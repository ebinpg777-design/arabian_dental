# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import fields, models

# The money columns of the Kerala Wage Protection System wage register.
WPS_COLUMNS = [
    ('basic', 'Basic'),
    ('da', 'DA'),
    ('hra', 'HRA'),
    ('cca', 'City Compensation Allowance'),
    ('overtime', 'Overtime Wages'),
    ('leave', 'Leave Wages'),
    ('holiday', 'National & Festival Holidays Wages'),
    ('arrear', 'Arrear Paid'),
    ('bonus', 'Bonus'),
    ('maternity', 'Maternity Benefit'),
    ('other_allowance', 'Other Allowances'),
    ('advance_paid', 'Advance (paid)'),
    ('epf', 'Employees Provident Fund'),
    ('esi', 'Employees State Insurance'),
    ('advance', 'Advances (recovered)'),
    ('welfare', 'Welfare Fund'),
    ('pt', 'Professional Tax'),
    ('tds', 'Tax Deducted at Source'),
    ('fine', 'Deduction of Fine'),
    ('damage', 'Deduction for Loss & Damages'),
    ('other_deduction', 'Other Deduction'),
]


class SalaryRule(models.Model):
    _inherit = 'hr.salary.rule'

    l10n_in_wps_column = fields.Selection(
        WPS_COLUMNS, string='Wage Register Column',
        help="Where this component goes in the Kerala WPS wage register. Empty: Other "
             "Allowances for an earning, Other Deduction for a deduction.")


class PayslipInputType(models.Model):
    _inherit = 'hr.payslip.input.type'

    l10n_in_wps_column = fields.Selection(WPS_COLUMNS, string='Wage Register Column')


class PayrollStructure(models.Model):
    _inherit = 'hr.payroll.structure'

    l10n_in_wps_register = fields.Boolean(
        'In the WPS Wage Register', default=True,
        help="Employees paid on this structure are listed in the Kerala WPS wage register. "
             "Off for those paid outside it (contract staff, trainees, daily wages).")
