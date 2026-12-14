# Part of ebshel_time_off_calendar. See LICENSE file for full copyright and licensing details.
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.fields import Domain

UPCOMING = 6            # public holidays listed beside the calendar
UPCOMING_DAYS = 370     # how far ahead they are looked for
OFF_TODAY = 40          # people listed as off today; the count is always the real one


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    # ------------------------------------------------------------ days off
    @api.model
    def get_unusual_days(self, date_from, date_to=None):
        """Odoo shades the days off of the viewer's own working schedule. A viewer
        with no employee record - an administrator, an HR clerk who is not on the
        payroll - has no schedule, and Odoo then counted EVERY day as a day off:
        the whole calendar grey, the weekly day off and the public holidays lost
        in it. They get the company's working hours instead."""
        if self.env.context.get('employee_id') or self.env.user.employee_id:
            return super().get_unusual_days(date_from, date_to)
        return self._company_unusual_days(date_from, date_to) \
            or super().get_unusual_days(date_from, date_to)

    @api.model
    def _company_unusual_days(self, date_from, date_to=None):
        """The days off of the company's working hours, or None without them."""
        calendar = self.env.company.resource_calendar_id
        if not calendar:
            return None
        start = fields.Datetime.to_datetime(date_from).date()
        end = fields.Datetime.to_datetime(date_to).date() if date_to else start
        return calendar._get_unusual_days(
            datetime.combine(start, time.min, tzinfo=ZoneInfo('UTC')),
            datetime.combine(end, time.max, tzinfo=ZoneInfo('UTC')),
            self.env.company)

    # ------------------------------------------------------ public holidays
    @api.model
    def _calendar_tz(self):
        employee = self.env['hr.employee'].browse(self.env.context.get('employee_id') or [])
        name = (employee.exists() and employee.sudo()._get_tz()) or self.env.user.tz \
            or self.env.company.partner_id.tz or 'UTC'
        try:
            return ZoneInfo(name)
        except Exception:       # a time zone the system does not know
            return ZoneInfo('UTC')

    @api.model
    def _calendar_public_holidays(self, date_start, date_end):
        """The public holidays of the company - for everyone, or for the working
        hours the calendar is about - that touch [date_start, date_end]."""
        calendars = [False, self.env.company.resource_calendar_id.id]
        employee = self.env['hr.employee'].browse(self.env.context.get('employee_id') or [])
        if employee.exists():
            calendars.append(employee.sudo().resource_calendar_id.id)
        return self.env['resource.calendar.leaves'].sudo().search([
            ('resource_id', '=', False),
            ('company_id', 'in', [self.env.company.id, False]),
            ('calendar_id', 'in', calendars),
            ('date_from', '<=', date_end),
            ('date_to', '>=', date_start),
        ], order='date_from')

    @api.model
    def _holiday_days(self, holiday, tz):
        """The local days a public holiday covers. It is stored as the moments it
        starts and ends: midnight to 23:59:59, or to the next midnight."""
        first = holiday.date_from.replace(tzinfo=ZoneInfo('UTC')).astimezone(tz)
        last = holiday.date_to.replace(tzinfo=ZoneInfo('UTC')).astimezone(tz)
        if last.time() == time.min and last > first:
            last -= timedelta(seconds=1)
        day = first.date()
        while day <= last.date():
            yield day
            day += timedelta(days=1)

    @api.model
    def get_calendar_holidays(self, date_start, date_end):
        """{'2026-12-25': 'Christmas Day'} for the days the calendar shows."""
        start = fields.Datetime.to_datetime(date_start) - timedelta(days=1)
        end = fields.Datetime.to_datetime(date_end) + timedelta(days=1)
        tz = self._calendar_tz()
        days = {}
        for holiday in self._calendar_public_holidays(start, end):
            for day in self._holiday_days(holiday, tz):
                key = fields.Date.to_string(day)
                days[key] = ' / '.join(filter(None, [days.get(key), holiday.name]))
        return days

    # ------------------------------------------------------------- today
    @api.model
    def _waiting_for_me_domain(self):
        """Odoo's own "Waiting For Me" filter, for the person asking - or None
        when they approve nobody's time off."""
        user = self.env.user
        uid = user.id
        if user.has_group('hr_holidays.group_hr_holidays_user'):
            return Domain([
                ('state', 'in', ['confirm', 'validate1']),
                '|', ('employee_id.user_id', '!=', uid),
                '|', '&', ('state', '=', 'confirm'),
                          ('work_entry_type_id.leave_validation_type', '=', 'hr'),
                     ('state', '=', 'validate1')])
        if user.has_group('hr_holidays.group_hr_holidays_responsible'):
            return Domain([
                ('state', '=', 'confirm'),
                '|', ('employee_id.user_id', '!=', uid),
                '&', ('employee_id.user_id', '=', uid),
                     ('employee_id.leave_manager_id', '=', uid)])
        return None

    @api.model
    def get_calendar_today(self):
        """What the panel beside the calendar says about now: who is off today,
        what waits for this person's approval, the public holidays coming up."""
        tz = self._calendar_tz()
        today = datetime.now(tz).date()
        companies = self.env.companies.ids

        # who is off - through the report the calendar itself reads, so each
        # person sees exactly the colleagues the calendar shows them
        Report = self.env['hr.leave.report.calendar']
        off_domain = [('request_date_from', '<=', today), ('request_date_to', '>=', today),
                      ('state', 'not in', ['refuse', 'cancel']),
                      ('employee_id.active', '=', True), ('company_id', 'in', companies + [False])]
        off = Report.browse()
        if Report.has_access('read'):
            off = Report.search(off_domain, order='request_date_to, employee_id')
        officer = self.env.user.has_group('hr_holidays.group_hr_holidays_user')
        people, seen = [], set()
        for row in off:
            if row.employee_id.id in seen:
                continue
            seen.add(row.employee_id.id)
            if len(people) < OFF_TODAY:
                people.append({
                    'id': row.id,
                    'employee': row.employee_id.name or '',
                    # the kind of leave is the officers' to see, as in Odoo
                    'type': row.sudo().work_entry_type_id.name if officer else '',
                    'until': fields.Date.to_string(row.request_date_to),
                    'pending': row.state in ('confirm', 'validate1'),
                })

        waiting = self._waiting_for_me_domain()
        pending = False
        if waiting is not None:
            pending = self.search_count(
                waiting & Domain('employee_id.company_id', 'in', companies))

        start = datetime.combine(today, time.min, tz).astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
        coming = []
        for holiday in self._calendar_public_holidays(
                start, start + timedelta(days=UPCOMING_DAYS)):
            days = [d for d in self._holiday_days(holiday, tz) if d >= today]
            if not days:
                continue
            coming.append({
                'id': holiday.id, 'name': holiday.name or '',
                'date': fields.Date.to_string(days[0]),
                'last': fields.Date.to_string(days[-1]),
                'in_days': (days[0] - today).days,
            })
            if len(coming) == UPCOMING:
                break
        return {
            'today': fields.Date.to_string(today),
            'off': people,
            'off_count': len(seen),
            'pending': pending,
            'upcoming': coming,
        }
