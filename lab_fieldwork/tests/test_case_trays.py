# -*- coding: utf-8 -*-
"""Aligner trays, counted by the executive on the case.

The slip counts the upper and lower trays; the order it becomes carries the
counts and prices itself at the product's price per tray. (client, 2026-12-30:
"do the same in executives case creation also". The rates and counts here are
made up for the tests.)"""
from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCaseTrays(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.tax_calculation_rounding_method = 'round_per_line'
        G = cls.env.ref
        groups = [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id]
        cls.exec_user = cls.env['res.users'].create({
            'name': 'Tray Exec', 'login': 'tray_exec', 'group_ids': [(6, 0, groups)]})
        route = cls.env['crm.team'].create({'name': 'Tray Route', 'user_id': cls.exec_user.id})
        cls.clinic = cls.env['res.partner'].create({
            'name': 'Tray Case Clinic', 'is_clinic': True, 'team_id': route.id})
        tax = cls.env['account.tax'].create({
            'name': 'Tray case 5%', 'amount': 5.0, 'amount_type': 'percent',
            'type_tax_use': 'sale'})
        Product = cls.env['product.product']
        cls.aligner = Product.create({
            'name': 'ZZ Case Aligners', 'sale_ok': True, 'list_price': 0.0,
            'taxes_id': [(6, 0, tax.ids)],
            'tray_priced': True, 'tray_price': 1000.0, 'tray_price_included': True})
        cls.crown = Product.create({
            'name': 'ZZ Tray Crown', 'sale_ok': True, 'list_price': 1000.0,
            'taxes_id': [(6, 0, tax.ids)]})
        cls.Case = cls.env['lab.case'].with_user(cls.exec_user)

    def _case(self, *lines):
        return self.Case.create({
            'received_via': 'courier', 'partner_id': self.clinic.id, 'patient': 'Tray Patient',
            'line_ids': [(0, 0, line) for line in lines]})

    def test_the_card_knows_work_priced_by_the_tray(self):
        case = self._case({'product_id': self.aligner.id, 'ul': 'ul'},
                          {'product_id': self.crown.id, 'ul': 'upper'})
        aligner, crown = case.line_ids
        self.assertTrue(aligner.tray_priced)
        self.assertEqual(aligner.tray_rate, 1000.0)
        self.assertTrue(aligner.tray_price_included)
        self.assertFalse(crown.tray_priced)

    def test_the_trays_go_to_the_order_and_price_it(self):
        case = self._case({'product_id': self.aligner.id, 'ul': 'ul',
                           'tray_upper': 14, 'tray_lower': 12})
        case.action_submit()
        line = case.sudo().sale_order_id.order_line.filtered(
            lambda l: l.product_id == self.aligner)
        self.assertEqual((line.tray_upper, line.tray_lower, line.tray_count), (14, 12, 26))
        self.assertEqual(line.product_uom_qty, 1.0)
        self.assertEqual(line.tray_price, 1000.0)
        self.assertAlmostEqual(line.price_total, 26000.00, 2)

    def test_a_case_without_a_count_is_an_order_without_one(self):
        """The doctor has not said yet: the office counts them on the order."""
        case = self._case({'product_id': self.aligner.id, 'ul': 'ul'})
        case.action_submit()
        line = case.sudo().sale_order_id.order_line.filtered(
            lambda l: l.product_id == self.aligner)
        self.assertEqual((line.tray_count, line.price_unit), (0, 0.0))

    def test_other_work_carries_no_trays(self):
        case = self._case({'product_id': self.crown.id, 'ul': 'upper',
                           'tray_upper': 5, 'tray_lower': 5})
        self.assertNotIn('tray_upper', case.line_ids._line_values())
        case.action_submit()
        line = case.sudo().sale_order_id.order_line.filtered(
            lambda l: l.product_id == self.crown)
        self.assertEqual((line.tray_count, line.price_unit), (0, 1000.0))

    def test_a_corrected_count_reprices_the_same_order_line(self):
        case = self._case({'product_id': self.aligner.id, 'ul': 'ul',
                           'tray_upper': 10, 'tray_lower': 10})
        case.action_submit()
        order = case.sudo().sale_order_id
        line = case.line_ids.sudo().sale_line_id
        self.assertAlmostEqual(line.price_total, 20000.00, 2)
        case.action_reset_to_draft()
        case.write({'line_ids': [(1, case.line_ids.id, {'tray_lower': 14})]})
        case.action_submit()
        self.assertEqual(case.line_ids.sudo().sale_line_id, line, "the same line, corrected")
        self.assertEqual((line.tray_upper, line.tray_lower), (10, 14))
        self.assertAlmostEqual(line.price_total, 24000.00, 2)
        self.assertIn('Lower Trays', ' '.join(order.message_ids.mapped('body')))

    def test_a_rate_the_office_agreed_survives_a_correction_of_something_else(self):
        case = self._case({'product_id': self.aligner.id, 'ul': 'ul',
                           'tray_upper': 10, 'tray_lower': 10})
        case.action_submit()
        line = case.line_ids.sudo().sale_line_id
        line.tray_price = 850.0
        self.assertAlmostEqual(line.price_total, 17000.00, 2)
        case.action_reset_to_draft()
        case.write({'patient': 'Tray Patient Corrected'})
        case.action_submit()
        self.assertEqual(line.tray_price, 850.0)
        self.assertAlmostEqual(line.price_total, 17000.00, 2)

    def test_no_negative_trays(self):
        with self.assertRaises(ValidationError):
            self._case({'product_id': self.aligner.id, 'ul': 'ul', 'tray_upper': -2})

    def test_the_case_form_loads_the_tray_fields(self):
        arch = etree.fromstring(self.env['lab.case'].get_view(
            self.env.ref('lab_fieldwork.view_case_form').id, 'form')['arch'])
        for name in ('tray_priced', 'tray_rate', 'tray_price_included', 'tray_upper', 'tray_lower'):
            self.assertTrue(
                arch.xpath("//field[@name='line_ids']/list/field[@name='%s']" % name), name)
