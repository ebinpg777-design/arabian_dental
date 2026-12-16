# -*- coding: utf-8 -*-
"""The payslip to the employee on WhatsApp (client, 2026-12-16)."""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.ebshel_hr_payroll.tests.common import PayrollCommon


@tagged('post_install', '-at_install')
class TestPayslipWhatsapp(PayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env['epg.whatsapp.account']
        Account.search([]).write({'active': False})   # the sender made here is the default
        cls.account = Account.create({'name': 'Payroll Sender', 'channel': 'link',
                                      'company_id': cls.env.company.id})
        cls.asha = cls._employee('Asha Payslip', 15000, 5000)
        # the office's shared line, and her own mobile
        cls.asha.write({'work_phone': '04931234567', 'private_phone': '9847012345'})

    def _confirmed(self):
        slip = self._slip(self.asha)
        slip.action_compute()
        slip.action_confirm()
        self.assertEqual(slip.state, 'done')
        return slip

    def _messages(self, action):
        self.assertEqual(action['tag'], 'epg_whatsapp_send')
        return self.env['epg.whatsapp.message'].browse(action['params']['message_ids'])

    def test_a_draft_is_not_sent(self):
        slip = self._slip(self.asha)
        slip.action_compute()
        with self.assertRaises(UserError):
            slip.action_whatsapp_payslip()

    def test_the_number_is_asked_once_then_the_pdf_goes(self):
        slip = self._confirmed()
        contact = self.asha.work_contact_id
        self.assertFalse(contact.whatsapp_number)
        ask = slip.action_whatsapp_payslip()
        self.assertEqual(ask['res_model'], 'lab.whatsapp.number', "no number on file: ask, do not guess")
        self.assertEqual(ask['context']['default_number'], '9847012345',
                         "her own mobile is offered, never the office line")
        wizard = self.env['lab.whatsapp.number'].with_context(ask['context']).create({})
        self.assertEqual((wizard.partner_id, wizard.number), (contact, '9847012345'))
        messages = self._messages(wizard.action_save())
        self.assertTrue(contact.whatsapp_number, "kept for next month")
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages.number.endswith('9847012345'))
        self.assertEqual((messages.res_model, messages.res_id), ('hr.payslip', slip.id))
        self.assertIn('payslip for November 2026', messages.body)
        self.assertTrue(messages.attachment_id.name.startswith('Payslip - Asha Payslip'))
        # (a test run renders the report as HTML; live has the PDF engine)
        self.assertTrue(bytes(messages.attachment_id.raw), "the payslip itself is attached")
        self.assertTrue(messages.attachment_id.name.endswith('.pdf'))
        # a payslip's link lives a month, not the lab's usual ninety days
        self.assertLessEqual(messages.link_expires_at, fields.Datetime.now() + timedelta(days=30, minutes=1))
        # next time: straight to the send dialog
        again = slip.action_whatsapp_payslip()
        self.assertEqual(again['tag'], 'epg_whatsapp_send')

    def test_the_list_says_whether_it_went(self):
        slip = self._confirmed()
        self.asha.work_contact_id.whatsapp_number = '919847012345'
        self.assertEqual(slip.whatsapp_state, 'none')
        messages = self._messages(slip.action_whatsapp_payslip())
        slip.invalidate_recordset()
        self.assertEqual(slip.whatsapp_state, 'none', "prepared, WhatsApp not opened yet")
        messages.sudo().write({'state': 'opened', 'opened_at': fields.Datetime.now()})
        slip.invalidate_recordset()
        self.assertEqual(slip.whatsapp_state, 'sent')
        messages.sudo().write({'seen_at': fields.Datetime.now()})
        slip.invalidate_recordset()
        self.assertEqual(slip.whatsapp_state, 'seen')
