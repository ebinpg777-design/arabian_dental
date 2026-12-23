# -*- coding: utf-8 -*-
"""Find the case when nobody is holding its number (client, 2026-12-22).

Track Order answered one question well - "where is S01234" - and the office is
asked a different one as often: "the bridge on 11 and 21 for that clinic", "what
is overdue", "what is standing at Ceramic". None of those has a number in it.

So this is the search behind the screen's filters: words, teeth, stage, due date,
bench, technician, route and category in one call, answered as rows the reader
can recognise the case by. The order is still found through the reader's own
rules - only what hangs off it is read as superuser, exactly as `get_work` does.
"""
import re
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace

from odoo import _, api, fields, models
from odoo.fields import Domain
from odoo.tools import SQL

from odoo.addons.lab_fieldwork.models.route_orders import STAGES

# A page of rows, and how many orders one search may weigh before it says "narrow
# it down". The stage of a case is worked out, not stored, so every candidate has
# to be looked at before the stage chips can be counted.
FIND_PAGE = 50
FIND_SCAN = 3000
# How many delivery notes, invoices or jobs a typed number may lead back from.
LOOKUP_ROWS = 300

# FDI notation: quadrants 1-4 are the permanent teeth, 5-8 the milk teeth.
TOOTH = re.compile(r'^[1-8][1-8]$')
ARCH = {'upper': '[1256][1-8]', 'lower': '[3478][1-8]'}
ARCH_JAWS = {'upper': ('upper', 'ul'), 'lower': ('lower', 'ul')}
ARCH_NAMES = {'upper': 'Upper', 'lower': 'Lower'}

SCOPES = ('all', 'order', 'patient', 'clinic', 'product', 'paper', 'job')
FLAGS = ('urgent', 'pending', 'rework', 'trial', 'scan', 'hold', 'watch')
DUES = ('overdue', 'today', 'tomorrow', 'week')
PERIOD_DAYS = {'today': 0, '7': 7, '30': 30, '90': 90}
PERIODS = ('open', 'all', 'range') + tuple(PERIOD_DAYS)
SORTS = {
    'new': 'date_order desc, id desc',
    'old': 'date_order, id',
    'due': 'date_due asc nulls last, date_order desc, id desc',
}
# Still owed to the doctor: a due date that has passed means something only here.
UNDELIVERED = ('registered', 'waiting', 'lab', 'ready', 'out')


