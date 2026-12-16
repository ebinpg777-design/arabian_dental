# Part of ebshel_time_off_approval_limit. See LICENSE file for full copyright and licensing details.
from datetime import timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestApprovalLimit(TransactionCase):
    """An officer who approves time off up to today only: what is over or today's is
    theirs, what runs to a later date waits for the approver in charge."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        officer, limited = G('hr_holidays.group_hr_holidays_user'), G('ebshel_time_off_approval_limit.group_approve_up_to_today')

        def user(login, *groups):
            return cls.env['res.users'].create({
                'name': login, 'login': login, 'tz': 'Asia/Kolkata',
                'group_ids': [(6, 0, [G('base.group_user').id] + [g.id for g in groups])]})
        cls.desk = user('tal_desk', officer, limited)          # enters leave, approves up to today
        cls.officer = user('tal_officer', officer)             # an officer with no limit
        cls.boss = user('tal_boss', G('hr_holidays.group_hr_holidays_manager'))
        cls.approver = user('tal_approver', G('hr_holidays.group_hr_holidays_responsible'))

        def employee(name, login=None):
            return cls.env['hr.employee'].create({
                'name': name, 'company_id': cls.env.company.id, 'tz': 'Asia/Kolkata',
                'leave_manager_id': cls.approver.id, 'user_id': login.id if login else False})
        cls.asha = employee('TAL Asha')
        cls.desk_employee = employee('TAL Desk', cls.desk)

        def kind(code, validation):
            return cls.env['hr.work.entry.type'].create({
                'name': 'TAL %s' % code, 'code': 'TAL%s' % code, 'requires_allocation': False,
                # every day counts: the tests then do not care which weekday today is
                'count_as': 'absence', 'count_days_as': 'calendar', 'include_public_holidays_in_duration': True,
                'request_unit': 'day', 'leave_validation_type': validation})
        cls.by_officer = kind('HR', 'hr')
        cls.by_approver = kind('MGR', 'manager')
        cls.today = fields.Date.context_today(cls.env['hr.leave'].with_user(cls.desk))

    def day(self, offset):
        return self.today + timedelta(days=offset)

    def enter(self, user, first, last, employee=None, kind=None):
        """`first`/`last` in days from today."""
        return self.env['hr.leave'].with_user(user).create({
            'name': 'TAL', 'employee_id': (employee or self.asha).id,
            'work_entry_type_id': (kind or self.by_officer).id,
            'request_date_from': self.day(first), 'request_date_to': self.day(last)})

    # ------------------------------------------------------------------ entering
    def test_what_is_over_or_today_is_approved_as_it_is_entered(self):
        past = self.enter(self.desk, -9, -8)
        today = self.enter(self.desk, 0, 0)
        self.assertEqual((past.state, today.state), ('validate', 'validate'))
        self.assertFalse(past.approval_limit_note or today.approval_limit_note)

    def test_what_is_still_to_come_waits_for_the_approver(self):
        for first, last in ((1, 1), (20, 24), (-2, 3)):
            leave = self.enter(self.desk, first, last)
            self.assertEqual(leave.state, 'confirm', "%s to %s: not approved by the desk" % (first, last))
            self.assertFalse(leave.can_validate or leave.can_approve, "and no Approve button")
            self.assertIn('later date is approved by tal_approver', leave.approval_limit_note)
            with self.assertRaises(UserError):
                leave.action_approve()
            with self.assertRaises(UserError):
                leave.write({'state': 'validate'})
            leave.unlink()

    def test_the_administrator_approves_what_the_desk_entered(self):
        leave = self.enter(self.desk, 5, 6)
        boss_view = leave.with_user(self.boss)
        self.assertTrue(boss_view.can_validate)
        self.assertFalse(boss_view.approval_limit_note, "the note is for the limited reader only")
        boss_view.action_approve()
        self.assertEqual(leave.state, 'validate')

    def test_the_employees_approver_approves_a_request_of_their_own_kind(self):
        leave = self.enter(self.desk, 5, 6, kind=self.by_approver)
        self.assertEqual(leave.state, 'confirm')
        leave.with_user(self.approver).action_approve()
        self.assertEqual(leave.state, 'validate')

    def test_the_approver_in_charge_is_told(self):
        leave = self.enter(self.desk, 5, 6, kind=self.by_approver)
        told = leave.sudo().activity_ids.mapped('user_id')
        self.assertIn(self.approver, told, "an approval to do, for the employee's approver")

    # ------------------------------------------------------------------ later
    def test_it_becomes_theirs_on_its_last_day(self):
        leave = self.enter(self.desk, 1, 2)
        self.assertEqual(leave.state, 'confirm')
        with freeze_time(self.day(1)):
            leave.invalidate_recordset()
            self.assertFalse(leave.can_validate, "its last day is still to come")
        with freeze_time(self.day(2)):
            leave.invalidate_recordset()
            self.assertTrue(leave.can_validate)
            leave.action_approve()
        self.assertEqual(leave.state, 'validate')

    def test_an_approved_request_moved_past_today_waits_for_the_approver_again(self):
        leave = self.enter(self.desk, -3, -3)
        self.assertEqual(leave.state, 'validate')
        later = {'request_date_from': self.day(4), 'request_date_to': self.day(4)}
        with self.assertRaises(UserError, msg="Odoo: an approved request is set back first"):
            leave.write(later)
        leave.action_back_to_approval()
        self.assertEqual(leave.state, 'confirm')
        leave.write(later)
        self.assertFalse(leave.can_validate, "now it is still to come: not theirs")
        with self.assertRaises(UserError):
            leave.action_approve()
        leave.with_user(self.boss).action_approve()
        self.assertEqual(leave.state, 'validate')

    def test_their_own_time_off_is_not_theirs_to_approve(self):
        own = self.enter(self.desk, -2, -2, employee=self.desk_employee)
        self.assertEqual(own.state, 'confirm')
        self.assertFalse(own.can_validate)
        self.assertIn('Your own time off', own.approval_limit_note)
        own.with_user(self.boss).action_approve()
        self.assertEqual(own.state, 'validate')

    # ------------------------------------------------------------------ nobody else
    def test_an_officer_without_the_limit_works_as_before(self):
        leave = self.enter(self.officer, 5, 6)
        self.assertEqual(leave.state, 'validate', "Odoo approves what an officer enters")
        waiting = self.enter(self.desk, 7, 8)
        self.assertTrue(waiting.with_user(self.officer).can_validate)

    def test_refusing_and_resetting_are_not_limited(self):
        leave = self.enter(self.desk, 5, 6)
        self.assertTrue(leave.can_refuse)
        leave.action_refuse()
        self.assertEqual(leave.state, 'refuse')
