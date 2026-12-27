# -*- coding: utf-8 -*-
"""An order changed from the Station Board, by the people making it.

A technician holding the case learns what the office could not: the doctor's
slip says two crowns, the impression shows a third tooth prepared; the shade on
the order is not the shade written on the box; "deliver before Friday" was on a
sticky note. Until now they walked to the office or rang it, because a
technician has no Sales rights - and must not be given them: the whole sales
side would open with them.

So the board brings the ORDER to the bench, the way the Scans desk brings a new
scan: the patient, the items (product, jaw, teeth, how many, shade, a remark),
the order's shade and due date and its "Anything special". No prices are sent
to the bench at all. Everything is read and written here, elevated, after the
board's own check that the person is posted to the station they ask from - and
only the fields listed below can be touched.

What a change does is said BEFORE it is saved (`review`), in the floor's words:
an added item starts a new job; a changed product or quantity is carried to
the job by the order's own amendment (lab_order_control - the job keeps the
steps already done); a removed item stops its job. A finished job's item cannot
be changed here. Every save is written on the order, with the bench and the
person. (client, 2026-12-27: "The technicians in the production can able to
edit a SO and add items and other informations, same like they are entering
the scans")
"""
import hashlib
import json
import re
from collections import defaultdict

from markupsafe import Markup, escape

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

JAWS = ('upper', 'lower', 'ul')
JAW_LABEL = {'upper': 'U', 'lower': 'L', 'ul': 'U+L'}
# FDI tooth numbers: permanent 11-48, primary 51-85
FDI = re.compile(r'^(?:[1-4][1-8]|[5-8][1-5])$')
UPPER_QUADRANTS = '1256'
TOKEN_SPLIT = re.compile(r'[\s,;/]+')
HEAD_TEXT = {           # field: the most a person types into it
    'patient': 120,
    'modification': 500,
    'instruction': 500,
    'lab_note': 4000,
}
MAX_QTY = 999
PICK_LIMIT = 40


