# -*- coding: utf-8 -*-
"""Orders the lab made for a route, and the route acknowledging them.

An order registered at the lab from a doctor's scan never passed through the
executive's hands, so it is dealt to the people on that doctor's route as a card:
what is to be made, on which teeth, what was asked specially. One of them
acknowledges it, the lab sees who, and nobody is asked twice. (client, 2026-12-22)
"""
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

CARD_KEYS = {
    'id', 'name', 'patient', 'clinic', 'clinic_id', 'city', 'route', 'phone', 'whatsapp',
    'made_ms', 'made', 'due', 'due_label', 'due_days', 'urgent', 'quotation', 'shade',
    'items', 'special', 'source', 'channel', 'by',
}
ITEM_KEYS = {'product', 'qty', 'teeth', 'jaw', 'shade'}


@tagged('post_install', '-at_install')
class TestOrderAck(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        exec_groups = [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id])]
        make = cls.env['res.users'].create
        cls.executive = make({'name': 'AK Exec', 'login': 'fw_ak_exec', 'group_ids': exec_groups})
        cls.helper = make({'name': 'AK Helper', 'login': 'fw_ak_helper', 'group_ids': exec_groups})
        cls.stranger = make({'name': 'AK Stranger', 'login': 'fw_ak_stranger', 'group_ids': exec_groups})
        cls.manager = make({
            'name': 'AK Manager', 'login': 'fw_ak_mgr',
            'group_ids': [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_manager').id])]})
        cls.office = make({'name': 'AK Office', 'login': 'fw_ak_office',
                           'group_ids': [(6, 0, [G('base.group_user').id])]})
        cls.route = cls.env['crm.team'].create({
            'name': 'AK Route', 'user_id': cls.executive.id, 'member_ids': [(6, 0, [cls.helper.id])]})
        cls.elsewhere = cls.env['crm.team'].create({'name': 'AK Elsewhere', 'user_id': cls.stranger.id})
        cls.clinic = cls.env['res.partner'].create({
            'name': 'AK Clinic', 'is_clinic': True, 'team_id': cls.route.id, 'city': 'Chemmad'})
        cls.doctor = cls.env['res.partner'].create({'name': 'Dr AK', 'parent_id': cls.clinic.id})
        cls.far_clinic = cls.env['res.partner'].create({
            'name': 'AK Far Clinic', 'is_clinic': True, 'team_id': cls.elsewhere.id})
        cls.crown = cls.env['product.product'].create({'name': 'AK Zirconia Crown', 'type': 'consu'})
        cls.shade = cls.env['product.colour'].create({'name': 'AK-A2'})
        cls.Inbox = cls.env['lab.order.inbox']
        cls.first = cls._made(cls.clinic, 'Meera Nair', instruction='Margins as before',
                              date_due=fields.Date.context_today(cls.env.user))
        cls.second = cls._made(cls.doctor, 'Arun Das')
        cls.theirs = cls._made(cls.far_clinic, 'Far Patient')
        # brought in by the field itself: nobody is asked about it
        cls.own = cls.env['sale.order'].create({'partner_id': cls.clinic.id, 'patient': 'Own Patient'})

    @classmethod
    def _made(cls, partner, patient, **vals):
        """An order as the lab's scan desk makes one."""
        Order = cls.env['sale.order']
        mark = {'scan_made': True} if 'scan_made' in Order._fields else {'fw_ack_state': 'wait'}
        return Order.create(dict({
            'partner_id': partner.id, 'patient': patient,
            'order_line': [(0, 0, {'product_id': cls.crown.id, 'product_uom_qty': 2, 'teeth': '11, 21',
                                   'ul': 'upper', 'color_scheme': cls.shade.id})]}, **mark, **vals))

    def _as(self, user):
        return self.Inbox.with_user(user)

    # ------------------------------------------------------------------ who is asked
    def test_an_order_the_lab_made_waits_for_its_route(self):
        self.assertEqual(self.first.fw_ack_state, 'wait')
        self.assertFalse(self.own.fw_ack_state, "an order the field brought in is never asked about")
        mine = self._as(self.executive).summary()
        self.assertEqual((mine['on'], mine['count']), (True, 2))
        self.assertEqual(mine['names'], [self.first.name, self.second.name], "the longest-waiting first")
        self.assertEqual(self._as(self.helper).summary()['count'], 2, "a member of the route is asked too")
        self.assertEqual(self._as(self.stranger).summary()['count'], 1, "their own route's, not this one's")
        self.assertEqual(self._as(self.office).summary(), {'on': False, 'count': 0, 'names': []})

    def test_my_day_carries_the_notice(self):
        day = self.env['lab.my.day'].with_user(self.executive).get_day()
        self.assertEqual(day['scan_inbox']['count'], 2)

    def test_a_cancelled_order_is_not_asked_about(self):
        self.second.write({'state': 'cancel'})
        self.assertEqual(self._as(self.executive).summary()['count'], 1)

    def test_the_people_on_the_route_today_are_told_at_once(self):
        cover = self.env['res.users'].create({
            'name': 'AK Cover', 'login': 'fw_ak_cover',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('lab_fieldwork.group_fieldwork_executive').id])]})
        today = self.env['lab.route.duty']._today()
        self.env['lab.route.duty'].create({
            'user_id': cover.id, 'team_id': self.route.id, 'date_from': today, 'date_to': today})
        self.assertEqual(self.Inbox._people_on(self.route), self.executive | self.helper | cover)
        told = []
        Users = self.registry['res.users']
        with patch.object(Users, '_bus_send', autospec=True,
                          side_effect=lambda users, kind, payload, **kw: told.append((users, kind, payload))):
            order = self._made(self.clinic, 'New Patient')
        self.assertEqual({users.id for users, _kind, _payload in told}, {self.executive.id, self.helper.id, cover.id})
        self.assertEqual({kind for _users, kind, _payload in told}, {'lab_fieldwork.scan_order'})
        self.assertEqual(told[0][2], {'id': order.id, 'name': order.name, 'patient': 'New Patient',
                                      'clinic': 'AK Clinic', 'route': 'AK Route'})

    # ------------------------------------------------------------------ the deck
    def test_a_card_is_a_fixed_list_of_keys_and_carries_no_price(self):
        inbox = self._as(self.executive).get_inbox()
        self.assertEqual([row['id'] for row in inbox['rows']], [self.first.id, self.second.id])
        card = inbox['rows'][0]
        self.assertEqual(set(card), CARD_KEYS)
        self.assertEqual(set(card['items'][0]), ITEM_KEYS)
        self.assertEqual((card['patient'], card['clinic'], card['city'], card['route']),
                         ('Meera Nair', 'AK Clinic', 'Chemmad', 'AK Route'))
        self.assertEqual(card['items'][0]['teeth'], ['11', '21'])
        self.assertEqual((card['items'][0]['qty'], card['items'][0]['shade']), (2, 'AK-A2'))
        self.assertEqual(card['special'], [{'label': 'Special instructions', 'text': 'Margins as before'}])
        self.assertEqual(card['due_days'], 0)
        self.assertTrue(card['made_ms'] and card['made'])
        self.assertTrue(card['quotation'])
        self.assertEqual(inbox['rows'][1]['clinic'], 'AK Clinic, Dr AK')
        self.assertFalse(inbox['done'])
        with self.assertRaises(AccessError):
            self._as(self.office).get_inbox()

    # ------------------------------------------------------------------ acknowledging
    def test_one_acknowledgement_settles_it_for_the_route_and_says_who(self):
        answer = self._as(self.executive).acknowledge([self.first.id])
        self.assertEqual(answer['count'], 1)
        self.assertEqual([row['id'] for row in answer['done']], [self.first.id])
        self.assertEqual(self.first.fw_ack_state, 'done')
        self.assertEqual(self.first.fw_ack_user_id, self.executive)
        self.assertTrue(self.first.fw_ack_date)
        self.assertIn('Acknowledged for route AK Route by AK Exec', self.first.message_ids[0].body)
        self.assertEqual(self._as(self.helper).summary()['count'], 1, "nobody is asked twice")
        mine = self._as(self.executive).get_inbox()
        self.assertEqual([row['id'] for row in mine['rows']], [self.second.id])
        self.assertEqual([row['id'] for row in mine['done']], [self.first.id])
        self.assertFalse(self._as(self.helper).get_inbox()['done'], "acknowledged today is one's own list")
        # again, by somebody a moment later: passed over
        again = self._as(self.helper).acknowledge([self.first.id])
        self.assertFalse(again['done'])
        self.assertEqual(self.first.fw_ack_user_id, self.executive)

    def test_all_of_them_at_once(self):
        answer = self._as(self.helper).acknowledge([self.first.id, self.second.id, self.theirs.id])
        self.assertEqual(answer['count'], 0)
        self.assertEqual({row['id'] for row in answer['done']}, {self.first.id, self.second.id})
        self.assertEqual(self.theirs.fw_ack_state, 'wait', "another route's order is not theirs to answer")

    def test_nobody_answers_for_another_route(self):
        self._as(self.stranger).acknowledge([self.first.id])
        self.assertEqual(self.first.fw_ack_state, 'wait')
        with self.assertRaises(AccessError):
            self._as(self.office).acknowledge([self.first.id])
        self.assertEqual(self.first.fw_ack_state, 'wait')
        self._as(self.manager).acknowledge([self.first.id])
        self.assertEqual(self.first.fw_ack_user_id, self.manager, "a manager may, under their own name")

    def test_an_acknowledgement_is_taken_back_by_whoever_gave_it(self):
        self._as(self.executive).acknowledge([self.first.id])
        with self.assertRaises(AccessError):
            self._as(self.helper).undo(self.first.id)
        answer = self._as(self.executive).undo(self.first.id)
        self.assertEqual(self.first.fw_ack_state, 'wait')
        self.assertFalse(self.first.fw_ack_user_id or self.first.fw_ack_date)
        self.assertEqual(answer['count'], 2)
        self.assertEqual([row['id'] for row in answer['rows']], [self.first.id], "the card comes back")
        self._as(self.executive).acknowledge([self.first.id])
        self._as(self.manager).undo(self.first.id)
        self.assertEqual(self.first.fw_ack_state, 'wait')

    # ------------------------------------------------------------------ route orders
    def test_route_orders_marks_it_and_tells_who_acknowledged(self):
        Routes = self.env['lab.route.orders']
        rows = {row['id']: row for row in Routes.with_user(self.executive).get_board(period='today')['rows']}
        self.assertIn('ack', rows[self.first.id]['flags'])
        self.assertNotIn('ack', rows[self.own.id]['flags'])
        self.assertEqual(Routes.with_user(self.executive).get_order(self.first.id)['ack'],
                         {'state': 'wait', 'by': '', 'when': ''})
        self.assertEqual(Routes.with_user(self.executive).get_order(self.own.id)['ack']['state'], '')
        self._as(self.executive).acknowledge([self.first.id])
        seen = Routes.with_user(self.manager).get_order(self.first.id)['ack']
        self.assertEqual((seen['state'], seen['by']), ('done', 'AK Exec'))
        self.assertTrue(seen['when'])
        rows = {row['id']: row for row in Routes.with_user(self.manager).get_board(period='today')['rows']}
        self.assertNotIn('ack', rows[self.first.id]['flags'])
        self.assertIn('ack', rows[self.theirs.id]['flags'], "a manager sees what every route still owes")

    def test_the_deck_has_no_way_into_a_form(self):
        from odoo.tools.misc import file_open
        for path in ('lab_fieldwork/static/src/js/scan_inbox.js', 'lab_fieldwork/static/src/xml/scan_inbox.xml'):
            with file_open(path) as handle:
                text = handle.read()
            self.assertNotIn('doAction', text)
            self.assertNotIn('act_window', text)
            self.assertNotIn('/odoo/', text)
            self.assertNotIn('amount', text)
