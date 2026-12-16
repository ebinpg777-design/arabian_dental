from odoo import fields, models

LAB_SHEETS = [
    ('salary', 'SALARY - permanent staff'),
    ('contract', 'CONTRACT - contract staff'),
    ('trainee', 'DAILY & TRAINEE - trainees and daily wages'),
]


class PayrollStructure(models.Model):
    _inherit = 'hr.payroll.structure'

    lab_sheet = fields.Selection(
        LAB_SHEETS, string='Salary Sheet Tab', default='salary', required=True,
        help="The tab of the monthly salary sheet this structure's people are listed on.")
    lab_sheet_title = fields.Char(
        'Salary Sheet Heading',
        help="The heading they are listed under (\"TRAINEE UNDER BOND\"); the month is added. "
             "Empty: the structure's name.")
