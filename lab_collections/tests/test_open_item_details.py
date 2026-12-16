# -*- coding: utf-8 -*-
"""An open item opened from the Overdue list, by a field manager who reads no invoices.

(client, 2026-12-16: "couldn't able to drill down and view the details ... not able to
open customer profile from this view")
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.lab_collections.models.collection_performance import OVERDUE_DAYS


@tagged('post_install', '-at_install')
class TestOpenItemDetails(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clinic = cls.env['res.partner'].create({'name': 'Details Clinic'})
        cls.product = cls.env['product.product'].create({'name': 'Details Crown', 'lst_price': 1000.0})
        cls.manager = cls.env['res.users'].create({
            'name': 'Details Manager', 'login': 'details_fw_manager',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('lab_fieldwork.group_fieldwork_manager').id])],
        })
        day = fields.Date.context_today(cls.env.user) - timedelta(days=OVERDUE_DAYS + 10)
        cls.invoice = cls.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': cls.clinic.id, 'invoice_date': day, 'date': day,
            'invoice_line_ids': [(0, 0, {'product_id': cls.product.id, 'quantity': 2, 'price_unit': 750.0,
                                         'tax_ids': [(6, 0, [])]})],
        })
        cls.invoice.action_post()

    def test_a_row_opens_its_details_and_the_customer(self):
        self.env.flush_all()
        Perf = self.env['lab.collection.performance'].with_user(self.manager)
        self.assertFalse(Perf._is_accounting_user(), "the manager reads no invoices")
        action = Perf.action_drill('overdue', group='team_id', key=None)
        self.assertIn('form', [kind for _id, kind in action['views']], "a row opens")
        item = self.env['lab.collection.open.item'].with_user(self.manager).search(
            action['domain'] + [('move_id', '=', self.invoice.id)])
        self.assertEqual(len(item), 1)
        self.assertFalse(item.can_open_document)
        self.assertIn('Details Crown', item.bill_lines, "the bill's lines, without reading the invoice")
        self.assertIn('1,500.00', item.bill_lines)
        self.env['lab.collection.open.item'].with_user(self.manager).get_view(view_type='form')
        opened = item.action_open_customer()
        self.assertEqual((opened['res_model'], opened['res_id']), ('res.partner', self.clinic.id))
        self.assertEqual(item.action_print_statement()['res_model'], 'epg.partner.statement.wizard')
