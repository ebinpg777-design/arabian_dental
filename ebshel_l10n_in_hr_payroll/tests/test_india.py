# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
import io
from datetime import date

import openpyxl

from odoo.tests import tagged

from odoo.addons.ebshel_hr_payroll.tests.common import PayrollCommon


@tagged('post_install', '-at_install')
class TestIndia(PayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.india = cls.env.ref('ebshel_l10n_in_hr_payroll.structure_india')
        cls.company.state_id = cls.env.ref('base.state_in_kl')

    def _indian(self, name, **amounts):
        employee = self.env['hr.employee'].create({
            'name': name, 'company_id': self.company.id, 'resource_calendar_id': self.calendar.id,
            'contract_date_start': date(2024, 1, 1), 'date_version': date(2024, 1, 1),
            'wage': sum(amounts.values()), 'payroll_structure_id': self.india.id, 'pay_mode': 'bank',
            'barcode': 'IN%s' % name.replace(' ', '')[:12], 'l10n_in_uan': '100200300400', 'l10n_in_esic_number': '3100200300',
            'l10n_in_guardian_name': 'Father Test', 'birthday': date(1990, 5, 1),
        })
        employee.version_id.salary_line_ids = [(5, 0, 0)] + [
            (0, 0, {'rule_id': self.india.rule_ids.filtered(lambda r: r.code == code).id, 'amount': amount})
            for code, amount in amounts.items()]
        bank = self.env['res.partner.bank'].create({
            'partner_id': employee.work_contact_id.id, 'account_number': '50100%s' % employee.id,
            'bank_name': 'Test Bank', 'bank_bic': 'TEST0000001', 'allow_out_payment': True})
        employee.bank_account_ids = [(4, bank.id)]
        return employee

    def test_statutory_lines(self):
        senior = self._indian('Senior Staff', BASIC=30000, DA=9500, HRA=5000)
        helper = self._indian('Helper Staff', BASIC=11000, DA=3000)
        senior_slip = self._slip(senior)
        helper_slip = self._slip(helper)
        senior_amounts, helper_amounts = self._amounts(senior_slip), self._amounts(helper_slip)
        self.assertEqual(senior_amounts['EPF'], 1800.0, "12% of the 15,000 ceiling")
        self.assertNotIn('ESI', senior_amounts, "44,500 is above the ESI ceiling")
        self.assertEqual(senior_amounts['LWF'], 50.0)
        self.assertEqual(helper_amounts['EPF'], 1680.0, "12% of 14,000")
        self.assertEqual(helper_amounts['ESI'], 105.0, "0.75% of 14,000")
        self.assertEqual(helper_amounts['ESI_ER'], 455.0, "3.25% of 14,000")
        self.assertEqual(helper_amounts['PF_ER_EPS'], 1166.0)
        self.assertEqual(helper_amounts['PF_ER_EPF'], 514.0)
        self.assertNotIn('PT', senior_amounts, "professional tax only in its two months")
        self.assertNotIn('TDS', senior_amounts, "44,500 a month stays under the rebate limit")

    def test_professional_tax_month_and_slab(self):
        employee = self._indian('Pt Staff', BASIC=20000, DA=5000)
        self.env.ref('ebshel_l10n_in_hr_payroll.param_pt_month_2').value_ids = [
            (0, 0, {'date_from': date(2026, 1, 1), 'value': 11})]
        amounts = self._amounts(self._slip(employee))
        self.assertEqual(amounts['PT'], 1250.0, "25,000 x 6 = 1,50,000: the top band")
        employee.l10n_in_pt_amount = 750.0
        self.assertEqual(self._amounts(self._slip(employee))['PT'], 750.0, "the assessed amount wins")

    def test_income_tax_projection(self):
        employee = self._indian('High Earner', BASIC=150000, DA=0)
        tds = self._amounts(self._slip(employee))['TDS']
        # 18,00,000 - 75,000 = 17,25,000: 20,000 + 40,000 + 60,000 + 25,000 = 1,45,000 + 4% = 1,50,800 a year
        self.assertAlmostEqual(tds, 12567.0, delta=1.0)
        employee.l10n_in_tds_amount = 5000.0
        self.assertEqual(self._amounts(self._slip(employee))['TDS'], 5000.0)

    def test_lop_shown_as_one_line_keeps_pf_on_earned(self):
        self.india.lop_mode = 'deduct'
        employee = self._indian('Lop Staff', BASIC=10000, DA=2000)
        slip = self._slip(employee)
        slip.write({'days_lop': 15.0, 'days_manual': True})
        slip.action_compute()
        amounts = self._amounts(slip)
        self.assertEqual(amounts['BASIC'], 10000.0)
        self.assertEqual(amounts['LOP'], 6000.0)
        self.assertEqual(amounts['EPF'], 720.0, "12% of the 6,000 earned")
        self.assertEqual(amounts['ESI'], 45.0, "0.75% of the 6,000 earned")

    def test_kerala_wps_register(self):
        first = self._indian('Register One', BASIC=22000, DA=5000)
        run = self.env['hr.payslip.run'].create({'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30),
                                                 'structure_ids': [(6, 0, self.india.ids)]})
        run.action_generate()
        slip = run.slip_ids.filtered(lambda s: s.employee_id == first)
        slip.write({'input_line_ids': [
            (0, 0, {'input_type_id': self.env.ref('ebshel_hr_payroll.input_type_incentive').id, 'amount': 4000.0}),
            (0, 0, {'input_type_id': self.env.ref('ebshel_hr_payroll.input_type_fine').id, 'amount': 100.0}),
        ]})
        slip.action_compute()
        name, content, _mime = run._export('kerala_wps_xlsx')
        sheet = openpyxl.load_workbook(io.BytesIO(content)).active
        self.assertEqual(sheet.max_column, 44)
        self.assertEqual(sheet.cell(2, 44).value, 44)
        row = [cell.value for cell in sheet[3]]
        self.assertEqual(row[0], first.barcode)
        self.assertEqual(row[2], 'Father Test')
        self.assertEqual(row[11], 'TEST0000001')
        self.assertEqual((row[17], row[18], row[21]), (22000, 5000, 27000))
        self.assertEqual(row[28], 4000, "the incentive is an other allowance")
        self.assertEqual(row[30], 31000)
        self.assertEqual(row[31], 1800, "EPF")
        self.assertEqual(row[34], 50, "welfare fund")
        self.assertEqual(row[37], 100, "fine")
        self.assertAlmostEqual(row[41], slip.net_amount, places=2)
        self.assertEqual(row[40], slip.deduction_amount)
        rows = run._kerala_wps_rows()
        self.assertEqual(sheet.cell(len(rows) + 3, 42).value, sum(r[41] for r in rows), "net wages summed")

    def test_kerala_wps_register_as_the_lab_keeps_it(self):
        """The register's name and designation, the attendance it counts, the leave
        typed from a paper sheet, only the structures it lists - and the .xls the
        upload sheet is."""
        employee = self._indian('Register Two', BASIC=15000, DA=3000)
        employee.write({'legal_name': 'REGISTER T W O', 'l10n_in_wps_designation': 'Sales Representative',
                        'job_title': 'Marketing Executive', 'private_phone': '+91 94470 00000'})
        other = self.env['hr.payroll.structure'].create({'name': 'Trainees', 'code': 'TRN_TEST',
                                                         'l10n_in_wps_register': False})
        trainee = self.env['hr.employee'].create({
            'name': 'Trainee Test', 'company_id': self.company.id, 'resource_calendar_id': self.calendar.id,
            'contract_date_start': date(2024, 1, 1), 'date_version': date(2024, 1, 1), 'wage': 8000,
            'payroll_structure_id': other.id, 'barcode': 'TRNTEST1'})
        self.company.l10n_in_wps_attendance = 'month'
        self.structure.l10n_in_wps_register = False
        run = self.env['hr.payslip.run'].create({'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30),
                                                 'structure_ids': [(6, 0, (self.india | other).ids)]})
        run.action_generate()
        slip = run.slip_ids.filtered(lambda s: s.employee_id == employee)
        self.assertTrue(run.slip_ids.filtered(lambda s: s.employee_id == trainee))
        run.set_lop(slip.id, 1)
        run.set_leave(slip.id, 3)
        rows = run._kerala_wps_rows()
        codes = [r[0] for r in rows]
        self.assertIn(employee.barcode, codes)
        self.assertNotIn('TRNTEST1', codes, "the trainee's structure is not in the register")
        row = rows[codes.index(employee.barcode)]
        self.assertEqual(row[1], 'REGISTER T W O')
        self.assertEqual(row[5], 'SALES REPRESENTATIVE')
        self.assertEqual(row[8], 9447000000)
        self.assertEqual((row[13], row[14], row[16]), (30, 1, 3), "the month's days, 1 loss of pay, 3 leave")
        if 'kerala_wps_xls' in dict(run._export_formats()):
            import xlrd
            name, content, _mime = run._export('kerala_wps_xls')
            self.assertEqual(name, 'salaryNOV2026.xls')
            sheet = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
            self.assertEqual(sheet.ncols, 44)
            self.assertEqual(sheet.cell_value(0, 12), 'Bank \nAccount Number')
            self.assertEqual(sheet.cell_value(2 + codes.index(employee.barcode), 1), 'REGISTER T W O')
            self.assertAlmostEqual(sheet.cell_value(len(rows) + 2, 41), sum(r[41] for r in rows), places=2)
            self.assertEqual(sheet.cell_value(len(rows) + 16, 1), '* Date format should be dd/mm/yyyy')

    def test_ecr_and_esic(self):
        helper = self._indian('Ecr Helper', BASIC=11000, DA=3000)
        run = self.env['hr.payslip.run'].create({'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30),
                                                 'structure_ids': [(6, 0, self.india.ids)]})
        run.action_generate()
        _name, content, _mime = run._export('epf_ecr')
        fields = content.decode().strip().split('#~#')
        self.assertEqual(fields[0], '100200300400')
        self.assertEqual(fields[3], '14000', "EPF wages")
        self.assertEqual(fields[6], '1680')
        self.assertEqual(fields[7], '1166', "8.33% to the pension scheme")
        self.assertEqual(fields[8], '514')
        _name, content, _mime = run._export('esic_xlsx')
        sheet = openpyxl.load_workbook(io.BytesIO(content)).active
        self.assertEqual(sheet.cell(2, 1).value, '3100200300')
        self.assertEqual(sheet.cell(2, 4).value, 14000)


@tagged('post_install', '-at_install')
class TestStatutoryPrivacy(PayrollCommon):
    """The statutory block is payroll set-up: an HR administrator without a payroll
    right does not see it, and cannot read what is deducted for tax."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from odoo.tests import new_test_user
        cls.hr_admin = new_test_user(
            cls.env, login='hr_admin_no_pay_in', groups='base.group_user,hr.group_hr_manager')
        cls.pay_admin = new_test_user(
            cls.env, login='pay_admin_in', groups='base.group_user,ebshel_hr_payroll.group_payroll_manager')
        cls.form = cls.env.ref('hr.view_employee_form')

    def test_the_tax_amounts_are_for_payroll_users(self):
        from odoo.exceptions import AccessError
        employee = self.emp_a.with_user(self.hr_admin)
        for name in ('l10n_in_tds_amount', 'l10n_in_pt_amount'):
            with self.assertRaises(AccessError):
                employee.read([name])
        self.assertEqual(self.emp_a.with_user(self.officer).l10n_in_tds_amount, 0.0)

    def test_the_statutory_block_is_shown_to_payroll_users_only(self):
        Employee = self.env['hr.employee']
        seen = Employee.with_user(self.pay_admin).get_view(self.form.id, 'form')['arch']
        hidden = Employee.with_user(self.hr_admin).get_view(self.form.id, 'form')['arch']
        for mark in ('name="statutory_in"', 'name="statutory_in_title"', 'name="l10n_in_pt_amount"'):
            self.assertIn(mark, seen)
            self.assertNotIn(mark, hidden)
