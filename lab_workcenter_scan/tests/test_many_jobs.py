# -*- coding: utf-8 -*-
"""Several jobs at once: ticked on the board, then taken onto the bench under a
name or handed on, in one go.

(client, 2026-12-31: "able to select all or multiple work to take and assign to a
person or pass to next stage")
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

STATION = 'odoo.addons.lab_workcenter_scan.models.station'


@tagged('post_install', '-at_install')
class TestManyJobs(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = [(6, 0, [cls.env.ref('base.group_user').id, cls.env.ref('mrp.group_mrp_user').id])]

        def user(name, login):
            return cls.env['res.users'].create({'name': name, 'login': login, 'group_ids': groups})

        cls.head = user('Many Head', 'many_head')
        cls.asha = user('Many Asha', 'many_asha')
        cls.ben = user('Many Ben', 'many_ben')
        cls.cara = user('Many Cara', 'many_cara')
        cls.bench = cls.env['mrp.workcenter'].create({
            'name': 'Many Ceramic', 'scan_confirm': False,
            'head_user_ids': [(6, 0, cls.head.ids)],
            'users': [(6, 0, (cls.asha | cls.ben | cls.cara).ids)]})
        cls.pack = cls.env['mrp.workcenter'].create({'name': 'Many Pack'})
        cls.product = cls.env['product.product'].create(
            {'name': 'Many Crown', 'type': 'consu', 'is_storable': True})
        cls.env['ir.config_parameter'].sudo().set_str(
            'lab_workcenter_scan.technician_takes_own_scan', '')
        cls.Station = cls.env['lab.station'].with_user(cls.head)

    def _job(self, bench=None):
        mo = self.env['mrp.production'].create({'product_id': self.product.id, 'product_qty': 1.0})
        wo = self.env['mrp.workorder'].create({
            'name': 'Build up', 'sequence': 10, 'production_id': mo.id,
            'workcenter_id': (bench or self.bench).id})
        self.env['mrp.workorder'].create({
            'name': 'Packing', 'sequence': 20, 'production_id': mo.id,
            'workcenter_id': self.pack.id})
        return wo

    def _jobs(self, count=3):
        jobs = self.env['mrp.workorder']
        for _n in range(count):
            jobs |= self._job()
        return jobs

    def _taken(self, count=3, by=None):
        """Jobs on the bench: accepted by the lead, under `by` or under nobody."""
        jobs = self._jobs(count)
        jobs.with_user(self.head).action_station_accept()
        if by:
            jobs.with_user(self.head).action_assign_bench_team(by.ids)
        return jobs

    # ----------------------------------------------------------------- taking
    def test_the_ticked_jobs_go_on_the_bench_under_one_name(self):
        jobs = self._jobs(3)
        answer = self.Station.take_many(jobs.ids, self.asha.id)
        self.assertEqual((answer['action'], answer['done'], answer['left']), ('taken', 3, []))
        for wo in jobs:
            self.assertTrue(wo.accepted_at, "taken: it is on the bench")
            self.assertEqual(wo.accepted_by_id, self.head, "the lead took it")
            self.assertEqual(wo.bench_user_id, self.asha, "under the name chosen")
            self.assertEqual(wo.state, 'progress', "and the work has started")
        board = answer['board']
        self.assertEqual({c['id'] for c in board['working']} & set(jobs.ids), set(jobs.ids))
        self.assertFalse({c['id'] for c in board['incoming']} & set(jobs.ids))

    def test_taken_for_the_people_working_them_together(self):
        jobs = self._jobs(2)
        self.Station.take_many(jobs.ids, [self.ben.id, self.cara.id])
        for wo in jobs:
            self.assertEqual(wo.bench_user_id, self.ben, "the first is the technician")
            self.assertEqual(wo.bench_helper_ids, self.cara)

    def test_a_job_given_out_is_taken_under_the_name_chosen_now(self):
        jobs = self._jobs(2)
        self.Station.assign(jobs.ids, self.ben.id)
        self.assertFalse(jobs[0].accepted_at, "given out, not started")
        answer = self.Station.take_many(jobs.ids, self.asha.id)
        self.assertEqual(answer['done'], 2)
        self.assertEqual(jobs.mapped('bench_user_id'), self.asha)

    def test_taking_for_somebody_is_the_leads_call(self):
        jobs = self._jobs(2)
        with self.assertRaises(UserError):
            self.Station.with_user(self.asha).take_many(jobs.ids, self.asha.id)
        self.assertFalse(any(jobs.mapped('accepted_at')), "nothing was taken")

    def test_taking_wants_a_name(self):
        jobs = self._jobs(2)
        with self.assertRaises(UserError):
            self.Station.take_many(jobs.ids, False)
        self.assertFalse(any(jobs.mapped('accepted_at')))

    def test_one_already_on_somebodys_bench_is_left_and_the_rest_go(self):
        jobs = self._jobs(3)
        theirs = jobs[1]
        theirs.with_user(self.head).action_station_accept()
        theirs.with_user(self.head).action_assign_bench_team(self.ben.ids)
        answer = self.Station.take_many(jobs.ids, self.asha.id)
        self.assertEqual(answer['done'], 2)
        self.assertEqual([row['id'] for row in answer['left']], [theirs.id])
        self.assertIn('Many Ben', answer['left'][0]['why'])
        self.assertTrue(answer['left'][0]['job'], "said by the number it is known by")
        self.assertEqual(theirs.bench_user_id, self.ben, "it stays theirs")
        self.assertEqual((jobs - theirs).mapped('bench_user_id'), self.asha)

    def test_somebody_not_at_the_bench_takes_none_of_them(self):
        jobs = self._jobs(2)
        stranger = self.env['res.users'].create({
            'name': 'Many Out', 'login': 'many_out',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        answer = self.Station.take_many(jobs.ids, stranger.id)
        self.assertEqual(answer['done'], 0)
        self.assertEqual(len(answer['left']), 2)
        self.assertFalse(any(jobs.mapped('accepted_at')),
                         "the acceptance is undone with the name that was refused")

    # ------------------------------------------------------------ what is ticked
    def test_nothing_ticked_is_said(self):
        with self.assertRaises(UserError):
            self.Station.take_many([], self.asha.id)
        with self.assertRaises(UserError):
            self.Station.handover_many([])

    def test_two_benches_are_done_one_at_a_time(self):
        here, there = self._job(), self._job(self.pack)
        with self.assertRaises(UserError):
            self.Station.take_many((here | there).ids, self.asha.id)
        with self.assertRaises(UserError):
            self.Station.handover_many((here | there).ids)

    def test_no_more_than_the_limit_in_one_go(self):
        jobs = self._jobs(3)
        with patch(STATION + '.PICK_LIMIT', 2):
            with self.assertRaises(UserError):
                self.Station.take_many(jobs.ids, self.asha.id)
            self.Station.take_many(jobs[:2].ids, self.asha.id)
        self.assertEqual(jobs.mapped(lambda wo: bool(wo.accepted_at)), [True, True, False])

    # ---------------------------------------------------------------- handing on
    def test_the_ticked_jobs_are_handed_on(self):
        jobs = self._taken(3, by=self.asha)
        answer = self.Station.handover_many(jobs.ids)
        self.assertEqual((answer['action'], answer['done'], answer['left']), ('handed', 3, []))
        for wo in jobs:
            self.assertTrue(wo.handed_over_at)
            self.assertEqual(wo.handed_over_by_id, self.head)
            self.assertEqual(wo.state, 'done')
        board = answer['board']
        self.assertFalse({c['id'] for c in board['working']} & set(jobs.ids))
        self.assertEqual({c['id'] for c in board['done_today']} & set(jobs.ids), set(jobs.ids),
                         "passed on today")
        following = jobs.mapped('next_workorder_id')
        self.assertEqual(len(following), 3)
        self.assertEqual({c['id'] for c in board['awaiting']} & set(following.ids),
                         set(following.ids), "sent on and not taken there yet")

    def test_nameless_ones_are_asked_about_once_and_nothing_moves(self):
        nameless = self._taken(2)
        named = self._taken(1, by=self.ben)
        ids = (nameless | named).ids
        ask = self.Station.handover_many(ids)
        self.assertEqual(ask['action'], 'needs_person')
        self.assertEqual(ask['stage'], 'handover')
        self.assertEqual(ask['count'], 2, "only the ones with nobody on them")
        self.assertTrue(ask['can_assign'], "the lead may answer")
        self.assertEqual({p['id'] for p in ask['people']},
                         set((self.head | self.asha | self.ben | self.cara).ids))
        self.assertNotIn('board', ask)
        self.assertFalse(any((nameless | named).mapped('handed_over_at')), "nothing has moved")
        # answered: the name goes on the nameless ones, and all of them go
        answer = self.Station.handover_many(ids, [self.asha.id, self.cara.id])
        self.assertEqual((answer['action'], answer['done']), ('handed', 3))
        self.assertEqual(nameless.mapped('bench_user_id'), self.asha)
        self.assertEqual(nameless.mapped('bench_helper_ids'), self.cara)
        self.assertEqual(named.bench_user_id, self.ben, "a name already there is kept")
        self.assertFalse(named.bench_helper_ids)

    def test_a_technician_hands_on_their_own_but_cannot_say_whose_the_rest_were(self):
        mine = self._taken(2, by=self.asha)
        nameless = self._taken(1)
        Asha = self.Station.with_user(self.asha)
        ask = Asha.handover_many((mine | nameless).ids)
        self.assertEqual(ask['action'], 'needs_person')
        self.assertFalse(ask['can_assign'], "whose work it was is the lead's to say")
        self.assertEqual(ask['teams'], [])
        self.assertFalse(any(mine.mapped('handed_over_at')))
        answer = Asha.handover_many(mine.ids)
        self.assertEqual((answer['action'], answer['done']), ('handed', 2))
        self.assertEqual(mine.mapped('handed_over_by_id'), self.asha)

    def test_where_technicians_take_their_own_scan_their_name_goes_on(self):
        self.env['ir.config_parameter'].sudo().set_str(
            'lab_workcenter_scan.technician_takes_own_scan', '1')
        nameless = self._taken(2)
        answer = self.Station.with_user(self.asha).handover_many(nameless.ids)
        self.assertEqual((answer['action'], answer['done']), ('handed', 2))
        self.assertEqual(nameless.mapped('bench_user_id'), self.asha)

    def test_a_finishing_bench_asks_who_finished_them_once(self):
        self.bench.is_finisher = True
        jobs = self._taken(3, by=self.asha)
        ask = self.Station.handover_many(jobs.ids)
        self.assertEqual((ask['action'], ask['stage'], ask['count']), ('needs_finisher', 'finisher', 3))
        self.assertTrue(ask['can_assign'], "anybody at the bench may say who finished")
        self.assertFalse(any(jobs.mapped('handed_over_at')), "nothing has moved")
        answer = self.Station.handover_many(jobs.ids, False, self.cara.id)
        self.assertEqual((answer['action'], answer['done']), ('handed', 3))
        self.assertEqual(jobs.mapped('finisher_user_id'), self.cara)
        self.assertEqual(jobs.mapped('bench_user_id'), self.asha)

    def test_both_questions_then_they_go(self):
        self.bench.is_finisher = True
        jobs = self._taken(2)
        first = self.Station.handover_many(jobs.ids)
        self.assertEqual(first['action'], 'needs_person')
        second = self.Station.handover_many(jobs.ids, self.asha.id)
        self.assertEqual(second['action'], 'needs_finisher')
        self.assertFalse(any(jobs.mapped('handed_over_at')))
        answer = self.Station.handover_many(jobs.ids, self.asha.id, self.ben.id)
        self.assertEqual((answer['action'], answer['done']), ('handed', 2))
        self.assertEqual(jobs.mapped('bench_user_id'), self.asha)
        self.assertEqual(jobs.mapped('finisher_user_id'), self.ben)

    def test_one_that_cannot_be_handed_on_is_left_and_the_rest_go(self):
        ready = self._taken(2, by=self.asha)
        waiting = self._job()       # ticked while it stood on the bench; not there now
        answer = self.Station.handover_many((ready | waiting).ids)
        self.assertEqual((answer['action'], answer['done']), ('handed', 2))
        self.assertEqual([row['id'] for row in answer['left']], [waiting.id])
        self.assertTrue(answer['left'][0]['why'])
        self.assertFalse(waiting.handed_over_at)
        self.assertTrue(all(ready.mapped('handed_over_at')))

    # ------------------------------------------------- the list they are ticked in
    def test_the_list_holds_what_each_column_holds(self):
        waiting = self._jobs(3)
        taken = self._taken(2, self.asha)
        arrived = self.Station.pick_list(self.bench.id, 'arr')
        working = self.Station.pick_list(self.bench.id, 'work')
        self.assertEqual({c['id'] for c in arrived['cards']}, set(waiting.ids))
        self.assertEqual({c['id'] for c in working['cards']}, set(taken.ids))
        self.assertEqual((arrived['total'], working['total']), (3, 2))

    def test_the_list_reaches_past_the_cards_of_the_board(self):
        jobs = self._jobs(4)
        with patch(STATION + '.COLUMN_LIMIT', 2):
            self.assertEqual(len(self.Station.get_station(self.bench.id)['incoming']), 2)
            for sort in ('oldest', 'newest', 'urgent'):
                listed = self.Station.pick_list(self.bench.id, 'arr', sort=sort)
                self.assertEqual({c['id'] for c in listed['cards']}, set(jobs.ids), sort)

    def test_the_list_is_narrowed_as_the_board_is(self):
        self._taken(2, self.asha)
        bens = self._taken(1, self.ben)
        listed = self.Station.pick_list(self.bench.id, 'work', self.ben.id)
        self.assertEqual([c['id'] for c in listed['cards']], bens.ids)

    def test_the_list_of_a_bench_not_ones_own_is_refused(self):
        with self.assertRaises(UserError):
            self.Station.pick_list(self.pack.id, 'arr')
