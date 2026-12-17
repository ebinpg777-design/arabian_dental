# Part of ebshel_hr_employee_relieving. See LICENSE file for full copyright and licensing details.
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestRelieving(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.officer = new_test_user(cls.env, login='rel_officer', groups='hr.group_hr_user')
        cls.clerk = new_test_user(cls.env, login='rel_clerk', groups='base.group_user')
        cls.employee = cls.env['hr.employee'].create({'name': 'Leaving Person', 'user_id': cls.clerk.id})
        cls.junior = cls.env['hr.employee'].create({'name': 'Junior', 'parent_id': cls.employee.id})
        cls.reason = cls.env.ref('hr.departure_resigned')
        cls.today = fields.Date.context_today(cls.employee)

    def relieve(self, day, employee=None, user=None, remark=False):
        employee = (employee or self.employee).with_user(user or self.officer)
        action = employee.action_relieve()
        form = Form(self.env[action['res_model']].with_user(user or self.officer).with_context(action['context']))
        form.relieving_date = day
        form.reason_id = self.reason
        if remark:
            form.remark = remark
        return form.save().action_relieve()

    def test_relieved_today_is_archived_with_the_reason(self):
        self.assertFalse(self.employee.contract_date_start, "works without a contract")
        self.relieve(self.today, remark='Moved abroad\n<b>')
        self.assertFalse(self.employee.active)
        self.assertEqual(self.employee.relieving_date, self.today)
        self.assertEqual(self.employee.departure_reason_id, self.reason)
        self.assertIn('Moved abroad', self.employee.departure_description)
        self.assertNotIn('<b>', self.employee.departure_description)
        self.assertFalse(self.clerk.active, "their login is closed")
        self.assertFalse(self.junior.parent_id)

    def test_a_date_before_the_record_was_typed(self):
        day = self.today - relativedelta(months=8)
        self.relieve(day)
        self.assertFalse(self.employee.active)
        self.assertEqual((self.employee.relieving_date, self.employee.departure_date), (day, day))
        self.assertLess(min(self.employee.version_ids.mapped('date_version')), day)

    def test_a_date_to_come_archives_the_day_after(self):
        day = self.today + relativedelta(days=10)
        self.relieve(day)
        self.assertTrue(self.employee.active)
        self.assertTrue(self.clerk.active)
        self.assertEqual(self.employee.relieving_date, day)
        self.assertEqual(self.employee.departure_action_date, day + relativedelta(days=1))
        with self.assertRaises(UserError):
            self.employee.action_relieve()
        self.env['hr.employee.departure']._cron_apply_departure()
        self.assertTrue(self.employee.active, "not yet")

    def test_the_date_typed_on_the_profile_is_offered(self):
        day = self.today - relativedelta(days=3)
        self.employee.with_user(self.officer).relieving_date = day
        self.assertTrue(self.employee.active, "a date alone archives nobody")
        wizard = Form(self.env['hr.employee.relieve'].with_user(self.officer).with_context(
            default_employee_id=self.employee.id))
        self.assertEqual(wizard.relieving_date, day)
        self.assertEqual(wizard.login, 'rel_clerk')

    def test_undo(self):
        self.relieve(self.today)
        self.employee.with_user(self.officer).action_undo_relieving()
        self.assertTrue(self.employee.active)
        self.assertFalse(self.employee.relieving_date)
        self.assertFalse(self.employee.departure_id)
        self.assertFalse(self.clerk.active, "opening a login is for whoever manages users")
        self.relieve(self.today)
        self.assertFalse(self.employee.active)

    def test_a_departure_made_on_odoos_screen_sets_the_date(self):
        self.employee.version_id.date_version = self.today - relativedelta(years=1)
        day = self.today - relativedelta(days=2)
        departure = self.env['hr.employee.departure'].create({
            'employee_id': self.employee.id, 'departure_reason_id': self.reason.id, 'dismissal_date': day})
        self.assertEqual(self.employee.relieving_date, day)
        departure.departure_date = self.today
        self.assertEqual(self.employee.relieving_date, self.today)

    def test_who_may(self):
        with self.assertRaises(AccessError):
            self.env['hr.employee.relieve'].with_user(self.clerk).create({
                'employee_id': self.junior.id, 'reason_id': self.reason.id})
        mine = self.env['hr.employee'].create({'name': 'HR Officer', 'user_id': self.officer.id})
        with self.assertRaises(UserError):
            self.relieve(self.today, employee=mine)
        self.assertTrue(mine.active)
