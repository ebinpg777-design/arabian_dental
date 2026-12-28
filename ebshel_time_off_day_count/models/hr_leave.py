# Part of ebshel_time_off_day_count. See LICENSE file for full copyright and licensing details.
from collections import defaultdict
from datetime import timedelta
from math import ceil

from dateutil import rrule

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tools.float_utils import float_round

HOURS_PER_DAY = 8
DECISIONS = ('skip_weekly_offs', 'skip_public_holidays')


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    skip_weekly_offs = fields.Boolean(
        string="Weekly Days Off Not Counted", tracking=True, copy=False,
        help="A calendar-days time off type counts every day of the request. With this on, "
             "the days the employee does not work anyway are left out of this request.")
    skip_public_holidays = fields.Boolean(
        string="Public Holidays Not Counted", tracking=True, copy=False,
        help="Leaves the public holidays inside this request out of its days.")
    work_entry_type_count_days_as = fields.Selection(
        related='work_entry_type_id.count_days_as', string="Type Counts Days as")
    work_entry_type_counts_public_holidays = fields.Boolean(
        related='work_entry_type_id.include_public_holidays_in_duration',
        string="Type Counts Public Holidays")
    can_decide_day_count = fields.Boolean(compute='_compute_can_decide_day_count')

    # ------------------------------------------------------------ who decides
    def _decides_day_count(self):
        """A Time Off officer, or the employee's own time off approver. Never the
        person asking for the days."""
        self.ensure_one()
        if self.env.su or self.env.user.has_group('hr_holidays.group_hr_holidays_user'):
            return True
        employee = self.sudo().employee_id
        return bool(employee) and employee.leave_manager_id == self.env.user \
            and employee.user_id != self.env.user

    @api.depends('employee_id')
    @api.depends_context('uid')
    def _compute_can_decide_day_count(self):
        for leave in self:
            leave.can_decide_day_count = leave._decides_day_count()

    def _check_day_count_decision(self):
        for leave in self:
            if not leave._decides_day_count():
                raise AccessError(self.env._(
                    "Only the time off approver decides which days of a request are not counted."))

    @api.model_create_multi
    def create(self, vals_list):
        leaves = super().create(vals_list)
        leaves.filtered(lambda leave: leave.skip_weekly_offs or leave.skip_public_holidays) \
            ._check_day_count_decision()
        return leaves

    def write(self, vals):
        decided = [name for name in DECISIONS if name in vals]
        if decided:
            self.filtered(lambda leave: any(bool(vals[name]) != leave[name] for name in decided)) \
                ._check_day_count_decision()
        return super().write(vals)

    # ------------------------------------------------------- the hours taken
    def _compute_date_from_to(self):
        """See hr.employee._get_hours_for_date: a request takes the whole working
        day of the employee, whatever its type counts."""
        return super(HrLeave, self.with_context(leave_takes_the_working_day=True))._compute_date_from_to()

    # ---------------------------------------------------------------- the days
    def _day_count_decision(self):
        """What the approver took out of this request: (weekly days off, public
        holidays), or None when the request is counted the way its type says."""
        self.ensure_one()
        kind = self.work_entry_type_id
        if kind.count_days_as != 'calendar' or not self.employee_id \
                or not self.date_from or not self.date_to:
            return None
        counts_holidays = kind.include_public_holidays_in_duration
        if self.skip_weekly_offs:
            return True, self.skip_public_holidays or not counts_holidays
        if self.skip_public_holidays and counts_holidays:
            return False, True
        return None

    def _calendar_day_share(self, day, holiday_days):
        """What one day of a calendar-days request charges: a day, half a day at a
        half-day end, nothing when the type or the approver leaves the day out (a
        public holiday in ``holiday_days``, a day the employee does not work)."""
        self.ensure_one()
        kind = self.work_entry_type_id
        weekly_out, holidays_out = self._day_count_decision() \
            or (False, not kind.include_public_holidays_in_duration)
        if holidays_out and day in holiday_days:
            return 0
        calendar = self.resource_calendar_id or self.employee_id.resource_calendar_id
        if weekly_out and calendar and not calendar._works_on_date(day):
            return 0
        share = 1
        if self.work_entry_type_request_unit == 'half_day':
            if day == self.request_date_from and self.request_date_from_period == 'pm':
                share -= 0.5
            if day == self.request_date_to and self.request_date_to_period == 'am':
                share -= 0.5
        return share

    def _working_days_window(self):
        """The first and the last moment of the request as a working-days type has
        them: the hours of the employee's schedule. A calendar-days type centres a
        day of average length on noon instead (07:30 to 16:30 for nine hours), and
        working time read through that window loses the end of the last day."""
        self.ensure_one()
        first, last = self.request_date_from, self.request_date_to
        if self.source_leave_id or self.is_time_rule_trimmed or not first or not last:
            return self.date_from, self.date_to
        unit = self.work_entry_type_request_unit
        if unit == 'hour':
            hour_from, hour_to = self.request_hour_from, self.request_hour_to
            if not hour_from and not hour_to:
                hour_from, hour_to = self._get_hour_from_to(first, last)
        elif unit == 'half_day':
            periods = {'am': 'morning', 'pm': 'afternoon'}
            from_period = periods.get(self.request_date_from_period)
            to_period = periods.get(self.request_date_to_period)
            if first == last:
                hour_from, hour_to = self._get_hour_from_to(
                    first, last, from_period if from_period == to_period else None)
            else:
                hour_from = self._get_hour_from_to(first, first, from_period)[0]
                hour_to = self._get_hour_from_to(last, last, to_period)[1]
        else:
            hour_from, hour_to = self._get_hour_from_to(first, last)
        whose = self.employee_id or self
        return self._to_utc(first, hour_from, whose), self._to_utc(last, hour_to, whose)

    @api.depends('skip_weekly_offs', 'skip_public_holidays')
    def _compute_duration(self):
        super()._compute_duration()

    def _get_durations(self, check_work_entry_type=True, resource_calendar=None, additional_domain=None):
        result = super()._get_durations(
            check_work_entry_type=check_work_entry_type, resource_calendar=resource_calendar,
            additional_domain=additional_domain)
        decisions = {leave: leave._day_count_decision() for leave in self}
        decisions = {leave: decision for leave, decision in decisions.items() if decision}
        if decisions:
            result.update(self._get_decided_durations(
                decisions, check_work_entry_type, resource_calendar, additional_domain))
        return result

    def _get_decided_durations(self, decisions, check_work_entry_type, resource_calendar, additional_domain):
        """The (days, hours) of the requests in ``decisions``, counted the way Odoo
        counts a type that is set up like the decision:

        * weekly days off left out -> a working-days type; its public holidays are
          counted or not as the decision says
        * only the public holidays left out -> a calendar-days type whose
          "Public Holiday Included" is off

        ``self`` is the whole batch being computed: Odoo leaves the batch's own
        leave lines out of the working time, and so does this."""
        batch = self.filtered('employee_id')
        domain = Domain([
            ('count_as', '=', 'absence'),
            ('company_id', 'in', self.env.companies.ids + self.env.context.get('allowed_company_ids', [])),
            '|', ('holiday_id', '=', False), ('holiday_id', 'not in', batch.ids)])
        if additional_domain:
            domain &= Domain(additional_domain)

        employees_by_key = defaultdict(lambda: self.env['hr.employee'])
        windows = {}
        for leave, (weekly_out, holidays_out) in decisions.items():
            calendar = resource_calendar or leave.resource_calendar_id
            windows[leave] = leave._working_days_window() if weekly_out else (leave.date_from, leave.date_to)
            employees_by_key[(*windows[leave], holidays_out, calendar)] |= leave.employee_id
        work_time = {
            key: employees.with_context(compute_leaves=key[2])._list_work_time_per_day(
                key[0], key[1], domain=domain, calendar=key[3])
            for key, employees in employees_by_key.items()}
        work_days = {
            key: employees._get_work_days_data_batch(
                key[0], key[1], compute_leaves=key[2], domain=domain, calendar=key[3])
            for key, employees in employees_by_key.items()}

        first_days = [leave.request_date_from for leave in self if leave.request_date_from]
        last_days = [leave.request_date_to for leave in self if leave.request_date_to]
        public_holidays = self.env['resource.calendar.leaves']
        if first_days and last_days:
            public_holidays = public_holidays.search([
                ('resource_id', '=', False),
                ('company_id', 'in', self.company_id.ids),
                ('date_from', '<=', max(last_days)),
                ('date_to', '>=', min(first_days))])
        holiday_dates = defaultdict(set)
        for holiday in public_holidays:
            first = holiday.date_from.date()
            last = first + timedelta(days=(holiday.date_to.date() - first).days + 1)
            for day in rrule.rrule(rrule.DAILY, dtstart=first, until=last):
                holiday_dates[holiday.company_id.id].add(day.date())

        result = {}
        for leave, (weekly_out, holidays_out) in decisions.items():
            calendar = resource_calendar or leave.resource_calendar_id
            starts, ends = windows[leave]
            key = (starts, ends, holidays_out, calendar)
            employee = leave.employee_id
            unit = leave.work_entry_type_request_unit
            its_holidays = public_holidays.filtered(lambda h: (
                h.calendar_id == calendar or not h.calendar_id) and h.company_id == leave.company_id)
            if not weekly_out:
                result[leave.id] = leave._calendar_days_without_holidays(
                    calendar, its_holidays, holiday_dates[leave.company_id.id],
                    work_time[key][employee.id], work_days[key][employee.id])
                continue
            working_time = leave.work_entry_type_id.count_as == 'working_time'
            if calendar._is_flexible() and leave.request_date_to == leave.request_date_from:
                hours = leave._subtract_public_holidays(
                    its_holidays if holidays_out else self.env['resource.calendar.leaves'])
                if unit != 'hour' and not public_holidays:
                    half = unit == 'half_day' and leave.request_date_from_period == leave.request_date_to_period
                    days = 0.5 if half else 1
                else:
                    days = hours / 24
            elif unit == 'day' and check_work_entry_type:
                per_day = work_time[key][employee.id]
                days = len(per_day)
                hours = sum(day[1] for day in per_day)
                if (hours, days) == (0, 0) and working_time:
                    days = (leave.request_date_to - leave.request_date_from).days + 1
                    hours_per_day = calendar.hours_per_day if calendar \
                        else employee.sudo().resource_calendar_id.hours_per_day
                    hours = days * (hours_per_day or HOURS_PER_DAY)
            else:
                data = work_days[key][employee.id]
                hours, days = data['hours'], data['days']
                if (hours, days) == (0, 0) and working_time:
                    hours = ceil((ends - starts).total_seconds()) / 3600
            if unit == 'day' and check_work_entry_type:
                if (leave.is_time_rule_trimmed or leave.source_leave_id) and hours > 0:
                    hours_per_day = (calendar.hours_per_day if calendar else None) \
                        or employee.sudo().resource_calendar_id.hours_per_day or HOURS_PER_DAY
                    days = hours / hours_per_day
                else:
                    days = ceil(days)
            elif unit == 'half_day':
                days = float_round(days, precision_rounding=0.5)
            result[leave.id] = (days, hours)
        return result

    def _calendar_days_without_holidays(self, calendar, its_holidays, holiday_dates, per_day, data):
        """Every day of the request but its public holidays: what Odoo counts for
        a calendar-days type with "Public Holiday Included" off."""
        self.ensure_one()
        start, end = self.request_date_from, self.request_date_to
        day_start, day_end = self.employee_id.sudo()._get_hours_for_date(start, count_non_working_days=True)
        if self.work_entry_type_request_unit == 'day':
            days = ceil(self._subtract_public_holidays(its_holidays) / 24)
            return days, days * (day_end - day_start)

        hours, days = data['hours'], data['days']
        if calendar._is_flexible():
            return days, hours
        worked = {day[0] for day in per_day}
        every = {start + timedelta(days=offset) for offset in range((end - start).days + 1)}
        off = every - worked - holiday_dates
        if not off:
            return days, hours
        if start == end:
            day_hours = min(day_end, self.request_hour_to) - max(day_start, self.request_hour_from)
            hours += max(0, day_hours)
            days += day_hours / calendar.hours_per_day
            off.discard(start)
        else:
            if start in off:
                days += 0.5 if self.request_date_from_period == 'pm' else 1
                hours += max(0, day_end - max(day_start, self.request_hour_from))
                off.discard(start)
            if end in off:
                days += 1 if self.request_date_to_period == 'pm' else 0.5
                hours += max(0, min(day_end, self.request_hour_to) - day_start)
                off.discard(end)
        days += len(off)
        hours += len(off) * calendar.hours_per_day
        return days, hours
