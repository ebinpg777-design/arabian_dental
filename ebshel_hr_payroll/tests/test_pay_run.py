# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
import csv
import io
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import PayrollCommon


@tagged('post_install', '-at_install')
class TestPayRun(PayrollCommon):

    def _run(self):
        run = self.env['hr.payslip.run'].create({'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30)})
        run.structure_ids = self.structure
        run.action_generate()
        return run

    def test_prepare_confirm_pay(self):
        self.env['hr.employee'].create({'name': 'No Structure', 'company_id': self.company.id})
        run = self._run()
        self.assertEqual(run.slip_ids.employee_id, self.emp_a | self.emp_b)
        self.assertEqual(run.name, 'Salary November 2026')
        self.assertEqual(run.net_amount, sum(run.slip_ids.mapped('net_amount')))
        run.action_generate()
        self.assertEqual(len(run.slip_ids), 2, "preparing again adds nobody twice")
        self.assertEqual(len(run.sheet['rows']), 2)
        run.set_lop(run.slip_ids[0].id, 2)
        self.assertEqual(run.slip_ids[0].days_lop, 2.0)
        # the leave taken, typed from a paper leave sheet, stays through computing again
        run.set_leave(run.slip_ids[0].id, 4)
        run.slip_ids[0].action_compute()
        self.assertEqual(run.slip_ids[0].days_leave, 4.0)
        self.assertEqual(run.slip_ids[0].days_lop, 2.0, "typing the leave leaves the loss of pay alone")
        self.assertEqual(run.sheet['rows'][0]['leave'] + run.sheet['rows'][1]['leave'], 4.0)
        run.action_confirm()
        self.assertEqual(set(run.slip_ids.mapped('state')), {'done'})
        pay = self.env['hr.payslip.pay'].browse(run.action_open_pay()['res_id'])
        pay.action_pay()
        self.assertEqual(run.state, 'paid')
        self.assertEqual(set(run.slip_ids.mapped('state')), {'paid'})
        with self.assertRaises(UserError):
            run.slip_ids[0].action_draft()
        run.action_draft()
        self.assertEqual(set(run.slip_ids.mapped('state')), {'draft'})

    def test_name_follows_period_and_filters(self):
        other = self.structure.copy({'name': 'Trainees', 'code': 'TRN'})
        department = self.env['hr.department'].create({'name': 'Ceramic'})
        form = Form(self.env['hr.payslip.run'])
        form.date_from = date(2026, 12, 1)
        self.assertEqual(form.date_to, date(2026, 12, 31), "another month: the period ends with it")
        self.assertEqual(form.name, 'Salary December 2026')
        form.structure_ids.add(self.structure)
        self.assertEqual(form.name, 'Salary December 2026 - Test Monthly')
        form.structure_ids.add(other)
        form.department_ids.add(department)
        self.assertEqual(form.name, 'Salary December 2026 - Test Monthly, Trainees - Ceramic')
        form.department_ids.remove(id=department.id)
        form.date_to = date(2027, 1, 31)
        self.assertEqual(form.name, 'Salary December 2026 to January 2027 - Test Monthly, Trainees')
        form.date_from = date(2026, 11, 1)
        self.assertEqual(form.date_to, date(2026, 11, 30))
        run = form.save()
        self.assertEqual(run.name, 'Salary November 2026 - Test Monthly, Trainees')
        # opened again it still follows; a name typed by hand stays
        with Form(run) as form:
            form.structure_ids.remove(id=other.id)
            self.assertEqual(form.name, 'Salary November 2026 - Test Monthly')
            form.name = 'November, second batch'
            form.structure_ids.add(other)
            self.assertEqual(form.name, 'November, second batch')
        with Form(run) as form:
            form.structure_ids.remove(id=other.id)
        self.assertEqual(run.name, 'November, second batch')
        # made by another program, without a name
        run = self._run()
        with Form(run) as form:
            form.structure_ids.add(other)
        self.assertEqual(run.name, 'Salary November 2026', "its name was made before its structure was set")

    def test_entry_on_many_payslips(self):
        run = self._run()
        incentive = self.env.ref('ebshel_hr_payroll.input_type_incentive')
        self.emp_a.barcode = 'T1001'
        fill = self.env['hr.payslip.input.fill'].create({
            'run_id': run.id, 'input_type_id': incentive.id, 'mode': 'list',
            'pasted': 'T1001\t4500\nBiju Test, 1200.50',
        })
        fill.action_apply()
        by_employee = {s.employee_id: self._amounts(s).get('INCENTIVE') for s in run.slip_ids}
        self.assertEqual(by_employee[self.emp_a], 4500.0)
        self.assertEqual(by_employee[self.emp_b], 1200.5)
        fill.pasted = 'Nobody Here 10'
        with self.assertRaises(UserError):
            fill.action_apply()

    def test_exports(self):
        run = self._run()
        name, content, _mime = run._export('register_xlsx')
        self.assertTrue(name.endswith('.xlsx'))
        self.assertEqual(content[:2], b'PK')
        with self.assertRaises(UserError):
            run._export('bank_csv')   # paid in cash
        partner = self.emp_a.work_contact_id
        bank = self.env['res.partner.bank'].create({
            'partner_id': partner.id, 'account_number': '000111222333', 'bank_name': 'Test Bank',
            'bank_bic': 'TEST0001234', 'allow_out_payment': True})
        self.emp_a.write({'bank_account_ids': [(4, bank.id)], 'pay_mode': 'bank',
                          'wps_person_id': '12345', 'wps_agent_id': '401020304'})
        run.slip_ids.write({'pay_mode': False})
        run.action_generate()
        _name, content, _mime = run._export('bank_csv')
        rows = list(csv.reader(io.StringIO(content.decode('utf-8-sig'))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][5], '000111222333')
        with self.assertRaises(UserError):
            run._export('wps_sif')     # no employer ID yet
        self.company.write({'wps_employer_id': '9876543', 'wps_bank_routing_code': '601020304'})
        name, content, _mime = run._export('wps_sif')
        lines = content.decode().strip().split('\r\n')
        self.assertTrue(name.startswith('0000009876543'))
        self.assertEqual(lines[0].split(',')[0], 'EDR')
        self.assertEqual(lines[-1].split(',')[0], 'SCR')
        edr = lines[0].split(',')
        self.assertAlmostEqual(float(edr[7]) + float(edr[8]), run.slip_ids.filtered(
            lambda s: s.employee_id == self.emp_a).net_amount, places=2)

    def test_desk(self):
        Run = self.env['hr.payslip.run'].with_user(self.officer)
        desk = Run.get_desk('2026-11')
        self.assertEqual(desk['month'], '2026-11')
        self.assertTrue(desk['officer'])
        self.assertFalse(desk['runs'])
        self.assertEqual(desk['setup']['to_pay'], 2)
        run_id = Run.desk_start('2026-11')
        desk = Run.get_desk('2026-11')
        self.assertEqual(desk['runs'][0]['id'], run_id)
        self.assertEqual(desk['runs'][0]['slips'], 2)
        self.assertEqual(desk['setup']['to_pay'], 0)
        mine = self.env['hr.payslip.run'].with_user(self.user_a).get_desk('2026-11')
        self.assertFalse(mine['officer'])
        self.assertFalse(mine['runs'], "an employee sees no pay run")
