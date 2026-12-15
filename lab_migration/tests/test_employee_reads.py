# -*- coding: utf-8 -*-
"""The migration's source id must not stop people reading employees (2026-12-15)."""
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestEmployeeReads(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        cls.plain = cls.env['res.users'].create({
            'name': 'MIG Plain', 'login': 'mig_plain',
            'group_ids': [(6, 0, [G('base.group_user').id])]})
        cls.officer = cls.env['res.users'].create({
            'name': 'MIG Officer', 'login': 'mig_officer',
            'group_ids': [(6, 0, [G('base.group_user').id, G('hr.group_hr_user').id])]})
        cls.employee = cls.env['hr.employee'].create({
            'name': 'MIG Plain', 'user_id': cls.plain.id, 'x_src_id': 987001})

    def test_a_person_without_hr_rights_reads_an_employee(self):
        """It failed on the first field touched: every stored field with no group
        is fetched together, and the source id is not on the public profile."""
        self.env.invalidate_all()
        mine = self.employee.with_user(self.plain)
        self.assertEqual(mine.name, 'MIG Plain')
        self.assertTrue(mine.resource_calendar_id is not None)
        self.assertEqual(self.plain.with_user(self.plain).employee_id, self.employee)

    def test_the_source_id_is_for_hr(self):
        self.env.invalidate_all()
        self.assertEqual(self.employee.with_user(self.officer).x_src_id, 987001)
        self.assertEqual(self.employee.x_src_id, 987001, "and for the migration itself")
        with self.assertRaises(AccessError):
            self.employee.with_user(self.plain).read(['x_src_id'])
        found = self.env['hr.employee'].search([('x_src_id', '=', 987001)])
        self.assertEqual(found, self.employee, "a re-sync still finds its record")
