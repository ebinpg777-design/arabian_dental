# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
"""What a person is paid is for those who run the payroll. An HR administrator
without a payroll right keeps the whole employee - and none of the pay."""
from datetime import date

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import PayrollCommon

PAY_FIELDS = ('wage', 'payroll_structure_id', 'salary_line_ids', 'pay_mode')


@tagged('post_install', '-at_install')
class TestSalaryPrivacy(PayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr_admin = new_test_user(
            cls.env, login='hr_admin_no_pay', groups='base.group_user,hr.group_hr_manager')
        cls.hr_officer = new_test_user(
            cls.env, login='hr_officer_no_pay', groups='base.group_user,hr.group_hr_user')
        cls.pay_admin = new_test_user(
            cls.env, login='pay_admin', groups='base.group_user,ebshel_hr_payroll.group_payroll_manager')
        cls.form = cls.env.ref('hr.view_employee_form')

    def _arch(self, user):
        return self.env['hr.employee'].with_user(user).get_view(self.form.id, 'form')['arch']

    # ------------------------------------------------------------ reading
    def test_an_hr_administrator_without_payroll_cannot_read_the_pay(self):
        for user in (self.hr_admin, self.hr_officer):
            employee = self.emp_a.with_user(user)
            for name in PAY_FIELDS + ('salary_preview',):
                with self.assertRaises(AccessError, msg='%s read %s' % (user.login, name)):
                    employee.read([name])
            version = self.emp_a.version_id.with_user(user)
            for name in PAY_FIELDS:
                with self.assertRaises(AccessError, msg='%s read version %s' % (user.login, name)):
                    version.read([name])
            with self.assertRaises(AccessError):
                self.env['hr.version.salary.line'].with_user(user).search([]).mapped('amount')
            with self.assertRaises(AccessError):
                self.env['hr.payslip'].with_user(user).search([])

    def test_they_cannot_search_or_group_on_it_either(self):
        Employee = self.env['hr.employee'].with_user(self.hr_admin)
        with self.assertRaises(AccessError):
            Employee.search([('wage', '>', 0)])
        with self.assertRaises(AccessError):
            Employee.read_group([], ['wage:sum'], ['department_id'])

    def test_they_cannot_write_it(self):
        with self.assertRaises(AccessError):
            self.emp_a.with_user(self.hr_admin).write({'wage': 1.0})
        with self.assertRaises(AccessError):
            self.emp_a.with_user(self.hr_admin).write({'pay_mode': 'bank'})

    # ------------------------------------------------------------ the form
    def test_the_form_shows_the_pay_to_payroll_users_only(self):
        marks = ('name="salary_setup"', 'name="salary_title"', 'name="wage"', 'for="wage"',
                 'name="payslip_count"',
                 'name="salary_line_ids"', 'name="salary_preview"', 'name="loan_balance"')
        # the Payroll tab is Odoo's, for HR administrators: a payroll administrator is one
        seen = self._arch(self.pay_admin)
        for mark in marks:
            self.assertIn(mark, seen, 'a payroll administrator sees %s' % mark)
        for user in (self.hr_admin, self.hr_officer):
            hidden = self._arch(user)
            for mark in marks:
                self.assertNotIn(mark, hidden, '%s must not see %s' % (user.login, mark))

    def test_the_rest_of_the_payroll_tab_stays_for_the_hr_administrator(self):
        arch = self._arch(self.hr_admin)
        self.assertIn('name="payroll_information"', arch)
        self.assertIn('name="resource_calendar_id"', arch)
        self.assertIn('name="contract_date_start"', arch)

    # ------------------------------------------------------------ their own work
    def test_they_still_read_and_change_the_employee(self):
        employee = self.emp_a.with_user(self.hr_admin)
        self.assertEqual(employee.name, 'Asha Test')
        employee.write({'job_title': 'Ceramist'})
        self.assertEqual(self.emp_a.job_title, 'Ceramist')
        created = self.env['hr.employee'].with_user(self.hr_admin).create({'name': 'Chitra New'})
        self.assertTrue(created.id)
        self.assertFalse(created.sudo().payroll_structure_id)

    def test_a_new_version_made_by_them_carries_the_pay(self):
        before = self.emp_a.version_id
        new = self.emp_a.with_user(self.hr_admin).create_version({'date_version': date(2026, 12, 1)})
        new = new.sudo()
        self.assertNotEqual(new, before)
        self.assertEqual(new.wage, before.wage)
        self.assertEqual(new.payroll_structure_id, before.payroll_structure_id)
        self.assertEqual(new.pay_mode, before.pay_mode)
        self.assertEqual(new._salary_amounts(), before._salary_amounts())
        self.assertTrue(new._salary_amounts())

    def test_a_template_gives_its_pay_only_through_a_payroll_user(self):
        template = self.env['hr.version'].create({
            'name': 'Technician template', 'wage': 33333.0, 'pay_mode': 'cheque',
            'payroll_structure_id': self.structure.id})
        Version = self.env['hr.version']
        taken = Version.with_user(self.hr_admin).get_values_from_contract_template(
            template.with_user(self.hr_admin))
        for name in ('wage', 'pay_mode', 'payroll_structure_id'):
            self.assertNotIn(name, taken)
        taken = Version.with_user(self.pay_admin).get_values_from_contract_template(
            template.with_user(self.pay_admin))
        self.assertEqual(taken.get('wage'), 33333.0)
        self.assertEqual(taken.get('pay_mode'), 'cheque')

    # ------------------------------------------------------------ payroll keeps it
    def test_payroll_users_read_it_and_the_administrator_sets_it(self):
        officer = self.emp_a.with_user(self.officer)
        self.assertEqual(officer.wage, 24000.0)
        self.assertTrue(officer.salary_line_ids)
        self.assertEqual(officer.salary_preview['gross'] > 0, True)
        line = self.emp_a.with_user(self.pay_admin).salary_line_ids[:1]
        line.amount = line.amount + 100.0
        self.emp_a.with_user(self.pay_admin).write({'wage': 25000.0, 'pay_mode': 'bank'})
        self.assertEqual(self.emp_a.wage, 25000.0)

    def test_a_salary_structure_still_counts_its_people_for_hr(self):
        structure = self.structure.with_user(self.hr_admin)
        self.assertEqual(structure.employee_count, self.structure.employee_count)
        self.assertGreaterEqual(structure.employee_count, 2)
