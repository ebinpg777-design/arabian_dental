# -*- coding: utf-8 -*-
"""Route Orders: every order on an executive's routes, on one phone screen.

My Day's "Track order" answers one question at a clinic door - where is this
patient's work - and reads only what is still open. This is the whole picture:
every order of the routes for a period, registered to delivered, with the patient,
the clinic, the work, its teeth and shade, where it stands in the lab and who has
it, and the flags an executive acts on (scan order, rework, trial, urgent, on
hold, doctor call). The screen filters and searches in the phone itself, so one
light read here is all it asks of the server.

An executive is not shown an order's prices, so nothing here hands back the record:
every answer is a fixed list of keys, read elevated, for THEIR routes only (and the
boxes in their bag). A manager reads any route. No answer carries a link into a
form. (client, 2026-12-21: "they can see the SOs in their route... easily see and
filter and search by customer, patient, product, teeth etc. and also filter the
scanned SOs")
"""
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

# What a period chip reads: days back from today; None = everything still open.
PERIODS = {'open': None, 'today': 0, '7': 7, '30': 30, '90': 90}
MAX_SPAN_DAYS = 120          # the longest "from - to" a phone is given
MAX_ROWS = 2500              # the newest this many; the screen says when it was cut
STAGES = [
    ('registered', 'Registered'),
    ('waiting', 'Confirmed'),
    ('lab', 'In the lab'),
    ('ready', 'Ready'),
    ('out', 'Out for delivery'),
    ('billed', 'Invoiced'),
    ('delivered', 'Delivered'),
    ('cancel', 'Cancelled'),
]


class LabOrderWatch(models.Model):
    """An order one executive is keeping an eye on: their own star, nobody else's."""
    _name = 'lab.order.watch'
    _description = "Executive's Watched Order"
    _rec_name = 'order_id'

    user_id = fields.Many2one('res.users', required=True, index=True, ondelete='cascade',
                              default=lambda self: self.env.user)
    order_id = fields.Many2one('sale.order', required=True, index=True, ondelete='cascade')

    _user_order_uniq = models.Constraint(
        'unique(user_id, order_id)', 'You are already watching this order.')