class LabTrackFind(models.AbstractModel):
    _inherit = 'lab.track'

    # ------------------------------------------------------------------ doors
    @api.model
    def find(self, criteria=None, offset=0):
        """The orders that answer `criteria`, a page at a time."""
        return self._find(criteria, offset, self.env['sale.order'])

    @api.model
    def floor_find(self, criteria=None, offset=0):
        return self._find(criteria, offset, self._floor_orders())

    @api.model
    def overview(self):
        """The counts on the quick tiles: what the office asks about every day."""
        return self._overview(self.env['sale.order'])

    @api.model
    def floor_overview(self):
        return self._overview(self._floor_orders())

    @api.model
    def find_options(self):
        """What the filter lists offer: benches, the technicians holding work now,
        routes and product categories. Names only."""
        # Who holds work of an order still open: a name that lists nothing is no help.
        self.env.cr.execute("""
            SELECT DISTINCT standing.bench_user_id
              FROM (%s) standing JOIN sale_order o ON o.id = standing.sale_id
             WHERE standing.bench_user_id IS NOT NULL
               AND (o.state IN ('draft', 'sent')
                    OR (o.state IN ('sale', 'done') AND o.invoice_status != 'invoiced'))
        """ % self._standing_sql())
        people = self.env['res.users'].sudo().with_context(active_test=False).browse(
            [row[0] for row in self.env.cr.fetchall()])
        categories = self.env['product.category'].sudo().browse([
            categ.id for [categ] in self.env['product.template'].sudo()._read_group(
                [('sale_ok', '=', True)], ['categ_id']) if categ])
        return {
            'benches': [{'id': w.id, 'name': w.display_name} for w in
                        self.env['mrp.workcenter'].sudo().search([], order='sequence, name')],
            'technicians': [{'id': u.id, 'name': u.name}
                            for u in people.sorted(lambda u: (u.name or '').lower())],
            'routes': [{'id': t.id, 'name': t.name} for t in
                       self.env['crm.team'].sudo().search([], order='name')],
            'categories': [{'id': c.id, 'name': c.display_name}
                           for c in categories.sorted('display_name')],
        }

    @api.model
    def floor_find_options(self):
        self._floor_orders()
        return self.find_options()

    @api.model
    def toggle_watch(self, order_id):
        """Star or unstar one order for the person asking; returns what it now is.

        The star is the reader's own and nobody else's, and it is put only on an
        order they may read: the list of starred orders names patients."""
        order = self.env['sale.order'].browse(int(order_id or 0)).exists()
        if not order:
            return False
        order.check_access('read')
        return self._toggle_watch(order)

    @api.model
    def floor_toggle_watch(self, order_id):
        order = self._floor_orders().browse(int(order_id or 0)).exists()
        return self._toggle_watch(order) if order else False

    @api.model
    def _toggle_watch(self, order):
        Watch = self.env['lab.order.watch'].sudo()
        mine = Watch.search([('user_id', '=', self.env.uid), ('order_id', '=', order.id)], limit=1)
        if mine:
            mine.unlink()
            return False
        Watch.create({'user_id': self.env.uid, 'order_id': order.id})
        return True

    # ------------------------------------------------------------------ what was asked
    @api.model
    def _criteria(self, raw):
        """`raw` as the browser sent it, made safe: unknown keys dropped, every list
        checked against what it may hold, every id an integer."""
        raw = raw if isinstance(raw, dict) else {}

        def number(key):
            try:
                return max(0, int(raw.get(key) or 0))
            except (TypeError, ValueError):
                return 0

        def words(key, allowed):
            value = raw.get(key) or []
            value = [value] if isinstance(value, str) else value
            return [word for word in allowed if word in value] if isinstance(value, list) else []

        teeth = []
        asked = raw.get('teeth') or []
        for tooth in (asked if isinstance(asked, list) else [])[:64]:
            tooth = str(tooth).strip()
            if TOOTH.match(tooth) and tooth not in teeth:
                teeth.append(tooth)
        return {
            'text': str(raw.get('text') or '').strip()[:80],
            'scope': raw.get('scope') if raw.get('scope') in SCOPES else 'all',
            'teeth': teeth[:32],
            'teeth_all': raw.get('teeth_mode') == 'all',
            'jaw': raw.get('jaw') if raw.get('jaw') in ARCH else '',
            'stages': words('stages', [key for key, _label in STAGES]),
            'flags': words('flags', FLAGS),
            'due': raw.get('due') if raw.get('due') in DUES else '',
            'period': raw.get('period') if raw.get('period') in PERIODS else '',
            'date_from': fields.Date.to_date(raw.get('date_from') or False) if self._is_day(
                raw.get('date_from')) else False,
            'date_to': fields.Date.to_date(raw.get('date_to') or False) if self._is_day(
                raw.get('date_to')) else False,
            'bench': number('bench'),
            'technician': number('technician'),
            'route': number('route'),
            'category': number('category'),
            'clinic': number('clinic'),
            'sort': raw.get('sort') if raw.get('sort') in SORTS else 'new',
        }

    @api.model
    def _is_day(self, value):
        return isinstance(value, str) and bool(re.match(r'^\d{4}-\d{2}-\d{2}$', value))

    @api.model
    def _day_start_utc(self, day):
        """Midnight at the start of `day` on the reader's own clock, as stored."""
        reader = self._tz_reader()
        start = datetime.combine(day, time.min, tzinfo=reader.env.tz)
        return start.astimezone(timezone.utc).replace(tzinfo=None)

    @api.model
    def _open_domain(self):
        """Still open: not confirmed yet, or confirmed and not finished.

        An order is finished when it is billed. A rework or a trial never is
        (`_never_billed_domain`), so the bill cannot be what closes it: it is
        finished once it is delivered. Without this every delivered rework stood
        in the open work, and among the late ones, for good."""
        # `any!`: the reader's right to the order was settled by the search itself;
        # whether its box was handed over is read whatever their delivery rights.
        delivered = Domain('delivery_ids', 'any!', Domain('direction', '=', 'out')
                           & Domain('state', '=', 'delivered'))
        confirmed = Domain('state', 'in', ('sale', 'done')) & Domain('invoice_status', '!=', 'invoiced')
        return Domain('state', 'in', ('draft', 'sent')) | (
            confirmed & ~(self._never_billed_domain() & delivered))

    @api.model
    def _never_billed_domain(self):
        """Reworks and trials: made again, or sent to be tried in, at no charge.
        "Reworks and trials are no need to be invoiced" (client, 2026-12-23), so
        nothing on this screen waits for a bill on them."""
        domain = Domain('is_rework', '=', True)
        if 'is_trial' in self.env['sale.order']._fields:
            domain |= Domain('is_trial', '=', True)
        return domain

    @api.model
    def _never_billed(self, order):
        return bool(order.is_rework or ('is_trial' in order._fields and order.is_trial))

    @api.model
    def _find_period(self, c):
        """Which period a search reads when the reader has not picked one.

        Nothing typed means the question is about the work in hand, so the open
        orders. A name or a number is as often about last month's case, and a
        starred order stays starred after it is billed: both read every date."""
        return c['period'] or ('all' if c['text'] or 'watch' in c['flags'] else 'open')

    @api.model
    def _find_domain(self, c, today):
        """(domain, answer) - everything the ORM can filter on, and what the screen
        is told about the period it read."""
        domain = Domain.TRUE
        answer = {}
        if c['text']:
            domain &= self._text_domain(c['text'], c['scope'])

        period = answer['period'] = self._find_period(c)
        if period == 'open':
            domain &= self._open_domain()
        elif period != 'all':
            if period == 'range':
                start, end = c['date_from'] or today, c['date_to'] or today
                if end < start:
                    start, end = end, start
            else:
                start, end = today - timedelta(days=PERIOD_DAYS[period]), today
            answer['date_from'] = fields.Date.to_string(start)
            answer['date_to'] = fields.Date.to_string(end)
            domain &= Domain('date_order', '>=', self._day_start_utc(start))
            domain &= Domain('date_order', '<', self._day_start_utc(end + timedelta(days=1)))

        Order = self.env['sale.order']
        flags = c['flags']
        if 'urgent' in flags:
            domain &= Domain('priority', 'in', ('urgent', 'emergency'))
        if 'rework' in flags:
            domain &= Domain('is_rework', '=', True)
        if 'trial' in flags:
            domain &= Domain('is_trial', '=', True) if 'is_trial' in Order._fields else Domain.FALSE
        if 'scan' in flags:
            scan = Domain('scanned_impression', '=', 'Yes')
            if 'scan_id' in Order._fields:
                scan |= Domain('scan_id', '!=', False)
            domain &= scan
        if 'hold' in flags:
            domain &= Domain('hold_reason', '!=', False) | Domain('verification_state', '=', 'on_hold')
        if 'watch' in flags:
            domain &= Domain('id', 'in', self.env['lab.order.watch'].sudo().search(
                [('user_id', '=', self.env.uid)]).order_id.ids)
        if 'pending' in flags:
            domain &= Domain('id', 'in', self._pending_order_ids())

        due = c['due']
        if due == 'overdue':
            domain &= Domain('date_due', '<', today)
        elif due == 'today':
            domain &= Domain('date_due', '=', today)
        elif due == 'tomorrow':
            domain &= Domain('date_due', '=', today + timedelta(days=1))
        elif due == 'week':
            domain &= Domain('date_due', '>=', today) & Domain('date_due', '<=', today + timedelta(days=7))

        if c['bench'] or c['technician']:
            domain &= Domain('id', 'in', self._standing_order_ids(c['bench'], c['technician']))
        if c['route']:
            domain &= Domain('partner_id.team_id', '=', c['route']) | (
                Domain('partner_id.team_id', '=', False)
                & Domain('partner_id.commercial_partner_id.team_id', '=', c['route']))
        if c['category']:
            domain &= Domain('order_line.product_id.categ_id', 'child_of', c['category'])
        if c['clinic']:
            # One clinic and the doctors under it: "what else do they have with us".
            domain &= Domain('partner_id', 'child_of', c['clinic'])
        return domain, answer

    @api.model
    def _text_domain(self, text, scope):
        """Where a typed word is looked for. A reference always has a digit in it,
        so the delivery notes, invoices and jobs are only asked about a word that
        has one - a doctor's name costs nothing there."""
        parts = {
            'order': lambda: Domain('name', 'ilike', text),
            'patient': lambda: Domain('patient', 'ilike', text),
            'clinic': lambda: Domain('partner_id', 'ilike', text),
            'product': lambda: Domain('order_line.product_id', 'ilike', text),
            'paper': lambda: Domain('id', 'in', self._paper_order_ids(text)),
            'job': lambda: Domain('id', 'in', self._job_order_ids(text)),
        }
        if scope != 'all':
            return parts[scope]()
        keys = ['order', 'patient', 'clinic', 'product']
        if any(ch.isdigit() for ch in text):
            keys += ['paper', 'job']
        return Domain.OR([parts[key]() for key in keys])

    @api.model
    def _paper_order_ids(self, text):
        """Orders behind a delivery note, a consignment, a warehouse note or an
        invoice whose number holds `text`. Looked up as superuser - the office does
        not hold the delivery desk's rights - and only ever used to narrow a search
        the reader's own rules still decide."""
        ids = set(self.env['lab.delivery'].sudo().search(
            ['|', ('name', 'ilike', text), ('courier_awb', 'ilike', text)],
            order='id desc', limit=LOOKUP_ROWS).sale_order_id.ids)
        ids.update(self.env['stock.picking'].sudo().search(
            [('name', 'ilike', text), ('sale_id', '!=', False)],
            order='id desc', limit=LOOKUP_ROWS).sale_id.ids)
        invoices = self.env['account.move'].sudo().search(
            [('name', 'ilike', text), ('move_type', 'in', ('out_invoice', 'out_refund'))],
            order='id desc', limit=LOOKUP_ROWS)
        if invoices:
            self.env.cr.execute("""
                SELECT DISTINCT line.order_id
                  FROM account_move_line item
                  JOIN sale_order_line_invoice_rel rel ON rel.invoice_line_id = item.id
                  JOIN sale_order_line line ON line.id = rel.order_line_id
                 WHERE item.move_id = ANY(%s)""", [invoices.ids])
            ids.update(row[0] for row in self.env.cr.fetchall())
        return list(ids)

    @api.model
    def _job_order_ids(self, text):
        return self.env['mrp.production'].sudo().search(
            [('name', 'ilike', text), ('sale_id', '!=', False)],
            order='id desc', limit=LOOKUP_ROWS).sale_id.ids

    @api.model
    def _pending_order_ids(self):
        """Orders with a job the bench has marked pending."""
        Production = self.env['mrp.production']
        if 'lab_pending' not in Production._fields:
            return []
        return Production.sudo().search(
            [('lab_pending', '=', True), ('state', 'not in', ('done', 'cancel')),
             ('sale_id', '!=', False)]).sale_id.ids

    # Where each open job stands: the step being worked, else the first one still to
    # do. Route Orders' own reading (`_jobs_of`), so "standing at Cutting" lists the
    # orders whose row says Cutting. The floor table reads the first unfinished step
    # whatever is being worked, and a bench that took a job out of turn showed the
    # filter one bench and the row another.
    _STANDING_SQL = """
        SELECT job.sale_id, step.workcenter_id, step.bench_user_id
          FROM mrp_production job
          JOIN LATERAL (
                SELECT w.workcenter_id, %s AS bench_user_id
                  FROM mrp_workorder w
                 WHERE w.production_id = job.id AND w.state NOT IN ('done', 'cancel')
              ORDER BY (w.state = 'progress') DESC, w.sequence, w.id
                 LIMIT 1) step ON TRUE
         WHERE job.state NOT IN ('done', 'cancel') AND job.sale_id IS NOT NULL"""

    @api.model
    def _standing_sql(self):
        Workorder = self.env['mrp.workorder']
        Workorder.flush_model()
        self.env['mrp.production'].flush_model()
        return self._STANDING_SQL % (
            'w.bench_user_id' if 'bench_user_id' in Workorder._fields else 'NULL::integer')

    @api.model
    def _standing_order_ids(self, bench, technician):
        """Orders with a job standing at `bench` (and/or with `technician`) now."""
        where, params = [], []
        if bench:
            where.append("workcenter_id = %s")
            params.append(bench)
        if technician:
            where.append("bench_user_id = %s")
            params.append(technician)
        self.env.cr.execute(
            "SELECT DISTINCT sale_id FROM (%s) standing WHERE %s" % (
                self._standing_sql(), ' AND '.join(where)), params)
        return [row[0] for row in self.env.cr.fetchall()]

    @api.model
    def _find_teeth(self, query, c):
        """Narrow `query` to orders with the teeth asked for.

        Teeth are written on the line as the lab writes them ("12, 11, 21"), so a
        tooth is that number with no digit either side of it - 11 must not find
        "1 unit" or tooth 41 written "411" by mistake. Added to the reader's own
        query rather than run on its own: tooth 11 is on thousands of orders, and
        the reader's rules and the period have to cut that down first."""
        order_id = query.table.id

        def lines(condition):
            query.add_where(SQL(
                "EXISTS (SELECT 1 FROM sale_order_line tl WHERE tl.order_id = %s AND %s)",
                order_id, condition))

        def has(numbers):
            return SQL("tl.teeth ~ %s", r'(^|\D)(%s)(\D|$)' % numbers)

        if c['teeth'] and c['teeth_all']:
            for tooth in c['teeth']:
                lines(has(tooth))
        elif c['teeth']:
            lines(has('|'.join(c['teeth'])))
        if c['jaw']:
            # A full denture is sold by the jaw with no tooth written at all.
            lines(SQL("(tl.ul IN %s OR %s)", ARCH_JAWS[c['jaw']], has(ARCH[c['jaw']])))

    # ------------------------------------------------------------------ the search
    @api.model
    def _find(self, criteria, offset, Order):
        c = self._criteria(criteria)
        reader = self._tz_reader()
        today = fields.Date.context_today(reader)
        domain, answer = self._find_domain(c, today)
        self.env['sale.order.line'].flush_model(['order_id', 'teeth', 'ul'])
        # PostgreSQL prices a search that ORs words across orders, clinics and
        # products high enough to JIT-compile it, and the compiling took a second
        # for a query that runs in sixty milliseconds. Off for this request only.
        self.env.cr.execute("SET LOCAL jit = off")
        query = Order.with_context(active_test=False)._search(
            domain, order=SORTS[c['sort']], limit=FIND_SCAN + 1)
        self._find_teeth(query, c)
        ids = list(query)
        capped = len(ids) > FIND_SCAN
        ids = ids[:FIND_SCAN]

        facts = self._stage_facts(ids, today)
        if c['due']:
            # A due date matters while the work is still owed: a case delivered a
            # week ago is not "overdue" because its day has passed.
            ids = [i for i in ids if facts[i]['stage'] in UNDELIVERED]
        counts = Counter(facts[i]['stage'] for i in ids)
        if c['stages']:
            ids = [i for i in ids if facts[i]['stage'] in c['stages']]

        try:
            offset = max(0, int(offset or 0))
        except (TypeError, ValueError):
            offset = 0
        page = ids[offset:offset + FIND_PAGE]
        answer.update({
            'rows': self._find_rows(page, facts, today),
            'total': len(ids),
            'offset': offset,
            'page': FIND_PAGE,
            'capped': capped,
            'scan': FIND_SCAN,
            'counts': dict(counts),
            'stages': [{'key': key, 'label': label} for key, label in STAGES],
            'read_at': self._clock_now(),
        })
        return answer

    @api.model
    def _stage_facts(self, order_ids, today=None):
        """{order id: {stage, due, late, pending, urgent}} for many orders at once.

        The stage is Route Orders' own rule (`lab.route.orders._stage`), fed from
        four grouped queries instead of a record at a time: the stage chips have to
        be counted over every candidate, and that is thousands of orders."""
        if not order_ids:
            return {}
        today = today or fields.Date.context_today(self._tz_reader())
        for model in ('sale.order', 'mrp.production', 'mrp.workorder', 'lab.delivery'):
            self.env[model].flush_model()
        cr = self.env.cr
        order_ids = list(order_ids)
        cr.execute("""
            SELECT id, state, invoice_status, date_due, priority
              FROM sale_order WHERE id = ANY(%s)""", [order_ids])
        orders = cr.fetchall()

        pending = 'lab_pending' in self.env['mrp.production']._fields
        cr.execute("""
            SELECT sale_id, count(*), count(*) FILTER (WHERE state = 'done'),
                   bool_or(%s AND state != 'done')
              FROM mrp_production
             WHERE sale_id = ANY(%%s) AND state != 'cancel'
          GROUP BY sale_id""" % ('COALESCE(lab_pending, FALSE)' if pending else 'FALSE'),
                   [order_ids])
        jobs = {order_id: {'total': total, 'done': done, 'pending': bool(waits)}
                for order_id, total, done, waits in cr.fetchall()}
        if jobs:
            cr.execute("""
                SELECT job.sale_id, count(*), count(*) FILTER (WHERE step.state = 'done')
                  FROM mrp_workorder step JOIN mrp_production job ON job.id = step.production_id
                 WHERE job.sale_id = ANY(%s) AND job.state != 'cancel' AND step.state != 'cancel'
              GROUP BY job.sale_id""", [list(jobs)])
            for order_id, total, done in cr.fetchall():
                jobs[order_id]['steps_done'] = bool(total) and done == total
        cr.execute("""
            SELECT sale_order_id, bool_or(state = 'delivered'), bool_or(state != 'delivered')
              FROM lab_delivery
             WHERE sale_order_id = ANY(%s) AND direction = 'out'
               AND state IN ('assigned', 'out', 'delivered')
          GROUP BY sale_order_id""", [order_ids])
        boxes = {order_id: {'delivered': delivered, 'out': out}
                 for order_id, delivered, out in cr.fetchall()}

        rule = self.env['lab.route.orders']._stage
        facts = {}
        for order_id, state, invoice_status, due, priority in orders:
            job = jobs.get(order_id) or {}
            stage = rule(SimpleNamespace(state=state, invoice_status=invoice_status),
                         job, boxes.get(order_id) or {})
            owed = stage in UNDELIVERED
            facts[order_id] = {
                'stage': stage,
                'due': due,
                'late': bool(due and owed and due < today),
                'pending': bool(job.get('pending')),
                'urgent': priority in ('urgent', 'emergency'),
            }
        return facts

    @api.model
    def _day_label(self, day, today):
        """"21 Dec", and the year only when it is not this one."""
        if not day:
            return ''
        return day.strftime('%d %b' if day.year == today.year else '%d %b %Y')

    @api.model
    def _find_rows(self, order_ids, facts, today):
        """The rows of one page: Route Orders' own row - patient, clinic, what is
        being made and on which teeth, where it stands - with the stage in words and
        the due date weighed against today."""
        if not order_ids:
            return []
        reader = self._tz_reader()
        orders = reader.env['sale.order'].sudo().with_context(active_test=False).browse(order_ids)
        rows = reader.env['lab.route.orders'].sudo()._rows(orders)
        labels = dict(STAGES)
        for row in rows:
            fact = facts.get(row['id']) or {}
            due = fields.Date.to_date(row['due']) if row['due'] else False
            owed = row['stage'] in UNDELIVERED
            row.update({
                'stage_label': labels.get(row['stage'], ''),
                'date_label': self._day_label(fields.Date.to_date(row['date'] or False), today),
                'due_label': self._day_label(due, today),
                # Days until it is due (negative once it is late) - only while the
                # work is still owed; False otherwise, which is not the same as 0.
                'due_days': (due - today).days if due and owed else False,
                'late': bool(due and owed and due < today),
                'pending': bool(fact.get('pending')),
            })
        return rows

    # ------------------------------------------------------------------ the quick tiles
    @api.model
    def _overview(self, Order):
        """How many open orders each quick tile would list. Each count is the total
        the tile's own search returns, so the number and the list never disagree."""
        today = fields.Date.context_today(self._tz_reader())
        ids = list(Order.with_context(active_test=False)._search(
            self._open_domain(), order='date_order desc, id desc', limit=FIND_SCAN))
        facts = self._stage_facts(ids, today)
        pending = set(self._pending_order_ids())
        watched = self.env['lab.order.watch'].sudo().search(
            [('user_id', '=', self.env.uid)]).order_id.ids
        tally = Counter()
        for order_id, fact in facts.items():
            owed = fact['stage'] in UNDELIVERED
            tally['overdue'] += fact['late']
            tally['today'] += bool(owed and fact['due'] == today)
            tally['urgent'] += bool(fact['urgent'] and fact['stage'] == 'lab')
            tally['pending'] += order_id in pending
            tally['ready'] += fact['stage'] == 'ready'
        tally['watch'] = Order.with_context(active_test=False).search_count(
            [('id', 'in', watched)]) if watched else 0
        return {key: tally[key] for key in
                ('overdue', 'today', 'urgent', 'pending', 'ready', 'watch')}

    # ------------------------------------------------------------------ one case, in full
    @api.model
    def _case(self, o):
        """The search row of one order, for its own page: the same items, teeth,
        flags and due date the list showed, so the two never read differently."""
        today = fields.Date.context_today(self._tz_reader())
        facts = self._stage_facts([o.id], today)
        return self._find_rows([o.id], facts, today)[0]

    @api.model
    def _notes(self, o):
        """What the doctor or the executive wrote for the lab, where they wrote any."""
        notes = []
        for name in ('instruction', 'modification', 'lab_note'):
            if name in o._fields and o[name]:
                notes.append({'label': o._fields[name]._description_string(self.env),
                              'text': o[name]})
        if 'material_id' in o._fields and o.material_id:
            notes.append({'label': _('Material'), 'text': o.material_id.display_name})
        return notes

    @api.model
    def _standing(self, o):
        """Where the work stands this minute: one entry per job still open - the
        step being worked, else the first one still to do - with who has it and
        for how long. A case sold as Upper & Lower has a step open on each piece."""
        rows = []
        for mo in o.mrp_production_ids.filtered(lambda m: m.state not in ('done', 'cancel')):
            steps = mo.workorder_ids.sorted(lambda w: (w.sequence, w.id))
            chains = {}
            for wo in steps:
                chains.setdefault(wo.arch if 'arch' in wo._fields else '', []).append(wo)
            for arch, chain in chains.items():
                open_steps = [wo for wo in chain if wo.state not in ('done', 'cancel')]
                if not open_steps:
                    continue
                taken = [wo for wo in open_steps if self._step_taken(wo)]
                wo = (taken or open_steps)[0]
                done = [w for w in chain if w.state == 'done']
                if taken:
                    since = ('accepted_at' in wo._fields and wo.accepted_at) or wo.date_start
                else:
                    # Waiting since the step before it was finished, not since the
                    # job was raised: that is how long it has stood at THIS bench.
                    since = max((w.date_finished for w in done if w.date_finished),
                                default=False) or wo.create_date
                rows.append({
                    'job': mo.name,
                    'arch': ARCH_NAMES.get(arch, ''),
                    'arch_short': ARCH_NAMES.get(arch, '')[:1],
                    'bench': wo.workcenter_id.display_name or wo.name or '',
                    'step': wo.name or '',
                    'people': self._lab_step_people(wo),
                    'taken': bool(taken),
                    'since': self._stamp(since),
                    'hours': self._hours_since(since),
                    'done': len(done),
                    'total': len([w for w in chain if w.state != 'cancel']),
                    'pending': bool(self._lab_pending(mo)),
                })
        return rows

    @api.model
    def _step_taken(self, wo):
        """Has a bench taken this step - not merely been given it?"""
        if wo.state == 'progress':
            return True
        return 'accepted_at' in wo._fields and bool(wo.accepted_at) and not wo.handed_over_at

    @api.model
    def _now(self, o, case, standing, deliveries):
        """The answer in one sentence: {stage, title, detail}. What the person on
        the phone is told before anything else on the page is read."""
        stage = case['stage']
        title, detail = case['stage_label'], ''
        if stage == 'registered':
            title = _('Registered - not confirmed yet')
            detail = dict(o._fields['verification_state']._description_selection(self.env)).get(
                o.verification_state, '')
        elif stage == 'waiting':
            title = _('Confirmed - no job on the benches yet')
        elif stage == 'lab' and standing:
            first = standing[0]
            if first['taken']:
                title = _('At %(bench)s with %(people)s', bench=first['bench'],
                          people=first['people']) if first['people'] else _(
                              'Being worked at %s', first['bench'])
                detail = _('since %s', first['since']) if first['since'] else ''
            else:
                title = _('Waiting at %s', first['bench'])
                detail = _('given to %s, not started yet', first['people']) \
                    if first['people'] else _('nobody has taken it yet')
            if len(standing) > 1:
                detail = ' · '.join(filter(None, [detail, _('%s more open', len(standing) - 1)]))
        elif stage == 'ready':
            title = _('Finished in the lab - ready to send')
        elif stage == 'out':
            box = next((d for d in deliveries if d['state'] in ('assigned', 'out')), None)
            if box and box['mode'] == 'courier' and box['courier']:
                title = _('Out for delivery by %s', box['courier'])
                detail = box['awb']
            elif box and box['executive']:
                title = _('Out for delivery with %s', box['executive'])
        elif stage == 'delivered':
            box = next((d for d in deliveries if d['state'] == 'delivered'), None)
            if box and box['delivered']:
                title = _('Delivered %s', box['delivered'])
                detail = ' · '.join(filter(None, [
                    box['received_by'] and _('received by %s', box['received_by']),
                    box['near_place'] and _('left at %s', box['near_place'])]))
        elif stage == 'billed':
            title = _('Invoiced - no delivery on record')
        return {'stage': stage, 'title': title, 'detail': detail}

