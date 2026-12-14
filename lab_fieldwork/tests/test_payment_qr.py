# -*- coding: utf-8 -*-
"""The lab's UPI QR on the executive's phone - asked for AS the executive."""
from odoo.tests import TransactionCase, tagged
from odoo.tools.binary import BinaryBytes

# a 1 x 1 PNG: enough for "there is a QR"
PNG = BinaryBytes(bytes.fromhex(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489'
    '0000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082'))


@tagged('post_install', '-at_install')
class TestPaymentQr(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        cls.executive = cls.env['res.users'].create({
            'name': 'Qr Exec', 'login': 'qr_exec',
            'group_ids': [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id])]})
        cls.company = cls.env.company
        cls.has_upi_field = 'l10n_in_upi_id' in cls.company._fields
        if cls.has_upi_field:
            cls.company.l10n_in_upi_id = False
        Account = cls.env.get('epg.whatsapp.account')
        if Account is not None and 'upi_id' in Account._fields:
            Account.search([]).write({'upi_id': False})

    def ask(self):
        return self.env['res.company'].with_user(self.executive).fw_payment_qr()

    def test_the_qr_the_office_prints_is_the_one_shown(self):
        self.company.payment_qr = PNG
        qr = self.ask()
        self.assertTrue(qr['image'].startswith('/web/image/res.company/%s/payment_qr' % self.company.id))
        self.assertEqual(qr['upi_id'], '', "no UPI ID: no amount can be filled in")
        self.assertEqual(qr['payee'], self.company.name)

    def test_no_qr_and_no_upi_id_says_so(self):
        self.company.payment_qr = False
        qr = self.ask()
        self.assertFalse(qr['image'])
        self.assertFalse(qr['upi_id'])

    def test_the_companys_upi_id_lets_the_amount_be_filled_in(self):
        if not self.has_upi_field:
            self.skipTest("Odoo India not installed")
        self.company.l10n_in_upi_id = ' lab.test@upi '
        self.assertEqual(self.ask()['upi_id'], 'lab.test@upi')
        self.company.l10n_in_upi_id = 'not-a-upi-id'
        self.assertEqual(self.ask()['upi_id'], '', "something that is no UPI ID is not used")