class LabOrderEdit(models.AbstractModel):
    _name = 'lab.order.edit'
    _description = 'Edit an Order at the Bench'

    # ------------------------------------------------------------ who, which
    @api.model
    def _bench(self, workcenter_id):
        """The station asked from, and the asker posted to it - the board's rule
        for every act. Never called elevated: under sudo everybody is a manager."""
        try:
            return self.env['lab.station']._bench_asked_from(workcenter_id, _('edit an order'))
        except AccessError:
            # a bench the person may not even read is one they are not posted to
            raise UserError(_("You are not posted to that station, so you cannot edit an "
                              "order from it."))

    @api.model
    def _order_by_id(self, order_id):
        order = self.env['sale.order'].sudo().browse(int(order_id or 0)).exists()
        if not order:
            raise UserError(_("That order no longer exists."))
        if order.state == 'cancel':
            raise UserError(_("%s is cancelled.", order.name))
        return order

    @api.model
    def open_order(self, code=None, workorder_id=None, workcenter_id=None):
        """The order behind a job card - scanned, typed, or the card tapped on the
        board - or behind an order or job number typed in full. Reads only."""
        workcenter = self._bench(workcenter_id)
        if workorder_id:
            wo = self.env['mrp.workorder'].sudo().browse(int(workorder_id)).exists()
            order = wo.production_id.sale_id
            if not order:
                raise UserError(_("That job was not made for a sales order."))
            if order.state == 'cancel':
                raise UserError(_("%s is cancelled.", order.name))
        else:
            order, wo = self.env['lab.station']._order_from_code(code, workcenter)
        return self._sheet(order.sudo())

    # ------------------------------------------------------------ the sheet
    @api.model
    def _jobs(self, lines):
        """{line id: its jobs}, cancelled ones left out."""
        out = defaultdict(lambda: self.env['mrp.production'].sudo())
        if lines:
            for job in self.env['mrp.production'].sudo().search(
                    [('sale_line_id', 'in', lines.ids), ('state', '!=', 'cancel')], order='id'):
                out[job.sale_line_id.id] |= job
        return out

    @api.model
    def _job_info(self, jobs):
        """Where an item's job stands, as the board says it."""
        if not jobs:
            return False
        names = ', '.join(jobs.mapped('name'))
        live = jobs.filtered(lambda j: j.state != 'done')
        if not live:
            return {'names': names, 'state': 'done', 'where': _("Finished")}
        steps = live.workorder_ids.filtered(lambda w: w.state not in ('done', 'cancel')) \
            .sorted(lambda w: (w.sequence, w.id))
        started = live.workorder_ids.filtered(
            lambda w: w.state == 'done' or w.accepted_at or w.state == 'progress')
        where = steps[:1].workcenter_id.display_name or ''
        return {'names': names, 'state': 'lab' if started else 'waiting', 'where': where}

    @api.model
    def _note_of(self, line):
        """The remark written on an item: the line's description, unless it is only
        what the product says of itself (Odoo 20 keeps the product's name apart)."""
        name = (line.name or '').strip()
        if not name:
            return ''
        default = (line._get_sale_order_line_multiline_description_sale() or '').strip()
        if name in (default, (line.product_id.display_name or '').strip()):
            return ''
        return name

    @api.model
    def _shade(self, colour):
        return {'id': colour.id, 'name': colour.name} if colour else False

    @api.model
    def _sheet(self, order):
        order = order.sudo()
        lines = order.order_line.filtered(lambda l: not l.display_type and l.product_id)
        jobs = self._jobs(lines)
        rows = []
        for line in lines.sorted(lambda l: (l.sequence, l.id)):
            job = self._job_info(jobs.get(line.id))
            rows.append({
                'id': line.id,
                'product': {'id': line.product_id.id, 'name': line.product_id.display_name},
                'ul': line.ul or False,
                'teeth': line.teeth or '',
                'qty': line.product_uom_qty,
                'shade': self._shade(line.color_scheme),
                'note': self._note_of(line),
                'job': job,
                'locked': bool(job and job['state'] == 'done'),
            })
        invoices = order.invoice_ids.filtered(
            lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
        states = dict(order._fields['state']._description_selection(self.env))
        amendment = False
        if order._fields.get('has_amendment') and order.has_amendment:
            when = order.amendment_date and fields.Datetime.context_timestamp(
                self, order.amendment_date)
            amendment = {
                'note': order.amendment_note or '',
                'by': order.amendment_user_id.name or '',
                'on': when.strftime('%d %b, %H:%M') if when else '',
            }
        return {
            'id': order.id,
            'name': order.name,
            'state': order.state,
            'state_label': {'draft': _("Registered"), 'sent': _("Registered"),
                            'sale': _("Confirmed")}.get(order.state)
            or states.get(order.state, order.state),
            'confirmed': order.state == 'sale',
            'amending': bool(order._fields.get('lab_amending') and order.lab_amending),
            'clinic': order.partner_id.display_name or '',
            'partner_id': (order.partner_id.commercial_partner_id or order.partner_id).id,
            'patient': order.patient or '',
            'shade': self._shade(order.color_scheme),
            'date_due': fields.Date.to_string(order.date_due) if order.date_due else False,
            'modification': order.modification or '',
            'instruction': order.instruction or '',
            'lab_note': order.lab_note or '',
            'rush': order.priority in order.RUSH,
            'invoiced': ', '.join(invoices.mapped('name')),
            'amendment': amendment,
            'lines': rows,
            # what was shown, as it was read: a save over somebody else's change to
            # any of it is refused. Not the order's write date: the case moving on
            # between benches is no reason to refuse.
            'token': self._fingerprint(order, rows),
        }

    @api.model
    def _fingerprint(self, order, rows=None):
        if rows is None:
            rows = self._sheet(order)['lines']
        seen = [order.patient or '', order.color_scheme.id, str(order.date_due or ''),
                order.modification or '', order.instruction or '', order.lab_note or '',
                order.state]
        seen += [(r['id'], r['product']['id'], r['ul'], r['teeth'], r['qty'],
                  r['shade'] and r['shade']['id'], r['note']) for r in rows]
        return hashlib.sha1(json.dumps(seen, default=str).encode()).hexdigest()

    # ------------------------------------------------------------ the pickers
    @api.model
    def _usage(self, column, since_days, partner_id=None, limit=400):
        """How often each product (or shade) went on an order lately: {id: count}."""
        self.env['sale.order.line'].flush_model()
        self.env['sale.order'].flush_model()
        where = SQL("AND o.partner_id IN (SELECT id FROM res_partner WHERE commercial_partner_id = %s)",
                    int(partner_id)) if partner_id else SQL("")
        rows = self.env.execute_query(SQL("""
            SELECT l.%s, COUNT(*) FROM sale_order_line l JOIN sale_order o ON o.id = l.order_id
             WHERE o.state = 'sale' AND o.company_id = %s
               AND o.date_order >= (CURRENT_DATE - %s * INTERVAL '1 day') AND l.%s IS NOT NULL %s
             GROUP BY 1 ORDER BY 2 DESC LIMIT %s
        """, SQL.identifier(column), self.env.company.id, since_days, SQL.identifier(column), where, limit))
        return {r[0]: r[1] for r in rows}

    @api.model
    def products(self, query='', categ_id=None, partner_id=None, workcenter_id=None):
        """What can be added, the likely ones first: what THIS clinic orders, what the
        lab makes most, then the search - the field app's picker, at the bench."""
        self._bench(workcenter_id)
        Product = self.env['product.product'].sudo()
        base = [('sale_ok', '=', True)]
        usage = self._usage('product_id', 180)

        def rows(products, uses=usage):
            return [{'id': p.id, 'name': p.display_name, 'categ': p.categ_id.name or '',
                     'uses': uses.get(p.id, 0)} for p in products]

        def ranked(products, n, uses=usage):
            return rows(sorted(products, key=lambda p: (-uses.get(p.id, 0), p.display_name or ''))[:n], uses)

        out = {'clinic': [], 'frequent': [], 'results': [], 'categories': []}
        query = (query or '').strip()
        if query or categ_id:
            domain = list(base)
            if categ_id:
                domain.append(('categ_id', '=', int(categ_id)))
            if query:
                domain += ['|', ('name', 'ilike', query), ('default_code', 'ilike', query)]
            out['results'] = ranked(Product.search(domain, limit=300), PICK_LIMIT)
            return out
        top = [pid for pid in usage if pid][:60]
        out['frequent'] = ranked(Product.browse(top).exists().filtered('sale_ok'), 12)
        if partner_id:
            mine = self._usage('product_id', 365, partner_id=partner_id, limit=30)
            clinic = Product.browse([pid for pid in mine if pid]).exists().filtered('sale_ok')
            out['clinic'] = ranked(clinic, 8, mine)
        groups = Product._read_group(base, ['categ_id'], ['__count'])
        cats = sorted(((c, n) for c, n in groups if c), key=lambda g: -g[1])
        out['categories'] = [{'id': c.id, 'name': c.name, 'count': n} for c, n in cats[:14]]
        return out

    @api.model
    def shades(self, query='', workcenter_id=None, limit=24):
        """Shades, the ones actually ordered first: hundreds exist, a dozen do the work."""
        self._bench(workcenter_id)
        Colour = self.env['product.colour'].sudo()
        usage = self._usage('color_scheme', 365)
        query = (query or '').strip()
        if query:
            colours = Colour.search([('name', 'ilike', query)], limit=200)
        else:
            colours = Colour.browse([cid for cid in usage if cid][:limit * 2]).exists()
            if len(colours) < limit:
                colours |= Colour.search([('id', 'not in', colours.ids)], limit=limit - len(colours))
        ranked = sorted(colours, key=lambda c: (-usage.get(c.id, 0), c.name or ''))[:limit]
        return [{'id': c.id, 'name': c.name} for c in ranked]

    # ------------------------------------------------------------ the change
    @api.model
    def _teeth(self, text, jaw, label):
        """The teeth as the lab writes them, checked against the item's jaw."""
        text = (text or '').strip()
        if not text:
            return False
        if len(text) > 200:
            raise UserError(_("%s: that is too long for a list of teeth.", label))
        tokens = [t for t in TOKEN_SPLIT.split(text) if t]
        if jaw in ('upper', 'lower'):
            stray = [t for t in tokens if FDI.match(t)
                     and (t[0] in UPPER_QUADRANTS) != (jaw == 'upper')]
            if stray:
                raise UserError(_(
                    "%(item)s: tooth %(teeth)s is not in the %(jaw)s jaw. Change the jaw "
                    "to both, or take the tooth off.", item=label, teeth=', '.join(stray),
                    jaw=_("upper") if jaw == 'upper' else _("lower")))
        return ', '.join(tokens)

    @api.model
    def _item(self, row, label=None):
        """One item as typed at the bench, checked: {field: value} of the line."""
        product = self.env['product.product'].sudo().browse(int(row.get('product_id') or 0)).exists()
        if not product or not product.sale_ok:
            raise UserError(_("Choose what is to be made for every item."))
        label = label or product.display_name
        jaw = row.get('ul') or False
        if jaw and jaw not in JAWS:
            raise UserError(_("%s: the jaw is upper, lower or both.", label))
        try:
            qty = float(row.get('qty') or 0)
        except (TypeError, ValueError):
            qty = 0
        if qty <= 0 or qty > MAX_QTY:
            raise UserError(_("%s: the quantity must be at least 1.", label))
        shade = self.env['product.colour'].sudo().browse(int(row.get('shade_id') or 0)).exists()
        note = (row.get('note') or '').strip()
        if len(note) > 500:
            raise UserError(_("%s: the remark is too long - say it in Notes for the Lab.", label))
        return {
            'product_id': product.id,
            'ul': jaw,
            'teeth': self._teeth(row.get('teeth'), jaw, label),
            'product_uom_qty': qty,
            'color_scheme': shade.id or False,
            'note': note,
        }

    @api.model
    def _say_item(self, vals):
        """"Zirconia Crown (U · 14, 13 · ×2 · A2)" - an item as one line of text."""
        product = self.env['product.product'].sudo().browse(vals['product_id'])
        bits = [JAW_LABEL.get(vals.get('ul')) or '', vals.get('teeth') or '']
        qty = vals.get('product_uom_qty') or 0
        bits.append('×%s' % (int(qty) if float(qty).is_integer() else qty))
        shade = self.env['product.colour'].sudo().browse(vals.get('color_scheme') or [])
        bits.append(shade.name or '')
        return '%s (%s)' % (product.display_name, ' · '.join(b for b in bits if b))

    @api.model
    def _plan(self, order, changes):
        """What saving `changes` would do to the order - checked, described, nothing
        written. `review` shows it; `save` does exactly it."""
        order = order.sudo()
        changes = changes or {}
        head = changes.get('head') or {}
        confirmed = order.state == 'sale'
        steps, warnings = [], []
        head_vals = {}

        def say(kind, text, effect=''):
            steps.append({'kind': kind, 'text': text, 'effect': effect})

        # ---- the order's own facts
        names = {'patient': _("Patient"), 'modification': _("Modifications"),
                 'instruction': _("Special instructions"), 'lab_note': _("Notes for the lab")}
        for key, most in HEAD_TEXT.items():
            if key not in head:
                continue
            new = (head.get(key) or '').strip()
            if len(new) > most:
                raise UserError(_("%s is too long.", names[key]))
            if new != (order[key] or '').strip():
                head_vals[key] = new or False
                if key == 'patient':
                    say('head', _("Patient: %(old)s → %(new)s", old=order.patient or '—', new=new or '—'))
                else:
                    say('head', _("%s changed", names[key]), new[:160])
        if 'shade_id' in head:
            shade = self.env['product.colour'].sudo().browse(int(head.get('shade_id') or 0)).exists()
            if shade != order.color_scheme:
                head_vals['color_scheme'] = shade.id or False
                say('head', _("Order shade: %(old)s → %(new)s", old=order.color_scheme.name or '—',
                              new=shade.name or '—'),
                    _("Items on the old shade follow it."))
        if 'date_due' in head:
            due = head.get('date_due') or False
            try:
                due = fields.Date.to_date(due) if due else False
            except (TypeError, ValueError):
                raise UserError(_("The due date is not a date."))
            if due != order.date_due:
                head_vals['date_due'] = due
                say('head', _("Due date: %(old)s → %(new)s",
                              old=order.date_due.strftime('%d %b') if order.date_due else '—',
                              new=due.strftime('%d %b') if due else '—'))

        # ---- the items
        lines = order.order_line.filtered(lambda l: not l.display_type and l.product_id)
        by_id = {l.id: l for l in lines}
        jobs = self._jobs(lines)
        updates, removals, creates = [], self.env['sale.order.line'].sudo(), []
        follows = 'color_scheme' in head_vals          # items on the old shade go with it
        old_shade = order.color_scheme.id or False
        for row in changes.get('lines') or []:
            line = False
            if row.get('id'):
                line = by_id.get(int(row['id']))
                if not line:
                    raise UserError(_("An item of %s was changed by somebody else meanwhile. Open the "
                                      "order again.", order.name))
            job = jobs.get(line.id) if line else False
            info = self._job_info(job) if job else False
            if row.get('remove'):
                if not line:
                    continue
                if info and info['state'] == 'done':
                    raise UserError(_("%(job)s is finished: %(item)s cannot be taken off the order "
                                      "here.", job=info['names'], item=line.product_id.display_name))
                removals |= line
                if not confirmed:
                    effect = ''
                elif info:
                    effect = _("Its job %(job)s (%(where)s) is stopped.", job=info['names'],
                               where=info['where'] or _("not started"))
                else:
                    effect = ''
                say('remove', _("Taken off: %s", self._say_item({
                    'product_id': line.product_id.id, 'ul': line.ul, 'teeth': line.teeth,
                    'product_uom_qty': line.product_uom_qty,
                    'color_scheme': line.color_scheme.id})), effect)
                continue
            item = self._item(row)
            if not line:
                vals = {k: v for k, v in item.items() if k != 'note'}
                if item['note']:
                    vals['name'] = item['note']
                creates.append(vals)
                say('add', _("Added: %s", self._say_item(item)),
                    _("A new job starts for it.") if confirmed else
                    _("It goes into production when the order is confirmed."))
                continue
            # what differs on an item already on the order
            vals, said = {}, []
            if item['product_id'] != line.product_id.id:
                vals['product_id'] = item['product_id']
                said.append(_("%(old)s → %(new)s", old=line.product_id.display_name,
                              new=self.env['product.product'].sudo().browse(item['product_id']).display_name))
            if (item['ul'] or False) != (line.ul or False):
                vals['ul'] = item['ul']
                said.append(_("jaw %(old)s → %(new)s", old=JAW_LABEL.get(line.ul, '—'),
                              new=JAW_LABEL.get(item['ul'], '—')))
            if (item['teeth'] or False) != (line.teeth or False):
                vals['teeth'] = item['teeth']
                said.append(_("teeth %(old)s → %(new)s", old=line.teeth or '—', new=item['teeth'] or '—'))
            if item['product_uom_qty'] != line.product_uom_qty:
                vals['product_uom_qty'] = item['product_uom_qty']
                said.append(_("quantity %(old)s → %(new)s", old='%g' % line.product_uom_qty,
                              new='%g' % item['product_uom_qty']))
            if (item['color_scheme'] or False) != (line.color_scheme.id or False):
                # an item on the order's old shade follows the new one by itself
                if not (follows and line.color_scheme.id in (old_shade, False)
                        and item['color_scheme'] == head_vals['color_scheme']):
                    vals['color_scheme'] = item['color_scheme']
                    said.append(_("shade %(old)s → %(new)s", old=line.color_scheme.name or '—',
                                  new=self.env['product.colour'].sudo().browse(
                                      item['color_scheme'] or []).name or '—'))
            if item['note'] != self._note_of(line):
                vals['name'] = item['note'] or (
                    line._get_sale_order_line_multiline_description_sale() or '')
                said.append(_("remark changed"))
            if not vals:
                continue
            if info and info['state'] == 'done':
                raise UserError(_("%(job)s is finished: %(item)s cannot be changed here.",
                                  job=info['names'], item=line.product_id.display_name))
            effect = ''
            if confirmed and info and ('product_id' in vals or 'product_uom_qty' in vals):
                effect = _("Its job %s follows; the steps already done are kept.", info['names'])
                more = vals.get('product_uom_qty', line.product_uom_qty) - line.product_uom_qty
                # core's Change Quantity: a step done for fewer units than the job now
                # makes is open again for the rest - said before it happens
                done = job.filtered(lambda j: j.state != 'done').workorder_ids.filtered(
                    lambda w: w.state == 'done').sorted(lambda w: (w.sequence, w.id))
                if more > 0 and done:
                    effect = _(
                        "Its job %(job)s makes %(qty)s. %(steps)s done for %(old)s opens again "
                        "for %(more)s more: the job goes back to %(first)s.",
                        job=info['names'], qty='%g' % vals['product_uom_qty'],
                        steps=', '.join(done.mapped('workcenter_id.display_name')),
                        old='%g' % line.product_uom_qty, more='%g' % more,
                        first=done[:1].workcenter_id.display_name)
                    warnings.append(_("%(job)s goes back to %(first)s for the extra unit(s).",
                                      job=info['names'], first=done[:1].workcenter_id.display_name))
            updates.append((line, vals))
            say('change', _("%(item)s: %(what)s", item=line.product_id.display_name,
                            what=', '.join(said)), effect)
        if lines and len(lines) - len(removals) + len(creates) < 1:
            raise UserError(_("An order needs at least one item. To cancel the order, ask the office."))

        amend = confirmed and bool(removals or any(
            'product_id' in vals or 'product_uom_qty' in vals for _line, vals in updates))
        invoices = order.invoice_ids.filtered(
            lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
        if invoices and (creates or removals or amend):
            warnings.append(_("Already invoiced (%s): the invoice is not changed. The office "
                              "bills the difference.", ', '.join(invoices.mapped('name'))))
        if amend:
            warnings.append(_("Saved as an amendment of the order: production goes on, and the "
                              "order shows who changed it."))
        if amend and creates and any(jobs.get(l.id) for l in removals):
            # lab_order_control hands a stopped job to a new line of the same work
            warnings.append(_("Where an added item is the same work as one taken off, the old "
                              "item's job carries on for it instead of stopping."))
        amending = bool(order._fields.get('lab_amending') and order.lab_amending)
        if amending and (creates or updates or removals):
            warnings.append(_("The office is amending this order: your change goes with "
                              "theirs when they confirm it."))
        elif order.state in ('draft', 'sent') and (creates or updates or removals):
            warnings.append(_("The order is not confirmed yet: nothing goes into production "
                              "until it is."))
        return {
            'head': head_vals, 'updates': updates, 'removals': removals, 'creates': creates,
            'amend': amend, 'steps': steps, 'warnings': warnings,
        }

    @api.model
    def review(self, order_id, changes, workcenter_id=None):
        """Said before it is done: what saving would change, and what that does."""
        self._bench(workcenter_id)
        plan = self._plan(self._order_by_id(order_id), changes)
        return {'steps': plan['steps'], 'warnings': plan['warnings'], 'nothing': not plan['steps']}

    @api.model
    def save(self, order_id, changes, token=None, amendment_done=False, workcenter_id=None):
        workcenter = self._bench(workcenter_id)
        order = self._order_by_id(order_id)
        if token and self._fingerprint(order) != token:
            raise UserError(_("%s was changed by somebody else while it was open here. Open it "
                              "again to see the change, then make yours.", order.name))
        plan = self._plan(order, changes)
        wants_done = bool(amendment_done and order._fields.get('has_amendment') and order.has_amendment)
        if not plan['steps'] and not wants_done:
            raise UserError(_("Nothing was changed."))
        if plan['steps']:
            self._apply(order, plan, workcenter)
        if wants_done:
            # as the person, through the order's own rule (manufacturing users may)
            self.env['sale.order'].browse(order.id).action_amendment_done()
        counts = defaultdict(int)
        for step in plan['steps']:
            counts[step['kind']] += 1
        bits = []
        if counts['add']:
            bits.append(_("%s item(s) added", counts['add']))
        if counts['change']:
            bits.append(_("%s item(s) changed", counts['change']))
        if counts['remove']:
            bits.append(_("%s item(s) taken off", counts['remove']))
        if counts['head']:
            bits.append(_("order details changed"))
        if wants_done:
            bits.append(_("amendment done"))
        return {'order': order.name,
                'message': _("%(order)s saved: %(what)s.", order=order.name, what=', '.join(bits))}

    @api.model
    def _apply(self, order, plan, workcenter):
        """The plan, written. One transaction: if the order cannot be confirmed again
        after an amendment, nothing of it stays."""
        order = order.sudo().with_context(lab_order_edit=True)
        if plan['amend']:
            order.action_amend()
        if plan['head']:
            order.write(plan['head'])
        for line, vals in plan['updates']:
            line.write(vals)
        if plan['removals']:
            plan['removals'].unlink()
        if plan['creates']:
            order.write({'order_line': [Command.create(vals) for vals in plan['creates']]})
        if plan['amend']:
            # the doctor was told once that the case is registered: not again
            order.with_context(lab_order_edit_reconfirm=True).action_confirm()
            if order.state != 'sale':
                raise UserError(_("%s could not be confirmed again after the change, so nothing was "
                                  "saved. Ask the office to make it.", order.name))
        items = Markup('').join(
            Markup('<li>%s%s</li>') % (step['text'], Markup(' <i>%s</i>') % step['effect']
                                        if step['effect'] else '')
            for step in plan['steps'])
        order.message_post(body=Markup('%s<ul>%s</ul>') % (
            _("Changed from the %(bench)s bench by %(user)s:", bench=workcenter.display_name,
              user=self.env.user.name), items))


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _whatsapp_send_event(self, event):
        # An order confirmed again after a change made at a bench is not a new case:
        # the doctor already had "Case Registered" for it.
        if event == 'order_confirm' and self.env.context.get('lab_order_edit_reconfirm'):
            return
        return super()._whatsapp_send_event(event)
