# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # The payslip is signed by whoever signs the salaries, not by the invoices'
    # signatory. Empty: the payslip keeps the invoice signature. (client, 2026-12-18)
    payslip_signature = fields.Binary(
        'Payslip Signature', copy=False, groups='ebshel_hr_payroll.group_payroll_user',
        help="Printed as the authorised signatory on payslips only. Left empty, payslips use the invoice signature.")