class LabRouteOrders(models.AbstractModel):
    _name = 'lab.route.orders'
    _description = 'Field Work - Orders on My Routes'

    # ------------------------------------------------------------------ who, which routes
    @api.model
    def _is_manager(self):
        return self.env.user.has_group('lab_fieldwork.group_fieldwork_manager') \
            or self.env.user.has_group('base.group_system')

    @api.model
    def _check_field_person(self):
        if not (self._is_manager() or self.env.user.has_group('lab_fieldwork.group_fieldwork_executive')):
            raise AccessError(_("Route Orders is for the field team."))

    @api.model
    def _my_routes(self):
        """The routes this person may read: their own; every route for a manager."""
        if self._is_manager():
            return self.env['crm.team'].sudo().search([], order='name')
        return self.env.user.fw_route_ids.sudo().sorted('name')

    @api.model
    def _carried_ids(self):
        return self.env['lab.my.day']._track_carried_ids()

    @api.model
    def _in_scope(self, order):
        """May this person be told about `order` (a sudo record)?"""
        if self._is_manager():
            return True
        team = order.partner_id.team_id or order.partner_id.commercial_partner_id.team_id
        return team.id in self.env.user.fw_route_ids.ids or order.id in self._carried_ids()

    # ------------------------------------------------------------------ the board
    @api.model
    def get_board(self, period='open', team_id=None, date_from=None, date_to=None, partner_id=None):
        """Every order of the routes for the period, as light rows the screen filters
        by itself. `period`: open (all still open, any date), today, 7, 30, 90 (days
        back) or range (date_from - date_to). `team_id` narrows to one route;
        `partner_id` to one clinic."""
        self._check_field_person()
        manager = self._is_manager()
        routes = self._my_routes()
        today = fields.Date.context_today(self)
        answer = {
            'today': fields.Date.to_string(today),
            'manager': manager,
            'routes': [{'id': team.id, 'name': team.name} for team in routes],
            'stages': [{'key': key, 'label': label} for key, label in STAGES],
            'period': period if period in PERIODS or period == 'range' else 'open',
            'rows': [], 'capped': False, 'no_route': False,
            'read_at': fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%H:%M'),
        }
        carried = [] if manager else self._carried_ids()
        if not routes and not carried:
            answer['no_route'] = True
            return answer
        team_id = int(team_id) if team_id and int(team_id) in routes.ids else False
        answer['team_id'] = team_id
        scope = [team_id] if team_id else routes.ids
        on_route = ['|', ('partner_id.team_id', 'in', scope),
                    '&', ('partner_id.team_id', '=', False),
                         ('partner_id.commercial_partner_id.team_id', 'in', scope)]
        period = answer['period']
        if period == 'open':
            # all that is still open on the books, whatever its date - and the boxes
            # in this person's bag, whichever route their clinic is on
            when = ['|', ('state', 'in', ('draft', 'sent')),
                    '&', ('state', 'in', ('sale', 'done')), ('invoice_status', '!=', 'invoiced')]
            domain = when + on_route
            if carried and not team_id:
                domain = ['|', ('id', 'in', carried)] + ['&'] + when + on_route
        else:
            if period == 'range':
                start = fields.Date.to_date(date_from) or today
                end = fields.Date.to_date(date_to) or today
                if end < start:
                    start, end = end, start
                start = max(start, end - timedelta(days=MAX_SPAN_DAYS))
            else:
                start, end = today - timedelta(days=PERIODS[period]), today
            answer['date_from'], answer['date_to'] = fields.Date.to_string(start), fields.Date.to_string(end)
            lo, hi = self._day_bounds(start, end)
            domain = [('date_order', '>=', lo), ('date_order', '<', hi)] + on_route
        if partner_id:
            domain = [('partner_id', 'child_of', int(partner_id))] + domain
        Order = self.env['sale.order'].sudo().with_context(active_test=False)
        orders = Order.search(domain, order='date_order desc, id desc', limit=MAX_ROWS + 1)
        answer['capped'] = len(orders) > MAX_ROWS
        orders = orders[:MAX_ROWS]
        answer['rows'] = self._rows(orders, set(carried))
        return answer

    @api.model
    def _day_bounds(self, start, end):
        """[start 00:00, end+1 00:00) of this person's own days, as UTC datetimes."""
        from .local_day import local_midnight_utc
        return (local_midnight_utc(self.env, start, self.env.user),
                local_midnight_utc(self.env, end + timedelta(days=1), self.env.user))

    # ------------------------------------------------------------------ rows
    @api.model
    def _rows(self, orders, carried=()):
        if not orders:
            return []
        ids = orders.ids
        jobs = self._jobs_of(ids)
        boxes = self._boxes_of(ids)
        items = self._items_of(orders)
        watched = set(self.env['lab.order.watch'].sudo().search(
            [('user_id', '=', self.env.uid), ('order_id', 'in', ids)]).order_id.ids)
        has = orders._fields.__contains__
        rows = []
        for order in orders:
            job = jobs.get(order.id) or {}
            box = boxes.get(order.id) or {}
            stage = self._stage(order, job, box)
            partner = order.partner_id
            flags = []
            if order.scanned_impression == 'Yes' or (has('scan_id') and order.scan_id):
                flags.append('scan')
            if order.is_rework:
                flags.append('rework')
            if has('is_trial') and order.is_trial:
                flags.append('trial')
            if has('is_repair') and order.is_repair:
                flags.append('repair')
            if order.priority in ('urgent', 'emergency'):
                flags.append('urgent')
            if order.hold_reason or order.verification_state == 'on_hold':
                flags.append('hold')
            if order.call_pending:
                flags.append('call')
            if order.has_amendment:
                flags.append('amended')
            if order.state in ('draft', 'sent') and order.verification_state == 'rejected':
                flags.append('sent_back')
            if order.id in carried:
                flags.append('bag')
            if order.id in watched:
                flags.append('watch')
            due = order.date_due or (order.commitment_date and fields.Datetime.context_timestamp(
                self, order.commitment_date).date())
            rows.append({
                'id': order.id,
                'name': order.name,
                'patient': order.patient or '',
                'age': order.age or 0,
                'gender': {'male': 'M', 'female': 'F'}.get(order.gender or '', ''),
                'clinic': partner.display_name or '',
                'clinic_id': partner.commercial_partner_id.id,
                'route': (partner.team_id or partner.commercial_partner_id.team_id).name or '',
                'date': fields.Date.to_string(fields.Datetime.context_timestamp(
                    self, order.date_order).date()) if order.date_order else '',
                'due': fields.Date.to_string(due) if due else '',
                'stage': stage,
                'invoiced': order.invoice_status == 'invoiced',
                'emergency': order.priority == 'emergency',
                'flags': flags,
                'shade': order.color_scheme.name or '',
                'items': items.get(order.id, []),
                'where': job.get('where', '') if stage == 'lab' else '',
                'progress': job.get('progress', 0) if stage in ('lab', 'ready') else 0,
                'carrier': box.get('carrier', '') if stage == 'out' else '',
                'delivered_on': box.get('delivered_on', '') if stage == 'delivered' else '',
            })
        return rows

    @api.model
    def _stage(self, order, job, box):
        """The furthest point the work has reached - My Day's tracker's own reading,
        with what it leaves out: not yet confirmed, invoiced with no box on record,
        and cancelled."""
        if order.state == 'cancel':
            return 'cancel'
        if order.state in ('draft', 'sent'):
            return 'registered'
        if box.get('delivered'):
            return 'delivered'
        if box.get('out'):
            return 'out'
        if order.invoice_status == 'invoiced':
            # Not every route's boxes go through the delivery desk: there the bill is
            # the one sign the work has left the lab, and without it a finished,
            # invoiced order stood at "Ready" for good.
            return 'billed'
        if job.get('total'):
            return 'ready' if job['done'] == job['total'] or job.get('steps_done') else 'lab'
        return 'waiting'

    @api.model
    def _items_of(self, orders):
        """{order id: [{product, qty, teeth, jaw, shade}]} - what is being made."""
        Line = self.env['sale.order.line'].sudo()
        domain = [('order_id', 'in', orders.ids), ('display_type', '=', False), ('product_id', '!=', False)]
        if 'is_urgent_service' in Line._fields:
            domain.append(('is_urgent_service', '=', False))
        jaws = dict(Line._fields['ul']._description_selection(self.env))
        items = defaultdict(list)
        for line in Line.search(domain, order='order_id, sequence, id'):
            qty = line.product_uom_qty
            items[line.order_id.id].append({
                'product': line.product_id.name or '',
                'qty': int(qty) if qty == int(qty) else qty,
                'teeth': [t for t in (bit.strip() for bit in (line.teeth or '').split(',')) if t],
                'jaw': jaws.get(line.ul, '') if line.ul else '',
                'shade': line.color_scheme.name or '',
            })
        return items

    @api.model
    def _jobs_of(self, order_ids):
        """{order id: {total, done, progress, where}} from the lab's jobs: how many
        there are, how many are finished, how far through their steps, and the bench
        and technician the work stands at now. {} where the lab runs no jobs."""
        if 'mrp.production' not in self.env or 'sale_id' not in self.env['mrp.production']._fields:
            return {}
        Production = self.env['mrp.production']
        Workorder = self.env['mrp.workorder'].sudo()
        Production.flush_model(['sale_id', 'state'])
        Workorder.flush_model(['production_id', 'state', 'sequence', 'workcenter_id'])
        cr = self.env.cr
        cr.execute("""
            SELECT sale_id, count(*), count(*) FILTER (WHERE state = 'done')
              FROM mrp_production
             WHERE sale_id = ANY(%s) AND state != 'cancel'
          GROUP BY sale_id""", [order_ids])
        jobs = {order_id: {'total': total, 'done': done} for order_id, total, done in cr.fetchall()}
        if not jobs:
            return jobs
        cr.execute("""
            SELECT mo.sale_id, count(*), count(*) FILTER (WHERE wo.state = 'done')
              FROM mrp_workorder wo JOIN mrp_production mo ON mo.id = wo.production_id
             WHERE mo.sale_id = ANY(%s) AND mo.state != 'cancel' AND wo.state != 'cancel'
          GROUP BY mo.sale_id""", [list(jobs)])
        for order_id, total, done in cr.fetchall():
            jobs[order_id]['progress'] = int(round(100.0 * done / total)) if total else 0
            # every step done, the job itself not closed yet: the work is finished
            jobs[order_id]['steps_done'] = bool(total) and done == total
        # the step being worked first, else the first one still to do, per order
        cr.execute("""
            SELECT DISTINCT ON (mo.sale_id) mo.sale_id, wo.id,
                   count(*) OVER (PARTITION BY mo.sale_id) - 1
              FROM mrp_workorder wo JOIN mrp_production mo ON mo.id = wo.production_id
             WHERE mo.sale_id = ANY(%s) AND mo.state NOT IN ('cancel', 'done')
               AND wo.id = (SELECT w.id FROM mrp_workorder w
                             WHERE w.production_id = mo.id AND w.state NOT IN ('done', 'cancel')
                          ORDER BY (w.state = 'progress') DESC, w.sequence, w.id LIMIT 1)
          ORDER BY mo.sale_id, (wo.state = 'progress') DESC, mo.id""", [list(jobs)])
        current = cr.fetchall()
        steps = Workorder.browse([row[1] for row in current])
        has_people = 'bench_user_id' in Workorder._fields
        by_id = {step.id: step for step in steps}
        for order_id, step_id, more in current:
            step = by_id[step_id]
            people = ''
            if has_people:
                crew = step.bench_user_id | (step.bench_helper_ids if 'bench_helper_ids' in step._fields
                                             else step.bench_user_id.browse())
                people = ', '.join(crew.mapped('name'))
            where = ' · '.join(filter(None, [step.workcenter_id.display_name or step.name, people]))
            if more:
                where += _(' (+%s more)', more)
            jobs[order_id]['where'] = where
        return jobs

    @api.model
    def _boxes_of(self, order_ids):
        """{order id: {delivered, out, carrier, delivered_on}} from the deliveries to
        the doctor. {} on a lab without the delivery desk."""
        if 'lab.delivery' not in self.env:
            return {}
        Delivery = self.env['lab.delivery'].sudo()
        boxes = {}
        for box in Delivery.search([('sale_order_id', 'in', order_ids), ('direction', '=', 'out'),
                                    ('state', 'in', ('assigned', 'out', 'delivered'))], order='id'):
            seen = boxes.setdefault(box.sale_order_id.id, {})
            if box.state == 'delivered':
                seen['delivered'] = True
                if box.delivered_datetime:
                    seen['delivered_on'] = fields.Date.to_string(fields.Datetime.context_timestamp(
                        self, box.delivered_datetime).date())
            else:
                seen['out'] = True
                seen['carrier'] = box.executive_id.name or ''
        return boxes

    # ------------------------------------------------------------------ one order
    @api.model
    def get_order(self, order_id):
        """Everything this person may be told about one order: the tracker's journey
        (My Day's), and what the row is too short for - each item with its teeth,
        the notes, what it is waiting on, its boxes."""
        self._check_field_person()
        order = self.env['sale.order'].sudo().with_context(active_test=False).browse(int(order_id)).exists()
        if not order or not self._in_scope(order):
            return {'ok': False}
        Day = self.env['lab.my.day']
        detail = Day._track_detail_of(order)
        if order.state in ('draft', 'sent'):
            detail['steps'] = [
                {'label': _('Registered'), 'when': Day._track_when(order.date_order), 'done': True},
                {'label': _('Confirmed by the office'), 'when': '', 'done': False}]
            detail['no_jobs'] = False
        elif order.state == 'cancel':
            detail['steps'] = [
                {'label': _('Registered'), 'when': Day._track_when(order.date_order), 'done': True},
                {'label': _('Cancelled'), 'when': '', 'done': True}]
            detail['no_jobs'] = False
        has = order._fields.__contains__
        label = lambda name: dict(order._fields[name]._description_selection(self.env)).get(order[name], '')  # noqa: E731
        waiting = []
        if order.state in ('draft', 'sent'):
            waiting.append({'kind': 'verify', 'title': label('verification_state') or _('To verify'),
                            'text': order.verification_note or ''})
        if order.hold_reason:
            waiting.append({'kind': 'hold', 'title': _('On hold: %s', label('hold_reason')),
                            'text': order.hold_note or ''})
        if order.call_pending:
            waiting.append({'kind': 'call', 'title': _('Doctor call needed'),
                            'text': ' '.join(filter(None, [
                                label('call_doctor_reason') if order.call_doctor_reason else '',
                                order.call_doctor_note or ''])).strip()})
        if order.has_amendment and order.amendment_note:
            waiting.append({'kind': 'amended', 'title': _('Amended'), 'text': order.amendment_note})
        if has('is_trial') and order.is_trial and has('trial_state') and order.trial_state:
            waiting.append({'kind': 'trial', 'title': _('Trial: %s', label('trial_state')), 'text': ''})
        if order.is_rework and has('rework_origin_id') and order.rework_origin_id:
            waiting.append({'kind': 'rework', 'title': _('Rework of %s', order.rework_origin_id.name),
                            'text': (order.rework_reason_id.name or '') if has('rework_reason_id') else ''})
        scan = False
        if has('scan_id') and order.scan_id:
            register = order.scan_id
            scan = {'name': register.name or '',
                    'state': dict(register._fields['state']._description_selection(self.env)).get(
                        register.state, '') if 'state' in register._fields else ''}
        elif order.scanned_impression == 'Yes':
            scan = {'name': '', 'state': ''}
        boxes = []
        if has('delivery_ids'):
            states = dict(self.env['lab.delivery']._fields['state']._description_selection(self.env))
            for box in order.delivery_ids.filtered(lambda d: d.state != 'cancel').sorted('id'):
                boxes.append({
                    'name': box.name or '',
                    'direction': 'out' if box.direction == 'out' else 'in',
                    'state': states.get(box.state, box.state),
                    'with': box.executive_id.name or '',
                    'when': Day._track_when(box.delivered_datetime or box.out_datetime or box.scheduled_date),
                })
        row = self._rows(order, set(self._carried_ids()))[0]
        detail.update({
            'ok': True,
            'row': row,
            'items': row['items'],
            'instruction': order.instruction or '',
            'lab_note': order.lab_note or '',
            'received_via': label('case_received_via') if order.case_received_via else '',
            'waiting': waiting,
            'scan': scan,
            'boxes': boxes,
        })
        return detail

    @api.model
    def toggle_watch(self, order_id):
        """Star or unstar one order for the person asking; returns what it now is."""
        self._check_field_person()
        order = self.env['sale.order'].sudo().with_context(active_test=False).browse(int(order_id)).exists()
        if not order or not self._in_scope(order):
            raise AccessError(_("That order is not on your routes."))
        Watch = self.env['lab.order.watch'].sudo()
        mine = Watch.search([('user_id', '=', self.env.uid), ('order_id', '=', order.id)], limit=1)
        if mine:
            mine.unlink()
            return False
        Watch.create({'user_id': self.env.uid, 'order_id': order.id})
        return True
