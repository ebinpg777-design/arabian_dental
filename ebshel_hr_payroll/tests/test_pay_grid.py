# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PayrollCommon


@tagged('post_install', '-at_install')
class TestPayGrid(PayrollCommon):
    """The pay grid: the month's entries, the employee's own amounts and the computed
    components of every payslip of a pay run, typed in place."""

    def _run(self, month=11):
        last = 30 if month == 11 else 31
        run = self.env['hr.payslip.run'].create({'date_from': date(2026, month, 1), 'date_to': date(2026, month, last)})
        run.structure_ids = self.structure
        run.action_generate()
        return run

    def _slip(self, run, employee=None):
        return run.slip_ids.filtered(lambda s: s.employee_id == (employee or self.emp_a))

    def _cell(self, grid, slip, key):
        return next(r for r in grid['rows'] if r['id'] == slip.id)['cells'].get(key)

    def _amount(self, slip, code):
        return sum(slip.line_ids.filtered(lambda l: l.code == code).mapped('amount'))

    def test_the_grid_shows_every_component_and_entry_type(self):
        run = self._run()
        grid = run.get_pay_grid()
        keys = [c['key'] for c in grid['columns']]
        self.assertTrue({'r:BASIC', 'r:HRA', 'r:PF', 'i:INCENTIVE', 'i:FINE'} <= set(keys))
        self.assertNotIn('r:PF_ER', keys, "what the employer pays is not typed here")
        kinds = [c['kind'] for c in grid['columns']]
        self.assertEqual(kinds, sorted(kinds, key=lambda k: k != 'earning'), "earnings, then deductions")
        slip = self._slip(run)
        self.assertEqual(self._cell(grid, slip, 'r:BASIC'),
                         {'value': 20000.0, 'usual': 20000.0, 'typed': False, 'paid': 20000.0, 'source': 'salary'})
        self.assertEqual(self._cell(grid, slip, 'r:PF')['source'], 'computed')
        self.assertTrue(grid['editable'])

    def test_an_entry_of_the_month(self):
        run = self._run()
        slip = self._slip(run)
        net = slip.net_amount
        grid = run.set_pay_amounts([{'slip': slip.id, 'key': 'i:INCENTIVE', 'amount': 7500}])
        self.assertEqual(self._cell(grid, slip, 'i:INCENTIVE')['value'], 7500.0)
        self.assertAlmostEqual(slip.net_amount, net + 7500, 2)
        self.assertEqual(len(slip.input_line_ids), 1)
        run.set_pay_amounts([{'slip': slip.id, 'key': 'i:INCENTIVE', 'amount': 9000},
                             {'slip': slip.id, 'key': 'i:FINE', 'amount': 250}])
        self.assertEqual(sorted(slip.input_line_ids.mapped('amount')), [250.0, 9000.0], "one figure per type")
        self.assertAlmostEqual(slip.net_amount, net + 9000 - 250, 2)
        run.set_pay_amounts([{'slip': slip.id, 'key': 'i:INCENTIVE', 'amount': 0}])
        self.assertEqual(slip.input_line_ids.mapped('input_type_id.code'), ['FINE'])
        # next month starts clean
        december = self._slip(self._run(12))
        self.assertFalse(december.input_line_ids)

    def test_a_salary_amount_for_this_month_only(self):
        run = self._run()
        slip = self._slip(run)
        grid = run.set_pay_amounts([{'slip': slip.id, 'key': 'r:HRA', 'amount': 6000}])
        cell = self._cell(grid, slip, 'r:HRA')
        self.assertEqual((cell['value'], cell['usual'], cell['typed']), (6000.0, 4000.0, True))
        self.assertEqual(self._amount(slip, 'HRA'), 6000.0)
        self.assertEqual(self.emp_a.version_id._salary_amounts()['HRA'], 4000.0, "the salary itself is untouched")
        slip.action_compute()
        self.assertEqual(self._amount(slip, 'HRA'), 6000.0, "computing again keeps what was typed")
        self.assertEqual(self._amount(self._slip(self._run(12)), 'HRA'), 4000.0, "next month is the usual again")
        # back to usual
        grid = run.set_pay_amounts([{'slip': slip.id, 'key': 'r:HRA', 'amount': None}])
        self.assertFalse(self._cell(grid, slip, 'r:HRA')['typed'])
        self.assertEqual(self._amount(slip, 'HRA'), 4000.0)
        self.assertFalse(slip.override_ids)

    def test_a_salary_amount_from_now_on(self):
        run = self._run()
        slip = self._slip(run)
        run.set_pay_amounts([{'slip': slip.id, 'key': 'r:HRA', 'amount': 5000}], 'onward')
        self.assertEqual(self.emp_a.version_id._salary_amounts()['HRA'], 5000.0, "written to the salary")
        self.assertFalse(slip.override_ids)
        self.assertEqual(self._amount(slip, 'HRA'), 5000.0)
        self.assertEqual(self._amount(self._slip(self._run(12)), 'HRA'), 5000.0)
        with self.assertRaises(UserError, msg="an officer types for the month only"):
            run.with_user(self.officer).set_pay_amounts([{'slip': slip.id, 'key': 'r:HRA', 'amount': 5500}], 'onward')
        run.with_user(self.officer).set_pay_amounts([{'slip': slip.id, 'key': 'r:HRA', 'amount': 5500}])
        self.assertEqual(self._amount(slip, 'HRA'), 5500.0)

    def test_a_computed_component_typed_for_one_payslip(self):
        run = self._run()
        slip = self._slip(run)
        self.assertEqual(self._amount(slip, 'PF'), 1800.0)
        grid = run.set_pay_amounts([{'slip': slip.id, 'key': 'r:PF', 'amount': 1000}])
        cell = self._cell(grid, slip, 'r:PF')
        self.assertEqual((cell['value'], cell['usual'], cell['typed']), (1000.0, 1800.0, True))
        self.assertEqual(self._amount(slip, 'PF'), 1000.0)
        other = self._slip(run, self.emp_b)
        self.assertEqual(self._amount(other, 'PF'), 1440.0, "nobody else's formula moves")
        grid = run.set_pay_amounts([{'slip': slip.id, 'key': 'r:PF', 'amount': None}])
        self.assertEqual(self._amount(slip, 'PF'), 1800.0, "back to the formula")

    def test_same_as_last_month(self):
        november = self._run()
        slip = self._slip(november)
        november.set_pay_amounts([{'slip': slip.id, 'key': 'i:INCENTIVE', 'amount': 7500},
                                  {'slip': slip.id, 'key': 'r:HRA', 'amount': 6000}])
        december = self._run(12)
        now = self._slip(december)
        self.assertEqual(december.pay_grid_last_month('i:INCENTIVE'), {now.id: 7500.0})
        self.assertEqual(december.pay_grid_last_month('r:HRA')[now.id], 6000.0)

    def test_what_cannot_be_typed(self):
        run = self._run()
        slip = self._slip(run)
        with self.assertRaises(UserError):
            run.set_pay_amounts([{'slip': slip.id, 'key': 'r:BASIC', 'amount': -5}])
        with self.assertRaises(UserError):
            run.set_pay_amounts([{'slip': slip.id, 'key': 'r:NOPE', 'amount': 5}])
        run.action_confirm()
        self.assertFalse(run.get_pay_grid()['editable'])
        with self.assertRaises(UserError):
            run.set_pay_amounts([{'slip': slip.id, 'key': 'i:FINE', 'amount': 100}])
