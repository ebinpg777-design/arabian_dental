# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    # Every field carries an HR group: a field on hr.employee without one makes the
    # employee unreadable for people without HR rights.
    l10n_in_guardian_name = fields.Char(
        'Father / Husband Name', groups='hr.group_hr_user', tracking=True)
    l10n_in_wps_designation = fields.Char(
        'Designation in the Wage Register', groups='hr.group_hr_user',
        help="The designation the WPS wage register shows, when it is not the job title "
             "(\"Sales Representative\" for a Marketing Executive). Empty: the job title.")
    l10n_in_designation_code = fields.Char(
        'Designation Code / Grade', groups='hr.group_hr_user',
        help="The designation code or grade as in the Government Order, for the wage register.")
    l10n_in_uan = fields.Char('UAN', groups='hr.group_hr_user', tracking=True,
                              help="Universal Account Number of the employee's provident fund.")
    l10n_in_pf_number = fields.Char('PF Member ID', groups='hr.group_hr_user')
    l10n_in_esic_number = fields.Char('ESI IP Number', groups='hr.group_hr_user', tracking=True)
    l10n_in_pan = fields.Char('PAN', groups='hr.group_hr_user', tracking=True)
    l10n_in_pf_member = fields.Boolean(
        'Provident Fund', default=True, groups='hr.group_hr_user', tracking=True,
        help="The employee contributes to the provident fund.")
    l10n_in_pf_above_ceiling = fields.Boolean(
        'PF on the Whole Wage', groups='hr.group_hr_user', tracking=True,
        help="Contribute on the whole PF wage, above the statutory ceiling.")
    l10n_in_esi_member = fields.Boolean(
        'ESI', default=True, groups='hr.group_hr_user', tracking=True,
        help="Covered by ESI while the wage is within the ceiling.")
    l10n_in_lwf_member = fields.Boolean(
        'Labour Welfare Fund', default=True, groups='hr.group_hr_user', tracking=True)
    l10n_in_pt_amount = fields.Float(
        'Professional Tax a Half Year', groups='ebshel_hr_payroll.group_payroll_user', tracking=True,
        help="What the local body assessed for a half year. Empty: worked out from the state's slab.")
    l10n_in_tax_regime = fields.Selection(
        [('new', 'New regime'), ('old', 'Old regime')], string='Income Tax Regime',
        default='new', groups='hr.group_hr_user', tracking=True)
    l10n_in_tds_amount = fields.Float(
        'Income Tax a Month (TDS)', groups='ebshel_hr_payroll.group_payroll_user', tracking=True,
        help="Deduct this every month. Empty: projected from the salary of the month.")
    l10n_in_tds_exempt = fields.Boolean('No TDS', groups='hr.group_hr_user')
