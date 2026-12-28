# Part of ebshel_time_off_day_count. See LICENSE file for full copyright and licensing details.
from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo import models


class HrLeaveEmployeeReport(models.Model):
    _inherit = 'hr.leave.employee.report'

    def _compute_leave_duration(self, report_records):
        """Odoo counts each row of the report (one day of a request) through a draft
        request that has only that day's first and last moment. A calendar-days type
        is counted by the request's dates, which such a draft does not have: it took
        today's, and the report failed (KeyError) as soon as a calendar-days request
        existed. Calendar-days requests are shared out over their rows here; the
        others are left to Odoo."""
        leaves = self.env['hr.leave'].sudo().browse({record['leave_id'] for record in report_records})
        by_calendar = leaves.filtered(lambda leave: (
            leave.employee_id and leave.work_entry_type_id.count_days_as == 'calendar'
            and leave.request_date_from and leave.request_date_to))
        ours = set(by_calendar.ids)
        super()._compute_leave_duration(
            [record for record in report_records if record['leave_id'] not in ours])
        self._share_calendar_days(
            [record for record in report_records if record['leave_id'] in ours], by_calendar)

    def _share_calendar_days(self, report_records, leaves):
        """Each row gets its share of the request's own days and hours: a day of the
        request counts one, half at a half-day end, nothing when it is left out (see
        hr.leave._calendar_day_share). The rows of a request so add up to what the
        request charges."""
        if not report_records:
            return
        rows_by_leave = defaultdict(list)
        for record in report_records:
            rows_by_leave[record['leave_id']].append((record, record.pop('day_aligned_date_to')))
        holidays = self.env['resource.calendar.leaves'].sudo().search([
            ('resource_id', '=', False),
            ('company_id', 'in', leaves.company_id.ids),
            ('date_from', '<=', datetime.combine(max(leaves.mapped('request_date_to')) + timedelta(days=1), time.min)),
            ('date_to', '>=', datetime.combine(min(leaves.mapped('request_date_from')) - timedelta(days=1), time.min)),
        ])
        for leave in leaves:
            rows = rows_by_leave.get(leave.id)
            if not rows:
                continue
            tz = ZoneInfo(leave.employee_id._get_tz() or leave.tz or 'UTC')
            holiday_days = self._holiday_days(leave, holidays, tz)
            seen, shares = set(), []
            for record, end in rows:
                start = record['working_schedule_aligned_date_from']
                # a row is one UTC day of the request: the day it stands for is where its middle falls
                day = (start + (end - start) / 2).replace(tzinfo=UTC).astimezone(tz).date()
                day = min(max(day, leave.request_date_from), leave.request_date_to)
                shares.append(0 if day in seen else leave._calendar_day_share(day, holiday_days))
                seen.add(day)
            total = sum(shares)
            for (record, _end), share in zip(rows, shares):
                part = share / total if total else 0
                record['number_of_days'] = leave.number_of_days * part
                record['number_of_hours'] = leave.number_of_hours * part

    def _holiday_days(self, leave, holidays, tz):
        """The dates, in the employee's time zone, of the public holidays that apply to the request."""
        calendar = leave.resource_calendar_id or leave.employee_id.resource_calendar_id
        days = set()
        for holiday in holidays:
            if holiday.company_id != leave.company_id or (holiday.calendar_id and holiday.calendar_id != calendar):
                continue
            first = holiday.date_from.replace(tzinfo=UTC).astimezone(tz).date()
            last = max(holiday.date_to - timedelta(seconds=1), holiday.date_from).replace(tzinfo=UTC).astimezone(tz).date()
            days.update(first + timedelta(days=offset) for offset in range((last - first).days + 1))
        return days
