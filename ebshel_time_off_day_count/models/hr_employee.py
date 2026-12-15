# Part of ebshel_time_off_day_count. See LICENSE file for full copyright and licensing details.
from odoo import models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _get_hours_for_date(self, target_date, day_period=None, count_non_working_days=False):
        """The hours a time off request takes on its first and its last day.

        For a calendar-days type Odoo centres a day of average length on noon:
        07:30 to 16:30 for nine hours a day. An employee who works 09:00 to 18:00
        is then on leave until 16:30 only, and the last hour and a half stays
        working time - attendance expects it, and an automatic attendance records
        it, on a day of leave. On a day the employee works, a request takes that
        day's own hours; a day off keeps Odoo's average day."""
        if count_non_working_days and self and target_date \
                and self.env.context.get('leave_takes_the_working_day'):
            self.ensure_one()
            version = self._get_version(target_date)
            calendar = version.resource_calendar_id
            if calendar and not version._is_flexible() and calendar._works_on_date(target_date):
                return super()._get_hours_for_date(target_date, day_period, False)
        return super()._get_hours_for_date(target_date, day_period, count_non_working_days)
