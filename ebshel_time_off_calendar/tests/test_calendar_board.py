# Part of ebshel_time_off_calendar. See LICENSE file for full copyright and licensing details.
from datetime import datetime, timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCalendarBoard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.partner_id.tz = 'Asia/Kolkata'
        G = cls.env.ref
        cls.officer = cls.env['res.users'].create({
            'name': 'TOC Officer', 'login': 'toc_officer', 'tz': 'Asia/Kolkata',
            'group_ids': [(6, 0, [G('base.group_user').id, G('hr_holidays.group_hr_holidays_user').id])]})
        cls.clerk = cls.env['res.users'].create({
            'name': 'TOC Clerk', 'login': 'toc_clerk', 'tz': 'Asia/Kolkata',
            'group_ids': [(6, 0, [G('base.group_user').id, G('hr_holidays.group_hr_holidays_employee').id])]})
        # a holiday the way Odoo stores one for India: midnight to midnight, local
        cls.holiday = cls.env['resource.calendar.leaves'].create({
            'name': 'TOC Founders Day', 'company_id': cls.company.id, 'calendar_id': False,
            'date_from': datetime(2031, 12, 24, 18, 30), 'date_to': datetime(2031, 12, 25, 18, 29, 59)})
        cls.two_days = cls.env['resource.calendar.leaves'].create({
            'name': 'TOC Harvest', 'company_id': cls.company.id, 'calendar_id': False,
            'date_from': datetime(2032, 1, 13, 18, 30), 'date_to': datetime(2032, 1, 15, 18, 30)})

    def test_public_holidays_by_day_in_local_time(self):
        days = self.env['hr.leave'].with_user(self.officer).get_calendar_holidays(
            '2031-11-30 18:30:00', '2032-01-31 18:30:00')
        self.assertEqual(days.get('2031-12-25'), 'TOC Founders Day')
        self.assertNotIn('2031-12-24', days, "18:30 UTC on the 24th is the 25th in India")
        self.assertEqual([d for d in days if days[d] == 'TOC Harvest'], ['2032-01-14', '2032-01-15'],
                         "a holiday ending at midnight does not take the next day")

    def test_a_viewer_without_an_employee_gets_the_company_week(self):
        """Odoo shaded every day for a viewer with no employee record."""
        Leave = self.env['hr.leave'].with_user(self.clerk)
        self.assertFalse(self.clerk.employee_id)
        days = Leave.get_unusual_days('2031-12-21 00:00:00', '2031-12-27 00:00:00')
        working = [d for d, off in days.items() if not off]
        self.assertTrue(working, "some days of the week are working days")
        self.assertTrue(days.get('2031-12-25'), "the public holiday is a day off")
        weekdays = {fields.Date.to_date(d).weekday() for d in working}
        company_days = {int(a.dayofweek) for a in self.company.resource_calendar_id.attendance_ids}
        self.assertTrue(weekdays <= company_days)
        overview = self.env['hr.leave.report.calendar'].with_user(self.clerk).get_unusual_days(
            '2031-12-21 00:00:00', '2031-12-27 00:00:00')
        self.assertEqual(overview, days, "the Overview calendar asks its own model")

    def test_a_viewer_with_an_employee_keeps_odoos_answer(self):
        employee = self.env['hr.employee'].create({'name': 'TOC Worker', 'user_id': self.officer.id})
        mine = self.env['hr.leave'].with_user(self.officer).get_unusual_days('2031-12-21 00:00:00', '2031-12-27 00:00:00')
        odoo = employee.with_user(self.officer)._get_unusual_days('2031-12-21 00:00:00', '2031-12-27 00:00:00')
        self.assertEqual(mine, odoo)

    def test_the_panel_says_who_is_off_today_and_what_waits(self):
        today = fields.Date.context_today(self.env['hr.leave'].with_user(self.officer))
        work_type = self.env['hr.work.entry.type'].create({
            'name': 'TOC Leave', 'code': 'TOC Leave', 'count_as': 'absence',
            'requires_allocation': False, 'request_unit': 'day', 'unit_of_measure': 'day',
            'leave_validation_type': 'hr'})
        people = self.env['hr.employee'].create([{'name': 'TOC Away %s' % i} for i in range(2)])
        Leave = self.env['hr.leave'].sudo().with_context(mail_create_nolog=True, tracking_disable=True)
        away = Leave.create({'employee_id': people[0].id, 'work_entry_type_id': work_type.id,
                             'request_date_from': today, 'request_date_to': today + timedelta(days=2)})
        asked = Leave.create({'employee_id': people[1].id, 'work_entry_type_id': work_type.id,
                              'request_date_from': today, 'request_date_to': today})
        # created as the superuser both come out approved: put one back to waiting
        away.write({'state': 'validate'})
        asked.write({'state': 'confirm'})
        board = self.env['hr.leave'].with_user(self.officer).get_calendar_today()
        names = {p['employee']: p for p in board['off']}
        self.assertIn('TOC Away 0', names)
        self.assertIn('TOC Away 1', names)
        self.assertEqual(names['TOC Away 0']['type'], 'TOC Leave', "an officer sees the kind of leave")
        self.assertFalse(names['TOC Away 0']['pending'])
        self.assertTrue(names['TOC Away 1']['pending'])
        self.assertGreaterEqual(board['pending'], 1, "the request waits for the officer")
        clerk = self.env['hr.leave'].with_user(self.clerk).get_calendar_today()
        self.assertIs(clerk['pending'], False, "somebody who approves nothing is not asked")
        for person in clerk['off']:
            self.assertEqual(person['type'], '', "the kind of leave is the officers' to see")

    def test_holidays_ahead_count_the_days(self):
        board = self.env['hr.leave'].with_user(self.officer).get_calendar_today()
        for holiday in board['upcoming']:
            self.assertGreaterEqual(holiday['in_days'], 0)
            self.assertEqual(fields.Date.to_date(holiday['date']) - fields.Date.to_date(board['today']),
                             timedelta(days=holiday['in_days']))

    def test_overview_comes_before_my_time_until_uninstalled(self):
        overview = self.env.ref('hr_holidays.menu_hr_holidays_dashboard')
        mine = self.env.ref('hr_holidays.menu_hr_holidays_my_leaves')
        self.assertLess(overview.sequence, mine.sequence)
        from odoo.addons.ebshel_time_off_calendar import uninstall_hook
        uninstall_hook(self.env)
        self.assertGreater(overview.sequence, mine.sequence, "Odoo's own order is put back")
