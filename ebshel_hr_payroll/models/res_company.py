# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    payroll_post_entries = fields.Boolean(
        'Post Payroll to Accounting',
        help="Confirming a pay run writes one journal entry: the earnings, the deductions "
             "and what is owed to the employees. Paying it writes the payment.")
    payroll_journal_id = fields.Many2one(
        'account.journal', string='Salary Journal', check_company=True,
        domain="[('type', '=', 'general')]")
    payroll_expense_account_id = fields.Many2one(
        'account.account', string='Salary Expense Account', check_company=True,
        help="Earnings and employer contributions whose salary component names no account.")
    payroll_payable_account_id = fields.Many2one(
        'account.account', string='Salaries Payable Account', check_company=True,
        help="The net pay owed to the employees until it is paid.")
    payroll_deduction_account_id = fields.Many2one(
        'account.account', string='Deductions Payable Account', check_company=True,
        help="Deductions and employer contributions whose salary component names no account.")
    payroll_loan_account_id = fields.Many2one(
        'account.account', string='Advances & Loans Account', check_company=True,
        help="What the employees owe the company: debited when an advance or a loan is "
             "paid out, credited as it is recovered.")
    payroll_advance_limit_percent = fields.Float(
        'Salary Advance Limit (%)',
        help="The most an employee may ask as a salary advance, in percent of the monthly "
             "wage. 0 = no limit.")
    payroll_single_advance = fields.Boolean(
        'One Salary Advance at a Time',
        help="A new salary advance is refused while an earlier one is still being recovered.")
    payroll_absence_is_lop = fields.Boolean(
        'Absence Without Leave Is Loss of Pay', default=True,
        help="For employees paid from their attendance: a working day with no attendance "
             "and no approved time off is not paid.")
    payroll_limit_leave = fields.Boolean(
        'Limit the Paid Leave of a Month',
        help="Leave over the limit is loss of pay, whatever the type of time off.")
    payroll_leave_days = fields.Float(
        'Paid Leave Days a Month', digits=(16, 2), default=2.0,
        help="Leave of one month up to this many days is paid; each day over it is a loss of "
             "pay day. A salary structure can have its own limit.")
    _payroll_leave_days_check = models.Constraint(
        'CHECK(payroll_leave_days >= 0)', 'The paid leave days of a month cannot be below zero.')
    payroll_net_rounding = fields.Selection(
        [('none', 'Not rounded'), ('nearest', 'To the nearest'), ('up', 'Always up'), ('down', 'Always down')],
        string='Round Off Net Pay', default='none', required=True,
        help="The difference prints on the payslip as its own Round Off line, so the earnings "
             "less the deductions still come to the net pay.")
    payroll_net_rounding_to = fields.Integer(
        'Round Off To', default=1, help="1 = a whole amount, 10 = a multiple of ten.")
    _payroll_net_rounding_to_check = models.Constraint(
        'CHECK(payroll_net_rounding_to > 0)', 'The net pay is rounded to 1 or more.')
    payroll_pay_days_off_before_joining = fields.Boolean(
        'Pay the Days Off Before the Joining Day', default=True,
        help="Someone who joins on the first working day of a month is paid the weekly days "
             "off and holidays before it: joining on Monday the 2nd after a Sunday the 1st is "
             "the whole month.")
    wps_employer_id = fields.Char(
        'WPS Employer ID', help="The establishment's number with the labour authority.")
    wps_bank_routing_code = fields.Char(
        'WPS Employer Bank Code', help="Routing code of the bank the salaries are paid from.")
    wps_employer_reference = fields.Char('WPS Employer Reference')
