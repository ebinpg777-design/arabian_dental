# -*- coding: utf-8 -*-
"""Invoiced Date on the order: its form, its lists, its search.

The lists said THAT an order was billed (green row, the amount) and never WHEN; the
day was one click away on the invoice. (client, 2026-12-15)
"""
from datetime import date
from importlib.util import module_from_spec, spec_from_file_location

from lxml import etree

from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_path


@tagged('post_install', '-at_install')
class TestInvoicedDate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clinic = cls.env['res.partner'].create({'name': 'Invoiced Date Clinic'})
        cls.product = cls.env['product.product'].create({
            'name': 'Invoiced Date Appliance', 'type': 'consu',
            'invoice_policy': 'order', 'list_price': 100.0})

    def _order(self, qty=2):
        order = self.env['sale.order'].create({
            'partner_id': self.clinic.id,
            'order_line': [(0, 0, {'product_id': self.product.id,
                                   'product_uom_qty': qty,
                                   'price_unit': 100.0,
                                   'tax_ids': [(6, 0, [])]})]})
        order.action_confirm()
        return order

    def _billed(self, order, day, qty=None):
        if qty is not None:
            order.order_line.qty_to_invoice = qty
        invoice = order._create_invoices()
        invoice.invoice_date = day
        invoice.action_post()
        return invoice

    def _fields(self, xmlid, kind):
        arch = self.env['sale.order'].get_view(self.env.ref(xmlid).id, kind)['arch']
        return etree.fromstring(arch)

    # --------------------------------------------------------------- the views
    def test_the_date_is_on_the_form_under_the_order_date(self):
        form = self._fields('sale.view_order_form', 'form')
        names = [node.get('name') for node in form.xpath("//group[@name='order_details']/field")]
        self.assertIn('invoiced_date', names)
        self.assertEqual(names[names.index('invoiced_date') - 1], 'date_order',
                         "right under the order date")
        node = form.xpath("//group[@name='order_details']/field[@name='invoiced_date']")[0]
        self.assertEqual(node.get('invisible'), 'not invoiced_date',
                         "an order nobody billed shows no empty line")

    def test_the_date_is_a_column_on_both_lists(self):
        for xmlid in ('sale.view_order_tree', 'sale.view_quotation_tree'):
            columns = [node.get('name') for node in self._fields(xmlid, 'list').iter('field')]
            self.assertIn('invoiced_date', columns, xmlid)
            self.assertEqual(columns[columns.index('invoiced_date') - 1], 'amount_invoiced',
                             "beside the amount billed (%s)" % xmlid)
            node = self._fields(xmlid, 'list').xpath("//field[@name='invoiced_date']")[0]
            self.assertEqual(node.get('optional'), 'show', xmlid)

    def test_the_lists_filter_and_group_by_it(self):
        search = self._fields('sale.view_sales_order_filter', 'search')
        self.assertTrue(search.xpath("//filter[@name='filter_invoiced_date'][@date='invoiced_date']"))
        self.assertTrue(search.xpath("//filter[@name='group_invoiced_date']"))
        # stored: the grouped read the list makes is one the database can answer
        self.env['sale.order'].formatted_read_group(
            [('partner_id', '=', self.clinic.id)], ['invoiced_date:day'], ['__count'])
        self.assertTrue(self.env['sale.order']._fields['invoiced_date'].store)

    # --------------------------------------------------------------- the value
    def test_an_order_nobody_billed_has_no_date(self):
        self.assertFalse(self._order().invoiced_date)

    def test_a_draft_invoice_is_not_a_billed_order(self):
        order = self._order()
        order._create_invoices()          # left in draft on purpose
        self.assertFalse(order.invoiced_date)

    def test_posting_the_invoice_gives_the_order_its_date(self):
        order = self._order()
        self._billed(order, date(2026, 12, 3))
        self.assertEqual(order.invoiced_date, date(2026, 12, 3),
                         "the date ON the invoice, not the day it was typed")

    def test_the_date_follows_the_invoice(self):
        order = self._order()
        invoice = self._billed(order, date(2026, 12, 3))
        invoice.button_draft()
        self.assertFalse(order.invoiced_date, "back in draft: not billed any more")
        invoice.invoice_date = date(2026, 12, 5)
        invoice.action_post()
        self.assertEqual(order.invoiced_date, date(2026, 12, 5))
        invoice.button_draft()
        invoice.button_cancel()
        self.assertFalse(order.invoiced_date, "a cancelled invoice bills nothing")

    def test_billed_twice_shows_the_latest(self):
        order = self._order(qty=2)
        self._billed(order, date(2026, 12, 1), qty=1)
        self.assertEqual(order.invoiced_date, date(2026, 12, 1))
        self._billed(order, date(2026, 12, 9))
        self.assertEqual(order.invoiced_date, date(2026, 12, 9))

    def test_a_credit_note_is_not_a_bill(self):
        order = self._order()
        invoice = self._billed(order, date(2026, 12, 3))
        credit = invoice._reverse_moves([{'invoice_date': date(2026, 12, 8)}])
        credit.action_post()
        self.assertEqual(order.invoiced_date, date(2026, 12, 3),
                         "the day it was billed stays; the credit note has its own")

    def test_one_order_s_invoice_does_not_date_another(self):
        billed, waiting = self._order(), self._order()
        self._billed(billed, date(2026, 12, 3))
        self.assertFalse(waiting.invoiced_date)

    # ----------------------------------------------------------- the upgrade
    def test_the_upgrade_fills_what_the_field_would_compute(self):
        """The orders that already exist are filled by one SQL statement, not by the
        compute: both must give the same answer, for every shape above."""
        never = self._order()
        draft = self._order()
        draft._create_invoices()
        once = self._order()
        self._billed(once, date(2026, 12, 3))
        twice = self._order(qty=2)
        self._billed(twice, date(2026, 12, 1), qty=1)
        self._billed(twice, date(2026, 12, 9))
        credited = self._order()
        self._billed(credited, date(2026, 12, 4))._reverse_moves(
            [{'invoice_date': date(2026, 12, 8)}]).action_post()
        cancelled = self._order()
        gone = self._billed(cancelled, date(2026, 12, 6))
        gone.button_draft()
        gone.button_cancel()
        orders = never | draft | once | twice | credited | cancelled
        expected = {order.id: order.invoiced_date for order in orders}
        self.assertEqual([expected[o.id] for o in orders],
                         [False, False, date(2026, 12, 3), date(2026, 12, 9), date(2026, 12, 4), False])
        self.env.flush_all()
        self.env.cr.execute("UPDATE sale_order SET invoiced_date = NULL WHERE id IN %s", [tuple(orders.ids)])
        # a version folder is not a package: the script is loaded from its file
        spec = spec_from_file_location(
            'sale_custom_invoiced_date_fill', file_path('sale_custom/migrations/20.0.1.70.0/pre-migrate.py'))
        fill = module_from_spec(spec)
        spec.loader.exec_module(fill)
        self.assertEqual(fill.fill_invoiced_date(self.env.cr), 3, "the three billed orders, and only those")
        orders.invalidate_recordset(['invoiced_date'])
        self.assertEqual({order.id: order.invoiced_date for order in orders}, expected)
