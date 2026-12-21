# -*- coding: utf-8 -*-
"""Route Orders: every order on an executive's routes, as rows the phone filters.

The server's part is one read: the orders of THEIR routes for a period, each a
fixed list of keys - the patient, the clinic, the work with its teeth and shade,
the stage, the flags - and one order's journey on demand. No prices, no records,
nobody else's route. (client, 2026-12-21)
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

ROW_KEYS = {
    'id', 'name', 'patient', 'age', 'gender', 'clinic', 'clinic_id', 'route', 'date', 'due',
    'stage', 'invoiced', 'emergency', 'flags', 'shade', 'items', 'where', 'progress',
    'carrier', 'delivered_on',
}
ITEM_KEYS = {'product', 'qty', 'teeth', 'jaw', 'shade'}


@tagged('post_install', '-at_install')
class TestRouteOrders(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        exec_groups = [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id])]
        cls.executive = cls.env['res.users'].create({
            'name': 'RO Exec', 'login': 'fw_ro_exec', 'group_ids': exec_groups})
        cls.stranger = cls.env['res.users'].create({
            'name': 'RO Stranger', 'login': 'fw_ro_stranger', 'group_ids': exec_groups})
        cls.manager = cls.env['res.users'].create({
            'name': 'RO Manager', 'login': 'fw_ro_mgr',
            'group_ids': [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_manager').id])]})
        cls.office = cls.env['res.users'].create({
            'name': 'RO Office', 'login': 'fw_ro_office', 'group_ids': [(6, 0, [G('base.group_user').id])]})
        cls.route = cls.env['crm.team'].create({'name': 'RO Route', 'user_id': cls.executive.id})
        cls.elsewhere = cls.env['crm.team'].create({'name': 'RO Elsewhere', 'user_id': cls.stranger.id})
        cls.clinic = cls.env['res.partner'].create({
            'name': 'RO Clinic', 'is_clinic': True, 'team_id': cls.route.id})
        cls.doctor = cls.env['res.partner'].create({'name': 'Dr RO', 'parent_id': cls.clinic.id})
        cls.far_clinic = cls.env['res.partner'].create({
            'name': 'RO Far Clinic', 'is_clinic': True, 'team_id': cls.elsewhere.id})
        cls.crown = cls.env['product.product'].create({'name': 'RO Zirconia Crown', 'type': 'consu'})
        cls.plate = cls.env['product.product'].create({'name': 'RO Hawley Plate', 'type': 'consu'})
        cls.shade = cls.env['product.colour'].create({'name': 'RO-A2'})
        Order = cls.env['sale.order']
        today = fields.Date.context_today(cls.env.user)

        def order(partner, patient, lines, state='sale', days_ago=0, **vals):
            record = Order.create(dict({
                'partner_id': partner.id, 'patient': patient,
                'order_line': [(0, 0, line) for line in lines]}, **vals))
            record.write({'state': state, 'date_order': fields.Datetime.now() - timedelta(days=days_ago)})
            return record

        cls.crowns = order(cls.clinic, 'Meera Nair', [
            {'product_id': cls.crown.id, 'product_uom_qty': 2, 'teeth': '11, 21', 'ul': 'upper',
             'color_scheme': cls.shade.id}],
            scanned_impression='Yes', priority='urgent', date_due=today - timedelta(days=1), age=34, gender='female')
        cls.hawley = order(cls.doctor, 'Arun Das', [{'product_id': cls.plate.id, 'product_uom_qty': 1, 'ul': 'lower'}],
                           state='draft', is_rework=True)
        cls.old = order(cls.clinic, 'Old Patient', [{'product_id': cls.crown.id, 'product_uom_qty': 1, 'teeth': '36'}],
                        days_ago=45)
        cls.old.invoice_status = 'invoiced'
        cls.gone = order(cls.clinic, 'Cancelled Patient', [{'product_id': cls.plate.id, 'product_uom_qty': 1}],
                         state='cancel', days_ago=2)
        cls.theirs = order(cls.far_clinic, 'Far Patient', [{'product_id': cls.crown.id, 'product_uom_qty': 1}])

    def _board(self, user=None, **kw):
        return self.env['lab.route.orders'].with_user(user or self.executive).get_board(**kw)

    def _ids(self, board):
        return {row['id'] for row in board['rows']}

    # ------------------------------------------------------------------ scope
    def test_open_is_everything_still_open_on_my_routes_and_nothing_else(self):
        board = self._board()
        self.assertEqual(board['period'], 'open')
        self.assertEqual(self._ids(board), {self.crowns.id, self.hawley.id},
                         "confirmed and registered; not the invoiced, the cancelled or another route's")
        self.assertEqual([r['name'] for r in board['routes']], ['RO Route'])
        self.assertFalse(board['manager'])

    def test_a_period_reads_every_order_of_its_days(self):
        week = self._board(period='7')
        self.assertEqual(self._ids(week), {self.crowns.id, self.hawley.id, self.gone.id})
        self.assertEqual(self._ids(self._board(period='90')),
                         {self.crowns.id, self.hawley.id, self.gone.id, self.old.id})
        day = fields.Date.to_string(fields.Date.context_today(self.env.user) - timedelta(days=45))
        self.assertEqual(self._ids(self._board(period='range', date_from=day, date_to=day)), {self.old.id})
        self.assertEqual(self._ids(self._board(period='7', partner_id=self.doctor.id)), {self.hawley.id})

    def test_nobody_reads_a_route_that_is_not_theirs(self):
        self.assertEqual(self._ids(self._board(self.stranger)), {self.theirs.id})
        # naming somebody else's route does not open it
        self.assertEqual(self._ids(self._board(team_id=self.elsewhere.id)), {self.crowns.id, self.hawley.id})
        Routes = self.env['lab.route.orders'].with_user(self.executive)
        self.assertFalse(Routes.get_order(self.theirs.id)['ok'])
        with self.assertRaises(AccessError):
            Routes.toggle_watch(self.theirs.id)
        with self.assertRaises(AccessError):
            self._board(self.office)
        nobody = self.env['res.users'].create({
            'name': 'RO Nobody', 'login': 'fw_ro_nobody', 'group_ids': [(6, 0, self.executive.group_ids.ids)]})
        self.assertTrue(self._board(nobody)['no_route'])

    def test_a_manager_reads_any_route(self):
        board = self._board(self.manager, team_id=self.elsewhere.id)
        self.assertTrue(board['manager'])
        self.assertEqual(self._ids(board), {self.theirs.id})
        self.assertIn(self.theirs.id, self._ids(self._board(self.manager)))
        self.assertTrue(self.env['lab.route.orders'].with_user(self.manager).get_order(self.theirs.id)['ok'])

    # ------------------------------------------------------------------ the row
    def test_a_row_is_a_fixed_list_of_keys_and_carries_no_price(self):
        rows = {row['id']: row for row in self._board(period='90')['rows']}
        for row in rows.values():
            self.assertEqual(set(row), ROW_KEYS)
            for item in row['items']:
                self.assertEqual(set(item), ITEM_KEYS)
        row = rows[self.crowns.id]
        self.assertEqual((row['patient'], row['age'], row['gender']), ('Meera Nair', 34, 'F'))
        self.assertEqual((row['clinic'], row['route']), ('RO Clinic', 'RO Route'))
        self.assertEqual(row['items'], [{'product': 'RO Zirconia Crown', 'qty': 2, 'teeth': ['11', '21'],
                                         'jaw': 'U', 'shade': 'RO-A2'}])
        self.assertEqual(row['due'], fields.Date.to_string(self.crowns.date_due))
        self.assertIn('scan', row['flags'])
        self.assertIn('urgent', row['flags'])
        self.assertEqual(rows[self.hawley.id]['stage'], 'registered')
        self.assertIn('rework', rows[self.hawley.id]['flags'])
        self.assertEqual(rows[self.hawley.id]['clinic_id'], self.clinic.id, "a doctor's order is the clinic's")
        self.assertEqual(rows[self.gone.id]['stage'], 'cancel')
        self.assertTrue(rows[self.old.id]['invoiced'])
        self.assertEqual(rows[self.old.id]['stage'], 'billed', "invoiced, and no box on record")
        self.assertIn(rows[self.crowns.id]['stage'], ('waiting', 'lab', 'ready'))

    def test_the_stage_follows_the_jobs_and_the_boxes(self):
        Routes = self.env['lab.route.orders']
        order = self.crowns
        self.assertEqual(Routes._stage(order, {}, {}), 'waiting')
        self.assertEqual(Routes._stage(order, {'total': 2, 'done': 1}, {}), 'lab')
        self.assertEqual(Routes._stage(order, {'total': 2, 'done': 2}, {}), 'ready')
        self.assertEqual(Routes._stage(order, {'total': 1, 'done': 0, 'steps_done': True}, {}), 'ready',
                         "every step done, the job not closed yet")
        self.assertEqual(Routes._stage(order, {'total': 2, 'done': 2}, {'out': True}), 'out')
        self.assertEqual(Routes._stage(order, {'total': 2, 'done': 1}, {'delivered': True, 'out': True}), 'delivered')
        self.assertEqual(Routes._stage(self.hawley, {'total': 1, 'done': 1}, {}), 'registered')
        self.assertEqual(Routes._stage(self.old, {'total': 1, 'done': 0}, {}), 'billed')
        self.assertEqual(Routes._stage(self.old, {}, {'delivered': True}), 'delivered')
        self.assertEqual(Routes._stage(self.gone, {}, {'delivered': True}), 'cancel')

    def test_a_box_out_for_delivery_and_a_box_in_my_bag(self):
        if 'lab.delivery' not in self.env:
            self.skipTest('no delivery desk on this database')
        Delivery = self.env['lab.delivery']
        box = Delivery.create({'sale_order_id': self.crowns.id, 'executive_id': self.executive.id,
                               'scheduled_date': fields.Datetime.now(), 'state': 'out'})
        row = next(r for r in self._board()['rows'] if r['id'] == self.crowns.id)
        self.assertEqual((row['stage'], row['carrier']), ('out', 'RO Exec'))
        self.assertIn('bag', row['flags'])
        box.write({'state': 'delivered', 'delivered_datetime': fields.Datetime.now()})
        row = next(r for r in self._board()['rows'] if r['id'] == self.crowns.id)
        self.assertEqual(row['stage'], 'delivered')
        self.assertTrue(row['delivered_on'])
        # the box in a carrier's hand is theirs to follow, whichever route its clinic is on
        Delivery.create({'sale_order_id': self.theirs.id, 'executive_id': self.executive.id,
                         'scheduled_date': fields.Datetime.now(), 'state': 'assigned'})
        self.assertIn(self.theirs.id, self._ids(self._board()))
        self.assertTrue(self.env['lab.route.orders'].with_user(self.executive).get_order(self.theirs.id)['ok'])

    # ------------------------------------------------------------------ one order, the watch
    def test_one_order_tells_its_journey_and_what_it_waits_on(self):
        Routes = self.env['lab.route.orders'].with_user(self.executive)
        detail = Routes.get_order(self.crowns.id)
        self.assertTrue(detail['ok'])
        self.assertEqual(set(detail['row']), ROW_KEYS)
        self.assertTrue(detail['steps'])
        self.assertTrue(detail['scan'], "the impression came as a scan")
        self.assertIn('summary', detail)
        for key in ('items', 'waiting', 'boxes', 'now', 'people', 'instruction', 'lab_note', 'read_at'):
            self.assertIn(key, detail)
        waiting = Routes.get_order(self.hawley.id)
        self.assertEqual([step['label'] for step in waiting['steps']], ['Registered', 'Confirmed by the office'])
        self.assertEqual(waiting['waiting'][0]['kind'], 'verify')
        self.assertEqual(Routes.get_order(self.gone.id)['steps'][-1]['label'], 'Cancelled')

    def test_a_watch_is_the_persons_own(self):
        Routes = self.env['lab.route.orders'].with_user(self.executive)
        self.assertTrue(Routes.toggle_watch(self.crowns.id))
        mine = next(r for r in self._board()['rows'] if r['id'] == self.crowns.id)
        self.assertIn('watch', mine['flags'])
        seen = next(r for r in self._board(self.manager)['rows'] if r['id'] == self.crowns.id)
        self.assertNotIn('watch', seen['flags'], "the manager did not star it")
        self.assertFalse(Routes.toggle_watch(self.crowns.id))
        self.assertNotIn('watch', next(r for r in self._board()['rows'] if r['id'] == self.crowns.id)['flags'])

    def test_the_screen_has_no_way_into_a_form(self):
        """Read through a whitelist, shown without links: the screen's own files carry
        no action into a record."""
        from odoo.tools.misc import file_open
        for path in ('lab_fieldwork/static/src/js/route_orders.js', 'lab_fieldwork/static/src/xml/route_orders.xml'):
            with file_open(path) as handle:
                text = handle.read()
            self.assertNotIn('doAction', text)
            self.assertNotIn('act_window', text)
            self.assertNotIn('/odoo/', text)
            self.assertNotIn('amount', text)
