# -*- coding: utf-8 -*-
"""Finished Works: each technician's finished steps, by product category.

(client, 2026-12-14: "technicians can able to see the list of finished works of
each technicians. also able to categorise it based on the category of product")
"""
from datetime import datetime, timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.tests import TransactionCase, tagged

# The day screen's clock: a Thursday, 14:30 in the lab.
NOW = '2026-12-10 09:00:00'


@tagged('post_install', '-at_install')
class TestFinishedWork(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = [(6, 0, [cls.env.ref('base.group_user').id,
                          cls.env.ref('mrp.group_mrp_user').id,
                          cls.env.ref('lab_workcenter_scan.group_workcenter_bound').id])]

        def user(name, login):
            return cls.env['res.users'].create({
                'name': name, 'login': login, 'group_ids': groups, 'tz': 'Asia/Kolkata'})

        cls.asha = user('Fin Asha', 'fin_asha')
        cls.ben = user('Fin Ben', 'fin_ben')
        cls.cara = user('Fin Cara', 'fin_cara')
        cls.dev = user('Fin Dev', 'fin_dev')
        cls.ceramic = cls.env['mrp.workcenter'].create({
            'name': 'Fin Ceramic', 'users': [(6, 0, (cls.asha | cls.ben | cls.cara).ids)]})
        cls.ortho = cls.env['mrp.workcenter'].create({
            'name': 'Fin Ortho', 'users': [(6, 0, cls.dev.ids)]})
        cls.zirconia = cls.env['product.category'].create({'name': 'Fin Zirconia'})
        cls.wire = cls.env['product.category'].create({'name': 'Fin Ortho Wire'})
        cls.crown = cls.env['product.product'].create(
            {'name': 'Fin Crown', 'type': 'consu', 'categ_id': cls.zirconia.id})
        cls.hawley = cls.env['product.product'].create(
            {'name': 'Fin Hawley', 'type': 'consu', 'categ_id': cls.wire.id})
        cls.Work = cls.env['lab.finished.work']

    def _step(self, product, bench, qty=1.0, **stamps):
        mo = self.env['mrp.production'].create({'product_id': product.id, 'product_qty': qty})
        wo = self.env['mrp.workorder'].create({
            'name': 'Fin Step', 'production_id': mo.id, 'workcenter_id': bench.id})
        if stamps:
            wo.write(stamps)
        self.env.flush_all()
        return wo

    def _next_step(self, wo, bench=None, **stamps):
        """Another step of the same job."""
        more = self.env['mrp.workorder'].create({
            'name': 'Fin Next Step', 'production_id': wo.production_id.id,
            'workcenter_id': (bench or wo.workcenter_id).id})
        if stamps:
            more.write(stamps)
        self.env.flush_all()
        return more

    def _rows(self, wo, as_user=None):
        Work = self.Work.with_user(as_user) if as_user else self.Work
        return Work.search([('workorder_id', '=', wo.id)])

    def test_a_finished_step_is_under_its_technician_with_its_category(self):
        wo = self._step(self.crown, self.ceramic, qty=3.0, bench_user_id=self.asha.id,
                        handed_over_at=datetime(2026, 12, 10, 6, 0))
        row = self._rows(wo)
        self.assertEqual(len(row), 1)
        self.assertEqual(row.technician_id, self.asha)
        self.assertEqual(row.role, 'technician')
        self.assertEqual(row.categ_id, self.zirconia)
        self.assertEqual(row.product_id, self.crown)
        self.assertEqual(row.units, 3.0)
        self.assertEqual(row.works, 1)
        self.assertEqual(row.workcenter_id, self.ceramic)

    def test_an_open_step_is_not_finished_work(self):
        wo = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id)
        self.assertFalse(self._rows(wo))

    def test_everyone_on_a_step_has_it_once(self):
        wo = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                        bench_helper_ids=[(6, 0, self.ben.ids)],
                        finisher_user_id=self.cara.id,
                        handed_over_at=datetime(2026, 12, 10, 6, 0))
        rows = self._rows(wo)
        self.assertEqual({(r.technician_id, r.role) for r in rows},
                         {(self.asha, 'technician'), (self.ben, 'together'),
                          (self.cara, 'finisher')})
        # The technician who also finished it: one row, as the technician.
        wo2 = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                         finisher_user_id=self.asha.id,
                         handed_over_at=datetime(2026, 12, 10, 7, 0))
        self.assertEqual(self._rows(wo2).mapped('role'), ['technician'])

    def test_the_day_is_the_labs_day(self):
        # 19:00 UTC on the 10th is 00:30 on the 11th in the lab.
        wo = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                        handed_over_at=datetime(2026, 12, 10, 19, 0))
        self.env.company.partner_id.tz = 'Asia/Kolkata'
        self.env.flush_all()
        self.assertEqual(str(self._rows(wo).finished_on), '2026-12-11')

    def test_counts_by_technician_and_category(self):
        for _i in range(2):
            self._step(self.crown, self.ceramic, bench_user_id=self.ben.id,
                       handed_over_at=datetime(2026, 12, 9, 6, 0))
        self._step(self.hawley, self.ceramic, bench_user_id=self.ben.id,
                   handed_over_at=datetime(2026, 12, 9, 6, 0))
        groups = self.Work._read_group(
            [('technician_id', '=', self.ben.id)], ['categ_id'], ['works:sum'])
        self.assertEqual({categ: works for categ, works in groups},
                         {self.zirconia: 2, self.wire: 1})

    # ------------------------------------------------------------------
    # WHAT IS COUNTED. A row is a step; a work is a job, once in a person's day.
    # (client, 2026-12-30: "Finished count is wrong" - somebody who had finished
    # three steps of one job was shown three works and its units three times.)
    # ------------------------------------------------------------------
    def test_several_steps_of_one_job_are_one_work_in_a_persons_day(self):
        first = self._step(self.crown, self.ceramic, qty=3.0, bench_user_id=self.asha.id,
                           handed_over_at=datetime(2026, 12, 10, 6, 0))
        second = self._next_step(first, bench_user_id=self.asha.id,
                                 handed_over_at=datetime(2026, 12, 10, 7, 0))
        third = self._next_step(first, bench=self.ortho, bench_user_id=self.asha.id,
                                handed_over_at=datetime(2026, 12, 10, 8, 0))
        rows = self._rows(first) | self._rows(second) | self._rows(third)
        self.assertEqual(len(rows), 3, "every step is still listed")
        self.assertEqual([(r.works, r.units, r.steps) for r in rows.sorted('finished_at')],
                         [(1, 3.0, 1), (0, 0.0, 1), (0, 0.0, 1)],
                         "the work and its units are on the first step she finished of it")
        self.assertEqual(set(rows.mapped('job_units')), {3.0}, "the job's own units, on every step")
        [(works, units, steps)] = self.Work._read_group(
            [('id', 'in', rows.ids)], [], ['works:sum', 'units:sum', 'steps:sum'])
        self.assertEqual((works, units, steps), (1, 3.0, 3), "what the list adds up under her name")
        figures = self.Work._board_figures([('id', 'in', rows.ids)])
        self.assertEqual(figures, {False: {'works': 1, 'units': 3, 'steps': 3}})
        # The job passed two benches: it is one work at each of them.
        by_bench = self.Work._board_figures([('id', 'in', rows.ids)], 'workcenter_id')
        self.assertEqual(by_bench, {self.ceramic.id: {'works': 1, 'units': 3, 'steps': 2},
                                    self.ortho.id: {'works': 1, 'units': 3, 'steps': 1}})

    def test_a_job_through_two_hands_is_one_work_each_and_one_for_the_lab(self):
        first = self._step(self.crown, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                           handed_over_at=datetime(2026, 12, 10, 6, 0))
        second = self._next_step(first, bench_user_id=self.ben.id,
                                 handed_over_at=datetime(2026, 12, 10, 7, 0))
        # and a step the two of them worked together, on another job
        shared = self._step(self.hawley, self.ceramic, qty=4.0, bench_user_id=self.ben.id,
                            bench_helper_ids=[(6, 0, self.asha.ids)],
                            handed_over_at=datetime(2026, 12, 10, 8, 0))
        rows = self._rows(first) | self._rows(second) | self._rows(shared)
        self.assertEqual(len(rows), 4)
        self.assertEqual(sorted(rows.mapped('works')), [1, 1, 1, 1],
                         "each of them finished it for the first time that day")
        by_person = self.Work._board_figures([('id', 'in', rows.ids)], 'technician_id')
        self.assertEqual(by_person, {self.asha.id: {'works': 2, 'units': 6, 'steps': 2},
                                     self.ben.id: {'works': 2, 'units': 6, 'steps': 2}})
        self.assertEqual(self.Work._board_figures([('id', 'in', rows.ids)]),
                         {False: {'works': 2, 'units': 6, 'steps': 4}},
                         "two jobs, however many hands: fewer than the technicians added up")

    def test_the_list_and_the_pivot_total_the_way_the_screen_does(self):
        """Grouped by anything, a total counts a job once a day: a bench is not left
        without the units of a job whose first step was done at another bench."""
        first = self._step(self.crown, self.ceramic, qty=3.0, bench_user_id=self.asha.id,
                           handed_over_at=datetime(2026, 12, 10, 6, 0))
        second = self._next_step(first, bench=self.ortho, bench_user_id=self.asha.id,
                                 handed_over_at=datetime(2026, 12, 10, 7, 0))
        third = self._next_step(first, bench_user_id=self.ben.id,
                                handed_over_at=datetime(2026, 12, 10, 8, 0))
        rows = self._rows(first) | self._rows(second) | self._rows(third)
        domain = [('id', 'in', rows.ids)]
        measures = ['works:sum', 'units:sum', 'steps:sum']
        # the list, grouped by work centre and ordered by its total
        groups = self.Work.formatted_read_group(
            domain, ['workcenter_id'], measures, order='units:sum desc, workcenter_id')
        self.assertEqual(
            {g['workcenter_id'][0]: (g['works:sum'], g['units:sum'], g['steps:sum']) for g in groups},
            {self.ceramic.id: (1, 3.0, 2), self.ortho.id: (1, 3.0, 1)})
        # the pivot: the total and the technicians in one read
        total, by_person = self.Work._read_grouping_sets(
            domain, [[], ['technician_id']], measures)
        self.assertEqual(total, [(1, 3.0, 3)], "one job, though two people and three steps")
        self.assertEqual({person: figures for person, *figures in by_person},
                         {self.asha: [1, 3.0, 2], self.ben: [1, 3.0, 1]})
        # and under one technician a total is what their rows add up to
        mine = rows.filtered(lambda r: r.technician_id == self.asha)
        self.assertEqual((sum(mine.mapped('works')), sum(mine.mapped('units'))), (1, 3.0))

    def test_a_job_counts_again_on_another_day(self):
        self.env.company.partner_id.tz = 'Asia/Kolkata'
        # 18:00 UTC is 23:30 in the lab; 19:00 UTC is half past midnight, the next day.
        late = self._step(self.crown, self.ceramic, qty=4.0, bench_user_id=self.asha.id,
                          handed_over_at=datetime(2026, 12, 9, 18, 0))
        after_midnight = self._next_step(late, bench_user_id=self.asha.id,
                                         handed_over_at=datetime(2026, 12, 9, 19, 0))
        rows = self._rows(late) | self._rows(after_midnight)
        self.assertEqual(rows.mapped('works'), [1, 1], "a day's count is that day's")
        by_day = self.Work._board_figures([('id', 'in', rows.ids)], 'finished_on')
        self.assertEqual({str(day): done['works'] for day, done in by_day.items()},
                         {'2026-12-09': 1, '2026-12-10': 1})
        self.assertEqual(self.Work._board_figures([('id', 'in', rows.ids)]),
                         {False: {'works': 2, 'units': 8, 'steps': 2}},
                         "a week adds its days")

    def test_a_step_reopened_and_finished_by_somebody_else_does_not_hide_the_first(self):
        """The earlier step of the job is what takes the work away from a later
        one - and only the SAME person's."""
        first = self._step(self.crown, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                           handed_over_at=datetime(2026, 12, 10, 6, 0))
        second = self._next_step(first, bench_user_id=self.ben.id,
                                 finisher_user_id=self.asha.id,
                                 handed_over_at=datetime(2026, 12, 10, 7, 0))
        asha_second = self._rows(second).filtered(lambda r: r.technician_id == self.asha)
        ben_second = self._rows(second).filtered(lambda r: r.technician_id == self.ben)
        self.assertEqual((asha_second.works, asha_second.units), (0, 0.0),
                         "she had already finished a step of this job today")
        self.assertEqual((ben_second.works, ben_second.units), (1, 2.0))

    def test_a_technician_sees_their_benches_and_their_own_work(self):
        mine = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                          handed_over_at=datetime(2026, 12, 10, 6, 0))
        colleague = self._step(self.crown, self.ceramic, bench_user_id=self.ben.id,
                               handed_over_at=datetime(2026, 12, 10, 6, 0))
        other_bench = self._step(self.hawley, self.ortho, bench_user_id=self.dev.id,
                                 handed_over_at=datetime(2026, 12, 10, 6, 0))
        # Asha once helped at Ortho, a bench she is not posted to.
        helped = self._step(self.hawley, self.ortho, bench_user_id=self.dev.id,
                            bench_helper_ids=[(6, 0, self.asha.ids)],
                            handed_over_at=datetime(2026, 12, 10, 6, 0))
        self.assertTrue(self._rows(mine, self.asha))
        self.assertTrue(self._rows(colleague, self.asha), "her bench's work is on her list")
        self.assertFalse(self._rows(other_bench, self.asha), "another bench's work is not")
        self.assertEqual(self._rows(helped, self.asha).technician_id, self.asha,
                         "her own work elsewhere is, under her name only")
        # Read as the list reads it: names of benches she is not posted to too.
        self._rows(helped, self.asha).web_read({'workcenter_id': {'fields': {'display_name': {}}},
                                                'categ_id': {'fields': {'display_name': {}}}})

    def test_the_form_reads_when_it_was_taken_and_the_shade(self):
        wo = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                        accepted_at=datetime(2026, 12, 10, 4, 30),
                        handed_over_at=datetime(2026, 12, 10, 6, 0))
        wo.production_id.color_scheme = ' A2 '
        self.env.flush_all()
        row = self._rows(wo)
        self.assertEqual(row.taken_at, datetime(2026, 12, 10, 4, 30))
        self.assertEqual(row.shade, 'A2')
        # No shade on the job is no shade, not a blank one.
        bare = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                          handed_over_at=datetime(2026, 12, 10, 6, 0))
        self.assertFalse(self._rows(bare).shade)
        self.assertFalse(self._rows(bare).taken_at)

    def test_the_form_lists_the_jobs_other_steps_in_the_order_they_were_done(self):
        first = self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                           handed_over_at=datetime(2026, 12, 10, 6, 0))
        job = first.production_id
        second = self.env['mrp.workorder'].create({
            'name': 'Fin Step 2', 'production_id': job.id, 'workcenter_id': self.ortho.id,
            'bench_user_id': self.dev.id, 'handed_over_at': datetime(2026, 12, 10, 8, 0)})
        still_open = self.env['mrp.workorder'].create({
            'name': 'Fin Step 3', 'production_id': job.id, 'workcenter_id': self.ortho.id})
        elsewhere = self._step(self.crown, self.ceramic, bench_user_id=self.ben.id,
                               handed_over_at=datetime(2026, 12, 10, 7, 0))
        self.env.flush_all()
        row = self._rows(first)
        self.assertEqual(row.job_work_ids.mapped('workorder_id').ids, [first.id, second.id],
                         "the job's finished steps, oldest first: not the open one, "
                         "not another job's")
        self.assertNotIn(still_open, row.job_work_ids.mapped('workorder_id'))
        self.assertNotIn(elsewhere, row.job_work_ids.mapped('workorder_id'))
        # A bench user is shown what the list shows them: Ortho is not Asha's bench.
        mine = self._rows(first, self.asha)
        self.assertEqual(mine.job_work_ids.mapped('workorder_id'), first)
        # ...and the form itself opens for her, as the browser reads it.
        view = self.env.ref('lab_workcenter_scan.view_finished_work_form')
        self.Work.with_user(self.asha).get_view(view.id, 'form')
        mine.web_read({'job_work_ids': {'fields': {
            'operation': {}, 'technician_id': {'fields': {'display_name': {}}}}}})

    def test_the_menu_is_a_technicians(self):
        menus = self.env['ir.ui.menu'].with_user(self.asha).load_menus(False)
        names = {m['name'] for m in menus.values() if isinstance(m, dict) and 'name' in m}
        self.assertIn('Finished Works', names)
        self.assertIn('Station Board', names)

    # ------------------------------------------------------------------
    # THE DAY SCREEN. (client, 2026-12-15: "the technicians need to see it in
    # mobile. also they need to check daily")
    # ------------------------------------------------------------------
    def _today(self):
        self.env.company.partner_id.tz = 'Asia/Kolkata'
        return self.env['lab.station'].with_user(self.asha)._lab_today()

    def _at(self, day, hour=6):
        """Mid-morning in the lab on that day, as the database keeps it (UTC)."""
        return datetime(day.year, day.month, day.day, hour, 0)

    def _board(self, user, **asked):
        return self.Work.with_user(user).board(**asked)

    @freeze_time(NOW)
    def test_the_day_screen_opens_on_my_own_today(self):
        today = self._today()
        mine = self._step(self.crown, self.ceramic, qty=3.0, bench_user_id=self.asha.id,
                          handed_over_at=self._at(today))
        self._step(self.hawley, self.ceramic, bench_user_id=self.ben.id,
                   handed_over_at=self._at(today))
        self._step(self.crown, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today - timedelta(days=1)))
        data = self._board(self.asha)
        self.assertEqual(data['who'], 'me', "somebody with work of their own lands on it")
        self.assertEqual(data['span'], 'day')
        self.assertEqual(data['day'], fields.Date.to_string(today))
        self.assertEqual(data['label'], 'Today')
        self.assertEqual((data['kpi']['works'], data['kpi']['units']), (1, 3))
        self.assertEqual((data['kpi']['before']['works'], data['kpi']['before']['units']), (1, 2),
                         "yesterday, to say more or fewer against")
        self.assertEqual(data['kpi']['before']['label'], 'this time yesterday')
        self.assertEqual([r['id'] for r in data['rows']], self._rows(mine).ids)
        row = data['rows'][0]
        self.assertEqual((row['product'], row['categ'], row['bench'], row['units']),
                         ('Fin Crown', 'Fin Zirconia', 'Fin Ceramic', 3))
        self.assertEqual(row['time'], '11:30', "the lab's clock, not UTC")
        self.assertFalse(data['people'], "one person's day ranks nobody")
        # The strip: a fortnight ending today, today marked and picked.
        strip = data['strip']
        self.assertEqual(len(strip), 14)
        self.assertEqual(strip[-1]['day'], fields.Date.to_string(today))
        self.assertTrue(strip[-1]['today'] and strip[-1]['picked'])
        self.assertEqual((strip[-1]['units'], strip[-2]['units']), (3, 2))
        # The month so far: both days, and the better of them.
        self.assertEqual(data['month']['best']['units'], 3)

    @freeze_time(NOW)
    def test_the_day_screen_counts_a_job_once(self):
        today = self._today()
        self.ceramic.head_user_ids = [(6, 0, self.asha.ids)]
        # Asha: three steps of one job of 3 units, and one step of another of 2.
        first = self._step(self.crown, self.ceramic, qty=3.0, bench_user_id=self.asha.id,
                           handed_over_at=self._at(today, hour=4))
        self._next_step(first, bench_user_id=self.asha.id, handed_over_at=self._at(today, hour=5))
        self._next_step(first, bench_user_id=self.asha.id, handed_over_at=self._at(today, hour=6))
        self._step(self.hawley, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today, hour=7))
        # Ben: the fourth step of Asha's first job.
        self._next_step(first, bench_user_id=self.ben.id, handed_over_at=self._at(today, hour=8))
        mine = self._board(self.asha, who='me')
        self.assertEqual((mine['kpi']['works'], mine['kpi']['units'], mine['kpi']['steps']), (2, 5, 4))
        self.assertEqual(mine['row_total'], 4, "every step is listed")
        self.assertEqual(sorted(r['units'] for r in mine['rows']), [2, 3, 3, 3],
                         "the chip on a step says its job's units")
        self.assertEqual(len({r['job_id'] for r in mine['rows']}), 2)
        self.assertEqual((mine['strip'][-1]['works'], mine['strip'][-1]['units']), (2, 5))
        self.assertEqual((mine['month']['works'], mine['month']['units']), (2, 5))
        self.assertEqual([(c['name'], c['works'], c['units']) for c in mine['categories']],
                         [('Fin Zirconia', 1, 3), ('Fin Ortho Wire', 1, 2)])
        # Her team: the same two jobs, though five steps and two people.
        team = self._board(self.asha, who='all')
        self.assertEqual((team['kpi']['works'], team['kpi']['units'], team['kpi']['steps']), (2, 5, 5))
        people = {p['id']: (p['works'], p['units'], p['steps']) for p in team['people']}
        self.assertEqual(people[self.asha.id], (2, 5, 4))
        self.assertEqual(people[self.ben.id], (1, 3, 1))
        self.assertEqual(people[self.cara.id], (0, 0, 0), "on the team, nothing finished")

    @freeze_time(NOW)
    def test_somebody_with_no_work_of_their_own_lands_on_everybody(self):
        today = self._today()
        # Enough units to head the ranking whatever else the day holds.
        self._step(self.crown, self.ceramic, qty=5000.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today))
        office = self.env['res.users'].create({
            'name': 'Fin Office', 'login': 'fin_office', 'tz': 'Asia/Kolkata',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('mrp.group_mrp_user').id])]})
        data = self._board(office)
        self.assertEqual(data['who'], 'all')
        self.assertFalse(data['bound'])
        self.assertEqual(data['people'][0]['id'], self.asha.id, "ranked by units")
        self.assertFalse(data['month'], "a month is one person's")

    @freeze_time(NOW)
    def test_a_lead_sees_the_whole_team_wherever_they_worked(self):
        """A lead's team is everybody posted at the benches they lead; their work at
        another bench is the team's work too. (client, 2026-12-17: "Everyone of the
        team is not showing in the login technician lead")"""
        self.ceramic.head_user_ids = [(6, 0, self.asha.ids)]
        away = self._step(self.hawley, self.ortho, bench_user_id=self.ben.id,
                          handed_over_at=datetime(2026, 12, 10, 6, 0))
        stranger = self._step(self.hawley, self.ortho, bench_user_id=self.dev.id,
                              handed_over_at=datetime(2026, 12, 10, 6, 0))
        self.assertEqual(self._rows(away, self.asha).technician_id, self.ben,
                         "her technician's work at a bench she is not posted to")
        self.assertFalse(self._rows(stranger, self.asha), "not that bench's own people")
        self.assertFalse(self._rows(away, self.cara), "a colleague who leads nobody is not shown it")
        # the office and the technician themselves are unchanged
        self.assertTrue(self._rows(away, self.ben))
        self.assertTrue(self._rows(away))

    def test_a_leads_ranking_names_the_people_they_lead(self):
        self.ceramic.head_user_ids = [(6, 0, self.asha.ids)]
        self.ortho.users = [(4, self.asha.id)]          # posted there too, leading nobody
        team = self.Work.with_user(self.asha)._board_team()
        self.assertEqual(team, self.asha | self.ben | self.cara, "the bench she leads, not every bench she is at")
        self.assertFalse(self.Work._board_team(), "the office's everyone is the whole floor: nobody is added")

    def test_the_day_screen_shows_a_bench_user_what_the_list_shows_them(self):
        today = self._today()
        self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today))
        self._step(self.crown, self.ceramic, bench_user_id=self.ben.id,
                   handed_over_at=self._at(today))
        self._step(self.hawley, self.ortho, qty=5.0, bench_user_id=self.dev.id,
                   handed_over_at=self._at(today))
        bench = self._board(self.asha, who='all')
        self.assertTrue(bench['bound'])
        self.assertEqual({p['id'] for p in bench['people']}, {self.asha.id, self.ben.id, self.cara.id},
                         "her bench - all of it - and not the bench she is not posted to")
        cara = next(p for p in bench['people'] if p['id'] == self.cara.id)
        self.assertEqual((cara['works'], cara['units']), (0, 0),
                         "a colleague with nothing finished yet is named all the same")
        self.assertEqual([p['id'] for p in bench['people']][-1], self.cara.id, "after those with work")
        self.assertEqual(bench['kpi']['works'], 2)
        # Asking for somebody at another bench by number shows nothing of theirs.
        other = self._board(self.asha, who=self.dev.id)
        self.assertEqual(other['who'], self.dev.id)
        self.assertEqual((other['kpi']['works'], other['kpi']['units']), (0, 0))
        self.assertFalse(other['rows'])
        # ...while that person reads their own.
        self.assertEqual(self._board(self.dev)['kpi']['units'], 5)

    @freeze_time(NOW)
    def test_a_week_and_a_month_add_their_days_up(self):
        today = self._today()
        monday = today - timedelta(days=today.weekday())
        self._step(self.crown, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(monday))
        self._step(self.hawley, self.ceramic, qty=4.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(monday, hour=7))
        # The week before. This one is still running (Monday to Thursday), so
        # it is held up against the same four days of last week: its Monday
        # counts, its Friday does not.
        self._step(self.crown, self.ceramic, qty=1.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(monday - timedelta(days=7)))
        self._step(self.crown, self.ceramic, qty=9.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(monday - timedelta(days=3)))
        week = self._board(self.asha, span='week', day=fields.Date.to_string(monday))
        self.assertEqual(week['start'], fields.Date.to_string(monday))
        self.assertEqual(week['end'], fields.Date.to_string(monday + timedelta(days=6)))
        self.assertEqual((week['kpi']['works'], week['kpi']['units']), (2, 6))
        self.assertEqual(week['kpi']['before']['units'], 1)
        self.assertEqual(week['kpi']['before']['label'], 'the same days last week')
        # A week that is over is held up against the whole of the one before.
        last_week = self._board(self.asha, span='week',
                                day=fields.Date.to_string(monday - timedelta(days=7)))
        self.assertEqual(last_week['kpi']['units'], 10)
        self.assertEqual(last_week['kpi']['before']['label'], 'the week before')
        self.assertEqual(len(week['strip']), 7)
        self.assertEqual(week['strip'][0]['units'], 6)
        self.assertFalse(week['day_target'], "a target is a day's")
        self.assertEqual([(c['name'], c['units']) for c in week['categories']],
                         [('Fin Ortho Wire', 4), ('Fin Zirconia', 2)], "most units first")
        month = self._board(self.asha, span='month', day=fields.Date.to_string(monday))
        self.assertEqual(month['start'][-2:], '01')
        self.assertGreaterEqual(month['kpi']['units'], 6)
        self.assertGreaterEqual(len(month['strip']), 28)

    @freeze_time(NOW)
    def test_a_category_narrows_the_works_and_leaves_the_figures(self):
        today = self._today()
        self._step(self.crown, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today))
        self._step(self.hawley, self.ceramic, qty=4.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today))
        data = self._board(self.asha, categ_id=self.wire.id)
        self.assertEqual([r['categ'] for r in data['rows']], ['Fin Ortho Wire'])
        self.assertEqual(data['row_total'], 1)
        self.assertEqual(data['kpi']['units'], 6, "the day's number is still the day's")
        self.assertEqual(len(data['categories']), 2, "and the other category is still offered")

    @freeze_time(NOW)
    def test_a_day_that_has_not_come_is_read_as_today(self):
        today = self._today()
        data = self._board(self.asha, day=fields.Date.to_string(today + timedelta(days=3)),
                           span='nonsense')
        self.assertEqual((data['day'], data['span']), (fields.Date.to_string(today), 'day'))
        self.assertEqual((data['kpi']['works'], data['kpi']['units']), (0, 0))
        self.assertEqual((data['kpi']['before']['works'], data['kpi']['before']['units']), (0, 0))
        # What the browser sent is read, never trusted.
        odd = self._board(self.asha, day='not a day', who='x; drop', categ_id='nine')
        self.assertEqual((odd['day'], odd['who'], odd['categ_id']),
                         (fields.Date.to_string(today), 'all', False))
        # A day long past ends its own strip, so it is never off the edge.
        old = today - timedelta(days=40)
        strip = self._board(self.asha, day=fields.Date.to_string(old))['strip']
        self.assertEqual(strip[-1]['day'], fields.Date.to_string(old))
        self.assertTrue(strip[-1]['picked'])

    @freeze_time(NOW)
    def test_a_day_is_held_up_against_the_last_day_worked_by_this_time(self):
        today = self._today()                       # Thursday, 14:30 in the lab
        self._step(self.crown, self.ceramic, qty=5.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today))
        # Nothing on Wednesday. Tuesday: two before 14:30, six after it.
        tuesday = today - timedelta(days=2)
        self._step(self.crown, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(tuesday, hour=5))
        self._step(self.crown, self.ceramic, qty=6.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(tuesday, hour=11))
        now = self._board(self.asha)['kpi']
        self.assertEqual(now['units'], 5)
        self.assertEqual(now['before']['units'], 2, "Tuesday as far as 14:30, not all of it")
        self.assertEqual(now['before']['label'], 'this time on Tue 08 Dec')
        # A day that is over is held up against the whole of the one before it.
        self._step(self.crown, self.ceramic, qty=1.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(tuesday - timedelta(days=1)))
        past = self._board(self.asha, day=fields.Date.to_string(tuesday))['kpi']
        self.assertEqual((past['units'], past['before']['units']), (8, 1))
        self.assertEqual(past['before']['label'], 'Mon 07 Dec')

    @freeze_time(NOW)
    def test_the_target_ring_is_the_persons_their_leads_and_the_offices(self):
        today = self._today()
        self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                   accepted_at=self._at(today, hour=5), handed_over_at=self._at(today))
        Target = self.env['lab.work.target']
        Target.create({'date': today, 'user_id': self.asha.id, 'target': 4})
        mine = self._board(self.asha)['day_target']
        self.assertEqual(mine['target'], 4)
        self.assertEqual(mine['done'], Target._done_for(today, [self.asha.id]).get(self.asha.id, 0),
                         "the board's own count: the ring and the chip say one number")
        self.assertGreaterEqual(mine['done'], 1)
        self.assertFalse(mine['met'])
        # A colleague picks her from the ranking: her works, not her target.
        asked = self._board(self.ben, who=self.asha.id)
        self.assertEqual(asked['kpi']['works'], 1)
        self.assertFalse(asked['day_target'])
        # The bench's lead is shown it.
        self.ceramic.head_user_ids = [(4, self.cara.id)]
        self.assertEqual(self._board(self.cara, who=self.asha.id)['day_target']['target'], 4)
        # Nobody set one for Ben: no ring, rather than a ring around nothing.
        self.assertFalse(self._board(self.ben, who='me')['day_target'])

    @freeze_time(NOW)
    def test_the_menu_opens_the_day_screen_and_the_list_stays(self):
        menu = self.env.ref('lab_workcenter_scan.menu_finished_work')
        self.assertEqual(menu.action, self.env.ref('lab_workcenter_scan.action_finished_works_day'))
        self.assertEqual(menu.action.tag, 'lab_finished_works')
        self.assertTrue(self.env.ref('lab_workcenter_scan.action_finished_work'),
                        "the screen's own List button opens it")

    # ------------------------------------------------------------------
    # THE SCREEN AS A FILE. (client, 2026-12-31: "needs to export report to PDF
    # and excel")
    # ------------------------------------------------------------------
    def _report(self, user, **asked):
        return self.Work.with_user(user)._export_data(**asked)

    def _sheets(self, user, **asked):
        """The Excel file, opened again -> (the file, {sheet: rows of cell values})."""
        import base64
        import io
        from openpyxl import load_workbook
        file = self.Work.with_user(user).board_export('xlsx', **asked)
        book = load_workbook(io.BytesIO(base64.b64decode(file['data'])), data_only=True)
        return file, {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)]
                      for sheet in book}

    def _a_day_of_two_jobs(self):
        """Asha: two steps of a crown of 3 and one of a Hawley of 2. Ben: the crown's third step."""
        today = self._today()
        self.ceramic.head_user_ids = [(6, 0, self.asha.ids)]
        first = self._step(self.crown, self.ceramic, qty=3.0, bench_user_id=self.asha.id,
                           handed_over_at=self._at(today, hour=4))
        self._next_step(first, bench=self.ortho, bench_user_id=self.asha.id,
                        handed_over_at=self._at(today, hour=5))
        self._step(self.hawley, self.ceramic, qty=2.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today, hour=7))
        self._next_step(first, bench_user_id=self.ben.id, handed_over_at=self._at(today, hour=8))
        return today

    @freeze_time(NOW)
    def test_a_file_says_what_the_screen_says(self):
        self._a_day_of_two_jobs()
        screen = self._board(self.asha, who='me')
        report = self._report(self.asha, who='me')
        self.assertEqual(report['kpi'], {key: screen['kpi'][key] for key in ('works', 'units', 'steps')})
        self.assertEqual((report['kpi']['works'], report['kpi']['units'], report['kpi']['steps']), (2, 5, 3))
        # the heading: what the report is, and whose and of when each on their own
        self.assertEqual((report['title'], report['kind']), ('Technician Work Report', 'Daily report'))
        self.assertEqual((report['whose_label'], report['whose']), ('Technician', 'Fin Asha'))
        self.assertEqual(report['whose_note'], 'Fin Ceramic, Fin Ortho', "where they worked, under the name")
        self.assertEqual(report['period'], 'Thu 10 Dec 2026')
        self.assertEqual(report['range'], '', "a day needs no dates under it")
        self.assertEqual(report['file'], 'Technician Work Report - Fin Asha - Thu 10 Dec 2026')
        self.assertFalse(report['people'], "one person's file ranks nobody")
        self.assertFalse(report['days'], "a day has no days under it")
        # every step, oldest first - the screen lists them newest first
        self.assertEqual(len(report['steps']), screen['row_total'])
        self.assertEqual([row['id'] for row in report['steps']], [row['id'] for row in reversed(screen['rows'])])
        # the works: each job once, with its units once and the steps it was given
        self.assertEqual([(w['product'], w['units'], w['steps'], w['benches'], w['first'], w['last'])
                          for w in report['works']],
                         [('Fin Crown', 3, 2, ['Fin Ceramic', 'Fin Ortho'], '09:30', '10:30'),
                          ('Fin Hawley', 2, 1, ['Fin Ceramic'], '12:30', '12:30')])
        self.assertEqual(report['listed'], report['kpi'], "the list adds up to the number over it")
        self.assertEqual([(g['label'], g['long'], g['units'], g['works']) for g in report['groups']],
                         [('Thu 10 Dec', 'Thursday 10 December 2026', 5, 2)])
        self.assertEqual([w['no'] for w in report['works']], [1, 2], "numbered through the report")
        self.assertEqual({c['name']: c['units'] for c in report['categories']},
                         {c['name']: c['units'] for c in screen['categories']})

    @freeze_time(NOW)
    def test_a_file_of_several_people_has_a_job_once_and_says_who_did_what(self):
        self._a_day_of_two_jobs()
        screen = self._board(self.asha, who='all')
        report = self._report(self.asha, who='all')
        self.assertEqual((report['title'], report['whose_label'], report['whose']),
                         ('Production Work Report', 'Technicians', 'My bench'))
        self.assertEqual(report['whose_note'], '2 technicians')
        self.assertTrue(report['everyone'])
        self.assertEqual((report['kpi']['works'], report['kpi']['units'], report['kpi']['steps']), (2, 5, 4))
        self.assertEqual(report['kpi'], {key: screen['kpi'][key] for key in ('works', 'units', 'steps')})
        # a day is read down by the time beside each work: its last step's
        self.assertEqual([(w['product'], w['last']) for w in report['works']],
                         [('Fin Hawley', '12:30'), ('Fin Crown', '13:30')])
        crown = report['works'][1]
        self.assertEqual((crown['units'], crown['steps'], crown['people']), (3, 3, ['Fin Asha', 'Fin Ben']))
        self.assertEqual(crown['trail'], [('Fin Ceramic', 'Fin Asha'), ('Fin Ortho', 'Fin Asha'),
                                          ('Fin Ceramic', 'Fin Ben')])
        self.assertEqual(report['listed'], report['kpi'])
        # the people with work, most units first - nobody with nothing to their name
        self.assertEqual([(p['name'], p['works'], p['units'], p['steps']) for p in report['people']],
                         [('Fin Asha', 2, 5, 3), ('Fin Ben', 1, 3, 1)])

    @freeze_time(NOW)
    def test_a_week_or_month_file_has_its_days(self):
        today = self._a_day_of_two_jobs()
        self._step(self.crown, self.ceramic, qty=9.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today - timedelta(days=1)))
        week = self._report(self.asha, who='me', span='week')
        self.assertEqual([(d['label'], d['units'], d['works']) for d in week['days']],
                         [('Wed 09 Dec', 9, 1), ('Thu 10 Dec', 5, 2)])
        self.assertEqual((week['stats']['days'], week['stats']['avg_units']), (2, 7.0))
        self.assertEqual(week['stats']['best']['label'], 'Wed 09 Dec')
        self.assertEqual((week['kind'], week['period'], week['range']),
                         ('Weekly report', '07 Dec 2026 - 13 Dec 2026', 'Week 50, Monday to Sunday'))
        self.assertEqual(week['day_scale'], 9, "the longest bar is the best day's")
        self.assertEqual([w['no'] for w in week['works']], [1, 2, 3], "numbered across the days")
        self.assertEqual([g['label'] for g in week['groups']], ['Wed 09 Dec', 'Thu 10 Dec'], "oldest day first")
        month = self._report(self.asha, who='me', span='month')
        self.assertEqual((month['kind'], month['period']), ('Monthly report', 'December 2026'))
        # a month that is not over says the day it is read up to
        self.assertEqual(month['range'], 'Tue 01 Dec 2026 to Thu 10 Dec 2026 (month to date)')
        self.assertEqual(month['kpi']['units'], 14)
        self.assertEqual(month['file'], 'Technician Work Report - Fin Asha - December 2026')
        last = self._report(self.asha, who='me', span='month', day='2026-11-15')
        self.assertEqual((last['period'], last['range']),
                         ('November 2026', 'Sun 01 Nov 2026 to Mon 30 Nov 2026'))

    @freeze_time(NOW)
    def test_a_file_keeps_the_category_and_the_words_typed(self):
        self._a_day_of_two_jobs()
        only = self._report(self.asha, who='me', categ_id=self.wire.id)
        self.assertEqual(only['category'], 'Fin Ortho Wire')
        self.assertEqual([w['product'] for w in only['works']], ['Fin Hawley'])
        self.assertEqual(only['listed'], {'units': 2, 'works': 1, 'steps': 1})
        self.assertEqual(only['kpi'], only['listed'], "a page adds up to the figure at its top")
        typed = self._report(self.asha, who='me', query='  CROWN ')
        self.assertEqual(typed['query'], 'CROWN')
        self.assertEqual([w['product'] for w in typed['works']], ['Fin Crown'])
        self.assertEqual(len(typed['steps']), 2)
        self.assertFalse(self._report(self.asha, who='me', query='nobody of that name')['works'])

    @freeze_time(NOW)
    def test_a_bench_users_file_holds_what_their_screen_holds(self):
        today = self._a_day_of_two_jobs()
        self._step(self.hawley, self.ortho, qty=7.0, bench_user_id=self.dev.id,
                   handed_over_at=self._at(today))
        # Ben is at the ceramic bench only: Asha's step at the ortho bench under her own
        # name is not his to read, and nothing of Dev's is.
        mine = self._report(self.ben, who='all')
        self.assertNotIn('Fin Dev', [p['name'] for p in mine['people']])
        self.assertEqual({row['bench'] for row in mine['steps']}, {'Fin Ceramic'})
        other = self._report(self.ben, who=self.dev.id)
        self.assertEqual(other['whose'], 'Fin Dev')
        self.assertFalse(other['works'])
        self.assertEqual(other['kpi']['units'], 0)
        self.assertEqual(self._report(self.dev)['kpi']['units'], 7)

    @freeze_time(NOW)
    def test_the_sheet_adds_up_to_the_figure(self):
        self._a_day_of_two_jobs()
        file, sheets = self._sheets(self.asha, who='all')
        self.assertEqual(file['name'], 'Production Work Report - My bench - Thu 10 Dec 2026.xlsx')
        self.assertEqual(list(sheets), ['Summary', 'Works', 'Steps'])
        # every sheet opens the same way: what it is, then whose and of when on their own lines
        for name, title in (('Summary', 'Production Work Report'),
                            ('Works', 'Production Work Report: Works'),
                            ('Steps', 'Production Work Report: Steps')):
            self.assertEqual([row[:2] for row in sheets[name][:4]], [
                ['DAILY REPORT', None], [title, None],
                ['Technicians', 'My bench'], ['Period', 'Thu 10 Dec 2026']], name)
        summary = {row[0]: row[1] for row in sheets['Summary'] if row[0]}
        self.assertEqual(summary['Technicians with work'], 2)
        self.assertEqual((summary['Units'], summary['Works finished'], summary['Steps']), (5, 2, 4))
        self.assertEqual((summary['Fin Asha'], summary['Fin Ben']), (5, 3))
        works = sheets['Works']
        head = works[6]
        units, people = head.index('Units'), head.index('Technicians')
        rows = works[7:-1]
        self.assertEqual([(row[head.index('Product')], row[units], row[people]) for row in rows],
                         [('Fin Hawley', 2, 'Fin Asha'), ('Fin Crown', 3, 'Fin Asha, Fin Ben')])
        self.assertEqual(works[-1][units], 5, "the total under the units is the figure on the summary")
        self.assertEqual(works[-1][0], 'Total (2 rows)')
        steps = sheets['Steps']
        self.assertEqual(len(steps[7:]), 4, "every step, under every name on it")
        self.assertEqual(steps[6][:5], ['Day', 'Time', 'Technician', 'As', 'Work centre'])
        # one person's sheet has no column of people, and is headed with their name
        file, own = self._sheets(self.asha, who='me')
        self.assertEqual(file['name'], 'Technician Work Report - Fin Asha - Thu 10 Dec 2026.xlsx')
        self.assertNotIn('Technicians', own['Works'][6])
        self.assertEqual([row[:2] for row in own['Summary'][1:5]], [
            ['Technician Work Report', None], ['Technician', 'Fin Asha'],
            ['Period', 'Thu 10 Dec 2026'], ['Work centres', 'Fin Ceramic, Fin Ortho']])

    @freeze_time(NOW)
    def test_the_pdf_is_of_what_was_read_here(self):
        import base64
        self._a_day_of_two_jobs()
        # under the test runner a report is rendered as its HTML: what the PDF is made of
        file = self.Work.with_user(self.asha).board_export('pdf', who='me')
        from lxml import html
        self.assertEqual(file['name'], 'Technician Work Report - Fin Asha - Thu 10 Dec 2026.pdf')
        page = base64.b64decode(file['data']).decode()
        for said in ('Technician Work Report', 'Daily report', 'Fin Asha', 'Thu 10 Dec 2026',
                     'Thursday 10 December 2026', 'Fin Crown', 'Fin Hawley', 'Fin Ceramic, Fin Ortho',
                     'By work centre', 'Work details', 'Printed '):
            self.assertIn(said, page)
        self.assertNotIn('Finished works', page, "the page is headed as a report, not as the screen")
        self.assertNotIn('By technician', page, "one person's page ranks nobody")
        everyone = base64.b64decode(
            self.Work.with_user(self.asha).board_export('pdf', who='all')['data']).decode()
        self.assertIn('By technician', everyone)
        self.assertIn('Production Work Report', everyone)

        # whose it is and of when are each in a box of their own, under their own label
        def boxed(page, box):
            return [' '.join(part.text_content().split()) for part in html.fromstring(page).xpath(
                "//td[contains(@class, '%s')]/div" % box)]

        self.assertEqual(boxed(page, 'o_fwp_whose'), ['Technician', 'Fin Asha', 'Fin Ceramic, Fin Ortho'])
        self.assertEqual(boxed(page, 'o_fwp_period'), ['Period', 'Thu 10 Dec 2026'])
        self.assertEqual(boxed(everyone, 'o_fwp_whose'), ['Technicians', 'My bench', '2 technicians'])
        # the works are numbered, and the list closes with what it adds up to
        listed = html.fromstring(page).xpath("//table[contains(@class, 'o_fwp_works')]/tbody/tr")
        self.assertEqual([row.xpath('./td')[0].text_content().strip() for row in listed[1:-1]], ['1', '2'])
        self.assertEqual([cell.text_content().strip() for cell in listed[-1].xpath('./td')],
                         ['Total', '5', '2 works'])

        # the small tables hold their rows, not only their headings
        def ranked_two_to_a_row(page):
            """The people: [name, units, works, steps], read across."""
            found = []
            for row in html.fromstring(page).xpath("//table[contains(@class, 'o_fwp_t2')]/tbody/tr"):
                cells = [cell.text_content().strip()
                         for cell in row.xpath("./td[not(contains(concat(' ', @class, ' '), ' g '))]")]
                found += [cells[at + 1:at + 5] for at in range(0, len(cells), 5)]
            return found

        def figures(page):
            """{what a table's rows are: its rows} - the bar beside a day and the total under the days are not rows of figures."""
            found = {}
            for table in html.fromstring(page).xpath("//table[@class='o_fwp_t']"):
                heads = table.xpath("./thead/tr/th[not(contains(@class, 'o_fwp_barc'))]")
                found.setdefault(heads[-4].text_content().strip(), []).extend(
                    [cell.text_content().strip()
                     for cell in row.xpath("./td[not(contains(@class, 'o_fwp_barc'))]")][-4:]
                    for row in table.xpath("./tbody/tr[not(contains(@class, 'o_fwp_tot'))]"))
            return found

        def said(rows):
            return [[row['name'], str(row['units']), str(row['works']), str(row['steps'])]
                    for row in rows]

        mine = self._report(self.asha, who='me')
        self.assertEqual(figures(page), {
            'Product category': said(mine['categories']),
            'Work centre': said(mine['benches']),
        })
        self.assertEqual(len(mine['benches']), 2)
        ranked = ranked_two_to_a_row(everyone)
        self.assertEqual(ranked, said(self._report(self.asha, who='all')['people']))
        self.assertIn('Fin Ben', [row[0] for row in ranked])
        # a week has its days, each with a bar as long as its share of the best day, and a total
        self._step(self.crown, self.ceramic, qty=9.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(self._today() - timedelta(days=1)))
        week = base64.b64decode(
            self.Work.with_user(self.asha).board_export('pdf', who='me', span='week')['data']).decode()
        self.assertIn('Weekly report', week)
        self.assertEqual(boxed(week, 'o_fwp_period'),
                         ['Period', '07 Dec 2026 - 13 Dec 2026', 'Week 50, Monday to Sunday'])
        self.assertEqual(figures(week)['Day'], [['Wed 09 Dec', '9', '1', '1'], ['Thu 10 Dec', '5', '2', '3']])
        days = [table for table in html.fromstring(week).xpath("//table[@class='o_fwp_t']")
                if table.xpath("./thead/tr/th[contains(@class, 'o_fwp_barc')]")]
        self.assertEqual(len(days), 1, "only the days have bars")
        self.assertEqual([bar.get('style').strip() for bar in days[0].xpath(".//div[contains(@class, 'o_fwp_bar')]")],
                         ['width: 100%;', 'width: 56%;'])
        self.assertEqual([cell.text_content().strip() for cell in days[0].xpath("./tbody/tr[contains(@class, 'o_fwp_tot')]/td")],
                         ['Total', '14', '3', '4'])
        # Asked for by its address, the report reads what the address names with the
        # reader's own rights - a table sent along with the request is not printed.
        Report = self.env['ir.actions.report'].with_user(self.ben)
        sent = Report._render_qweb_html(
            'lab_workcenter_scan.action_report_finished_works', [],
            data={'who': str(self.dev.id), 'report': {'whose': 'SOMEBODY ELSE'}})[0].decode()
        self.assertNotIn('SOMEBODY ELSE', sent)
        self.assertIn('Fin Dev', sent)
        self.assertIn('Nothing was finished in this period', sent)

    # ------------------------------------------------------------------
    # How it is printed. (client, 2026-12-31: "option needs detailed or not ...
    # print department wise ... each employee in a page and more options")
    # ------------------------------------------------------------------
    def _two_departments(self):
        """Asha in one department, Ben in another; Cara has no employee record."""
        today = self._a_day_of_two_jobs()
        Department = self.env['hr.department']
        self.crowns = Department.create({'name': 'Fin Crowns Dept'})
        self.wires = Department.create({'name': 'Fin Wires Dept'})
        for user, home in ((self.asha, self.crowns), (self.ben, self.wires)):
            self.env['hr.employee'].create(
                {'name': user.name, 'user_id': user.id, 'department_id': home.id})
        self._step(self.hawley, self.ceramic, qty=4.0, bench_user_id=self.cara.id,
                   handed_over_at=self._at(today, 5))
        return today

    def _html(self, user, options, **asked):
        import base64
        from lxml import html
        file = self.Work.with_user(user).board_export('pdf', options=options, **asked)
        return html.fromstring(base64.b64decode(file['data']).decode())

    @freeze_time(NOW)
    def test_the_print_window_is_told_who_there_is_to_print(self):
        self._two_departments()
        plan = self.Work.with_user(self.asha).export_plan(who='all')
        self.assertEqual([(d['name'], d['people']) for d in plan['departments']],
                         [('Fin Crowns Dept', 1), ('Fin Wires Dept', 1), ('No department', 1)])
        people = {p['name']: (p['units'], p['works'], p['department_id']) for p in plan['people']}
        self.assertEqual(people, {'Fin Asha': (5, 2, self.crowns.id), 'Fin Ben': (3, 1, self.wires.id),
                                  'Fin Cara': (4, 1, 0)})
        self.assertEqual((plan['total']['works'], plan['total']['units']), (3, 9))
        self.assertEqual((plan['start'], plan['end']), ('2026-12-10', '2026-12-10'))
        # the words typed on the screen narrow it, and it says so
        typed = self.Work.with_user(self.asha).export_plan(who='all', query='hawley')
        self.assertEqual({p['name'] for p in typed['people']}, {'Fin Asha', 'Fin Cara'})
        self.assertEqual(typed['total']['units'], 6)
        # a bench user is told of nobody their screen does not show: of the step at their
        # own bench, and not of its technician's work elsewhere
        theirs = self.Work.with_user(self.dev).export_plan(who='all')
        self.assertEqual([(p['name'], p['steps']) for p in theirs['people']], [('Fin Asha', 1)])

    @freeze_time(NOW)
    def test_the_figures_alone_or_every_work(self):
        self._a_day_of_two_jobs()
        short = self._html(self.asha, {'detail': False}, who='all')
        self.assertFalse(short.xpath("//table[contains(@class, 'o_fwp_works')]"))
        self.assertIn('By technician', short.text_content())
        self.assertNotIn('Work details', short.text_content())
        self.assertTrue(self._html(self.asha, {'detail': True}, who='all').xpath(
            "//table[contains(@class, 'o_fwp_works')]"))
        self.assertEqual(list(self._sheets(self.asha, who='all', options={'detail': False})[1]), ['Summary'])

    @freeze_time(NOW)
    def test_a_report_in_parts(self):
        self._two_departments()

        def parts(**options):
            report = self._report(self.asha, who='all', options=options)
            for part in report['sections']:
                self.assertEqual(part['kpi']['units'], sum(w['units'] for w in part['works']))
            return report, [[(p['title'].split()[0], p['whose'], p['kpi']['units'], p['listing'])
                             for p in sheet] for sheet in report['sheets']]

        total = [('Production', 'My bench', 9, False)]
        asha, ben, cara = [[('Technician', name, units, True)] for name, units in (
            ('Fin Asha', 5), ('Fin Ben', 3), ('Fin Cara', 4))]
        report, sheets = parts(by='employee')
        self.assertEqual(sheets, [total, asha, ben, cara], "a page for the totals, and one for each")
        self.assertEqual(report['sections'][0]['whose_note'], 'Fin Crowns Dept: Fin Ceramic, Fin Ortho')
        self.assertEqual(report['pdf_listed'], 4)
        self.assertEqual(parts(by='employee', cover=False)[1], [asha, ben, cara])
        self.assertEqual(parts(by='employee', pages=False)[1], [total + asha + ben + cara])
        self.assertEqual(parts(by='department')[1], [
            total, [('Department', 'Fin Crowns Dept', 5, True)],
            [('Department', 'Fin Wires Dept', 3, True)], [('Department', 'No department', 4, True)]])
        # a department's own totals, then the people in it, whose pages hold the works
        self.assertEqual(parts(by='both')[1], [
            total, [('Department', 'Fin Crowns Dept', 5, False)], asha,
            [('Department', 'Fin Wires Dept', 3, False)], ben,
            [('Department', 'No department', 4, False)], cara])
        self.assertEqual([(d['name'], d['units']) for d in report['departments']],
                         [('Fin Crowns Dept', 5), ('No department', 4), ('Fin Wires Dept', 3)])
        # nonsense from a browser is a plain report
        self.assertEqual(parts(by='planet', people='all', start='soon')[1], [
            [('Production', 'My bench', 9, True)]])

    @freeze_time(NOW)
    def test_a_part_has_a_page_with_its_own_heading(self):
        self._two_departments()
        page = self._html(self.asha, {'by': 'employee', 'sign': True}, who='all')
        sheets = page.xpath("//div[contains(@class, 'article')]")
        self.assertEqual(len(sheets), 4)
        self.assertEqual(len(page.xpath("//div[@class='header']")), 4, "a heading each: matched by their order")
        self.assertEqual(len(page.xpath("//div[@class='footer']")), 4)
        self.assertEqual([s.xpath(".//h2")[0].text_content() for s in sheets],
                         ['Production Work Report'] + ['Technician Work Report'] * 3)
        self.assertIn('Checked by', sheets[1].text_content())
        self.assertNotIn('Fin Ben', sheets[1].text_content(), "one person's page is theirs alone")
        together = self._html(self.asha, {'by': 'employee', 'pages': False}, who='all')
        self.assertEqual(len(together.xpath("//div[contains(@class, 'article')]")), 1)
        self.assertEqual(len(together.xpath("//div[contains(@class, 'o_fwp_next')]")), 3)

    @freeze_time(NOW)
    def test_chosen_people_and_chosen_dates(self):
        today = self._two_departments()
        some = self._report(self.asha, options={'people': [self.asha.id, self.ben.id]})
        self.assertEqual((some['whose'], some['kpi']['units']), ('Chosen technicians', 5))
        one = self._report(self.asha, options={'people': [self.ben.id]})
        self.assertEqual((one['title'], one['whose'], one['kpi']['units']),
                         ('Technician Work Report', 'Fin Ben', 3))
        # picked by hand, somebody out of the reader's sight is still out of it
        self.assertFalse(self._report(self.dev, options={'people': [self.cara.id]})['works'])
        self._step(self.crown, self.ceramic, qty=9.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today - timedelta(days=9)))
        spread = self._report(self.asha, who='me', options={'start': '2026-12-01', 'end': '2026-12-31'})
        self.assertEqual((spread['period'], spread['range']), ('01 Dec 2026 - 10 Dec 2026', '10 days'))
        self.assertEqual([d['units'] for d in spread['days']], [9, 5])
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self._report(self.asha, options={'start': '2020-01-01', 'end': '2026-12-01'})

    @freeze_time(NOW)
    def test_the_sheet_of_each_part(self):
        today = self._two_departments()
        self._step(self.crown, self.ceramic, qty=9.0, bench_user_id=self.asha.id,
                   handed_over_at=self._at(today - timedelta(days=1)))
        book = self._sheets(self.asha, who='all', span='week', options={'by': 'employee', 'steps': False})[1]
        self.assertEqual(list(book), ['Summary', 'Units by day', 'Fin Asha', 'Fin Ben', 'Fin Cara'])
        grid = book['Units by day']
        head = next(row for row in grid if row[0] == 'Technician' and row[1] == 'Department')
        self.assertEqual(head[2:5], ['09 Dec', '10 Dec', 'Total'])
        self.assertIn(['Fin Asha', 'Fin Crowns Dept', 9, 5, 14], [row[:5] for row in grid])
        names = {row[0] for row in book['Summary']}
        self.assertTrue({'By department', 'Fin Crowns Dept', 'By technician'} <= names)

    @freeze_time(NOW)
    def test_the_figures_worked_out_here_are_the_screens(self):
        """The screen counts in the database, a file in its rows: one rule."""
        self._two_departments()
        for who in ('me', 'all'):
            screen = self._board(self.asha, who=who)
            report = self._report(self.asha, who=who)
            self.assertEqual(report['kpi'], {key: screen['kpi'][key] for key in report['kpi']})
            for mine, theirs in (('people', 'people'), ('categories', 'categories')):
                if report[mine]:
                    self.assertEqual({r['name']: (r['units'], r['works']) for r in report[mine]},
                                     {r['name']: (r['units'], r['works']) for r in screen[theirs] if r['works']})

    def test_a_file_is_a_pdf_or_a_sheet(self):
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self.Work.with_user(self.asha).board_export('csv')

    # ------------------------------------------------------------------
    # The day screen is the report. (client, 2027-01-01: "update the current
    # dashboard view to the printed view's preview")
    # ------------------------------------------------------------------
    def _view(self, user, **asked):
        return self.Work.with_user(user).board_view(**asked)

    def _page(self, view):
        from lxml import html
        return html.fromstring(view['html'])

    @staticmethod
    def _work_rows(doc):
        return [' '.join(row.text_content().split())
                for row in doc.xpath("//table[contains(@class, 'o_fwp_works')]//tr")]

    @freeze_time(NOW)
    def test_the_day_screen_is_the_report_as_it_would_print(self):
        today = self._a_day_of_two_jobs()
        view = self._view(self.asha, who='me')
        # the way around it: whose, which day, and the days beside it to step through
        self.assertEqual((view['who'], view['span'], view['day'], view['label']),
                         ('me', 'day', fields.Date.to_string(today), 'Today'))
        self.assertEqual(view['person'], {'id': self.asha.id, 'name': 'Fin Asha'})
        self.assertTrue([day for day in view['strip'] if day['picked'] and day['units'] == 5])
        self.assertFalse(view['several'], "one person's report has nothing to arrange")
        self.assertEqual(view['kpi'], {'works': 2, 'units': 5, 'steps': 3})
        # a piece of the screen, not a page of its own: no letterhead, nothing to run or fetch
        self.assertFalse(view['html'].lstrip().lower().startswith('<!doctype'))
        page = self._page(view)
        self.assertFalse(page.xpath('//script | //link | //iframe | //form | //img'))
        self.assertFalse(page.xpath('//@*[starts-with(name(), "on")]'))
        said = page.text_content()
        for words in ('Technician Work Report', 'Daily report', 'Fin Asha', 'Thu 10 Dec 2026',
                      'Thursday 10 December 2026', 'Fin Crown', 'Fin Hawley', 'Fin Ceramic, Fin Ortho',
                      'By work centre', 'Work details'):
            self.assertIn(words, said)
        # what is read is what would print: the same works, in the same words
        self.assertTrue(self._work_rows(page))
        self.assertEqual(self._work_rows(page), self._work_rows(self._html(self.asha, {}, who='me')))
        self.assertEqual(view['parts'], [{
            'id': 'fwp-0', 'label': 'Fin Asha', 'level': 'total', 'inner': False, 'units': 5, 'works': 2}])
        self.assertEqual(len(page.xpath("//div[@id='fwp-0']")), 1)
        # the figures alone: the same heading and tables, and no list of works
        short = self._view(self.asha, who='me', options={'detail': False})
        self.assertFalse(short['detail'])
        self.assertFalse(self._page(short).xpath("//table[contains(@class, 'o_fwp_works')]"))
        self.assertIn('By work centre', self._page(short).text_content())

    @freeze_time(NOW)
    def test_the_day_screen_lays_the_report_out_in_parts(self):
        self._two_departments()
        view = self._view(self.asha, who='all', options={'by': 'both'})
        self.assertTrue(view['several'])
        self.assertEqual(view['by'], 'both')
        self.assertEqual(
            [(part['label'], part['level'], part['inner']) for part in view['parts']],
            [('Totals', 'total', False),
             ('Fin Crowns Dept', 'department', False), ('Fin Asha', 'employee', True),
             ('Fin Wires Dept', 'department', False), ('Fin Ben', 'employee', True),
             ('No department', 'department', False), ('Fin Cara', 'employee', True)])
        page = self._page(view)
        # every part is on the screen under its name, once, in that order
        self.assertEqual(page.xpath("//div[contains(@class, 'o_fwr_part')]/@id"),
                         [part['id'] for part in view['parts']])
        figures = {part['label']: (part['units'], part['works']) for part in view['parts']}
        self.assertEqual(figures['Totals'], (9, 3))
        self.assertEqual((figures['Fin Asha'], figures['Fin Ben'], figures['Fin Cara']), ((5, 2), (3, 1), (4, 1)))
        # The screen chooses how much and how arranged. What only a file is asked -
        # the people ticked, no totals, lines to sign on - is not the browser's to send.
        own = self._view(self.asha, who='all', options={
            'by': 'employee', 'people': [self.ben.id], 'cover': False, 'sign': True, 'pages': True})
        self.assertEqual([part['label'] for part in own['parts']], ['Totals', 'Fin Asha', 'Fin Ben', 'Fin Cara'])
        self.assertFalse(self._page(own).xpath("//table[contains(@class, 'o_fwp_sign')]"))
        # an arrangement that is none is one report
        self.assertEqual(self._view(self.asha, who='all', options={'by': 'sideways'})['by'], 'together')

    @freeze_time(NOW)
    def test_a_row_of_the_report_on_the_screen_says_what_a_tap_reads(self):
        today = self._two_departments()
        page = self._page(self._view(self.asha, who='all'))
        # a technician: every cell of theirs, and the name is what the keyboard stops at
        who = {cell.get('data-fw-who') for cell in page.xpath("//td[@data-fw-who]")}
        self.assertEqual(who, {str(user.id) for user in (self.asha, self.ben, self.cara)})
        named = page.xpath("//td[@data-fw-who and @tabindex]")
        self.assertEqual(sorted(cell.text_content().strip() for cell in named),
                         ['Fin Asha', 'Fin Ben', 'Fin Cara'])
        # a category
        self.assertEqual({row.get('data-fw-categ') for row in page.xpath("//tr[@data-fw-categ]")},
                         {str(self.zirconia.id), str(self.wire.id)})
        # a work opens the last step it was given that day, which the reader may read
        steps = [int(row.get('data-fw-row')) for row in page.xpath("//tr[@data-fw-row]")]
        self.assertEqual(len(steps), 3)
        opened = self.Work.with_user(self.asha).browse(steps)
        self.assertEqual(set(opened.mapped('finished_on')), {today})
        crown = opened.filtered(lambda step: step.product_id == self.crown)
        self.assertEqual(crown.technician_id, self.ben, "the crown's last step of the day was Ben's")
        # a work centre and a department are read, not tapped
        self.assertFalse(page.xpath("//tr[@data-fw-day]"), "one day has no days to pick")
        # a week: each of its days
        week = self._page(self._view(self.asha, who='all', span='week'))
        self.assertEqual(week.xpath("//tr[@data-fw-day]/@data-fw-day"), [fields.Date.to_string(today)])
        # paper has nothing to tap
        paper = self._html(self.asha, {}, who='all', span='week')
        self.assertFalse(paper.xpath("//@*[starts-with(name(), 'data-fw')] | //@tabindex"))

    @freeze_time(NOW)
    def test_the_day_screen_is_read_with_the_readers_rights(self):
        self._two_departments()
        # a bench user reads the step at their own bench, as their list and their PDF do
        theirs = self._view(self.dev, who='all', options={'by': 'employee'})
        self.assertEqual([part['label'] for part in theirs['parts']], ['Totals', 'Fin Asha'])
        said = self._page(theirs).text_content()
        for hidden in ('Fin Ben', 'Fin Cara', 'Fin Hawley'):
            self.assertNotIn(hidden, said)
        self.assertEqual(theirs['parts'][0]['units'], 3)

    @freeze_time(NOW)
    def test_the_day_screen_keeps_the_category_and_the_words_typed(self):
        self._a_day_of_two_jobs()
        found = self._view(self.asha, who='me', query='  hawley ')
        self.assertEqual((found['query'], found['kpi']), ('hawley', {'works': 1, 'units': 2, 'steps': 1}))
        said = self._page(found).text_content()
        self.assertIn('Fin Hawley', said)
        self.assertNotIn('Fin Crown', said)
        only = self._view(self.asha, who='me', categ_id=self.zirconia.id)
        self.assertEqual((only['categ_id'], only['category']), (self.zirconia.id, 'Fin Zirconia'))
        self.assertEqual(only['kpi']['units'], 3)
        # the days beside it are the person's own days, whatever is left out of the report
        self.assertTrue([day for day in only['strip'] if day['picked'] and day['units'] == 5])

    @freeze_time(NOW)
    def test_a_long_list_on_the_screen_is_cut_and_says_so(self):
        from unittest.mock import patch
        self._two_departments()
        short = 'odoo.addons.lab_workcenter_scan.models.finished_work_export.SCREEN_WORKS'
        with patch(short, 2):
            view = self._view(self.asha, who='all')
        page = self._page(view)
        listed = page.xpath("//table[contains(@class, 'o_fwp_works')]//tr[@data-fw-row]")
        self.assertEqual(len(listed), 2)
        cut = ' '.join(page.xpath("//tr[contains(@class, 'o_fwp_cut')]")[0].text_content().split())
        self.assertIn('The first 2 are listed here, and 1 more are in the total.', cut)
        # the figures are of all of them: only the list is short
        total = ' '.join(page.xpath("//table[contains(@class, 'o_fwp_works')]//tr[contains(@class, 'o_fwp_tot')]")[0]
                         .text_content().split())
        self.assertEqual(total, 'Total 9 3 works')
        self.assertEqual(view['kpi'], {'works': 3, 'units': 9, 'steps': 5})
        # in parts, the first takes what it needs and the next what is left
        with patch(short, 2):
            parts = self._page(self._view(self.asha, who='all', options={'by': 'employee'}))
        rows = {part.get('id'): len(part.xpath(".//tr[@data-fw-row]"))
                for part in parts.xpath("//div[contains(@class, 'o_fwr_part')]")}
        self.assertEqual(rows, {'fwp-0': 0, 'fwp-1': 2, 'fwp-2': 0, 'fwp-3': 0})
        self.assertEqual(len(parts.xpath("//div[contains(@class, 'o_fwp_cut')]")), 2,
                         "Ben's and Cara's works are said to be there, and how to read them")
        # nothing is cut on paper
        with patch(short, 2):
            paper = self._html(self.asha, {}, who='all')
        self.assertFalse(paper.xpath("//*[contains(@class, 'o_fwp_cut')]"))
        self.assertEqual(len(self._work_rows(paper)), len(self._work_rows(self._html(self.asha, {}, who='all'))))

    @freeze_time(NOW)
    def test_a_leads_team_is_named_on_the_screen_with_nothing_finished(self):
        """(client, 2026-12-17: "Everyone of the team is not showing in the login technician lead")"""
        self._a_day_of_two_jobs()        # Asha leads the bench; Cara, posted there, finished nothing
        page = self._page(self._view(self.asha, who='all'))
        people = {cell.text_content().strip(): cell.get('data-fw-who')
                  for cell in page.xpath("//td[@data-fw-who and @tabindex]")}
        self.assertEqual(people, {'Fin Asha': str(self.asha.id), 'Fin Ben': str(self.ben.id),
                                  'Fin Cara': str(self.cara.id)})
        # ...on the screen, where she is looked for; a file lists who has work
        self.assertNotIn('Fin Cara', self._html(self.asha, {}, who='all').text_content())

    @freeze_time(NOW)
    def test_the_days_target_on_the_report_says_how_far_it_is(self):
        today = self._today()
        self._step(self.crown, self.ceramic, bench_user_id=self.asha.id,
                   accepted_at=self._at(today, hour=5), handed_over_at=self._at(today))
        self.env['lab.work.target'].create({'date': today, 'user_id': self.asha.id, 'target': 4})
        page = self._page(self._view(self.asha, who='me'))
        said = ' '.join(page.text_content().split())
        self.assertIn('Day target 1 of 4 jobs · 25%', said)
        self.assertEqual(page.xpath("//div[contains(@class, 'o_fwp_meter')]/div/@style"), ['width: 25%;'])

    def test_the_report_on_the_screen_is_the_printers_templates(self):
        """One dress for paper and screen: the screen's piece calls the parts the PDF
        prints, and the tables wear the ruled grey-blue headings the client asked back
        (2027-01-01: "red header background is not good. The previous style of table
        ... was good")."""
        arch = self.env.ref('lab_workcenter_scan.report_finished_works_board').arch_db
        self.assertIn('lab_workcenter_scan.report_finished_works_part', arch)
        self.assertIn('lab_workcenter_scan.report_finished_works_style', arch)
        style = self.env.ref('lab_workcenter_scan.report_finished_works_style').arch_db
        heading = style.split('.o_fwp th {')[1].split('}')[0]
        self.assertIn('background-color: #e3ecee', heading)
        self.assertIn('border: 1px solid #b9c6cb', heading)
        self.assertNotIn('#fdeced', style)
