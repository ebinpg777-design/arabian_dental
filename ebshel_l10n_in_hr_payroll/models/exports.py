# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
import io
from datetime import date, datetime, time

import xlsxwriter

from odoo import api, models
from odoo.exceptions import UserError

# The Kerala Wage Protection System wage register: 44 columns, in this order,
# headed as the Labour Commissionerate's upload sheet heads them.
KERALA_WPS_HEADERS = [
    'Employee\ncode', 'Employee name', 'Name of father\n/husband', 'Sex', 'Date of Birth', 'Designation',
    'Designation code/ grade as in Government Order', 'Date of joining', 'Mobile Number', 'E-mail ID',
    'Bank Name', 'IFSC Code', 'Bank \nAccount Number', 'Days of attendance', 'Loss of pay days',
    'Number of weekly off granted', 'Number of Leave granted', 'Basic', 'DA', 'HRA',
    'city Compensation allowances', 'Gross Monthly Wages', 'Overtime wages', 'Leave wages',
    'National & Festival Holidays wages', 'Arrear paid', 'Bonus', 'Maternity Benefit', 'Other Allowances',
    'Advance', 'Total Amount', 'Employees Provident Fund', 'Employees State Insurance', 'Advances',
    'Welfare Fund', 'Professional Tax', 'Tax Deductedat Source', 'Deduction of Fine',
    'Deduction  for  Loss & Damages', 'Other Deduction', 'Total Deduction', 'Net wages paid',
    'Date of payment\n', 'Remarks',
]
EARNING_COLUMNS = ['overtime', 'leave', 'holiday', 'arrear', 'bonus', 'maternity', 'other_allowance', 'advance_paid']
DEDUCTION_COLUMNS = ['epf', 'esi', 'advance', 'welfare', 'pt', 'tds', 'fine', 'damage', 'other_deduction']


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    @api.model
    def _export_formats(self):
        return super()._export_formats() + [
            ('kerala_wps_xlsx', self.env._("Kerala WPS wage register (Excel)")),
            ('epf_ecr', self.env._("EPF return - ECR file (text)")),
            ('esic_xlsx', self.env._("ESIC monthly contribution (Excel)")),
        ]

    # ------------------------------------------------------------------ Kerala WPS
    def _kerala_wps_rows(self):
        """One list of 44 values per payslip, in the register's order."""
        rows = []
        for slip in self._export_slips():
            employee = slip.employee_id.sudo()
            version = slip.version_id.sudo()
            bank = slip.bank_account_id.sudo()
            columns = slip._wps_columns()
            fixed = [columns.get(key, 0.0) for key in ('basic', 'da', 'hra', 'cca')]
            gross_monthly = sum(fixed)
            earnings = [columns.get(key, 0.0) for key in EARNING_COLUMNS]
            deductions = [columns.get(key, 0.0) for key in DEDUCTION_COLUMNS]
            total = gross_monthly + sum(earnings)
            total_deduction = sum(deductions)
            sex = dict(version._fields['sex']._description_selection(self.env)).get(version.sex, '') \
                if 'sex' in version._fields and version.sex else ''
            joined = employee._get_first_version_date() if hasattr(employee, '_get_first_version_date') else False
            rows.append([
                employee.barcode or '', employee.name or '', employee.l10n_in_guardian_name or '',
                sex.upper(), employee.birthday or '', (slip.job_title or '').upper(),
                employee.l10n_in_designation_code or '', version.contract_date_start or joined or '',
                (employee.private_phone or employee.mobile_phone or '').replace(' ', ''),
                employee.private_email or employee.work_email or '',
                (bank.bank_name or '').upper(), bank.bank_bic or '', bank.account_number or '',
                slip.days_paid, slip.days_lop, slip.days_weekly_off,
                slip.days_leave_paid + slip.days_leave_unpaid,
                *fixed, gross_monthly, *earnings, total, *deductions, total_deduction,
                total - total_deduction, slip.payment_date or self.payment_date or '', slip.note or '',
            ])
        return rows

    def _export_kerala_wps_xlsx(self):
        rows = self._kerala_wps_rows()
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True})
        sheet = book.add_worksheet('Sheet1')
        head = book.add_format({'bold': True, 'text_wrap': True, 'valign': 'top', 'border': 1})
        plain = book.add_format({'border': 1})
        day = book.add_format({'border': 1, 'num_format': 'dd/mm/yyyy'})
        money = book.add_format({'border': 1, 'num_format': '0.00'})
        number = book.add_format({'border': 1, 'num_format': '0.##'})
        for col, label in enumerate(KERALA_WPS_HEADERS):
            sheet.write(0, col, label, head)
            sheet.write(1, col, col + 1, plain)
        for index, row in enumerate(rows, start=2):
            for col, value in enumerate(row):
                if isinstance(value, date):
                    moment = value if isinstance(value, datetime) else datetime.combine(value, time.min)
                    sheet.write_datetime(index, col, moment, day)
                elif isinstance(value, float):
                    sheet.write_number(index, col, value, money if col >= 17 else number)
                else:
                    sheet.write_string(index, col, str(value), plain)
        total_row = len(rows) + 2
        sheet.write_number(total_row, 41, sum(row[41] for row in rows), money)
        sheet.set_column(0, 0, 10)
        sheet.set_column(1, 2, 22)
        sheet.set_column(3, 43, 12)
        sheet.set_row(0, 48)
        sheet.freeze_panes(2, 2)
        book.close()
        return ('wps_wage_register_%s.xlsx' % self._file_stamp(), buffer.getvalue(),
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    # ------------------------------------------------------------------ EPF ECR
    def _export_epf_ecr(self):
        """The EPFO electronic challan-cum-return: one line per member,
        fields separated by #~#."""
        lines, missing = [], []
        for slip in self._export_slips():
            amounts = {}
            for line in slip.line_ids:
                amounts[line.code] = amounts.get(line.code, 0.0) + line.amount
            employee_share = amounts.get('EPF', 0.0)
            if not employee_share:
                continue
            employee = slip.employee_id.sudo()
            if not employee.l10n_in_uan:
                missing.append(employee.name)
                continue
            ceiling = self.env['hr.payroll.parameter']._values_on(slip.date_to).get('PF_WAGE_CEILING', 15000.0)
            rate = self.env['hr.payroll.parameter']._values_on(slip.date_to).get('PF_EMPLOYEE_RATE', 12.0)
            epf_wages = round(employee_share * 100.0 / rate) if rate else 0
            age = slip._employee_facts(slip.version_id)['age']
            eps_wages = min(epf_wages, ceiling) if age < 58 else 0
            eps_share = round(eps_wages * 0.0833)
            lines.append('#~#'.join(str(value) for value in (
                employee.l10n_in_uan, (employee.name or '').upper(), round(slip.gross_amount), epf_wages,
                round(eps_wages), round(eps_wages), round(employee_share), eps_share,
                round(employee_share) - eps_share, round(slip.days_lop), 0,
            )))
        if missing:
            raise UserError(self.env._("No UAN on: %s.", ', '.join(missing)))
        if not lines:
            raise UserError(self.env._("No payslip of %s deducts provident fund (component code EPF).", self.name))
        return ('ecr_%s.txt' % self._file_stamp(), ('\n'.join(lines) + '\n').encode(), 'text/plain')

    # ------------------------------------------------------------------ ESIC
    def _export_esic_xlsx(self):
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True})
        sheet = book.add_worksheet('Sheet1')
        head = book.add_format({'bold': True, 'text_wrap': True, 'border': 1})
        headers = ['IP Number', 'IP Name', 'No of Days for which wages paid/payable during the month',
                   'Total Monthly Wages', 'Reason Code for Zero workings days', 'Last Working Day']
        for col, label in enumerate(headers):
            sheet.write(0, col, label, head)
        row = 1
        for slip in self._export_slips():
            if not any(line.code == 'ESI' and line.amount for line in slip.line_ids):
                continue
            employee = slip.employee_id.sudo()
            wages = sum(slip.line_ids.filtered(
                lambda l: l.kind == 'earning' and l.rule_id.l10n_in_wps_column != 'advance_paid').mapped('amount'))
            if slip.structure_id.lop_mode == 'deduct':
                wages -= sum(slip.line_ids.filtered(lambda l: l.code == 'LOP').mapped('amount'))
            sheet.write_string(row, 0, employee.l10n_in_esic_number or '')
            sheet.write_string(row, 1, (employee.name or '').upper())
            sheet.write_number(row, 2, round(slip.days_paid))
            sheet.write_number(row, 3, round(wages))
            sheet.write_string(row, 4, '' if slip.days_paid else '1')
            sheet.write_string(row, 5, '')
            row += 1
        if row == 1:
            raise UserError(self.env._("No payslip of %s deducts ESI (component code ESI).", self.name))
        sheet.set_column(0, 5, 18)
        book.close()
        return ('esic_contribution_%s.xlsx' % self._file_stamp(), buffer.getvalue(),
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
