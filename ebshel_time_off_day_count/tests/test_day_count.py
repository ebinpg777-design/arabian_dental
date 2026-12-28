# Part of ebshel_time_off_day_count. See LICENSE file for full copyright and licensing details.
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, TransactionCase, tagged

SAT, SUN, MON, TUE, WED, THU, FRI = (date(2031, 12, day) for day in (20, 21, 22, 23, 24, 25, 26))
NEXT_SAT, NEXT_MON = date(2031, 12, 27), date(2031, 12, 29)


@tagged('post_install', '-at_install')
class TestDayCount(TransactionCase):
    """A six-day week (Sunday off) with a public holiday on Thursday the 25th."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        G = cls.env.ref
        cls.week = cls.env['resource.calendar'].create({
            'name': 'TDC six days', 'company_id': False,
            'hours_per_day': 9, 'hours_per_week': 54,
            'attendance_ids': [(5, 0, 0)] + [
                (0, 0, {'dayofweek': str(day), 'hour_from': 9, 'hour_to': 18}) for day in range(6)]})

        def user(login, group):
            return cls.env['res.users'].create({
                'name': login, 'login': login, 'tz': 'Asia/Kolkata',
                'group_ids': [(6, 0, [G('base.group_user').id, G(group).id])]})
        cls.officer = user('tdc_officer', 'hr_holidays.group_hr_holidays_user')
        cls.approver = user('tdc_approver', 'hr_holidays.group_hr_holidays_responsible')
        cls.worker = user('tdc_worker', 'hr_holidays.group_hr_holidays_employee')

        def employee(name, login=None):
            return cls.env['hr.employee'].create({
                'name': name, 'company_id': cls.company.id, 'tz': 'Asia/Kolkata',
                'resource_calendar_id': cls.week.id, 'leave_manager_id': cls.approver.id,
                'user_id': login.id if login else False})
        cls.asha = employee('TDC Asha', cls.worker)
        cls.binu = employee('TDC Binu')

        cls.env['resource.calendar.leaves'].create({
            'name': 'TDC holiday', 'company_id': cls.company.id, 'calendar_id': False,
            'date_from': datetime(2031, 12, 24, 18, 30), 'date_to': datetime(2031, 12, 25, 18, 29, 59)})

        def kind(code, count, holidays, unit):
            return cls.env['hr.work.entry.type'].create({
                'name': 'TDC %s' % code, 'code': 'TDC%s' % code, 'requires_allocation': False,
                'count_as': 'absence',
                'count_days_as': count, 'include_public_holidays_in_duration': holidays,
                'request_unit': unit, 'leave_validation_type': 'hr'})
        cls.kinds = {
            (count, holidays, unit): kind('%s%s%s' % (count[0], int(holidays), unit[0]), count, holidays, unit)
            for count in ('calendar', 'working') for holidays in (True, False) for unit in ('day', 'half_day')}

    def request(self, employee, kind, first, last, **more):
        return self.env['hr.leave'].create({
            'name': 'TDC', 'employee_id': employee.id, 'work_entry_type_id': kind.id,
            'request_date_from': first, 'request_date_to': last, **more})

    def asked(self, kind, first, last):
        """The employee's own request, waiting for approval."""
        leave = self.env['hr.leave'].with_user(self.worker).create({
            'name': 'TDC', 'employee_id': self.asha.id, 'work_entry_type_id': kind.id,
            'request_date_from': first, 'request_date_to': last})
        self.assertEqual(leave.state, 'confirm')
        return leave.with_user(self.env.user)

    def counted(self, kind, first, last, **more):
        """(days, hours) of such a request, or 'refused' when Odoo will not take
        it - a request that comes to no day at all."""
        try:
            with self.env.cr.savepoint():
                leave = self.request(self.asha, kind, first, last, **more)
        except ValidationError:
            return 'refused'
        figure = (leave.number_of_days, leave.number_of_hours)
        leave.unlink()
        return figure

    # ------------------------------------------------------------------ days
    def test_a_calendar_type_counts_every_day(self):
        both = self.kinds['calendar', True, 'day']
        self.assertEqual(self.request(self.asha, both, SAT, MON).number_of_days, 3,
                         "the Sunday between is charged")
        self.assertEqual(self.request(self.binu, both, TUE, NEXT_MON).number_of_days, 7)

    def test_the_approver_leaves_the_weekly_day_off_out(self):
        leave = self.request(self.asha, self.kinds['calendar', True, 'day'], SAT, MON)
        leave.with_user(self.approver).skip_weekly_offs = True
        self.assertEqual(leave.number_of_days, 2)
        self.assertEqual(leave.number_of_hours, 18)
        leave.with_user(self.approver).skip_weekly_offs = False
        self.assertEqual(leave.number_of_days, 3, "taken back, every day is charged again")

    def test_each_switch_leaves_out_its_own_days(self):
        kind = self.kinds['calendar', True, 'day']
        leave = self.request(self.asha, kind, TUE, NEXT_MON)      # a holiday and a Sunday inside
        self.assertEqual(leave.number_of_days, 7)
        leave.skip_public_holidays = True
        self.assertEqual(leave.number_of_days, 6)
        leave.skip_weekly_offs = True
        self.assertEqual(leave.number_of_days, 5)
        leave.skip_public_holidays = False
        self.assertEqual(leave.number_of_days, 6, "the holiday is a working day of the week: charged")

    def test_a_working_days_type_is_left_alone(self):
        leave = self.request(self.asha, self.kinds['working', True, 'day'], SAT, MON)
        self.assertEqual(leave.number_of_days, 2)
        leave.write({'skip_weekly_offs': True, 'skip_public_holidays': True})
        self.assertEqual(leave.number_of_days, 2)

    def test_counted_the_way_odoo_counts_the_matching_type(self):
        """Each decision gives the figure Odoo itself gives for a type set up that
        way - day by day and in half days, whatever the request looks like."""
        spans = {
            'over a Sunday': (SAT, MON, {}),
            'over the holiday': (WED, NEXT_SAT, {}),
            'holiday and Sunday': (TUE, NEXT_MON, {}),
            'starts on the day off': (SUN, TUE, {}),
            'ends on the day off': (FRI, date(2031, 12, 28), {}),
            'one working day': (MON, MON, {}),
            'the holiday alone': (THU, THU, {}),
        }
        halves = {
            'afternoon to morning': (SAT, MON, {'request_date_from_period': 'pm', 'request_date_to_period': 'am'}),
            'afternoon over the holiday': (WED, FRI, {'request_date_from_period': 'pm', 'request_date_to_period': 'pm'}),
        }
        # (the type asked on, what the approver ticks) -> the type Odoo counts alike
        same_as = [
            (('calendar', True), {'skip_weekly_offs': True}, ('working', True)),
            (('calendar', True), {'skip_weekly_offs': True, 'skip_public_holidays': True}, ('working', False)),
            (('calendar', True), {'skip_public_holidays': True}, ('calendar', False)),
            (('calendar', False), {'skip_weekly_offs': True}, ('working', False)),
            (('calendar', False), {'skip_public_holidays': True}, ('calendar', False)),
        ]
        for unit in ('day', 'half_day'):
            cases = dict(spans, **(halves if unit == 'half_day' else {}))
            for label, (first, last, more) in cases.items():
                for asked, ticks, alike in same_as:
                    with self.subTest(unit=unit, request=label, asked=asked, ticks=sorted(ticks)):
                        decided = self.counted(self.kinds[asked + (unit,)], first, last, **more, **ticks)
                        odoo = self.counted(self.kinds[alike + (unit,)], first, last, **more)
                        self.assertEqual(decided, odoo)

    def test_the_figures_of_a_week(self):
        """The parity above, pinned to numbers a person can check on a calendar."""
        for unit in ('day', 'half_day'):
            kind = self.kinds['calendar', True, unit]
            with self.subTest(unit=unit):
                self.assertEqual(self.counted(kind, SAT, MON)[0], 3)
                self.assertEqual(self.counted(kind, SAT, MON, skip_weekly_offs=True)[0], 2)
                self.assertEqual(self.counted(kind, WED, NEXT_SAT)[0], 4)
                self.assertEqual(self.counted(kind, WED, NEXT_SAT, skip_public_holidays=True)[0], 3)
                self.assertEqual(self.counted(kind, WED, NEXT_SAT, skip_weekly_offs=True)[0], 4)
        half = self.kinds['calendar', True, 'half_day']
        periods = {'request_date_from_period': 'pm', 'request_date_to_period': 'am'}
        self.assertEqual(self.counted(half, SAT, MON, **periods)[0], 2)
        self.assertEqual(self.counted(half, SAT, MON, skip_weekly_offs=True, **periods)[0], 1)

    # ------------------------------------------------------ the hours taken
    def working_time_left(self, day):
        """What the schedule still expects of the employee on that day."""
        tz = ZoneInfo('Asia/Kolkata')
        resource = self.asha.resource_id
        work = self.week._work_intervals_batch(
            datetime.combine(day, time.min, tzinfo=tz), datetime.combine(day, time.max, tzinfo=tz),
            resources_per_tz=resource._get_resources_per_tz())[resource.id]
        return ['%s-%s' % (start.astimezone(tz).strftime('%H:%M'), end.astimezone(tz).strftime('%H:%M'))
                for start, end, _records in work]

    def test_a_calendar_days_request_takes_the_whole_working_day(self):
        """Odoo centres such a request on noon - 07:30 to 16:30 here - and the end
        of a 09:00 to 18:00 day stayed working time on a day of leave."""
        self.assertEqual(self.working_time_left(MON), ['09:00-18:00'])
        for unit in ('day', 'half_day'):
            with self.subTest(unit=unit):
                leave = self.asked(self.kinds['calendar', True, unit], SAT, TUE)
                leave.with_user(self.officer).action_approve()
                self.assertEqual((leave.state, leave.number_of_days), ('validate', 4))
                self.assertEqual(leave.number_of_hours, 36, "four days of nine hours")
                for day in (SAT, MON, TUE):
                    self.assertEqual(self.working_time_left(day), [], day)
                leave.sudo().action_refuse()

    def test_half_a_day_leaves_the_other_half(self):
        kind = self.kinds['calendar', True, 'half_day']
        for period, left in (('am', ['12:00-18:00']), ('pm', ['09:00-12:00'])):
            with self.subTest(period=period):
                leave = self.env['hr.leave'].with_user(self.worker).create({
                    'name': 'TDC', 'employee_id': self.asha.id, 'work_entry_type_id': kind.id,
                    'request_date_from': MON, 'request_date_to': MON,
                    'request_date_from_period': period, 'request_date_to_period': period})
                leave.with_user(self.officer).action_approve()
                self.assertEqual(leave.number_of_days, 0.5)
                self.assertEqual(self.working_time_left(MON), left)
                leave.sudo().action_refuse()

    def test_a_working_days_request_is_as_it_was(self):
        leave = self.asked(self.kinds['working', True, 'day'], SAT, TUE)
        leave.with_user(self.officer).action_approve()
        self.assertEqual((leave.number_of_days, leave.number_of_hours), (3, 27))
        self.assertEqual(self.working_time_left(MON), [])

    # ----------------------------------------------------------- who decides
    def test_the_employee_cannot_leave_days_out_of_their_own_request(self):
        kind = self.kinds['calendar', True, 'day']
        leave = self.asked(kind, SAT, MON)
        with self.assertRaises(AccessError):
            leave.with_user(self.worker).skip_weekly_offs = True
        with self.assertRaises(AccessError):
            self.env['hr.leave'].with_user(self.worker).create({
                'name': 'TDC', 'employee_id': self.asha.id, 'work_entry_type_id': kind.id,
                'request_date_from': TUE, 'request_date_to': TUE, 'skip_public_holidays': True})
        self.assertEqual(leave.number_of_days, 3)
        # a value that changes nothing is not a decision
        leave.with_user(self.worker).write({'skip_weekly_offs': False, 'name': 'TDC again'})

    def test_the_approver_and_the_officer_decide(self):
        leave = self.request(self.asha, self.kinds['calendar', True, 'day'], SAT, MON)
        self.assertFalse(leave.with_user(self.worker).can_decide_day_count)
        self.assertTrue(leave.with_user(self.approver).can_decide_day_count)
        self.assertTrue(leave.with_user(self.officer).can_decide_day_count)
        leave.with_user(self.officer).skip_weekly_offs = True
        self.assertEqual(leave.number_of_days, 2)
        other = self.env['res.users'].create({
            'name': 'tdc_other', 'login': 'tdc_other',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('hr_holidays.group_hr_holidays_responsible').id])]})
        self.assertFalse(leave.with_user(other).can_decide_day_count, "an approver of other people")

    def test_an_approved_request_is_counted_again_and_the_change_is_written(self):
        leave = self.asked(self.kinds['calendar', True, 'day'], SAT, MON)
        leave.with_user(self.officer).action_approve()
        self.assertEqual(leave.state, 'validate')
        self.env.flush_all()
        self.cr.precommit.run()

        def history():
            return leave.sudo().message_ids.filtered(lambda message: message.message_type == 'tracking')
        before = history()
        leave.with_user(self.approver).skip_weekly_offs = True
        self.env.flush_all()
        self.cr.precommit.run()
        self.assertEqual(leave.number_of_days, 2)
        self.assertEqual(len(history() - before), 1, "the decision is in the request's history")

    # ------------------------------------------------------------- the screen
    def test_the_form_counts_again_at_the_tick(self):
        leave = self.request(self.asha, self.kinds['calendar', True, 'day'], TUE, NEXT_MON)
        with Form(leave.with_user(self.approver)) as form:
            self.assertEqual(form.number_of_days, 7)
            form.skip_weekly_offs = True
            self.assertEqual(form.number_of_days, 6)
            form.skip_public_holidays = True
            self.assertEqual(form.number_of_days, 5)
        self.assertEqual(leave.number_of_days, 5)
        with self.assertRaises(AssertionError, msg="read-only for the employee"):
            with Form(leave.with_user(self.worker)) as form:
                form.skip_weekly_offs = False

    def test_the_switches_show_only_on_a_calendar_type(self):
        arch = self.env['hr.leave'].get_view(
            self.env.ref('hr_holidays.hr_leave_view_form').id, 'form')['arch']
        self.assertIn('name="skip_weekly_offs"', arch)
        self.assertIn("work_entry_type_count_days_as != 'calendar'", arch)

    # ----------------------------------------------- a type goes to calendar
    def test_a_type_with_requests_can_go_to_calendar_days(self):
        kind = self.kinds['working', True, 'day']
        old = self.asked(kind, SAT, MON)
        old.with_user(self.officer).action_approve()
        self.assertEqual((old.state, old.number_of_days), ('validate', 2))

        kind.with_user(self.env.ref('base.user_admin')).count_days_as = 'calendar'    # Odoo alone refuses this

        self.assertTrue(old.skip_weekly_offs, "the old request keeps the count it was made with")
        self.assertEqual(old.number_of_days, 2)
        self.env.add_to_compute(old._fields['number_of_days'], old)
        self.assertEqual(old.number_of_days, 2, "also when Odoo counts it again")
        self.assertEqual(self.request(self.binu, kind, SAT, MON).number_of_days, 3,
                         "a new request is counted in calendar days")

    def test_old_requests_keep_their_public_holidays_too(self):
        for holidays, expected in ((True, 4), (False, 3)):
            kind = self.kinds['working', holidays, 'half_day']
            employee = self.asha if holidays else self.binu
            old = self.request(employee, kind, WED, NEXT_SAT)
            self.assertEqual(old.number_of_days, expected)
            kind.count_days_as = 'calendar'
            self.env.add_to_compute(old._fields['number_of_days'], old)
            self.assertEqual(old.number_of_days, expected)

    def test_going_back_to_working_days_is_still_refused(self):
        kind = self.kinds['calendar', True, 'day']
        self.request(self.asha, kind, SAT, MON)
        with self.assertRaises(ValidationError):
            kind.count_days_as = 'working'

    # ------------------------------------------------------------ the report
    def report(self, employee):
        """Time Off > Reporting > by Employee: {day: (days, hours)} of the employee's rows."""
        tz = ZoneInfo('Asia/Kolkata')
        rows = self.env['hr.leave.employee.report'].search_read(
            [('employee_id', '=', employee.id)],
            ['working_schedule_aligned_date_from', 'number_of_days', 'number_of_hours'])
        figures = {}
        for row in rows:
            day = row['working_schedule_aligned_date_from'].replace(tzinfo=UTC).astimezone(tz).date()
            days, hours = figures.get(day, (0, 0))
            figures[day] = (round(days + row['number_of_days'], 2), round(hours + row['number_of_hours'], 2))
        return figures

    def test_the_report_counts_every_day_of_a_calendar_days_request(self):
        """Odoo counts each day of a request through a draft that has no dates of its
        own; for a calendar-days type the draft took today, and the report failed
        (KeyError) as soon as such a request existed."""
        self.env['hr.leave.employee.report'].get_views([(False, 'pivot'), (False, 'search')])
        leave = self.request(self.asha, self.kinds['calendar', True, 'half_day'], SAT, NEXT_MON)
        self.assertEqual((leave.number_of_days, leave.number_of_hours), (10, 90))
        self.env['hr.leave.employee.report'].get_views([(False, 'pivot'), (False, 'search')])
        figures = self.report(self.asha)
        self.assertEqual(sorted(figures), [date(2031, 12, day) for day in range(20, 30)])
        self.assertEqual(set(figures.values()), {(1, 9)}, "the Sunday and the holiday are a day each")

    def test_the_report_leaves_out_the_days_the_approver_left_out(self):
        leave = self.request(self.binu, self.kinds['calendar', True, 'half_day'], TUE, NEXT_MON)
        leave.skip_weekly_offs = True
        figures = self.report(self.binu)
        self.assertNotIn(date(2031, 12, 28), figures, "the Sunday")
        self.assertEqual(figures[THU], (1, 9), "the holiday is a working day of the week")
        self.assertEqual(sum(days for days, _hours in figures.values()), leave.number_of_days)
        leave.skip_public_holidays = True
        figures = self.report(self.binu)
        self.assertEqual(sorted(figures), [TUE, WED, FRI, NEXT_SAT, NEXT_MON])
        self.assertEqual(sum(days for days, _hours in figures.values()), leave.number_of_days)

    def test_the_report_halves_the_half_days(self):
        kind = self.kinds['calendar', True, 'half_day']
        self.request(self.asha, kind, SAT, MON, request_date_from_period='pm', request_date_to_period='am')
        self.request(self.binu, kind, NEXT_SAT, NEXT_SAT,
                     request_date_from_period='am', request_date_to_period='am')
        self.assertEqual({day: days for day, (days, _hours) in self.report(self.asha).items()},
                         {SAT: 0.5, SUN: 1, MON: 0.5})
        self.assertEqual({day: days for day, (days, _hours) in self.report(self.binu).items()},
                         {NEXT_SAT: 0.5})

    def test_the_report_adds_up_to_what_each_request_charges(self):
        spans = [(SAT, MON, {}), (TUE, NEXT_MON, {}), (SUN, TUE, {}), (THU, THU, {}),
                 (SAT, MON, {'request_date_from_period': 'pm', 'request_date_to_period': 'am'})]
        for (count, holidays, unit), kind in self.kinds.items():
            for first, last, more in spans:
                if more and unit != 'half_day':
                    continue
                with self.subTest(type=kind.name, first=first, last=last, **more):
                    try:
                        with self.env.cr.savepoint():
                            leave = self.request(self.asha, kind, first, last, **more)
                    except ValidationError:
                        continue    # a request of no day at all: Odoo refuses it
                    figures = self.report(self.asha)
                    self.assertAlmostEqual(sum(days for days, _hours in figures.values()),
                                           leave.number_of_days, places=2)
                    self.assertAlmostEqual(sum(hours for _days, hours in figures.values()),
                                           leave.number_of_hours, places=2)
                    leave.unlink()
