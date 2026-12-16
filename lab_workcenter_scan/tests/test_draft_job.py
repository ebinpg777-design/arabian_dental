# -*- coding: utf-8 -*-
"""A job whose bill of materials is steps alone.

Core leaves such a job DRAFT when an order makes it, and rebuilds a draft job's
steps whenever the job is written to. Starting a step writes the job, so a lead
scanning one at its second bench for a team was told "Record does not exist or
has been deleted" - the step had been swapped for a copy under the scan.
(client, 2026-12-16, a photo of the Scooping bench)
"""
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDraftJob(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = [(6, 0, [cls.env.ref('base.group_user').id,
                          cls.env.ref('mrp.group_mrp_user').id,
                          cls.env.ref('lab_workcenter_scan.group_workcenter_bound').id])]

        def user(name, login):
            return cls.env['res.users'].create({'name': name, 'login': login, 'group_ids': groups})

        cls.lead = user('Draft Lead', 'draft_lead')
        cls.nisha = user('Draft Nisha', 'draft_nisha')
        cls.rashi = user('Draft Rashi', 'draft_rashi')
        cls.elsewhere = user('Draft Else', 'draft_else')
        people = (cls.lead | cls.nisha | cls.rashi).ids
        Bench = cls.env['mrp.workcenter']
        cls.cutting = Bench.create({'name': 'Draft Cutting', 'scan_confirm': False,
                                    'users': [(6, 0, people)], 'head_user_ids': [(6, 0, cls.lead.ids)]})
        cls.scooping = Bench.create({'name': 'Draft Scooping', 'scan_confirm': False,
                                     'users': [(6, 0, people)], 'head_user_ids': [(6, 0, cls.lead.ids)]})
        # a bench the lead may not read: the job's steps there are what the
        # scan's lookup used to carry along
        cls.scanning = Bench.create({'name': 'Draft Scanning', 'users': [(6, 0, cls.elsewhere.ids)]})
        cls.product = cls.env['product.product'].create({'name': 'Draft Crown', 'type': 'consu'})
        cls.bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.product.product_tmpl_id.id,
            'product_qty': 1.0,
            'operation_ids': [
                (0, 0, {'name': 'Cutting', 'workcenter_id': cls.cutting.id, 'sequence': 10}),
                (0, 0, {'name': 'Scooping', 'workcenter_id': cls.scooping.id, 'sequence': 20}),
                (0, 0, {'name': 'Scanning', 'workcenter_id': cls.scanning.id, 'sequence': 30}),
            ],
        })

    def _draft_job(self):
        job = self.env['mrp.production'].create({
            'product_id': self.product.id, 'bom_id': self.bom.id, 'product_qty': 1.0})
        self.assertEqual(job.state, 'draft')
        self.assertEqual(len(job.workorder_ids), 3, "the steps come from the bill of materials")
        self.assertFalse(job.move_raw_ids, "and nothing else does")
        return job

    def test_a_draft_job_is_scanned_at_its_second_bench_for_a_team(self):
        job = self._draft_job()
        step = job.workorder_ids.filtered(lambda w: w.workcenter_id == self.scooping)
        team = (self.nisha | self.rashi).ids
        answer = self.env['lab.station'].with_user(self.lead).scan(
            job.name, self.scooping.id, team=team)
        self.assertEqual(answer['action'], 'accepted')
        self.assertTrue(step.exists(), "the step scanned is the step taken on")
        self.assertEqual((step.bench_user_id, step.bench_helper_ids), (self.nisha, self.rashi))
        self.assertTrue(step.accepted_at)
        self.assertNotEqual(job.state, 'draft', "a job a bench has started is confirmed")
        self.assertEqual(len(job.workorder_ids), 3, "and nothing was rebuilt under it")

    def test_a_draft_job_is_confirmed_when_its_first_step_starts(self):
        job = self._draft_job()
        first = job.workorder_ids.filtered(lambda w: w.workcenter_id == self.cutting)
        first.with_user(self.lead).action_station_accept()
        self.assertTrue(first.exists())
        self.assertIn(job.state, ('confirmed', 'progress'))
        self.assertTrue(all(m.state != 'draft' for m in job.move_finished_ids),
                        "confirmed, not merely marked as started")

    def test_an_order_confirms_a_job_that_is_only_steps(self):
        job = self._draft_job()
        Rule = self.env['stock.rule']
        self.assertTrue(job.picking_type_id.auto_confirm_production)
        self.assertTrue(Rule._should_auto_confirm_procurement_mo(job))
        job.picking_type_id.auto_confirm_production = False
        self.assertFalse(Rule._should_auto_confirm_procurement_mo(job),
                         "an operation type set not to confirm is still obeyed")
