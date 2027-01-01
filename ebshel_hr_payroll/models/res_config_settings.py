# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    payroll_post_entries = fields.Boolean(related='company_id.payroll_post_entries', readonly=False)
    payroll_journal_id = fields.Many2one(related='company_id.payroll_journal_id', readonly=False)
    payroll_expense_account_id = fields.Many2one(related='company_id.payroll_expense_account_id', readonly=False)
    payroll_payable_account_id = fields.Many2one(related='company_id.payroll_payable_account_id', readonly=False)
    payroll_deduction_account_id = fields.Many2one(related='company_id.payroll_deduction_account_id', readonly=False)
    payroll_loan_account_id = fields.Many2one(related='company_id.payroll_loan_account_id', readonly=False)
    payroll_advance_limit_percent = fields.Float(related='company_id.payroll_advance_limit_percent', readonly=False)
    payroll_single_advance = fields.Boolean(related='company_id.payroll_single_advance', readonly=False)
    payroll_absence_is_lop = fields.Boolean(related='company_id.payroll_absence_is_lop', readonly=False)
    payroll_limit_leave = fields.Boolean(related='company_id.payroll_limit_leave', readonly=False)
    payroll_leave_days = fields.Float(related='company_id.payroll_leave_days', readonly=False)
    payroll_net_rounding = fields.Selection(related='company_id.payroll_net_rounding', readonly=False)
    payroll_net_rounding_to = fields.Integer(related='company_id.payroll_net_rounding_to', readonly=False)
    payroll_pay_days_off_before_joining = fields.Boolean(
        related='company_id.payroll_pay_days_off_before_joining', readonly=False)
    wps_employer_id = fields.Char(related='company_id.wps_employer_id', readonly=False)
    wps_bank_routing_code = fields.Char(related='company_id.wps_bank_routing_code', readonly=False)
    wps_employer_reference = fields.Char(related='company_id.wps_employer_reference', readonly=False)
    group_payroll_self = fields.Boolean(
        'Employee Self-Service', implied_group='ebshel_hr_payroll.group_payroll_self',
        help="Every employee sees their own payslips and asks for a salary advance or a loan.")
