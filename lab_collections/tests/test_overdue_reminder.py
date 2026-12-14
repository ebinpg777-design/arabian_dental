# -*- coding: utf-8 -*-
"""The WhatsApp reminder on a customer's row of the Overdue list.

(client, 2026-12-14: "Provide a whatsapp button to send customer remind the
overdue payments. Humble and professional message")
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.lab_collections.models.collection_performance import OVERDUE_DAYS


@tagged('post_install', '-at_install')
class TestOverdueReminder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clinic = cls.env['res.partner'].create(
            {'name': 'Remind Clinic', 'whatsapp_number': '+91 98470 00001'})
        cls.product = cls.env['product.product'].create(
            {'name': 'Remind Crown', 'lst_price': 1000.0})
        cls.today = fields.Date.context_today(cls.env.user)

    def _invoice(self, partner, amount, days_ago):
        day = self.today - timedelta(days=days_ago)
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'invoice_date': day, 'date': day,
            'invoice_line_ids': [(0, 0, {
                'product_id': self.product.id, 'quantity': 1, 'price_unit': amount,
                'tax_ids': [(6, 0, [])]})],
        })
        invoice.action_post()
        return invoice

    def test_the_figures_are_the_old_items_only(self):
        self._invoice(self.clinic, 1500.0, OVERDUE_DAYS + 15)
        self._invoice(self.clinic, 700.0, OVERDUE_DAYS + 40)
        self._invoice(self.clinic, 9000.0, 5)       # open, but not overdue
        self.env.flush_all()
        self.assertEqual(self.clinic.overdue_open_count, 2)
        self.assertEqual(self.clinic.overdue_open_bills, '2 bills')
        self.assertIn('2,200.00', self.clinic.overdue_open_amount)
        self.assertEqual(self.clinic.overdue_after_days, OVERDUE_DAYS)

    def test_the_button_puts_a_courteous_message_in_the_send_dialog(self):
        self._invoice(self.clinic, 1500.0, OVERDUE_DAYS + 15)
        self.env.flush_all()
        before = self.env['epg.whatsapp.message'].search(
            [('partner_id', '=', self.clinic.id)])
        action = self.clinic.action_whatsapp_overdue_reminder()
        message = self.env['epg.whatsapp.message'].search(
            [('partner_id', '=', self.clinic.id)]) - before
        if action.get('tag') == 'epg_whatsapp_send':
            # The free channel: the message waits in the dialog to be read and sent.
            self.assertEqual(len(message), 1)
            self.assertEqual(action['params']['message_id'], message.id)
        else:
            # Another channel on this database: the composer, with the reminder chosen.
            self.assertEqual(action.get('res_model'), 'epg.whatsapp.composer')
        template = self.env.ref('lab_collections.tmpl_overdue_reminder')
        body = template.render(self.clinic)
        body = body if isinstance(body, str) else str(body)
        self.assertIn('1,500.00', body)
        self.assertIn('across 1 bill open for more than %s days' % OVERDUE_DAYS, body)
        self.assertIn('Remind Clinic', body)
        self.assertIn('kindly ignore', body)
        self.assertNotIn('{{', body, "every placeholder was filled")

    def test_nothing_overdue_is_said_and_not_sent(self):
        self._invoice(self.clinic, 900.0, 5)
        self.env.flush_all()
        with self.assertRaises(UserError):
            self.clinic.action_whatsapp_overdue_reminder()

    def test_without_a_whatsapp_number_it_asks_for_one(self):
        quiet = self.env['res.partner'].create({'name': 'Remind No Number'})
        self._invoice(quiet, 1200.0, OVERDUE_DAYS + 3)
        self.env.flush_all()
        action = quiet.action_whatsapp_overdue_reminder()
        self.assertEqual(action.get('res_model'), 'lab.whatsapp.number')
        self.assertFalse(self.env['epg.whatsapp.message'].search(
            [('partner_id', '=', quiet.id), ('direction', '=', 'outbound'),
             ('template_id.event', '=', 'overdue')]))

    def test_saving_the_number_goes_on_to_the_reminder(self):
        quiet = self.env['res.partner'].create({'name': 'Remind Number Later'})
        self._invoice(quiet, 1200.0, OVERDUE_DAYS + 3)
        self.env.flush_all()
        asked = quiet.action_whatsapp_overdue_reminder()
        wizard = self.env['lab.whatsapp.number'].with_context(**asked['context']).create(
            {'partner_id': quiet.id, 'number': '+91 98470 00002'})
        action = wizard.action_save()
        self.assertTrue(quiet.whatsapp_number)
        self.assertIn(action.get('tag') or action.get('res_model'),
                      ('epg_whatsapp_send', 'epg.whatsapp.composer'),
                      "the reminder follows the number, not a closed window")
        # Anywhere else the same wizard still just saves and closes.
        other = self.env['res.partner'].create({'name': 'Remind Elsewhere'})
        plain = self.env['lab.whatsapp.number'].create(
            {'partner_id': other.id, 'number': '+91 98470 00003'}).action_save()
        self.assertEqual(plain.get('type'), 'ir.actions.act_window_close')

    def test_the_list_is_the_one_with_the_button_on_the_customer_row(self):
        arch = self.env['lab.collection.open.item'].get_view(
            self.env.ref('lab_collections.view_collection_open_item_list').id, 'list')['arch']
        self.assertIn('js_class="lab_open_item_list"', arch)
