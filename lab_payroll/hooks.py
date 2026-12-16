# How the lab's own salary structures go in its files (they were made from the lab's
# November 2026 sheets): permanent staff are in the WPS wage register and on the
# SALARY tab; contract staff, trainees and daily wages are paid outside the register
# and listed on their own tabs. Set once at install; the structure form changes it.
STRUCTURE_SHEETS = {
    'ADL_WPS': ('salary', 'PERMANENT STAFF', True),
    'ADL_WPS_SALES': ('salary', 'PERMANENT STAFF', True),
    'ADL_CONTRACT': ('contract', 'CONTRACT STAFF', False),
    'ADL_TRAINEE': ('trainee', 'TRAINEE UNDER BOND', False),
    'ADL_DAILY': ('trainee', 'DAILY WAGES', False),
}


def post_init_hook(env):
    for structure in env['hr.payroll.structure'].search([('code', 'in', list(STRUCTURE_SHEETS))]):
        sheet, title, in_register = STRUCTURE_SHEETS[structure.code]
        structure.write({'lab_sheet': sheet, 'lab_sheet_title': title, 'l10n_in_wps_register': in_register})
    # The register's "Days of attendance" is the month's days, as the lab writes it.
    env['res.company'].search([]).write({'l10n_in_wps_attendance': 'month'})
