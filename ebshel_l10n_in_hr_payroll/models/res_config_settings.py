# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    l10n_in_wps_attendance = fields.Selection(related='company_id.l10n_in_wps_attendance', readonly=False)
