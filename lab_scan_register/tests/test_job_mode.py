# -*- coding: utf-8 -*-
"""Where the scan is the order: one order at Confirm, under one number.

(client, 2026-12-17: "No need separate sequence for scan register. SO and scan register
number will be same ... Multiple SOs will not be created from scan register.")
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import ScanCase


@tagged('post_install', '-at_install')
class TestJobMode(ScanCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.lab_scan_mode = 'job'
        # the order's own confirmation is the lab's business; these tests are about the link
        cls.env.company.lab_scan_confirm_order = False

    def _one(self, **vals):
        return self._register(patients=(('Tanvi', 'upper crown'), ('Tanvi', 'lower crown')), **vals)

    def test_a_new_register_takes_no_number_of_its_own(self):
        before = self.env['ir.sequence'].search([('code', '=', 'lab.scan')]).number_next_actual
        scan = self._one()
        self.assertEqual(scan.name, 'New scan')
        self.assertEqual(self.env['ir.sequence'].search([('code', '=', 'lab.scan')]).number_next_actual, before)

    def test_confirm_makes_the_one_order_and_takes_its_number(self):
        scan = self._one()
        scan.action_confirm()
        order = scan.sale_order_id
        self.assertTrue(order)
        self.assertEqual(scan.name, order.name, "one number for the case")
        self.assertEqual(scan.state, 'confirmed')
        self.assertEqual(order.scan_id, scan)
        self.assertEqual(order.patient, 'Tanvi')
        self.assertEqual(len(order.order_line), 2, "the register's lines are the order's lines")
        self.assertEqual(scan.line_ids.sale_order_id, order)
        self.assertEqual(scan.order_count, 1)
        if 'ul' in order.order_line._fields:
            # the register read each line's arch off its description
            self.assertEqual(set(order.order_line.mapped('ul')), {'upper', 'lower'})

    def test_never_a_second_order(self):
        scan = self._one()
        scan.action_confirm()
        first = scan.sale_order_id
        scan.action_create_orders()
        scan.action_job_make_order()
        self.assertEqual(scan.sale_order_id, first)
        self.assertEqual(self.env['sale.order'].search_count([('scan_id', '=', scan.id)]), 1)

    def test_what_the_order_needs_is_asked_at_confirm(self):
        no_clinic = self._one(partner_id=False)
        with self.assertRaises(UserError):
            no_clinic.action_confirm()
        self.assertEqual(no_clinic.state, 'draft')
        no_product = self._register(patients=(('Tanvi', 'crown'),), product=False)
        with self.assertRaises(UserError):
            no_product.action_confirm()
        two = self._register(patients=(('Tanvi', 'crown'), ('Aarav', 'crown')))
        with self.assertRaises(UserError):
            two.action_confirm()
        self.assertFalse((no_clinic | no_product | two).sale_order_id)

    def test_the_registers_own_plates_are_not_used(self):
        scan = self._one()
        scan.action_confirm()
        with self.assertRaises(UserError):
            scan.action_send_to_print()

    def test_a_file_arriving_later_reaches_the_order(self):
        scan = self._one()
        scan.action_confirm()
        order = scan.sale_order_id
        scan.attachment_ids = [(4, self._file(scan=scan).id)]
        self.assertTrue(self.env['ir.attachment'].search_count(
            [('res_model', '=', 'sale.order'), ('res_id', '=', order.id)]))

    def test_an_existing_order_becomes_the_registers_order(self):
        scan = self._one()
        order = self.env['sale.order'].create({
            'partner_id': self.clinic.id, 'patient': 'Tanvi',
            'order_line': [(0, 0, {'product_id': self.hawley.id, 'product_uom_qty': 1})]})
        scan._link_orders([(scan.line_ids[0], order)])
        self.assertEqual(scan.sale_order_id, order)
        self.assertEqual(scan.name, order.name)
        self.assertEqual(scan.state, 'confirmed')
        self.assertEqual(scan.line_ids.sale_order_id, order, "every line of the register goes to it")

    def test_cancelling_the_order_cancels_the_case(self):
        scan = self._one()
        scan.action_confirm()
        scan.sale_order_id._action_cancel()
        self.assertEqual(scan.state, 'cancel')

    def test_the_other_way_is_untouched(self):
        self.env.company.lab_scan_mode = 'separate'
        scan = self._register(patients=(('Tanvi', 'upper'), ('Aarav', 'lower')))
        self.assertTrue(scan.name.startswith('SCN/'))
        scan.action_confirm()
        self.assertFalse(scan.sale_order_id)
        self.assertFalse(scan.line_ids.sale_order_id)
