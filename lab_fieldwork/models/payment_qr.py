# -*- coding: utf-8 -*-
"""The lab's UPI QR, on the executive's phone. (client, 2026-12-14: "Add Payment QR
code in executives widget so that they can easily show the qr code in clinics to
scan for doing UPI payment")

The QR shown is the one the office already prints on every invoice (Settings >
Companies > Payment QR). When the lab's UPI ID is known - Odoo's own company
field, or the WhatsApp sender's Pay now ID - the phone can also draw a QR with the
amount filled in, so the doctor only confirms. Nothing is stored and no payment is
recorded here: the money is still entered through Cash in / the visit, as now.
"""
from odoo import api, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def fw_payment_qr(self):
        """What the Pay by UPI screen shows, for the company the person works in."""
        company = self.env.company
        sudo = company.sudo()
        upi = ''
        payee = ''
        if 'l10n_in_upi_id' in sudo._fields:
            upi = sudo.l10n_in_upi_id or ''
        Account = self.env.get('epg.whatsapp.account')
        if not upi and Account is not None and 'upi_id' in Account._fields:
            account = Account.sudo().search(
                [('upi_id', '!=', False), ('company_id', 'in', [company.id, False])], limit=1)
            upi = account.upi_id or ''
            payee = account.upi_payee_name or ''
        upi = upi.strip()
        image = ''
        if sudo.payment_qr:
            stamp = sudo.write_date and int(sudo.write_date.timestamp()) or 0
            image = '/web/image/res.company/%s/payment_qr?unique=%s' % (company.id, stamp)
        return {
            'image': image,
            'upi_id': upi if '@' in upi else '',
            'payee': payee or company.name or '',
            'currency': company.currency_id.name or 'INR',
            'currency_id': company.currency_id.id,
        }
