# -*- coding: utf-8 -*-
"""Work the lab made for a route, and the route saying it has seen it.

A doctor sends an intra-oral scan and the lab registers it straight from the
Station Board: the order exists, its jobs are running, and the executive who works
that doctor's route never brought it in - so they learn of it when the box is
handed to them, or when the doctor asks. Here every order made that way is dealt
to the people on its route as a card to acknowledge, and the lab sees who did.
(client, 2026-12-22: "Any SOs created from this window ... notify those SOs in the
sales executive's widget so that they can acknowledge the work in their route")

What counts: an order its scan register MADE (`scan_made`, the register module's
own mark). An order an executive registered themselves and the lab later linked to
a register is theirs already, and is never asked about.

One acknowledgement settles an order for the whole route: a route has its own
executive, and on some days a stand-in or a helper, and any one of them knowing is
the route knowing. Whose name it carries, and when, is kept.

As everywhere on an executive's screens: fixed keys, read elevated, for their own
routes only; no prices, and nothing that opens a form.
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import format_date

from .lab_visit import _wa_number, _wa_source
from .local_day import local_midnight_utc, local_now

# The deck deals the longest-waiting orders first, this many at a sitting.
INBOX_LIMIT = 60
# "Acknowledged today" under the deck: the last few, for the Undo.
DONE_LIMIT = 20
# What the phones of a route listen for.
BUS_EVENT = 'lab_fieldwork.scan_order'


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # Empty on every order that never needed it - which is nearly all of them, so
    # the index holds only the ones that did.
    fw_ack_state = fields.Selection(
        [('wait', 'To Acknowledge'), ('done', 'Acknowledged')],
        string='Route Acknowledgement', readonly=True, copy=False, index='btree_not_null',
        help="Set on an order the lab made for a route (from a scan): the route's "
             "executive acknowledges it from My Day.")
    fw_ack_user_id = fields.Many2one(
        'res.users', string='Acknowledged By', readonly=True, copy=False)
    fw_ack_date = fields.Datetime('Acknowledged On', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('scan_made') and not vals.get('fw_ack_state'):
                vals['fw_ack_state'] = 'wait'
        orders = super().create(vals_list)
        waiting = orders.filtered(lambda o: o.fw_ack_state == 'wait')
        if waiting:
            self.env['lab.order.inbox']._announce(waiting)
        return orders


class LabOrderInbox(models.AbstractModel):
    _name = 'lab.order.inbox'
    _description = 'Field Work - Orders the Lab Made for My Routes'

    # ------------------------------------------------------------------ who, which
    @api.model
    def _routes_api(self):
        return self.env['lab.route.orders']

    @api.model
    def _waiting_domain(self, route_ids):
        """The orders still to be acknowledged on these routes - by the clinic's
        route, as Route Orders reads it, so an order follows its clinic."""
        return [('fw_ack_state', '=', 'wait'), ('state', '!=', 'cancel'),
                '|', ('partner_id.team_id', 'in', route_ids),
                '&', ('partner_id.team_id', '=', False),
                     ('partner_id.commercial_partner_id.team_id', 'in', route_ids)]

    @api.model
    def _route_of(self, order):
        partner = order.partner_id
        return partner.team_id or partner.commercial_partner_id.team_id

    @api.model
    def _people_on(self, team):
        """Who works `team` today: its own people and whoever is on it by a duty."""
        Duty = self.env['lab.route.duty'].sudo()
        day = Duty._today()
        duties = Duty.search([
            ('team_id', '=', team.id), ('state', '=', 'active'), ('date_from', '<=', day),
            '|', ('date_to', '=', False), ('date_to', '>=', day)])
        return (Duty._standing_users(team) | duties.user_id).filtered('active')

    # ------------------------------------------------------------------ told at once
    @api.model
    def _announce(self, orders):
        """Tell the open screens of each order's route that it is there. Sent when
        the order is saved for good, to those people only; a phone that is asleep
        reads the same thing off My Day when it wakes."""
        for order in orders.sudo():
            team = self._route_of(order)
            if not team:
                continue
            payload = {
                'id': order.id,
                'name': order.name or '',
                'patient': order.patient or '',
                'clinic': order.partner_id.display_name or '',
                'route': team.name or '',
            }
            for user in self._people_on(team):
                user._bus_send(BUS_EVENT, payload)

    # ------------------------------------------------------------------ the notice
    @api.model
    def summary(self):
        """How many orders wait for this person and the first few by number: all
        the My Day notice shows. `on` is False for somebody with no route, who is
        never asked again."""
        routes = self.env.user.fw_route_ids.ids
        if not routes:
            return {'on': False, 'count': 0, 'names': []}
        Order = self.env['sale.order'].sudo()
        domain = self._waiting_domain(routes)
        first = Order.search(domain, order='id', limit=4)
        count = len(first) if len(first) < 4 else Order.search_count(domain)
        return {'on': True, 'count': count, 'names': first[:3].mapped('name')}

    # ------------------------------------------------------------------ the deck
    @api.model
    def get_inbox(self):
        """The orders waiting for this person, longest-waiting first, and what they
        acknowledged today."""
        self._routes_api()._check_field_person()
        Order = self.env['sale.order'].sudo().with_context(active_test=False)
        routes = self.env.user.fw_route_ids.ids
        waiting = Order.search(self._waiting_domain(routes), order='id', limit=INBOX_LIMIT + 1) \
            if routes else Order
        today = local_now(self.env, self.env.user).date()
        done = Order.search([
            ('fw_ack_state', '=', 'done'), ('fw_ack_user_id', '=', self.env.uid),
            ('fw_ack_date', '>=', local_midnight_utc(self.env, today, self.env.user))],
            order='fw_ack_date desc, id desc', limit=DONE_LIMIT)
        return {
            'rows': self._rows(waiting[:INBOX_LIMIT]),
            'more': len(waiting) > INBOX_LIMIT,
            'done': [self._done_row(order) for order in done],
            'read_at': local_now(self.env, self.env.user).strftime('%H:%M'),
        }

    @api.model
    def _when(self, value):
        return fields.Datetime.context_timestamp(self, value).strftime('%d %b %H:%M') if value else ''

    @api.model
    def _done_row(self, order):
        return {
            'id': order.id,
            'name': order.name or '',
            'patient': order.patient or '',
            'clinic': order.partner_id.display_name or '',
            'time': fields.Datetime.context_timestamp(self, order.fw_ack_date).strftime('%H:%M')
            if order.fw_ack_date else '',
        }

    @api.model
    def _rows(self, orders):
        """One card each: who it is for, what is to be made and on which teeth, what
        the doctor asked specially, when it is due and who registered it."""
        if not orders:
            return []
        items = self._routes_api()._items_of(orders)
        has = orders._fields.__contains__
        today = local_now(self.env, self.env.user).date()
        Scan = self.env['lab.scan'] if 'lab.scan' in self.env else None
        sources = dict(Scan._fields['source']._description_selection(self.env)) \
            if Scan is not None and 'source' in Scan._fields else {}
        rows = []
        for order in orders:
            partner = order.partner_id
            register = order.scan_id if has('scan_id') else False
            special = []
            for name, label in (('modification', _('Modifications')),
                                ('instruction', _('Special instructions')),
                                ('lab_note', _('Notes for the lab'))):
                text = (order[name] or '').strip() if has(name) else ''
                if text:
                    special.append({'label': label, 'text': text})
            due = order.date_due
            made = order.create_date
            rows.append({
                'id': order.id,
                'name': order.name or '',
                'patient': order.patient or '',
                'clinic': partner.display_name or '',
                'clinic_id': partner.commercial_partner_id.id,
                'city': partner.city or '',
                'route': self._route_of(order).name or '',
                'phone': partner.phone or partner.commercial_partner_id.phone or '',
                'whatsapp': _wa_number(_wa_source(partner), partner) or '',
                # the phone's own clock says "25 min ago" from this
                'made_ms': int(made.timestamp() * 1000) if made else 0,
                'made': self._when(made),
                'due': fields.Date.to_string(due) if due else '',
                'due_label': format_date(self.env, due, date_format='EEE d MMM') if due else '',
                'due_days': (due - today).days if due else 0,
                'urgent': order.priority in ('urgent', 'emergency'),
                # still a quotation: the office has it to confirm
                'quotation': order.state in ('draft', 'sent'),
                'shade': order.color_scheme.name or '',
                'items': items.get(order.id, []),
                'special': special,
                'source': sources.get(register.source, '') if register else '',
                'channel': (register.channel_id.name or '') if register else '',
                'by': (register.confirm_user_id.name if register else '') or order.create_uid.name or '',
            })
        return rows

    # ------------------------------------------------------------------ acknowledge
    @api.model
    def _mine(self, order_ids, state):
        """The orders among `order_ids` in `state` that this person may answer for."""
        Routes = self._routes_api()
        Routes._check_field_person()
        ids = [int(order_id) for order_id in (order_ids or [])]
        orders = self.env['sale.order'].sudo().with_context(active_test=False).browse(ids).exists()
        return orders.filtered(lambda o: o.fw_ack_state == state and Routes._in_scope(o))

    @api.model
    def acknowledge(self, order_ids):
        """This person has seen these orders. One that somebody else acknowledged a
        moment ago, or that is not on their routes, is passed over without a fuss."""
        orders = self._mine(order_ids, 'wait')
        if orders:
            orders.write({'fw_ack_state': 'done', 'fw_ack_user_id': self.env.uid,
                          'fw_ack_date': fields.Datetime.now()})
            for order in orders:
                # on the order itself, where the office reads it
                order.message_post(
                    body=_("Acknowledged for route %(route)s by %(who)s.",
                           route=self._route_of(order).name or '-', who=self.env.user.name),
                    subtype_xmlid='mail.mt_note')
        answer = self.summary()
        answer['done'] = [self._done_row(order) for order in orders]
        return answer

    @api.model
    def undo(self, order_id):
        """Take an acknowledgement back - one's own, tapped by mistake (a manager,
        anybody's). The order waits for the route again."""
        orders = self._mine([order_id], 'done')
        if orders and orders.fw_ack_user_id != self.env.user and not self._routes_api()._is_manager():
            raise AccessError(_("%s acknowledged this order: only they can take it back.",
                                orders.fw_ack_user_id.name))
        if orders:
            orders.write({'fw_ack_state': 'wait', 'fw_ack_user_id': False, 'fw_ack_date': False})
            orders.message_post(
                body=_("%s took their acknowledgement back.", self.env.user.name),
                subtype_xmlid='mail.mt_note')
        answer = self.summary()
        answer['rows'] = self._rows(orders)
        return answer


class LabMyDay(models.AbstractModel):
    _inherit = 'lab.my.day'

    @api.model
    def get_day(self, day=None):
        data = super().get_day(day)
        # the notice above the day's work: orders the lab made for my routes
        data['scan_inbox'] = self.env['lab.order.inbox'].summary()
        return data


class LabRouteOrders(models.AbstractModel):
    _inherit = 'lab.route.orders'

    @api.model
    def _rows(self, orders, carried=()):
        rows = super()._rows(orders, carried)
        waiting = set(orders.filtered(lambda o: o.fw_ack_state == 'wait').ids)
        if waiting:
            for row in rows:
                if row['id'] in waiting:
                    row['flags'].append('ack')
        return rows

    @api.model
    def get_order(self, order_id):
        detail = super().get_order(order_id)
        if detail.get('ok'):
            order = self.env['sale.order'].sudo().browse(int(order_id))
            detail['ack'] = {
                'state': order.fw_ack_state or '',
                'by': order.fw_ack_user_id.name or '',
                'when': self.env['lab.order.inbox']._when(order.fw_ack_date),
            }
        return detail
