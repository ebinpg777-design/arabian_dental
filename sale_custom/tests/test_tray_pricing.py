# -*- coding: utf-8 -*-
"""Aligners priced by the tray.

One line of quantity 1; what it bills is the upper and lower trays times a
price per tray that already includes the tax. The counts used to be a note and
the unit price a sum on a calculator - the tests hold the line to the paisa.
(The rates and counts here are made up for the tests.)
"""
from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestTrayPricing(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.tax_calculation_rounding_method = 'round_per_line'
        Tax = cls.env['account.tax']
        halves = Tax.create([
            {'name': 'Tray half A 2.5%', 'amount': 2.5, 'amount_type': 'percent',
             'type_tax_use': 'none'},
            {'name': 'Tray half B 2.5%', 'amount': 2.5, 'amount_type': 'percent',
             'type_tax_use': 'none'},
        ])
        # the way the lab's 5% is built: two halves, each rounded on the line
        cls.split = Tax.create({
            'name': 'Tray 5% in two halves', 'amount_type': 'group',
            'type_tax_use': 'sale', 'children_tax_ids': [(6, 0, halves.ids)]})
        cls.single = Tax.create({
            'name': 'Tray 5% in one', 'amount': 5.0, 'amount_type': 'percent',
            'type_tax_use': 'sale'})
        cls.clinic = cls.env['res.partner'].create({'name': 'Tray Clinic'})
        cls.other_clinic = cls.env['res.partner'].create({'name': 'Other Tray Clinic'})
        cls.aligner = cls.env['product.product'].create({
            'name': 'Test Aligners', 'type': 'consu', 'list_price': 0.0,
            'taxes_id': [(6, 0, cls.split.ids)],
            'tray_priced': True, 'tray_price': 1000.0, 'tray_price_included': True})
        cls.crown = cls.env['product.product'].create({
            'name': 'Test Crown', 'type': 'consu', 'list_price': 450.0,
            'taxes_id': [(6, 0, cls.split.ids)]})

    def _order(self, product=None, partner=None, **vals):
        product = product or self.aligner
        return self.env['sale.order'].create({
            'partner_id': (partner or self.clinic).id,
            'order_line': [(0, 0, dict(vals, product_id=product.id))]})

    def _line(self, **vals):
        return self._order(**vals).order_line

    # ------------------------------------------------------------ the sum
    def test_the_line_bills_trays_times_the_rate(self):
        line = self._line(tray_upper=14, tray_lower=12)
        self.assertEqual(line.tray_count, 26)
        self.assertEqual(line.tray_price, 1000.0, "the product's rate, kept on the line")
        self.assertEqual(line.product_uom_qty, 1.0, "one case is one line of one")
        self.assertAlmostEqual(line.price_total, 26000.00, 2)
        self.assertAlmostEqual(line.price_unit, 24761.90, 2)
        self.assertEqual(line.tray_amount, 26000.00)
        self.assertFalse(line.tray_off)

    def test_every_count_to_the_paisa(self):
        """Worked back by hand, the total used to land a paisa or two off. Every
        count, both ways of charging the 5%, bills the round amount - but for the
        few amounts no unit price can bill, which come out one paisa under."""
        no_price_bills = {self.split: {11, 32, 53}, self.single: {16, 37, 58}}
        for tax, under in no_price_bills.items():
            self.aligner.taxes_id = [(6, 0, tax.ids)]
            order = self.env['sale.order'].create({
                'partner_id': self.clinic.id,
                'order_line': [(0, 0, {'product_id': self.aligner.id, 'tray_upper': n})
                               for n in range(1, 61)]})
            for line in order.order_line:
                expected = 1000.0 * line.tray_upper - (0.01 if line.tray_upper in under else 0)
                self.assertAlmostEqual(
                    line.price_total, expected, 2,
                    "%s trays under %s" % (line.tray_upper, tax.name))
                self.assertFalse(line.tray_off)

    def test_a_rate_of_its_own(self):
        line = self._line(tray_upper=12, tray_lower=10, tray_price=700.0)
        self.assertAlmostEqual(line.price_total, 15400.00, 2)
        line.tray_price = 1200.0
        self.assertAlmostEqual(line.price_total, 26400.00, 2)

    def test_an_amount_no_price_can_bill_is_a_paisa_off_and_not_flagged(self):
        """11 trays at 1,000 with the two halves: no unit price bills 11,000.00.
        The nearest is taken, and it is not called a hand-typed price."""
        line = self._line(tray_upper=11)
        self.assertAlmostEqual(line.price_total, 10999.99, 2,
                               "a paisa under, never a paisa over")
        self.assertFalse(line.tray_off)
        self.assertEqual(line.tray_gap, 0.0)

    def test_an_agreed_total_is_a_rate(self):
        """20,000 for 24 trays: the pad writes it as 833.333333 a tray."""
        line = self._line(tray_upper=12, tray_lower=12, tray_price=round(20000 / 24, 6))
        self.assertEqual(line.tray_amount, 20000.00)
        self.assertAlmostEqual(line.price_total, 20000.00, 2)

    def test_the_quantity_does_not_multiply_the_trays(self):
        line = self._line(tray_upper=10, tray_lower=10, product_uom_qty=2)
        self.assertAlmostEqual(line.price_total, 20000.00, 2,
                               "the trays are the line's, whatever its quantity")

    def test_tax_on_top(self):
        self.aligner.tray_price_included = False
        line = self._line(tray_upper=10, tray_lower=5)
        self.assertEqual(line.price_unit, 15000.00)
        self.assertAlmostEqual(line.price_subtotal, 15000.00, 2)
        self.assertAlmostEqual(line.price_total, 15750.00, 2)

    def test_an_order_shown_tax_included(self):
        """Odoo 20 lets an order show its prices with the tax in: the unit price
        is then the tray amount itself."""
        order = self._order(tray_upper=14, tray_lower=12)
        if 'document_tax_mode' not in order._fields:
            self.skipTest("this Odoo has no tax-included order mode")
        order.document_tax_mode = 'tax_included'
        line = order.order_line
        line.tray_lower = 13
        self.assertAlmostEqual(line.price_total, 27000.00, 2)
        self.assertAlmostEqual(line.price_unit, 27000.00, 2)

    def test_no_tax_on_the_line(self):
        self.aligner.taxes_id = [(5, 0, 0)]
        line = self._line(tray_upper=3)
        self.assertEqual(line.price_unit, 3000.00)

    # ------------------------------------------------------------ changing it
    def test_changing_the_trays_reprices(self):
        line = self._line(tray_upper=10)
        self.assertAlmostEqual(line.price_total, 10000.00, 2)
        line.write({'tray_upper': 14, 'tray_lower': 11})
        self.assertAlmostEqual(line.price_total, 25000.00, 2)

    def test_taking_the_trays_off_gives_the_line_back_to_the_product(self):
        line = self._line(tray_upper=10)
        line.write({'tray_upper': 0})
        self.assertEqual(line.tray_count, 0)
        self.assertEqual(line.price_unit, 0.0, "the product's own price again")
        self.assertEqual(line.tray_amount, 0.0)

    def test_a_price_typed_by_hand_is_said_and_can_be_put_back(self):
        line = self._line(tray_upper=14, tray_lower=12)
        line.price_unit = 24761.88          # two paise short, as a calculator leaves it
        self.assertTrue(line.tray_off)
        self.assertAlmostEqual(line.tray_gap, -0.02, 2)
        self.assertAlmostEqual(line.tray_unit_price, 24761.90, 2)
        line.action_tray_reprice()
        self.assertFalse(line.tray_off)
        self.assertAlmostEqual(line.price_total, 26000.00, 2)

    def test_a_hand_typed_price_follows_the_trays_when_they_change(self):
        line = self._line(tray_upper=14, tray_lower=12)
        line.price_unit = 20000.0
        line.tray_lower = 13
        self.assertAlmostEqual(line.price_total, 27000.00, 2)

    def test_a_tax_changed_on_the_line_does_not_reprice_it(self):
        line = self._line(tray_upper=14, tray_lower=12)
        line.price_unit = 20000.0
        line.tax_ids = [(6, 0, self.single.ids)]
        self.assertEqual(line.price_unit, 20000.0)

    def test_a_line_from_before_the_tray_price_takes_the_products_rate(self):
        """Orders older than the feature have no rate on the line."""
        line = self._line()
        self.env.cr.execute(
            "UPDATE sale_order_line SET tray_price = NULL WHERE id = %s", [line.id])
        line.invalidate_recordset(['tray_price'])
        self.assertEqual(line.tray_price, 0.0)
        line.write({'tray_upper': 5, 'tray_lower': 5})
        self.assertAlmostEqual(line.price_total, 10000.00, 2)
        self.assertEqual(line.tray_price, 1000.0, "and keeps it from then on")
        self.aligner.tray_price = 1100.0
        self.assertEqual(line.tray_amount, 10000.00, "a later price change leaves it alone")

    def test_an_invoiced_line_keeps_its_price(self):
        order = self._order(tray_upper=10, tray_lower=10)
        order.action_confirm()
        line = order.order_line
        invoice = order._create_invoices()
        self.assertGreater(line.qty_invoiced, 0)
        price = line.price_unit
        line.tray_upper = 12
        self.assertEqual(line.price_unit, price)
        self.assertTrue(invoice)

    def test_other_work_is_priced_as_before(self):
        line = self._line(product=self.crown, tray_upper=4, tray_lower=4)
        self.assertEqual(line.price_unit, 450.0)
        self.assertEqual(line.tray_price, 0.0)
        self.assertFalse(line.tray_off)
        self.assertFalse(line.order_id.has_tray_lines)

    def test_no_negative_trays(self):
        with self.assertRaises(ValidationError):
            self._line(tray_upper=-1)
        with self.assertRaises(ValidationError):
            self.aligner.tray_price = -5

    # ------------------------------------------------------------ on the form
    def test_the_form_prices_the_line_as_the_trays_are_entered(self):
        form = Form(self.env['sale.order'])
        form.partner_id = self.clinic
        with form.order_line.new() as line:
            line.product_id = self.aligner
            self.assertEqual(line.tray_price, 1000.0)
            line.tray_upper = 20
            line.tray_lower = 15
            self.assertAlmostEqual(line.price_unit, 33333.34, 2)
        order = form.save()
        self.assertTrue(order.has_tray_lines)
        self.assertAlmostEqual(order.order_line.price_total, 35000.00, 2)
        self.assertAlmostEqual(order.amount_total, 35000.00, 2)

    def test_the_views_carry_the_trays(self):
        arch = etree.fromstring(self.env['sale.order'].get_view(
            self.env.ref('sale.view_order_form').id, 'form')['arch'])
        for path in (
                "//field[@name='order_line']/list/field[@name='tray_upper'][@widget='lab_trays']",
                "//field[@name='order_line']/list/field[@name='tray_lower']",
                "//field[@name='order_line']/list/field[@name='tray_price']",
                "//field[@name='order_line']/form//field[@name='tray_upper'][@widget='lab_trays']",
                "//field[@name='has_tray_lines']"):
            self.assertTrue(arch.xpath(path), path)
        column = arch.xpath("//field[@name='order_line']/list/field[@name='tray_upper']")[0]
        self.assertEqual(column.get('column_invisible'), 'not parent.has_tray_lines')
        product = etree.fromstring(self.env['product.template'].get_view(
            self.env.ref('product.product_template_form_view').id, 'form')['arch'])
        for name in ('tray_priced', 'tray_price', 'tray_price_included'):
            self.assertTrue(product.xpath("//field[@name='%s']" % name), name)

    # ------------------------------------------------------------ the pad's hint
    def test_the_hint_offers_the_products_rate_and_the_customers_last(self):
        Line = self.env['sale.order.line']
        hint = Line.tray_price_hint(self.aligner.id, self.clinic.id)
        self.assertEqual(hint['standard'], 1000.0)
        self.assertTrue(hint['included'])
        self.assertFalse(hint['last'])
        order = self._order(tray_upper=12, tray_lower=10, tray_price=700.0)
        self.assertFalse(Line.tray_price_hint(self.aligner.id, self.clinic.id)['last'],
                         "a quotation is not yet what the customer was charged")
        order.action_confirm()
        last = Line.tray_price_hint(self.aligner.id, self.clinic.id)['last']
        self.assertEqual((last['rate'], last['order'], last['trays']), (700.0, order.name, 22))
        self.assertFalse(Line.tray_price_hint(self.aligner.id, self.other_clinic.id)['last'])
        self.assertFalse(
            Line.tray_price_hint(self.aligner.id, self.clinic.id, order.order_line.id)['last'],
            "the line being edited is not its own precedent")
        self.assertEqual(Line.tray_price_hint(self.crown.id, self.clinic.id)['standard'], 0.0)

    # ------------------------------------------------------------ the invoice
    def test_the_invoice_line_carries_the_trays(self):
        order = self._order(tray_upper=14, tray_lower=12)
        order.action_confirm()
        invoice = order._create_invoices()
        line = invoice.invoice_line_ids.filtered(lambda l: l.product_id == self.aligner)
        self.assertEqual((line.tray_upper, line.tray_lower, line.tray_price), (14, 12, 1000.0))
        self.assertAlmostEqual(line.price_total, 26000.00, 2)
        text = line._tray_print()
        self.assertIn('Upper 14 + Lower 12 = 26 trays', text)
        self.assertIn('1,000', text)
        self.assertIn('per tray incl. tax', text)

    def test_the_invoice_does_not_print_a_rate_the_line_does_not_bill(self):
        order = self._order(tray_upper=14, tray_lower=12)
        order.order_line.price_unit = 20000.0
        order.action_confirm()
        line = order._create_invoices().invoice_line_ids.filtered(
            lambda l: l.product_id == self.aligner)
        self.assertEqual(line._tray_print(), 'Upper 14 + Lower 12 = 26 trays')

    def test_one_jaw_only_and_other_work_on_the_invoice(self):
        order = self.env['sale.order'].create({
            'partner_id': self.clinic.id,
            'order_line': [
                (0, 0, {'product_id': self.aligner.id, 'tray_lower': 9}),
                (0, 0, {'product_id': self.crown.id}),
            ]})
        order.action_confirm()
        lines = order._create_invoices().invoice_line_ids
        aligner = lines.filtered(lambda l: l.product_id == self.aligner)
        crown = lines.filtered(lambda l: l.product_id == self.crown)
        self.assertTrue(aligner._tray_print().startswith('Lower 9 trays'))
        self.assertEqual(crown._tray_print(), '')
