# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import PayrollCommon


@tagged('post_install', '-at_install')
class TestPayslip(PayrollCommon):

    def test_full_month(self):
        slip = self._slip(self.emp_a)
        amounts = self._amounts(slip)
        self.assertEqual(slip.days_paid, 30.0)
        self.assertEqual(slip.days_lop, 0.0)
        self.assertEqual(amounts['BASIC'], 20000.0)
        self.assertEqual(amounts['HRA'], 4000.0)
        self.assertEqual(amounts['CONV'], 1500.0)
        self.assertEqual(amounts['PF'], 1800.0, "12% of the basic, capped at the ceiling parameter")
        self.assertEqual(amounts['PF_ER'], 1800.0)
        self.assertNotIn('LOP', amounts, "no unpaid day, no Loss of Pay line")
        self.assertEqual(slip.gross_amount, 25500.0)
        self.assertEqual(slip.deduction_amount, 1800.0)
        self.assertEqual(slip.net_amount, 23700.0)
        self.assertEqual(slip.employer_amount, 1800.0)
        self.assertEqual(slip.days_weekly_off, 5.0, "five Sundays in November 2026")
        self.assertTrue(slip.net_in_words)
        self.assertEqual(len(slip.statement['earnings']), 3)

    def test_lop_typed_prorates_each_earning(self):
        slip = self._slip(self.emp_a)
        slip.write({'days_lop': 3.0, 'days_manual': True})
        slip.action_compute()
        amounts = self._amounts(slip)
        self.assertEqual(slip.days_paid, 27.0)
        self.assertEqual(amounts['BASIC'], 18000.0)
        self.assertEqual(amounts['HRA'], 3600.0)
        self.assertEqual(amounts['CONV'], 1350.0)
        self.assertEqual(amounts['PF'], 1800.0, "PF follows the reduced basic, still above the ceiling")
        slip.action_reset_days()
        self.assertEqual(slip.days_lop, 0.0, "counting the days again forgets the typed ones")
        self.assertFalse(slip.days_manual)

    def test_lop_as_one_deduction_line(self):
        self.structure.lop_mode = 'deduct'
        slip = self._slip(self.emp_b)
        slip.write({'days_lop': 2.0, 'days_manual': True})
        slip.action_compute()
        amounts = self._amounts(slip)
        self.assertEqual(amounts['BASIC'], 12000.0, "earnings print whole")
        self.assertAlmostEqual(amounts['LOP'], round((12000 + 2000 + 1500) / 30 * 2, 2))
        self.assertAlmostEqual(slip.net_amount, 15500.0 - amounts['LOP'] - amounts['PF'])

    def test_unpaid_time_off_is_loss_of_pay(self):
        unpaid = self.env['hr.work.entry.type'].create({
            'name': 'Unpaid Test', 'code': 'UNPAIDTEST', 'count_as': 'absence', 'unpaid': True,
            'requires_allocation': False, 'request_unit': 'day',
        })
        paid = self.env['hr.work.entry.type'].create({
            'name': 'Casual Test', 'code': 'CASUALTEST', 'count_as': 'absence',
            'requires_allocation': False, 'request_unit': 'day',
        })
        Leave = self.env['hr.leave'].with_context(leave_skip_state_check=True, mail_create_nolog=True)
        for kind, first, last in ((unpaid, date(2026, 11, 9), date(2026, 11, 11)),
                                  (paid, date(2026, 11, 16), date(2026, 11, 16))):
            leave = Leave.create({
                'name': 'x', 'employee_id': self.emp_a.id, 'work_entry_type_id': kind.id,
                'request_date_from': first, 'request_date_to': last,
            })
            if leave.state != 'validate':
                leave.sudo().action_approve()
        slip = self._slip(self.emp_a)
        self.assertEqual(slip.days_leave_unpaid, 3.0)
        self.assertEqual(slip.days_leave_paid, 1.0)
        self.assertEqual(slip.days_lop, 3.0)
        self.assertEqual(slip.days_paid, 27.0)
        self.assertIn('Unpaid Test 3', slip.leave_summary)

    def test_joined_mid_month(self):
        newcomer = self._employee('Chitra Test', 15000.0, 3000.0, start=date(2026, 11, 16))
        slip = self._slip(newcomer)
        self.assertEqual(slip.days_out, 15.0)
        self.assertEqual(slip.days_paid, 15.0)
        self.assertEqual(self._amounts(slip)['BASIC'], 7500.0)

    def test_joined_on_the_first_working_day(self):
        # 1 November 2026 is a Sunday
        monday = self._employee('Dinesh Test', 15000.0, 3000.0, start=date(2026, 11, 2))
        slip = self._slip(monday)
        self.assertEqual(slip.days_out, 0.0, "the Sunday before the joining day is paid")
        self.assertEqual(slip.days_paid, 30.0)
        self.assertEqual(self._amounts(slip)['BASIC'], 15000.0)
        self.assertEqual(self._slip(self._employee('Mid Test', 15000.0, 3000.0, start=date(2026, 11, 16))).days_out,
                         15.0, "joining on a Monday mid-month does not pay the Sunday before")
        tuesday = self._employee('Ebin Test', 15000.0, 3000.0, start=date(2026, 11, 3))
        self.assertEqual(self._slip(tuesday).days_out, 2.0, "a working day missed is not paid")
        self.company.payroll_pay_days_off_before_joining = False
        self.assertEqual(self._slip(monday).days_out, 1.0, "switched off: paid from the joining day")

    def test_other_earnings_and_deductions(self):
        bonus = self.env.ref('ebshel_hr_payroll.input_type_bonus')
        fine = self.env.ref('ebshel_hr_payroll.input_type_fine')
        slip = self._slip(self.emp_b)
        slip.write({'input_line_ids': [
            (0, 0, {'input_type_id': bonus.id, 'amount': 2500.0}),
            (0, 0, {'input_type_id': fine.id, 'amount': 100.0}),
        ]})
        slip.action_compute()
        amounts = self._amounts(slip)
        self.assertEqual(amounts['BONUS'], 2500.0)
        self.assertEqual(amounts['FINE'], 100.0)
        self.assertEqual(slip.gross_amount, 12000.0 + 2000.0 + 1500.0 + 2500.0)
        with self.assertRaises(UserError):
            slip.input_line_ids[:1].amount = -5.0

    def test_parameter_takes_the_value_in_force(self):
        parameter = self.env['hr.payroll.parameter'].search([('code', '=', 'TEST_PF_CEILING')])
        parameter.value_ids = [(0, 0, {'date_from': date(2026, 12, 1), 'value': 25000.0})]
        november = self._slip(self.emp_a)
        december = self._slip(self.emp_a, period=(date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual(self._amounts(november)['PF'], 1800.0)
        self.assertEqual(self._amounts(december)['PF'], 2400.0, "12% of a 20,000 basic under a 25,000 ceiling")

    def test_slab_tables(self):
        slab = self.env['hr.payroll.slab'].create({
            'name': 'Test bands', 'code': 'TEST_BANDS',
            'line_ids': [(0, 0, {'limit_from': 0, 'rate': 0, 'amount': 0}),
                         (0, 0, {'limit_from': 10000, 'rate': 10, 'amount': 100}),
                         (0, 0, {'limit_from': 20000, 'rate': 20, 'amount': 300})],
        })
        self.assertEqual(slab._band_amount(9999), 0)
        self.assertEqual(slab._band_amount(15000), 100)
        self.assertEqual(slab._band_amount(50000), 300)
        self.assertEqual(slab._progressive(25000), 1000 + 1000, "10% of 10,000 and 20% of 5,000")

    def test_a_formula_cannot_reach_the_database(self):
        bad = self.structure.rule_ids.filtered(lambda r: r.code == 'PF')
        with self.assertRaises(ValidationError):
            bad.formula = "rules.__class__"
        bad.formula = "env['res.users'].search([])"
        with self.assertRaises(UserError):
            self._slip(self.emp_a)

    def test_formula_with_several_lines(self):
        rule = self.structure.rule_ids.filtered(lambda r: r.code == 'CONV')
        rule.write({'amount_type': 'formula', 'prorate': False,
                    'formula': "base = 1000\nresult = base * 2 if days.paid >= 30 else base"})
        self.assertEqual(self._amounts(self._slip(self.emp_a))['CONV'], 2000.0)

    def test_confirm_numbers_and_locks(self):
        slip = self._slip(self.emp_a)
        slip.action_confirm()
        self.assertEqual(slip.state, 'done')
        self.assertTrue(slip.number)
        with self.assertRaises(UserError):
            slip.action_compute()
        with self.assertRaises(UserError):
            slip.unlink()
        slip.action_draft()
        self.assertEqual(slip.state, 'draft')

    def test_employee_reads_only_own_confirmed(self):
        mine = self._slip(self.emp_a)
        other = self._slip(self.emp_b)
        Slip = self.env['hr.payslip'].with_user(self.user_a)
        self.assertFalse(Slip.search([('id', 'in', (mine | other).ids)]), "a draft is not shown")
        (mine | other).action_confirm()
        self.assertEqual(Slip.search([('id', 'in', (mine | other).ids)]), mine)
        with self.assertRaises(AccessError):
            other.with_user(self.user_a).read(['net_amount'])
        with self.assertRaises(AccessError):
            mine.with_user(self.user_a).write({'note': 'x'})

    def test_plain_user_still_reads_employees(self):
        """The payroll fields carry an HR group: a user without HR rights reads employees as before."""
        plain = self.env['res.users'].create({'name': 'Plain', 'login': 'pay_plain'})
        names = self.env['hr.employee'].with_user(plain).search_read([('id', '=', self.emp_a.id)], ['name'])
        self.assertEqual(names[0]['name'], 'Asha Test')

    def test_salary_preview(self):
        preview = self.emp_a.salary_preview
        self.assertEqual(preview['gross'], 25500.0)
        self.assertEqual(preview['net'], 23700.0)
        self.assertEqual(preview['cost'], 27300.0)

    def test_post_to_accounting(self):
        company = self.company
        accounts = self.env['account.account'].search([('company_ids', 'in', company.id)], limit=3)
        journal = self.env['account.journal'].search([('type', '=', 'general'), ('company_id', '=', company.id)], limit=1)
        if len(accounts) < 3 or not journal:
            self.skipTest("no chart of accounts")
        company.write({
            'payroll_post_entries': True, 'payroll_journal_id': journal.id,
            'payroll_expense_account_id': accounts[0].id, 'payroll_payable_account_id': accounts[1].id,
            'payroll_deduction_account_id': accounts[2].id, 'payroll_loan_account_id': accounts[2].id,
        })
        slip = self._slip(self.emp_a)
        slip.action_confirm()
        move = slip.move_id
        self.assertEqual(move.state, 'posted')
        self.assertAlmostEqual(sum(move.line_ids.mapped('debit')), 25500.0 + 1800.0)
        slip.action_draft()
        self.assertFalse(slip.move_id)
        self.assertEqual(move.state, 'posted', "the entry stays in the books")
        self.assertEqual(move.reversal_move_ids.state, 'posted', "and is reversed")

    def test_day_rate(self):
        daily = self.env['hr.payroll.structure'].create({
            'name': 'Daily', 'day_basis': '30',
            'rule_ids': [
                (0, 0, {'name': 'Day Rate', 'code': 'DAY_RATE', 'sequence': 1, 'category_id': self.basic.id,
                        'amount_type': 'rate'}),
                (0, 0, {'name': 'Wages', 'code': 'WAGES', 'sequence': 10, 'category_id': self.basic.id,
                        'amount_type': 'formula', 'formula': 'amounts.DAY_RATE * days.paid'}),
            ],
        })
        worker = self._employee('Daily Test', 0.0, 0.0, structure=daily)
        worker.version_id.salary_line_ids = [(0, 0, {'rule_id': daily.rule_ids[0].id, 'amount': 500.0})]
        slip = self._slip(worker)
        slip.write({'days_paid': 24.0, 'days_lop': 6.0, 'days_manual': True})
        slip.action_compute()
        self.assertEqual(self._amounts(slip), {'WAGES': 12000.0}, "the rate prints no line of its own")

    def _leave(self, employee, first, last, unpaid=False):
        kind = self.env['hr.work.entry.type'].create({
            'name': 'Limit test leave', 'code': 'LIMT%s' % unpaid, 'requires_allocation': False,
            'unpaid': unpaid, 'count_days_as': 'working'})
        leave = self.env['hr.leave'].with_context(leave_skip_state_check=True, mail_create_nolog=True).create({
            'employee_id': employee.id, 'work_entry_type_id': kind.id,
            'request_date_from': first, 'request_date_to': last})
        leave.sudo().write({'state': 'validate'})
        return leave

    def test_leave_over_the_limit_is_loss_of_pay(self):
        self._leave(self.emp_a, date(2026, 11, 2), date(2026, 11, 5))  # Mon-Thu, 4 days
        slip = self._slip(self.emp_a)
        self.assertEqual((slip.days_leave, slip.days_lop), (4.0, 0.0), "no limit set: all of it is paid")
        self.company.write({'payroll_limit_leave': True, 'payroll_leave_days': 2.0})
        slip.action_compute()
        self.assertEqual((slip.days_leave_over, slip.days_lop, slip.days_paid), (2.0, 2.0, 28.0))
        self.assertAlmostEqual(self._amounts(slip)['BASIC'], 20000.0 * 28 / 30, 2)
        self.assertEqual(self._slip(self.emp_b).days_lop, 0.0, "nobody without leave is cut")
        # the structure's own limit, and none at all
        self.structure.write({'leave_limit': 'own', 'leave_days': 1.0})
        slip.action_compute()
        self.assertEqual(slip.days_lop, 3.0)
        self.structure.leave_limit = 'none'
        slip.action_compute()
        self.assertEqual(slip.days_lop, 0.0)

    def test_leave_limit_and_typed_days(self):
        self.company.write({'payroll_limit_leave': True, 'payroll_leave_days': 2.0})
        slip = self._slip(self.emp_a)
        slip.write({'days_leave': 3.5, 'leave_manual': True})
        slip.action_compute()
        self.assertEqual(slip.days_lop, 1.5, "leave typed from a paper sheet counts too")
        slip.write({'days_lop': 1.0, 'days_manual': True})
        slip.action_compute()
        self.assertEqual(slip.days_lop, 1.0, "what payroll typed stands")
        slip.action_reset_days()
        self.assertEqual(slip.days_lop, 0.0)

    def test_unpaid_leave_is_not_cut_twice(self):
        self.company.write({'payroll_limit_leave': True, 'payroll_leave_days': 2.0})
        self._leave(self.emp_a, date(2026, 11, 2), date(2026, 11, 5), unpaid=True)
        slip = self._slip(self.emp_a)
        self.assertEqual((slip.days_leave_over, slip.days_lop), (0.0, 4.0))

    def test_net_pay_rounded_off(self):
        slip = self._slip(self.emp_b)
        slip.write({'days_lop': 2.0, 'days_manual': True})
        slip.action_compute()
        plain = slip.net_amount
        self.assertNotEqual(plain, round(plain), "the case needs paise")
        self.assertNotIn('ROUND_OFF', self._amounts(slip))
        for how, step in (('nearest', 1), ('up', 1), ('down', 1), ('nearest', 10), ('up', 10)):
            self.company.write({'payroll_net_rounding': how, 'payroll_net_rounding_to': step})
            slip.action_compute()
            self.assertEqual(slip.net_amount % step, 0.0)
            self.assertLess(abs(slip.net_amount - plain), step)
            self.assertGreaterEqual(slip.net_amount, plain) if how == 'up' else None
            self.assertLessEqual(slip.net_amount, plain) if how == 'down' else None
            self.assertLessEqual(abs(slip.net_amount - plain), step / 2) if how == 'nearest' else None
            self.assertAlmostEqual(slip.gross_amount - slip.deduction_amount, slip.net_amount, 2)
            line = slip.line_ids.filtered(lambda l: l.code == 'ROUND_OFF')
            self.assertEqual(len(line), 1, "computing again does not add a second line")
            self.assertEqual(line.kind, 'earning' if slip.net_amount > plain else 'deduction')
        # a whole amount needs no line
        slip.write({'days_lop': 0.0})
        slip.action_compute()
        if slip.net_amount % 10 == 0:
            self.assertNotIn('ROUND_OFF', self._amounts(slip))
