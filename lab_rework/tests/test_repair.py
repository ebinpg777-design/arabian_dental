# -*- coding: utf-8 -*-
"""A repair: an ordinary, charged order whose acrylic jobs are mended before they are
trimmed (models/mrp_production.py).

(client, 2026-12-01: "Add an additional type in sale order that Repair. It can be
added in SO form and case entry by executives. No separate sequence needed. For
acrylic products if the SO is Repair then add two additional operations Acrylic/Tooth
Repair and Acrylic/Repair additionally in the MOs" - before Acrylic/Trimming,
charged normally.)
"""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestRepair(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        groups = [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id]
        cls.exec_user = cls.env['res.users'].create({
            'name': 'Repair Exec', 'login': 'repair_exec', 'group_ids': [(6, 0, groups)]})
        route = cls.env['crm.team'].create({'name': 'Repair Route', 'user_id': cls.exec_user.id})
        cls.clinic = cls.env['res.partner'].create({
            'name': 'Repair Clinic', 'is_clinic': True, 'team_id': route.id})
        cls.crown = cls.env['product.product'].create(
            {'name': 'ZZ Repair Crown', 'sale_ok': True, 'list_price': 1000})
        cls.reason = cls.env['lab.rework.reason'].search([], limit=1)
        cls.Case = cls.env['lab.case'].with_user(cls.exec_user)
        cls.rpd = cls.env.ref('lab_masters.bom_rpd')
        cls.denture = cls.rpd.product_tmpl_id.product_variant_id
        cls.denture.sale_ok = True
        cls.tooth = cls.env.ref('lab_masters.wc_acr_tooth_repair')
        cls.repair = cls.env.ref('lab_masters.wc_acr_repair')
        cls.trimming = cls.env.ref('lab_masters.wc_acr_trimming')

    def _case(self, **vals):
        return self.Case.create(dict({
            'received_via': 'courier', 'partner_id': self.clinic.id, 'patient': 'Repair Patient',
            'line_ids': [(0, 0, {'product_id': self.crown.id, 'ul': 'upper', 'quantity': 1})],
        }, **vals))

    def _order(self, case):
        case.action_submit()
        return case.sudo().sale_order_id

    def _job(self, order, product=None, bom=None):
        line = order.order_line[:1]
        bom = bom or self.rpd
        job = self.env['mrp.production'].create({
            'product_id': (product or self.denture).id, 'bom_id': bom.id, 'product_qty': 1,
            'sale_line_id': line.id})
        job.action_confirm()
        return job

    def _denture_order(self, kind='repair', ul='upper'):
        return self._order(self._case(case_kind=kind, line_ids=[
            (0, 0, {'product_id': self.denture.id, 'ul': ul, 'quantity': 1})]))

    def _names(self, steps):
        # not mapped(): it drops a bench that comes twice
        return [w.workcenter_id.name for w in steps.sorted(lambda w: (w.sequence, w.id))]

    def test_the_two_repair_benches(self):
        self.assertEqual((self.tooth.name, self.repair.name),
                         ('Acrylic/Tooth Repaire', 'Acrylic/Repaire'))
        self.assertEqual((self.tooth | self.repair).department_id, self.trimming.department_id)

    def test_a_repair_case_makes_an_ordinary_charged_order(self):
        order = self._order(self._case(case_kind='repair'))
        self.assertTrue(order.is_repair)
        self.assertFalse(order.is_rework or order.is_trial)
        self.assertFalse(order.name.startswith(('RE', 'TR')), "the ordinary numbers")
        self.assertEqual(order.order_line.price_unit, 1000, "a repair is charged")
        self.assertFalse(order.repeat_patient_note, "a repair IS the same patient again")

    def test_an_order_is_one_kind(self):
        order = self._order(self._case(case_kind='repair'))
        with self.assertRaises(ValidationError):
            order.sudo().write({'is_rework': True, 'rework_reason_id': self.reason.id})

    def test_an_acrylic_job_of_a_repair_is_mended_before_its_trimming(self):
        job = self._job(self._denture_order())
        names = self._names(job.workorder_ids)
        at = names.index('Acrylic/Trimming')
        self.assertEqual(names[at - 3:at + 1],
                         ['Flasking', 'Acrylic/Tooth Repaire', 'Acrylic/Repaire', 'Acrylic/Trimming'])
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier,
                             "%s waits for %s" % (later.name, earlier.name))
        self.assertFalse(job._lab_add_repair_steps(), "only once")
        self.assertEqual(len(job.workorder_ids), len(names))

    def test_each_arch_is_mended(self):
        job = self._job(self._denture_order(ul='ul'))
        for arch in ('upper', 'lower'):
            chain = job.workorder_ids.filtered(lambda w: w.arch == arch)
            names = self._names(chain)
            at = names.index('Acrylic/Trimming')
            self.assertEqual(names[at - 2:at], ['Acrylic/Tooth Repaire', 'Acrylic/Repaire'], arch)
            self.assertEqual(names.count('Acrylic/Repaire'), 1, arch)

    def test_new_work_and_other_products_are_not(self):
        job = self._job(self._denture_order(kind='new'))
        self.assertNotIn('Acrylic/Repaire', self._names(job.workorder_ids))
        crown = self.env.ref('lab_masters.bom_metal_ceramic')
        order = self._order(self._case(case_kind='repair'))
        job = self._job(order, crown.product_tmpl_id.product_variant_id, crown)
        self.assertNotIn('Acrylic/Repaire', self._names(job.workorder_ids), "no acrylic, no repair")

    def test_marked_repair_afterwards_and_unmarked_again(self):
        order = self._denture_order(kind='new')
        job = self._job(order)
        order.sudo().is_repair = True
        self.assertIn('Acrylic/Repaire', self._names(job.workorder_ids))
        order.sudo().is_repair = False
        self.assertNotIn('Acrylic/Repaire', self._names(job.workorder_ids))
        self.assertNotIn('Acrylic/Tooth Repaire', self._names(job.workorder_ids))
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier)
