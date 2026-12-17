# -*- coding: utf-8 -*-
"""Track Order at the bench: which technician did each step, and where the case is now.

Asked on a phone or a tablet at the bench, with the job card in hand (client,
2026-12-17). It is not the office's tracker made smaller: it answers only the floor's
question, and it is built so it can show nothing a bench has no business seeing.

The security is in what goes over the wire, not in what the screen chooses to draw:

* only manufacturing users may ask, and every record is read here, as superuser, so
  the bench needs no right on orders, deliveries or partners;
* every answer is assembled from an explicit list of plain values - names, labels and
  times. No record ids beyond the order's own key, no prices, no invoices, no phone
  numbers, no addresses, no consignment numbers;
* the screen opens nothing: there is no link in it to a form, a list or a record.
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError

BENCH_MATCHES = 12


class LabTrack(models.AbstractModel):
    _inherit = 'lab.track'

    @api.model
    def _bench_orders(self):
        if not (self.env.su or self.env.user.has_group('mrp.group_mrp_user')):
            raise AccessError(_("Track Order at the bench is for the production floor."))
        return self.env['sale.order'].sudo()

    # ------------------------------------------------------------------ search
    @api.model
    def bench_search(self, term):
        """The order number, the job number off the card, the patient or the clinic."""
        Order = self._bench_orders()
        term = (term or '').strip()
        if len(term) < 2:
            return []
        exact = Order.search([('name', '=', term)], limit=1)
        jobs = self.env['mrp.production'].sudo().search(
            [('name', 'ilike', term), ('sale_id', '!=', False)],
            order='id desc', limit=BENCH_MATCHES).sale_id
        orders = exact | jobs | self._candidates(term, Order)
        return [self._bench_row(o) for o in orders[:BENCH_MATCHES]]

    @api.model
    def _bench_row(self, o):
        stage = o.portal_stage if 'portal_stage' in o._fields else ''
        return {
            'key': o.id,
            'name': o.name,
            'patient': o.patient or '',
            'clinic': o.partner_id.commercial_partner_id.name or o.partner_id.name or '',
            'product': (o.product_names or '') if 'product_names' in o._fields else '',
            'date': self._stamp(o.date_order, '%d %b %Y'),
            'stage': stage,
            'stage_label': self.STAGE_LABELS.get(stage, ''),
        }

    # ------------------------------------------------------------------ the case
    @api.model
    def bench_track(self, key):
        order = self._bench_orders().browse(int(key or 0)).exists()
        if not order:
            return {'found': False}
        o = order
        stage = o.portal_stage if 'portal_stage' in o._fields else ''
        jobs = [self._bench_job(job) for job in self._productions(o)]
        now = [step for job in jobs for step in job['steps'] if step['current']]
        return {
            'found': True,
            'read_at': fields.Datetime.context_timestamp(
                self._tz_reader(), fields.Datetime.now()).strftime('%H:%M'),
            'order': {
                'key': o.id,
                'name': o.name,
                'patient': o.patient or '',
                'clinic': o.partner_id.commercial_partner_id.name or o.partner_id.name or '',
                'date': self._stamp(o.date_order, '%d %b %Y'),
                'priority': o.priority or '',
                'priority_label': dict(o._fields['priority']._description_selection(self.env)).get(o.priority, '')
                if 'priority' in o._fields else '',
                'is_rework': bool(o.is_rework) if 'is_rework' in o._fields else False,
                'stage': stage,
                'stage_label': self.STAGE_LABELS.get(stage, ''),
                'progress': o.portal_progress if 'portal_progress' in o._fields else 0,
            },
            'jobs': jobs,
            'now': [{'job': s['job'], 'step': s['name'], 'station': s['station'], 'person': s['person'],
                     'state_label': s['state_label']} for s in now],
            'delivery': [{
                'state_label': d['state_label'],
                'scheduled': d['scheduled'],
                'delivered': d['delivered'],
            } for d in self._deliveries(o)],
        }

    @api.model
    def _bench_job(self, job):
        """One job, from the office tracker's own reading of it, cut down to the floor's
        list. Copied key by key on purpose: a field added to the office screen later
        must not reach the bench by itself."""
        steps = []
        current_given = set()
        for wo in job['workorders']:
            arch = wo.get('arch') or ''
            current = wo['state'] not in ('done', 'cancel') and arch not in current_given
            if current:
                current_given.add(arch)
            steps.append({
                'job': job['name'],
                'name': wo['name'],
                'station': wo['station'],
                'arch': arch,
                'state': wo['state'],
                'state_label': wo['state_label'],
                'person': wo['person'],
                'first_person': wo['first_person'],
                'finisher': wo['finisher'],
                'started': wo['started'],
                'finished': wo['finished'],
                'minutes': wo['minutes'],
                'current': current,
            })
        pending = job.get('pending') or False
        return {
            'name': job['name'],
            'product': job['product'],
            'ul': job['ul'],
            'state': job['state'],
            'state_label': job['state_label'],
            'progress': job['progress'],
            'done': job['done'],
            'total': job['total'],
            'pending': {'reason': pending['reason'], 'by': pending['by'], 'since': pending['since']}
            if pending else False,
            'steps': steps,
        }
