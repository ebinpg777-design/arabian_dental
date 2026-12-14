# -*- coding: utf-8 -*-
"""Finished Works: each technician's finished steps, by product category.

(client, 2026-12-14: "technicians can able to see the list of finished works of
each technicians. also able to categorise it based on the category of product")
"""
from datetime import datetime

from odoo.tests import TransactionCase, tagged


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
