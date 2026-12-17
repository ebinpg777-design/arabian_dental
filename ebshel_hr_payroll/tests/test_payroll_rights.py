# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestPayrollRights(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.settings = new_test_user(cls.env, login='pr_settings', groups='base.group_system,hr.group_hr_manager')
        cls.payroll = new_test_user(
            cls.env, login='pr_payroll', groups='base.group_system,ebshel_hr_payroll.group_payroll_manager')
        cls.clerk = new_test_user(cls.env, login='pr_clerk', groups='base.group_user')
        cls.manager = cls.env.ref('ebshel_hr_payroll.group_payroll_manager')
        cls.officer = cls.env.ref('ebshel_hr_payroll.group_payroll_user')

    def test_settings_cannot_let_anybody_into_payroll(self):
        Users = self.env['res.users'].with_user(self.settings)
        Groups = self.env['res.groups'].with_user(self.settings)
        hr = self.env.ref('hr.group_hr_manager')
        for attempt in (
                lambda: Users.browse(self.settings.id).write({'group_ids': [(4, self.manager.id)]}),
                lambda: Users.browse(self.clerk.id).write({'group_ids': [(4, self.officer.id)]}),
                lambda: Users.create({'name': 'X', 'login': 'pr_x', 'group_ids': [(4, self.officer.id)]}),
                lambda: Groups.browse(self.manager.id).write({'user_ids': [(4, self.clerk.id)]}),
                lambda: Groups.browse(hr.id).write({'implied_ids': [(4, self.officer.id)]}),
                lambda: Groups.create({'name': 'Back door', 'implied_ids': [(4, self.officer.id)],
                                       'user_ids': [(4, self.clerk.id)]})):
            with self.assertRaises(AccessError), self.cr.savepoint():
                attempt()
            self.env.invalidate_all()
        self.assertFalse(self.clerk.has_group('ebshel_hr_payroll.group_payroll_user'))
        self.assertFalse(self.settings.has_group('ebshel_hr_payroll.group_payroll_user'))

    def test_every_other_right_is_still_given_in_settings(self):
        hr = self.env.ref('hr.group_hr_user')
        self.clerk.with_user(self.settings).write({'group_ids': [(4, hr.id)]})
        self.assertIn(hr, self.clerk.group_ids)
        self.payroll.with_user(self.settings).write({'group_ids': [(4, hr.id)]})
        self.assertIn(self.manager, self.payroll.group_ids, "who has it keeps it")

    def test_a_payroll_administrator_gives_it(self):
        self.clerk.with_user(self.payroll).write({'group_ids': [(4, self.officer.id)]})
        self.assertTrue(self.clerk.has_group('ebshel_hr_payroll.group_payroll_user'))
