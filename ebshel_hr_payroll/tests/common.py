# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from datetime import date

from odoo.tests import TransactionCase, new_test_user


class PayrollCommon(TransactionCase):
    """A Monday-to-Saturday company calendar, a structure with Basic, HRA, an
    allowance, PF and a Loss of Pay line, and two employees paid from it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.payroll_absence_is_lop = False
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Six days', 'company_id': cls.company.id,
            'attendance_ids': [(0, 0, {
                'dayofweek': str(day), 'hour_from': 9.0, 'hour_to': 18.0,
            }) for day in range(6)],
        })
        ref = cls.env.ref
        cls.basic = ref('ebshel_hr_payroll.category_basic')
        cls.allowance = ref('ebshel_hr_payroll.category_allowance')
        cls.deduction = ref('ebshel_hr_payroll.category_deduction')
        cls.employer = ref('ebshel_hr_payroll.category_employer')
        cls.structure = cls.env['hr.payroll.structure'].create({
            'name': 'Test Monthly', 'day_basis': '30', 'lop_mode': 'prorate',
            'rule_ids': [
                (0, 0, {'name': 'Basic', 'code': 'BASIC', 'sequence': 10, 'category_id': cls.basic.id}),
                (0, 0, {'name': 'HRA', 'code': 'HRA', 'sequence': 20, 'category_id': cls.allowance.id}),
                (0, 0, {'name': 'Conveyance', 'code': 'CONV', 'sequence': 30, 'category_id': cls.allowance.id,
                        'amount_type': 'fixed', 'amount_fixed': 1500.0}),
                (0, 0, {'name': 'Provident Fund', 'code': 'PF', 'sequence': 300, 'category_id': cls.deduction.id,
                        'amount_type': 'formula', 'formula': "min(rules.BASIC, param('TEST_PF_CEILING')) * 0.12",
                        'rounding': 'nearest'}),
                (0, 0, {'name': 'PF Employer', 'code': 'PF_ER', 'sequence': 500, 'category_id': cls.employer.id,
                        'amount_type': 'percent', 'percent': 12.0, 'percent_base': 'min(rules.BASIC, 15000)'}),
                (0, 0, {'name': 'Loss of Pay', 'code': 'LOP', 'sequence': 400, 'category_id': cls.deduction.id,
                        'amount_type': 'formula', 'formula': 'lop_base / days.basis * days.unpaid',
                        'condition': 'lop_base > 0 and days.unpaid > 0', 'prorate': False}),
            ],
        })
        cls.env['hr.payroll.parameter'].create({
            'name': 'Test PF ceiling', 'code': 'TEST_PF_CEILING',
            'value_ids': [(0, 0, {'date_from': date(2014, 9, 1), 'value': 15000.0})],
        })
        cls.user_a = new_test_user(cls.env, login='pay_a', groups='base.group_user,ebshel_hr_payroll.group_payroll_self')
        cls.officer = new_test_user(cls.env, login='pay_officer', groups='base.group_user,ebshel_hr_payroll.group_payroll_user')
        cls.emp_a = cls._employee('Asha Test', 20000.0, 4000.0, user=cls.user_a)
        cls.emp_b = cls._employee('Biju Test', 12000.0, 2000.0)
        cls.nov = (date(2026, 11, 1), date(2026, 11, 30))

    @classmethod
    def _employee(cls, name, basic, hra, user=None, start=date(2024, 1, 1), structure=None):
        employee = cls.env['hr.employee'].create({
            'name': name, 'company_id': cls.company.id, 'resource_calendar_id': cls.calendar.id,
            'user_id': user.id if user else False, 'work_email': '%s@example.com' % name.split()[0].lower(),
            'contract_date_start': start, 'date_version': start, 'wage': basic + hra,
            'payroll_structure_id': (structure or cls.structure).id, 'pay_mode': 'cash',
        })
        rules = (structure or cls.structure).rule_ids
        employee.version_id.salary_line_ids = [(5, 0, 0)] + [
            (0, 0, {'rule_id': rules.filtered(lambda r: r.code == code).id, 'amount': amount})
            for code, amount in (('BASIC', basic), ('HRA', hra))
            if rules.filtered(lambda r: r.code == code)]
        return employee

    def _slip(self, employee, period=None, **values):
        first, last = period or self.nov
        slip = self.env['hr.payslip'].create({
            'employee_id': employee.id, 'date_from': first, 'date_to': last, **values})
        slip.action_compute()
        return slip

    @staticmethod
    def _amounts(slip):
        return {line.code: line.amount for line in slip.line_ids}
