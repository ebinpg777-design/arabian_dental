# Part of ebshel_time_off_calendar. See LICENSE file for full copyright and licensing details.
from odoo import api, models


class HrLeaveReportCalendar(models.Model):
    _inherit = 'hr.leave.report.calendar'

    @api.model
    def get_unusual_days(self, date_from, date_to=None):
        """The Overview calendar asks this model, not hr.leave: same fix, the
        company's working week for a viewer with no employee record."""
        if self.env.user.employee_id:
            return super().get_unusual_days(date_from, date_to)
        return self.env['hr.leave']._company_unusual_days(date_from, date_to) \
            or super().get_unusual_days(date_from, date_to)
