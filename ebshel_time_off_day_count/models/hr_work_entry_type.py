# Part of ebshel_time_off_day_count. See LICENSE file for full copyright and licensing details.
from odoo import api, models


class HrWorkEntryType(models.Model):
    _inherit = 'hr.work.entry.type'

    def write(self, vals):
        to_calendar = self.browse()
        if vals.get('count_days_as') == 'calendar':
            to_calendar = self.filtered(lambda kind: kind.count_days_as != 'calendar')
        result = super().write(vals)
        to_calendar._keep_the_counts_of_old_requests()
        return result

    def _keep_the_counts_of_old_requests(self):
        """The requests made while the type counted working days keep that count:
        they are marked "weekly days off not counted", which is the same thing on a
        calendar-days type. Written straight to the table - nothing about them
        changes, so no day is counted again and no history line is added."""
        if not self.ids:
            return
        self.env['hr.leave'].flush_model(['skip_weekly_offs', 'work_entry_type_id'])
        self.env.cr.execute(
            "UPDATE hr_leave SET skip_weekly_offs = TRUE"
            " WHERE work_entry_type_id IN %s AND skip_weekly_offs IS NOT TRUE",
            [tuple(self.ids)])
        self.env['hr.leave'].invalidate_model(['skip_weekly_offs'])

    @api.constrains('count_days_as')
    def _check_leaves_for_count_days_as(self):
        """Odoo refuses any change once a request exists, because the days of the
        old requests would change. Going to calendar days they do not change here
        (see write), so that way is open; going back to working days is not."""
        return super(HrWorkEntryType, self.filtered(
            lambda kind: kind.count_days_as != 'calendar'))._check_leaves_for_count_days_as()
