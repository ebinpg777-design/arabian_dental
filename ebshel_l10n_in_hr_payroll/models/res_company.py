# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import fields, models

WPS_ATTENDANCE = [
    ('paid', 'Paid days'),
    ('month', 'Days of the month in service'),
    ('worked', 'Days worked'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    l10n_in_wps_attendance = fields.Selection(
        WPS_ATTENDANCE, string='Days of Attendance in the Wage Register', default='paid', required=True,
        help="What the register's \"Days of attendance\" column counts: the paid days (the "
             "month less loss of pay), every day of the month the employee was in service, "
             "or the working days worked.")
