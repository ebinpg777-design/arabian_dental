# -*- coding: utf-8 -*-
"""Find the case when nobody is holding its number (client, 2026-12-22).

What is pinned here: a tooth finds its own orders and not its neighbours', a word
is looked for wherever a person would say it, the list never shows an order the
reader may not open, the stage chips count before one is pressed, and a quick tile
and the list it opens agree on the number.
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged

from .test_track import link_job

# In every patient name, so a search for it reads this test's orders and no others
# on a database that holds the lab's own.
MARK = 'Qzfind'


@tagged('post_install', '-at_install')
class TestFind(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Track = cls.env['lab.track']
        cls.clinic = cls.env['res.partner'].create({'name': 'Qzfind Clinic Thrissur'})
        cls.category = cls.env['product.category'].create({'name': 'Qzfind Category'})
        cls.product = cls.env['product.product'].create({
            'name': 'Qzfind Veneer', 'type': 'consu', 'list_price': 1500.0,
            'categ_id': cls.category.id})
        cls.today = fields.Date.context_today(cls.Track._tz_reader())
        cls.front = cls._order('front', [('11, 21', False)])
        cls.lower = cls._order('lower', [('41', False)])
        # 111 is not tooth 11: a slip of the keyboard, and it is on live orders.
        cls.junk = cls._order('junk', [('111', False)])
        cls.one = cls._order('one', [('11', False)])
        cls.split = cls._order('split', [('11', False), ('21', False)])
        cls.denture = cls._order('denture', [(False, 'upper')])
        cls.staff = cls.env['res.users'].create({
            'name': 'Qzfind Sales Staff', 'login': 'qzfind_staff',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('sales_team.group_sale_salesman').id])]})

    @classmethod
    def _order(cls, patient, lines, confirm=True, **values):
        order = cls.env['sale.order'].create(dict({
            'partner_id': cls.clinic.id,
            'patient': '%s %s' % (MARK, patient),
            'order_line': [(0, 0, {'product_id': cls.product.id, 'product_uom_qty': 1,
                                   'teeth': teeth, 'ul': jaw})
                           for teeth, jaw in lines]}, **values))
        if confirm:
            order.action_confirm()
        return order

    def _job(self, order):
        """A job of `order`, the way the lab's own are tied to it: through the line."""
        job = self.env['mrp.production'].create({
            'product_id': self.product.id, 'product_qty': 1.0,
            'sale_line_id': order.order_line[0].id})
        self.assertEqual(job.sale_id, order, "the job must know its order, or this tests nothing")
        return link_job(order, job)

    def _ids(self, criteria, Track=None):
        answer = (Track or self.Track).find(dict({'text': MARK}, **criteria))
        return set(row['id'] for row in answer['rows'])

    # ------------------------------------------------------------------ teeth
    def test_a_tooth_finds_its_orders_and_not_its_neighbours(self):
        found = self._ids({'teeth': ['11']})
        self.assertEqual(found, set((self.front | self.one | self.split).ids))
        self.assertNotIn(self.junk.id, found, "111 is not tooth 11")
        self.assertNotIn(self.lower.id, found, "41 is not tooth 11")

    def test_any_of_the_teeth_is_enough_by_default(self):
        found = self._ids({'teeth': ['21', '41']})
        self.assertEqual(found, set((self.front | self.lower | self.split).ids))

    def test_all_of_the_teeth_must_be_on_the_order(self):
        found = self._ids({'teeth': ['11', '21'], 'teeth_mode': 'all'})
        self.assertIn(self.front.id, found)
        self.assertIn(self.split.id, found, "the two teeth may be on two lines")
        self.assertNotIn(self.one.id, found, "11 alone is not 11 and 21")

    def test_a_jaw_finds_work_sold_without_tooth_numbers(self):
        upper = self._ids({'jaw': 'upper'})
        self.assertIn(self.denture.id, upper, "sold by the jaw, no tooth written")
        self.assertIn(self.front.id, upper, "11 and 21 are upper teeth")
        self.assertNotIn(self.lower.id, upper)
        self.assertEqual(self._ids({'jaw': 'lower'}), {self.lower.id})

    def test_the_row_carries_the_teeth_as_a_list(self):
        row = next(r for r in self.Track.find({'text': MARK})['rows'] if r['id'] == self.front.id)
        self.assertEqual(row['items'][0]['teeth'], ['11', '21'])
        self.assertEqual(row['items'][0]['product'], 'Qzfind Veneer')
        self.assertEqual(row['clinic'], 'Qzfind Clinic Thrissur')
        self.assertEqual(row['stage'], 'waiting')
        self.assertEqual(row['stage_label'], 'Confirmed')

    # ------------------------------------------------------------------ words
    def test_a_word_is_looked_for_in_patient_clinic_and_product(self):
        for word in ('Qzfind front', 'Clinic Thrissur', 'Qzfind Veneer'):
            found = set(r['id'] for r in self.Track.find({'text': word})['rows'])
            self.assertIn(self.front.id, found, word)

    def test_a_scope_narrows_where_the_word_is_looked_for(self):
        found = set(r['id'] for r in self.Track.find(
            {'text': 'Qzfind Veneer', 'scope': 'patient'})['rows'])
        self.assertFalse(found, "that is the product's name, not a patient's")

    def test_a_job_number_finds_and_opens_its_case(self):
        job = self._job(self.front)
        found = set(r['id'] for r in self.Track.find({'text': job.name})['rows'])
        self.assertEqual(found, {self.front.id})
        opened = self.Track.search_work(job.name)
        self.assertTrue(opened['found'])
        self.assertEqual(opened['order']['id'], self.front.id)

    def test_a_delivery_note_finds_its_order_without_delivery_rights(self):
        """The office does not hold the delivery desk's rights, and the number on the
        box is still the one the doctor reads out."""
        self.front.user_id = self.staff
        delivery = self.env['lab.delivery'].create({'sale_order_id': self.front.id})
        with self.assertRaises(AccessError):
            self.env['lab.delivery'].with_user(self.staff).check_access('read')
        answer = self.Track.with_user(self.staff).find({'text': delivery.name})
        self.assertEqual([r['id'] for r in answer['rows']], [self.front.id])

    def test_tooth_numbers_and_words_narrow_each_other(self):
        self.assertEqual(self._ids({'teeth': ['41']}), {self.lower.id})
        found = set(r['id'] for r in self.Track.find(
            {'text': 'Qzfind front', 'teeth': ['41']})['rows'])
        self.assertFalse(found)

    # ------------------------------------------------------------------ what is read
    def test_nothing_typed_reads_the_open_work_and_a_word_reads_every_date(self):
        self.assertEqual(self.Track.find({'clinic': self.clinic.id})['period'], 'open')
        self.assertEqual(self.Track.find({'text': MARK})['period'], 'all')
        gone = self._order('gone', [('36', False)])
        gone._action_cancel()
        open_now = set(r['id'] for r in self.Track.find({'clinic': self.clinic.id})['rows'])
        self.assertNotIn(gone.id, open_now, "a cancelled order is not open work")
        every = set(r['id'] for r in self.Track.find(
            {'clinic': self.clinic.id, 'period': 'all'})['rows'])
        self.assertIn(gone.id, every)
        row = next(r for r in self.Track.find({'text': 'Qzfind gone'})['rows'])
        self.assertEqual(row['stage'], 'cancel')

    def test_the_stage_chips_count_before_one_is_pressed(self):
        draft = self._order('draft', [('24', False)], confirm=False)
        everything = self.Track.find({'text': MARK})
        self.assertEqual(everything['counts'].get('registered'), 1)
        self.assertEqual(everything['counts'].get('waiting'), 6)
        pressed = self.Track.find({'text': MARK, 'stages': ['registered']})
        self.assertEqual([r['id'] for r in pressed['rows']], [draft.id])
        self.assertEqual(pressed['total'], 1)
        self.assertEqual(pressed['counts'], everything['counts'],
                         "pressing a chip does not empty the others")

    def test_overdue_is_work_still_owed_to_the_doctor(self):
        yesterday = self.today - timedelta(days=1)
        self.front.date_due = yesterday
        gone = self._order('gone', [('36', False)])
        gone.date_due = yesterday
        gone._action_cancel()
        self.one.date_due = self.today + timedelta(days=1)
        overdue = self._ids({'due': 'overdue'})
        self.assertEqual(overdue, {self.front.id}, "a cancelled order is not overdue")
        row = next(r for r in self.Track.find({'text': MARK, 'due': 'overdue'})['rows'])
        self.assertTrue(row['late'])
        self.assertEqual(row['due_days'], -1)
        self.assertEqual(self._ids({'due': 'tomorrow'}), {self.one.id})

    def test_the_bench_filter_finds_the_case_standing_there(self):
        bench = self.env['mrp.workcenter'].create({'name': 'Qzfind Bench'})
        later = self.env['mrp.workcenter'].create({'name': 'Qzfind Later Bench'})
        job = self._job(self.front)
        job.action_confirm()
        for name, where, sequence in (('First', bench, 10), ('Second', later, 20)):
            self.env['mrp.workorder'].create({
                'name': name, 'production_id': job.id,
                'workcenter_id': where.id, 'sequence': sequence})
        self.assertEqual(self._ids({'bench': bench.id}), {self.front.id})
        self.assertFalse(self._ids({'bench': later.id}),
                         "it has a step there, and has not reached it")
        row = next(r for r in self.Track.find({'text': 'Qzfind front'})['rows'])
        self.assertEqual(row['stage'], 'lab')
        self.assertIn('Qzfind Bench', row['where'])

    def test_what_the_browser_sends_is_checked(self):
        answer = self.Track.find({
            'text': MARK, 'teeth': ["11'; DROP TABLE sale_order; --", 'x', 99, '21'],
            'stages': ['nope'], 'flags': 'urgent; --', 'sort': 'evil', 'bench': 'abc',
            'period': 'never', 'scope': 'everything', 'jaw': 'side',
            'date_from': 'yesterday', 'clinic': None}, offset='lots')
        self.assertEqual(set(r['id'] for r in answer['rows']),
                         set((self.front | self.split).ids), "only tooth 21 was a tooth")
        self.assertEqual(self.Track.find('not a dictionary')['period'], 'open')

    # ------------------------------------------------------------------ access
    def test_the_list_never_shows_an_order_the_reader_may_not_read(self):
        outsider = self.env['res.users'].create({
            'name': 'Qzfind Outsider', 'login': 'qzfind_outsider',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        Track = self.Track.with_user(outsider)
        with self.assertRaises(AccessError):
            Track.find({'text': MARK})
        with self.assertRaises(AccessError):
            Track.find({'teeth': ['11']})
        with self.assertRaises(AccessError):
            Track.toggle_watch(self.front.id)
        with self.assertRaises(AccessError):
            Track.overview()

    def test_the_floor_door_stays_shut_to_the_office(self):
        for call in ('floor_find', 'floor_overview', 'floor_find_options'):
            with self.assertRaises(AccessError):
                getattr(self.Track.with_user(self.staff), call)()
        with self.assertRaises(AccessError):
            self.Track.with_user(self.staff).floor_toggle_watch(self.front.id)
        head = self.env['res.users'].create({
            'name': 'Qzfind Head', 'login': 'qzfind_head',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('mrp.group_mrp_manager').id])]})
        found = self.Track.with_user(head).floor_find({'text': MARK, 'teeth': ['41']})
        self.assertEqual([r['id'] for r in found['rows']], [self.lower.id])

    def test_a_star_is_the_readers_own(self):
        self.front.user_id = self.staff
        mine = self.Track.with_user(self.staff)
        self.assertTrue(mine.toggle_watch(self.front.id))
        self.assertEqual(mine.find({'flags': ['watch']})['period'], 'all',
                         "a starred order stays on the list after it is billed")
        self.assertEqual([r['id'] for r in mine.find({'flags': ['watch']})['rows']],
                         [self.front.id])
        self.assertEqual(mine.overview()['watch'], 1)
        self.assertNotIn(self.front.id,
                         [r['id'] for r in self.Track.find({'flags': ['watch']})['rows']],
                         "nobody else's list shows it")
        self.assertFalse(mine.toggle_watch(self.front.id))
        self.assertFalse(mine.find({'flags': ['watch']})['rows'])

    # ------------------------------------------------------------------ the tiles
    def test_a_tile_and_the_list_it_opens_agree(self):
        self.front.date_due = self.today - timedelta(days=3)
        self.one.date_due = self.today
        self.lower.priority = 'urgent'
        tiles = self.Track.overview()
        self.assertGreaterEqual(tiles['overdue'], 1)
        self.assertGreaterEqual(tiles['today'], 1)
        for key, criteria in (
                ('overdue', {'due': 'overdue'}), ('today', {'due': 'today'}),
                ('urgent', {'flags': ['urgent'], 'stages': ['lab']}),
                ('pending', {'flags': ['pending']}), ('ready', {'stages': ['ready']})):
            self.assertEqual(tiles[key], self.Track.find(criteria)['total'], key)

    def test_the_filter_lists_offer_names_only(self):
        options = self.Track.find_options()
        self.assertEqual(set(options), {'benches', 'technicians', 'routes', 'categories'})
        self.assertIn(self.category.id, [c['id'] for c in options['categories']])
        self.assertEqual(self._ids({'category': self.category.id}),
                         set((self.front | self.lower | self.junk | self.one
                              | self.split | self.denture).ids))
        for rows in options.values():
            for row in rows:
                self.assertEqual(set(row), {'id', 'name'})

    # ------------------------------------------------------------------ the case page
    def test_the_case_page_says_where_it_stands_and_what_is_ahead(self):
        self.front.instruction = 'Match the neighbour tooth'
        data = self.Track.get_work(self.front.id)
        self.assertEqual(data['case']['id'], self.front.id)
        self.assertEqual(data['case']['items'][0]['teeth'], ['11', '21'])
        self.assertEqual(data['now']['stage'], 'waiting')
        self.assertTrue(data['now']['title'])
        self.assertEqual(data['standing'], [])
        self.assertIn('Match the neighbour tooth', [n['text'] for n in data['notes']])
        done = [e['label'] for e in data['timeline'] if not e.get('todo')]
        ahead = [e['label'] for e in data['timeline'] if e.get('todo')]
        self.assertEqual(done[0], 'Registered')
        self.assertIn('Confirmed', done)
        self.assertEqual(ahead, ['In production', 'Ready', 'Out for delivery',
                                 'Delivered', 'Invoiced'])

    # ------------------------------------------------------- reworks and trials
    def _handed_over(self, order):
        return self.env['lab.delivery'].create({
            'sale_order_id': order.id, 'direction': 'out', 'state': 'delivered',
            'delivered_datetime': fields.Datetime.now()})

    def test_a_rework_or_a_trial_is_not_waited_on_for_a_bill(self):
        """They are never billed: "Invoiced" still to come would stand there for good."""
        rework = self._order('rework', [('15', False)], is_rework=True)
        trial = self._order('trial', [('15', False)], is_trial=True)
        for order in (rework, trial):
            data = self.Track.get_work(order.id)
            ahead = [e['label'] for e in data['timeline'] if e.get('todo')]
            self.assertEqual(ahead, ['In production', 'Ready', 'Out for delivery', 'Delivered'])
            self.assertTrue(data['order']['no_bill'])
        self.assertTrue(self.Track.get_work(trial.id)['order']['is_trial'])
        self.assertFalse(self.Track.get_work(self.front.id)['order']['no_bill'])

    def test_a_delivered_rework_is_finished_work(self):
        """A bill closes an order; a rework or a trial never gets one, so the hand-over
        does. An ordinary order that was handed over is still owed its bill."""
        rework = self._order('rework', [('15', False)], is_rework=True)
        trial = self._order('trial', [('15', False)], is_trial=True)
        open_work = lambda: self._ids({'period': 'open'})
        self.assertTrue({rework.id, trial.id, self.front.id} <= open_work())
        for order in (rework, trial, self.front):
            self._handed_over(order)
        still = open_work()
        self.assertNotIn(rework.id, still)
        self.assertNotIn(trial.id, still)
        self.assertIn(self.front.id, still, "delivered and not billed is still open on the books")
        self.assertIn(rework.id, self._ids({'period': 'all'}), "finished, not gone")
        self.assertEqual(self.Track.get_work(rework.id)['now']['stage'], 'delivered')
        self.assertFalse([e for e in self.Track.get_work(rework.id)['timeline'] if e.get('todo')],
                         "nothing is ahead of a delivered rework")

    def test_work_that_left_the_lab_stands_at_no_bench(self):
        """A step nobody scanned on the way out is not where the case is."""
        bench = self.env['mrp.workcenter'].create({'name': 'Qzfind Cutting'})
        job = self._job(self.front)
        job.action_confirm()
        self.env['mrp.workorder'].create({
            'name': 'Cutting', 'production_id': job.id, 'workcenter_id': bench.id})
        data = self.Track.get_work(self.front.id)
        self.assertTrue(data['standing'])
        self.assertFalse(data['left_lab'])
        self._handed_over(self.front)
        data = self.Track.get_work(self.front.id)
        self.assertEqual(data['now']['stage'], 'delivered')
        self.assertTrue(data['left_lab'])
        self.assertEqual(data['standing'], [])
        self.assertEqual([e['label'] for e in data['timeline'] if e.get('todo')], ['Invoiced'])

    def test_the_hand_over_is_read_without_delivery_rights(self):
        rework = self._order('rework', [('15', False)], is_rework=True, user_id=self.staff.id)
        self._handed_over(rework)
        with self.assertRaises(AccessError):
            self.env['lab.delivery'].with_user(self.staff).check_access('read')
        Track = self.Track.with_user(self.staff)
        self.assertNotIn(rework.id, self._ids({'period': 'open'}, Track))
        self.assertIn(rework.id, self._ids({'period': 'all'}, Track))

    def test_a_cancelled_case_ends_there(self):
        self.lower._action_cancel()
        timeline = self.Track.get_work(self.lower.id)['timeline']
        self.assertEqual(timeline[-1]['label'], 'Cancelled')
        self.assertFalse([e for e in timeline if e.get('todo')],
                         "nothing is ahead of a cancelled case")

    def test_a_case_on_a_bench_says_which_and_since_when(self):
        bench = self.env['mrp.workcenter'].create({'name': 'Qzfind Ceramic'})
        job = self._job(self.front)
        job.action_confirm()
        self.env['mrp.workorder'].create({
            'name': 'Layering', 'production_id': job.id,
            'workcenter_id': bench.id, 'sequence': 10})
        data = self.Track.get_work(self.front.id)
        self.assertEqual(data['now']['stage'], 'lab')
        self.assertIn('Qzfind Ceramic', data['now']['title'])
        self.assertEqual(len(data['standing']), 1)
        here = data['standing'][0]
        self.assertEqual((here['bench'], here['done'], here['total'], here['taken']),
                         ('Qzfind Ceramic', 0, 1, False))
        ahead = [e['label'] for e in data['timeline'] if e.get('todo')]
        self.assertNotIn('In production', ahead, "it has started")
        self.assertIn('Ready', ahead)
