import io
from datetime import date

import openpyxl

from odoo.tests import tagged

from odoo.addons.ebshel_hr_payroll.tests.common import PayrollCommon


@tagged('post_install', '-at_install')
class TestLabPayroll(PayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.india = cls.env.ref('ebshel_l10n_in_hr_payroll.structure_india')
        cls.contract = cls.env['hr.payroll.structure'].create({
            'name': 'Contract Test', 'code': 'CONTRACT_TEST', 'lab_sheet': 'contract',
            'lab_sheet_title': 'Contract Staff', 'l10n_in_wps_register': False,
            'rule_ids': [(0, 0, {'name': 'Consolidated Salary', 'code': 'GROSS', 'sequence': 1,
                                 'category_id': cls.env.ref('ebshel_hr_payroll.category_basic').id,
                                 'amount_type': 'employee'})],
        })
        cls.india.write({'lab_sheet': 'salary', 'lab_sheet_title': 'Permanent Staff'})
        cls.permanent = cls._employee('Lab Permanent', 0, 0, structure=cls.india)
        cls.permanent.barcode = 'LABT0001'
        cls.permanent.version_id.salary_line_ids.filtered(lambda l: l.rule_id.code == 'BASIC').amount = 15000
        cls.temp = cls._employee('Lab Contract', 0, 0, structure=cls.contract)
        cls.temp.barcode = 'LABT0002'
        cls.temp.version_id.salary_line_ids = [(5, 0, 0), (0, 0, {'rule_id': cls.contract.rule_ids.id, 'amount': 18000})]

    def _runs(self):
        nov = (date(2026, 11, 1), date(2026, 11, 30))
        one = self.env['hr.payslip.run'].create({'name': 'Permanent', 'date_from': nov[0], 'date_to': nov[1],
                                                 'structure_ids': [(6, 0, self.india.ids)]})
        two = self.env['hr.payslip.run'].create({'name': 'Others', 'date_from': nov[0], 'date_to': nov[1],
                                                 'structure_ids': [(6, 0, self.contract.ids)]})
        one.action_generate()
        two.action_generate()
        return one, two

    def test_salary_sheet_covers_the_month(self):
        one, two = self._runs()
        slip = one.slip_ids.filtered(lambda s: s.employee_id == self.permanent)
        one.set_leave(slip.id, 3)
        one.set_lop(slip.id, 1)
        name, content, _mime = one._export('lab_salary_sheet')
        self.assertEqual(name, 'nov 2026.xlsx')
        book = openpyxl.load_workbook(io.BytesIO(content))
        self.assertIn('SALARY', book.sheetnames)
        self.assertIn('CONTRACT', book.sheetnames, "the other pay run of the month is in the same workbook")
        self.assertIn('STAFF LIST', book.sheetnames)

        def find(sheet, code):
            for row in sheet.iter_rows(values_only=True):
                if row and row[0] == code:
                    return row
        salary = book['SALARY']
        self.assertTrue(any(str(c.value or '').startswith('PERMANENT STAFF (NOV 2026)') for c in salary[1]))
        row = find(salary, 'LABT0001')
        heads = [c.value for c in salary[2]]
        self.assertEqual(row[heads.index('LEAVE')], 3)
        self.assertEqual(row[heads.index('cut')], 1)
        self.assertAlmostEqual(row[heads.index('NET SALARY')], slip.net_amount, places=2)
        contract = book['CONTRACT']
        heads = [c.value for c in contract[2]]
        row = find(contract, 'LABT0002')
        self.assertEqual(row[heads.index('GROSS SALARY')], 18000)
        # the buttons hand the files to the browser and keep them on the pay run
        action = two.action_export_salary_sheet()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        action = one.action_export_wps_register()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        self.assertTrue(self.env['ir.attachment'].search([('res_model', '=', 'hr.payslip.run'), ('res_id', '=', one.id)]))

    def test_payslip_prints_on_the_lab_stationery(self):
        one, _two = self._runs()
        slip = one.slip_ids.filtered(lambda s: s.employee_id == self.permanent)
        html = self.env['ir.actions.report']._render_qweb_html('ebshel_hr_payroll.report_payslip', slip.ids)[0].decode()
        self.assertIn('lab-payslip', html)
        self.assertIn('PAYSLIP', html)
        self.assertIn('Salary for November 2026', html)
        self.assertIn('oi-foot', html, "the closing bar")
        self.assertIn('LABT0001', html)
        report = self.env.ref('ebshel_hr_payroll.action_report_payslip')
        self.assertEqual(report.paperformat_id, self.env.ref('sale_custom.paperformat_lab_invoice'))

    def test_the_payslip_has_its_own_signature(self):
        one, _two = self._runs()
        slip = one.slip_ids.filtered(lambda s: s.employee_id == self.permanent)
        company = slip.company_id
        invoice_sign = 'aW52b2ljZQ=='
        payslip_sign = 'cGF5c2xpcA=='
        company.write({'invoice_signature': invoice_sign, 'payslip_signature': False})

        def printed():
            return self.env['ir.actions.report']._render_qweb_html('ebshel_hr_payroll.report_payslip', slip.ids)[0].decode()
        self.assertIn(invoice_sign, printed(), "with none of its own, the payslip keeps the invoice's")
        company.payslip_signature = payslip_sign
        html = printed()
        self.assertIn(payslip_sign, html)
        self.assertNotIn(invoice_sign, html)
        company.payslip_signature = False
        self.assertIn(invoice_sign, printed(), "the invoice signature itself is untouched")

    def test_the_desk_hands_over_the_months_files(self):
        """The WPS register, those paid outside it and the lab's salary sheet, one tap
        each on the Payroll desk - with nothing to set up first. (client, 2026-12-16:
        "WPS download option is still not available ... without any config of WPS.
        also need to download the employees details which are not in WPS")"""
        one, two = self._runs()
        Run = self.env['hr.payslip.run'].with_user(self.officer)
        desk = Run.get_desk('2026-11')
        files = {f['code']: f for f in desk['downloads']}
        wps = files.get('kerala_wps_xls') or files['kerala_wps_xlsx']
        self.assertEqual(wps['people'], 1, "the permanent staff")
        self.assertEqual(files['not_in_wps_xlsx']['people'], 1, "the contract staff")
        self.assertEqual(files['lab_salary_sheet']['people'], 2, "everybody")
        self.assertAlmostEqual(files['not_in_wps_xlsx']['amount'], two.slip_ids.net_amount, places=2)
        # each one downloads, and is kept on the month's pay run
        for code in files:
            action = Run.desk_download('2026-11', code)
            self.assertEqual(action['type'], 'ir.actions.act_url')
            self.assertEqual(action['target'], 'download')
        # the people outside the register, with their details, under their structure
        name, content, _mime = one._export('not_in_wps_xlsx')
        self.assertEqual(name, 'not_in_wps_2026_11.xlsx')
        sheet = openpyxl.load_workbook(io.BytesIO(content))['NOT IN WPS']
        rows = [r for r in sheet.iter_rows(values_only=True) if any(v not in (None, '') for v in r)]
        self.assertIn('PAID OUTSIDE THE WPS REGISTER - NOVEMBER 2026', rows[0][0])
        heads = list(rows[2])
        self.assertIn('Bank account number', heads)
        person = next(r for r in rows if r[0] == 'LABT0002')
        self.assertEqual(person[heads.index('Gross')], 18000)
        self.assertFalse(any(r[0] == 'LABT0001' for r in rows), "the register's people are not here")
        self.assertTrue(any(str(r[0] or '').startswith('CONTRACT TEST') for r in rows), "headed by its structure")
        with self.assertRaises(Exception, msg="a file the desk does not offer"):
            Run.desk_download('2026-11', 'nothing')
        with self.assertRaises(Exception, msg="only payroll officers"):
            self.env['hr.payslip.run'].with_user(self.user_a).desk_download('2026-11', 'lab_salary_sheet')
        self.assertFalse(self.env['hr.payslip.run'].with_user(self.user_a).get_desk('2026-11')['downloads'])

    def test_no_wps_set_up_means_everybody_is_in_the_register(self):
        """A structure is in the register unless it is switched off: nothing to configure."""
        structure = self.env['hr.payroll.structure'].create({'name': 'Fresh', 'code': 'FRESH_TEST'})
        self.assertTrue(structure.l10n_in_wps_register)
