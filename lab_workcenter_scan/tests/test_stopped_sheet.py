# -*- coding: utf-8 -*-
"""A job sheet whose job was cancelled or finished, and numbers typed loosely.

(client, 2026-12-17: "Unable to scan these works in workstations ... Should not happen
in future")
"""
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestStoppedSheet(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tech = cls.env['res.users'].create({
            'name': 'SSh Tech', 'login': 'ssh_tech', 'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id, cls.env.ref('mrp.group_mrp_user').id,
                cls.env.ref('lab_workcenter_scan.group_workcenter_bound').id])]})
        Bench = cls.env['mrp.workcenter']
        cls.bench = Bench.create({'name': 'SSh Opaque', 'scan_confirm': False, 'users': [(6, 0, cls.tech.ids)]})
        cls.other = Bench.create({'name': 'SSh Acrylic'})
        cls.crown, cls.denture = (cls.env['product.product'].create({'name': n, 'type': 'consu'})
                                  for n in ('SSh Crown', 'SSh Denture'))
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.env['res.partner'].create({'name': 'SSh Clinic'}).id,
            'order_line': [(0, 0, {'product_id': cls.denture.id, 'product_uom_qty': 1})]})
        cls.Station = cls.env['lab.station'].with_user(cls.tech)

    def _job(self, product, bench, name=False, on_order=True):
        job = self.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 1, 'origin': self.order.name,
            'sale_line_id': self.order.order_line.id if on_order else False})
        if name:
            job.name = name
        self.env['mrp.workorder'].create({'name': bench.name, 'production_id': job.id, 'workcenter_id': bench.id})
        job.action_confirm()
        return job

    def _refusal(self, code):
        with self.assertRaises(UserError) as caught:
            self.Station.scan(code, self.bench.id)
        return str(caught.exception)

    def test_a_job_taken_off_its_order_says_so_and_names_the_others(self):
        gone = self._job(self.crown, self.bench, on_order=False)
        gone.action_cancel()
        self.assertFalse(gone.sale_id)
        alone = self._refusal(gone.name)
        self.assertIn('taken off order %s' % self.order.name, alone)
        self.assertIn('ask the office', alone)
        live = self._job(self.denture, self.other)
        said = self._refusal(gone.name)
        self.assertIn(live.name, said)
        self.assertIn('SSh Acrylic', said, "where the other one stands")

    def test_the_old_sheet_works_for_the_job_that_took_its_place(self):
        gone = self._job(self.crown, self.bench, on_order=False)
        gone.action_cancel()
        new = self._job(self.crown, self.bench)
        self.Station.scan(gone.name, self.bench.id)
        self.assertTrue(new.workorder_ids.accepted_at)

    def test_two_pieces_are_never_guessed_at(self):
        first, second = (self._job(self.crown, self.bench, on_order=False) for _i in range(2))
        (first | second).action_cancel()
        new = self._job(self.crown, self.bench)
        self.assertIn(new.name, self._refusal(first.name))
        self.assertFalse(new.workorder_ids.accepted_at)

    def test_a_cancelled_order_is_named(self):
        job = self._job(self.denture, self.bench)
        job.action_cancel()
        self.order._action_cancel()
        self.assertIn('%s was cancelled' % self.order.name, self._refusal(job.name))

    def test_what_the_floor_types_is_understood(self):
        job = self._job(self.crown, self.bench, name='MO0987654')
        for typed in ('MO987654', 'mo 0987654', 'SMO0987654', 'MO0987654]', '987654'):
            with self.subTest(typed=typed):
                self.assertEqual(self.Station._workorder_from_code(typed, self.bench).production_id, job)
        for wrong in ('MO98765', 'WC-987654', 'RE987654', 'S987654', '%', '0'):
            with self.subTest(wrong=wrong), self.assertRaises(UserError):
                self.Station._workorder_from_code(wrong, self.bench)

    def test_an_order_with_no_item_says_so(self):
        self.order.order_line.unlink()
        self.assertIn('has no item', self._refusal(self.order.name))
