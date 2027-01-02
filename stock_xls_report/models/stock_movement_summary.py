# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

LAB_TZ = 'Asia/Kolkata'
# every column is the change it makes to the stock: opening + all of them = closing
MOVES = ('purchase', 'production', 'transfer_in', 'transfer_out', 'used', 'issue', 'sale', 'adjust')
COLUMNS = ('opening', *MOVES, 'closing')
INSIDE = ('internal', 'transit')
MAX_LINES = 500


class StockMovementSummary(models.AbstractModel):
    _name = 'stock.movement.summary'
    _description = 'Stock Movement Summary'

    # ------------------------------------------------------------------
    # Period
    # ------------------------------------------------------------------
    def _local_tz(self):
        """Context tz, else user tz, else company tz, else Kolkata."""
        name = (self.env.context.get('tz') or self.env.user.tz
                or self.env.company.partner_id.tz or LAB_TZ)
        try:
            return pytz.timezone(name)
        except pytz.UnknownTimeZoneError:
            return pytz.timezone(LAB_TZ)

    def _day_start_utc(self, day):
        """Local midnight at the start of `day`, as the naive UTC datetime moves store."""
        local = self._local_tz().localize(datetime.combine(day, time.min))
        return local.astimezone(pytz.utc).replace(tzinfo=None)

    def _bounds(self, date_from, date_to):
        first, last = fields.Date.to_date(date_from), fields.Date.to_date(date_to)
        if not first or not last or first > last:
            raise UserError(self.env._("Choose a first day that is not after the last day."))
        return self._day_start_utc(first), self._day_start_utc(last + timedelta(days=1))

    def _check_reader(self):
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(self.env._("The stock movement summary is for Inventory users."))

    # ------------------------------------------------------------------
    # Figures
    # ------------------------------------------------------------------
    def _hits(self, dt_to):
        """Each done move once per internal location it touches, signed."""
        def one(here, there, sign, production, transfer):
            return SQL("""
                SELECT m.id, m.date, m.product_id,
                       m.%(here)s AS location_id, m.%(there)s AS other_id,
                       %(sign)s * m.quantity * mu.factor / COALESCE(NULLIF(pu.factor, 0), 1) AS qty,
                       CASE WHEN o.usage = 'supplier' THEN 'purchase'
                            WHEN o.usage = 'production' THEN %(production)s
                            WHEN o.usage IN ('internal', 'transit') THEN %(transfer)s
                            WHEN o.usage = 'customer' THEN 'sale'
                            WHEN o.usage = 'inventory' AND NOT COALESCE(m.is_inventory, FALSE) THEN 'used'
                            ELSE 'adjust' END AS kind
                  FROM stock_move m
                  JOIN stock_location h ON h.id = m.%(here)s AND h.usage = 'internal'
                  JOIN stock_location o ON o.id = m.%(there)s
                  JOIN product_product p ON p.id = m.product_id
                  JOIN product_template t ON t.id = p.product_tmpl_id
                  JOIN uom_uom mu ON mu.id = m.uom_id
                  JOIN uom_uom pu ON pu.id = t.uom_id
                 WHERE m.state = 'done' AND m.date < %(to)s AND m.company_id = ANY(%(companies)s)
                   AND m.location_id != m.location_dest_id
            """, here=SQL.identifier(here), there=SQL.identifier(there), sign=sign,
                production=production, transfer=transfer, to=dt_to, companies=self.env.companies.ids)
        return SQL("%s UNION ALL %s",
                   one('location_dest_id', 'location_id', 1, 'production', 'transfer_in'),
                   one('location_id', 'location_dest_id', -1, 'issue', 'transfer_out'))

    @api.model
    def get_summary(self, date_from, date_to):
        """Every figure of the period, per location and product: the page filters,
        groups and adds them up itself, so a click never waits for the server."""
        self._check_reader()
        dt_from, dt_to = self._bounds(date_from, date_to)
        self.env['stock.move'].flush_model()
        # one reading of the moves; a transfer of the period keeps its other location
        self.env.cr.execute(SQL("""
            SELECT location_id, product_id, CASE WHEN date < %(start)s THEN 'opening' ELSE kind END AS col,
                   CASE WHEN date >= %(start)s AND kind IN ('transfer_in', 'transfer_out') THEN other_id END AS other,
                   SUM(qty), COUNT(*)
              FROM (%(hits)s) AS hit GROUP BY 1, 2, 3, 4
        """, start=dt_from, hits=self._hits(dt_to)))
        found = self.env.cr.fetchall()
        inside = set(self.env['stock.location'].with_context(active_test=False).search([('usage', '=', 'internal')]).ids)
        cells, routes = {}, []
        for location_id, product_id, col, other_id, qty, count in found:
            qty = float(qty or 0.0)
            cell = cells.setdefault((location_id, product_id), {})
            cell[col] = cell.get(col, 0.0) + qty
            # a way between two locations is told once, by the one that sends
            if col == 'transfer_out':
                routes.append([location_id, other_id, product_id, round(-qty, 6), count])
            elif col == 'transfer_in' and other_id not in inside:
                routes.append([other_id, location_id, product_id, round(qty, 6), count])

        rows = []
        for (location_id, product_id), cell in cells.items():
            values = [cell.get(col, 0.0) for col in COLUMNS[:-1]]
            values.append(sum(values))
            values = [round(v, 6) + 0.0 for v in values]
            if any(values):
                rows.append([location_id, product_id, values])

        product_ids = {r[1] for r in rows} | {r[2] for r in routes}
        # archived products still moved stock in the period and still hold it
        products = self.env['product.product'].with_context(active_test=False).search([('id', 'in', list(product_ids))])
        location_ids = {r[0] for r in rows} | {x for r in routes for x in r[:2]}
        locations = self.env['stock.location'].with_context(active_test=False).search([
            '|', ('id', 'in', list(location_ids)),
            '&', '&', ('usage', '=', 'internal'), ('active', '=', True),
            ('company_id', 'in', [False, *self.env.companies.ids])])
        currency = self.env.company.currency_id
        products.product_tmpl_id.fetch(['name', 'uom_id', 'categ_id', 'is_storable'])
        known = set(products.ids)
        return {
            'from': fields.Date.to_string(fields.Date.to_date(date_from)),
            'to': fields.Date.to_string(fields.Date.to_date(date_to)),
            'columns': list(COLUMNS),
            'rows': [r for r in rows if r[1] in known],
            'routes': [r for r in routes if r[2] in known],
            'products': {p.id: {
                'name': p.name if not p.product_template_variant_value_ids else p.with_context(display_default_code=False).display_name,
                'code': p.default_code or '',
                'uom': p.uom_id.name,
                'cost': p.standard_price,
                'categ': p.categ_id.id or 0,
                'archived': not p.active,
                # Odoo keeps no stock on hand for the others
                'tracked': p.is_storable,
            } for p in products},
            'categories': [{'id': c.id, 'name': c.complete_name, 'path': [int(x) for x in (c.parent_path or '').split('/') if x]}
                           for c in products.categ_id.sorted('complete_name')],
            'locations': [{'id': l.id, 'name': l.complete_name, 'internal': l.usage == 'internal'}
                          for l in locations.sorted('complete_name')],
            'symbol': currency.symbol,
            'company': self.env.company.name,
        }

    # ------------------------------------------------------------------
    # Movements behind a figure
    # ------------------------------------------------------------------
    @api.model
    def get_movements(self, date_from, date_to, product_ids, location_ids, kind=None, route=None):
        """The movements behind a figure, oldest first.

        `kind` is one column; without it every movement of the period is listed
        with the balance after it. `route` is [from, to] for one way between two
        locations, whatever locations are chosen.
        """
        self._check_reader()
        dt_from, dt_to = self._bounds(date_from, date_to)
        product_ids = [int(p) for p in product_ids]
        if kind and kind not in MOVES:
            raise UserError(self.env._("There is no such column."))
        where = [SQL("product_id = ANY(%s)", product_ids)]
        if route:
            start, end = (int(x) for x in route)
            # a way is told once, by the location that sends; transit has no such side
            sends = self.env['stock.location'].browse(start).usage == 'internal'
            here, there, kind = (start, end, 'transfer_out') if sends else (end, start, 'transfer_in')
            where += [SQL("location_id = %s", here), SQL("other_id = %s", there)]
        else:
            where.append(SQL("location_id = ANY(%s)", [int(x) for x in location_ids]))
        if kind:
            where += [SQL("kind = %s", kind), SQL("date >= %s", dt_from)]
        self.env['stock.move'].flush_model()
        self.env.cr.execute(SQL("""
            WITH hit AS (%s)
            SELECT id, date, product_id, location_id, other_id, qty, kind FROM hit
             WHERE %s ORDER BY date, id, qty DESC
        """, self._hits(dt_to), SQL(" AND ").join(where)))
        hits = self.env.cr.fetchall()
        opening = sum(float(h[5] or 0) for h in hits if h[1] < dt_from)
        hits = [h for h in hits if h[1] >= dt_from]
        moves = self.env['stock.move'].search([('id', 'in', list({h[0] for h in hits}))])
        allowed = {m.id: m for m in moves}
        hits = [h for h in hits if h[0] in allowed]
        products = self.env['product.product'].with_context(active_test=False).browse({h[2] for h in hits})
        cost = {p.id: p.standard_price for p in products}
        balance, lines = opening, []
        for move_id, when, product_id, here, there, qty, hit_kind in hits:
            qty = float(qty or 0.0)
            balance += qty
            lines.append((move_id, when, product_id, here, there, qty, hit_kind, balance))
        total = sum(line[5] for line in lines)
        value = sum(line[5] * cost[line[2]] for line in lines)
        count = len(lines)
        # the latest ones, when there are too many to read
        lines = lines[-MAX_LINES:]
        self.env['stock.move'].browse([line[0] for line in lines]).fetch(['picking_id', 'reference', 'origin'])
        names = {l.id: l.complete_name for l in self.env['stock.location'].with_context(active_test=False).search(
            [('id', 'in', list({x for line in lines for x in line[3:5]}))])}
        tz = self._local_tz()
        return {
            'opening': round(opening, 6),
            'closing': round(balance, 6),
            'total': round(total, 6),
            'value': round(value, 2),
            'count': count,
            'lines': [{
                'key': index,
                'when': pytz.utc.localize(when).astimezone(tz).strftime('%d %b %Y, %I:%M %p'),
                'doc': self._document(allowed[move_id]),
                'product': product_id,
                'from': names.get(there if qty > 0 else here, ''),
                'to': names.get(here if qty > 0 else there, ''),
                'kind': hit_kind,
                'qty': round(qty, 6),
                'value': round(qty * cost[product_id], 2),
                'balance': round(after, 6),
            } for index, (move_id, when, product_id, here, there, qty, hit_kind, after) in enumerate(lines)],
        }

    def _document(self, move):
        """Name of the document of a move, and where it opens for this user."""
        record = move.picking_id
        if not record:
            order = move.production_id or move.raw_material_production_id
            record = order if order.has_access('read') else record
        name = move.reference or move.origin or ''
        if not record or not record.has_access('read'):
            return {'name': name, 'origin': '', 'model': False, 'id': False}
        return {'name': record.name, 'origin': record.origin or '', 'model': record._name, 'id': record.id}
