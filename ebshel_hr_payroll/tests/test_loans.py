# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from datetime import date

from odoo.exceptions import AccessError, UserError

from odoo.tests import tagged

from .common import PayrollCommon


@tagged('post_install', '-at_install')
class TestLoans(PayrollCommon):

    def _loan(self, employee, amount, **values):
        loan = self.env['hr.loan'].create({
            'employee_id': employee.id, 'amount': amount, 'first_due': date(2026, 11, 1), **values})
        loan.action_submit()
        loan.action_approve()
        loan.action_disburse()
        return loan

    def test_advance_recovered_in_one_go(self):
        loan = self._loan(self.emp_a, 6000.0)
        self.assertEqual(loan.state, 'running')
        self.assertTrue(loan.name.startswith('ADV/'))
        slip = self._slip(self.emp_a)
        self.assertEqual(self._amounts(slip)['ADVANCE'], 6000.0)
        self.assertEqual(slip.net_amount, 23700.0 - 6000.0)
        slip.action_confirm()
        self.assertEqual(loan.state, 'closed')
        self.assertEqual(loan.balance_amount, 0.0)
        slip.action_draft()
        self.assertEqual(loan.state, 'running', "a payslip set back to draft gives the instalment back")
        self.assertEqual(loan.line_ids.state, 'due')

    def test_loan_in_instalments(self):
        loan = self._loan(self.emp_b, 10000.0, kind='loan', repay='emi', instalments=3)
        self.assertEqual(loan.line_ids.mapped('amount'), [3333.0, 3333.0, 3334.0])
        self.assertEqual([d.month for d in loan.line_ids.mapped('date_due')], [11, 12, 1])
        slip = self._slip(self.emp_b)
        self.assertEqual(self._amounts(slip)['LOAN'], 3333.0, "only the instalment of the month")
        slip.action_confirm()
        self.assertEqual(loan.paid_amount, 3333.0)
        self.assertEqual(loan.progress, 33)

    def test_one_instalment_on_one_payslip(self):
        self._loan(self.emp_a, 3000.0)
        first = self._slip(self.emp_a)
        second = self._slip(self.emp_a, period=(date(2026, 11, 16), date(2026, 11, 30)))
        self.assertIn('ADVANCE', self._amounts(first))
        self.assertNotIn('ADVANCE', self._amounts(second), "the instalment is on the other payslip")

    def test_reducing_balance_interest(self):
        loan = self._loan(self.emp_a, 12000.0, kind='loan', repay='emi', instalments=12,
                          interest_method='reducing', interest_rate=12.0)
        self.assertEqual(len(loan.line_ids), 12)
        self.assertAlmostEqual(sum(loan.line_ids.mapped('principal')), 12000.0, places=2)
        self.assertAlmostEqual(loan.interest_amount, 794.3, delta=1.0, msg="1% a month on the reducing balance: 12 x 1,066.19")
        self.assertGreater(loan.line_ids[0].interest, loan.line_ids[-1].interest)

    def test_postpone_and_pay_back_part_directly(self):
        loan = self._loan(self.emp_b, 9000.0, kind='loan', repay='emi', instalments=3)
        loan.action_postpone()
        self.assertEqual(loan.line_ids[0].date_due, date(2026, 12, 1))
        self.assertFalse(self._slip(self.emp_b).input_line_ids, "nothing falls due in November now")
        settle = self.env['hr.loan.settle'].create({'loan_id': loan.id, 'mode': 'direct', 'amount': 4000.0})
        settle.action_apply()
        self.assertEqual(loan.paid_amount, 4000.0)
        self.assertEqual(loan.balance_amount, 5000.0)
        self.assertEqual(len(loan.line_ids), 4, "the part of an instalment not paid falls due later")
        settle = self.env['hr.loan.settle'].create({'loan_id': loan.id, 'mode': 'plan', 'instalments': 5,
                                                    'first_due': date(2027, 2, 1)})
        settle.action_apply()
        due = loan.line_ids.filtered(lambda l: l.state == 'due')
        self.assertEqual(len(due), 5)
        self.assertAlmostEqual(sum(due.mapped('amount')), 5000.0)

    def test_limits(self):
        self.company.write({'payroll_advance_limit_percent': 50.0, 'payroll_single_advance': True})
        too_much = self.env['hr.loan'].create({'employee_id': self.emp_a.id, 'amount': 13000.0})
        with self.assertRaises(UserError):
            too_much.action_submit()
        self._loan(self.emp_a, 5000.0)
        second = self.env['hr.loan'].create({'employee_id': self.emp_a.id, 'amount': 1000.0})
        with self.assertRaises(UserError):
            second.action_submit()

    def test_employee_asks_but_cannot_approve(self):
        Loan = self.env['hr.loan'].with_user(self.user_a)
        mine = Loan.create({'amount': 2000.0, 'reason': 'School fees'})
        self.assertEqual(mine.employee_id, self.emp_a)
        mine.action_submit()
        self.assertEqual(mine.state, 'submitted')
        with self.assertRaises(AccessError):
            mine.action_approve()
        with self.assertRaises(AccessError):
            Loan.create({'amount': 100.0, 'employee_id': self.emp_b.id})
        mine.sudo().action_approve()
        with self.assertRaises(AccessError):
            mine.write({'amount': 9000.0})
        self.assertTrue(mine.with_user(self.user_a).line_ids, "the employee sees their instalments")
