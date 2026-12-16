# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
import io
import re
from datetime import date, datetime, time

import xlsxwriter

from odoo import api, models
from odoo.exceptions import UserError

try:
    # The Labour Commissionerate's upload sheet is an Excel 97-2003 workbook (.xls);
    # without xlwt the register is still offered as .xlsx.
    import xlwt
except ImportError:
    xlwt = None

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
# The column widths and the header row's height of the Commissionerate's sheet
# (1/256 of a character; twips), so the file opens looking like the one it replaces.
KERALA_WPS_WIDTHS = [
    2446, 4238, 3470, 2332, 2304, 4323, 2332, 2133, 2275, 8817, 4579, 4266, 3640, 2332, 2275, 2417, 3185, 2389,
    2161, 1905, 2133, 2304, 2986, 2048, 1194, 1024, 1365, 1052, 1905, 1877, 2161, 1450, 1308, 1848, 1393, 1877,
    1536, 1507, 1592, 1991, 1962, 2730, 2730, 2730,
]
KERALA_WPS_HEADER_HEIGHT = 2760
KERALA_WPS_NOTE = '* Date format should be dd/mm/yyyy'
# columns (0-based) that hold money; the others are text, dates or day counts
KERALA_WPS_MONEY = set(range(17, 42))
KERALA_WPS_DATES = {4, 7, 42}
KERALA_WPS_MOBILE = 8
KERALA_WPS_NET = 41
EARNING_COLUMNS = ['overtime', 'leave', 'holiday', 'arrear', 'bonus', 'maternity', 'other_allowance', 'advance_paid']
DEDUCTION_COLUMNS = ['epf', 'esi', 'advance', 'welfare', 'pt', 'tds', 'fine', 'damage', 'other_deduction']


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    @api.model
    def _export_formats(self):
        formats = []
        if xlwt:
            formats.append(('kerala_wps_xls', self.env._("Kerala WPS wage register (Excel 97-2003, the upload sheet)")))
        return super()._export_formats() + formats + [
            ('kerala_wps_xlsx', self.env._("Kerala WPS wage register (Excel)")),
            ('epf_ecr', self.env._("EPF return - ECR file (text)")),
            ('esic_xlsx', self.env._("ESIC monthly contribution (Excel)")),
        ]

    # ------------------------------------------------------------------ Kerala WPS
    def _kerala_wps_slips(self):
        """The payslips the month's wage register lists: those of every pay run of the
        company for this period whose structure is in the register - one register a
        month, however many pay runs it took."""
        self.ensure_one()
        slips = self.env['hr.payslip'].search([
            ('company_id', '=', self.company_id.id), ('date_from', '=', self.date_from),
            ('date_to', '=', self.date_to), ('state', '!=', 'cancel'),
        ]).filtered(lambda s: s.structure_id.l10n_in_wps_register)
        if not slips:
            raise UserError(self.env._(
                "No payslip of %s is in the WPS wage register. Tick \"In the WPS Wage Register\" "
                "on the salary structures it lists.", self.name))
        return slips.sorted(lambda s: (s.employee_id.sudo().barcode or '', s.employee_id.name or ''))

    @api.model
    def _wps_mobile(self, phone):
        """A ten-digit mobile number as a number, like the register writes it; anything
        else as it was typed."""
        digits = re.sub(r'\D', '', phone or '')
        if len(digits) == 12 and digits.startswith('91'):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith('0'):
            digits = digits[1:]
        return int(digits) if len(digits) == 10 else (phone or '').strip()

    def _wps_attendance(self, slip):
        how = self.company_id.l10n_in_wps_attendance
        if how == 'month':
            return slip.days_month - slip.days_out
        if how == 'worked':
            return slip.days_worked
        return slip.days_paid

    def _kerala_wps_rows(self):
        """One list of 44 values per payslip, in the register's order."""
        rows = []
        for slip in self._kerala_wps_slips():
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
                employee.barcode or '', employee.legal_name or employee.name or '',
                employee.l10n_in_guardian_name or '', sex.upper(), employee.birthday or '',
                (employee.l10n_in_wps_designation or slip.job_title or '').upper(),
                employee.l10n_in_designation_code or '', version.contract_date_start or joined or '',
                self._wps_mobile(employee.private_phone or employee.mobile_phone),
                employee.private_email or employee.work_email or '',
                (bank.bank_name or '').upper(), (bank.bank_bic or '').upper(), bank.account_number or '',
                self._wps_attendance(slip), slip.days_lop, slip.days_weekly_off, slip.days_leave,
                *fixed, gross_monthly, *earnings, total, *deductions, total_deduction,
                total - total_deduction, slip.payment_date or slip.run_id.payment_date or '', slip.note or '',
            ])
        return rows

    def _kerala_wps_cells(self):
        """(row, column, value, style) of the register as the Commissionerate's sheet
        lays it out: the headings, their numbers, a row per employee, the net wages
        summed under its column, and the sheet's own note on dates."""
        rows = self._kerala_wps_rows()
        cells = []
        for col, label in enumerate(KERALA_WPS_HEADERS):
            cells.append((0, col, label, 'head'))
            cells.append((1, col, col + 1, 'number'))
        for index, row in enumerate(rows, start=2):
            for col, value in enumerate(row):
                if col in KERALA_WPS_DATES and value:
                    style = 'date'
                elif col in KERALA_WPS_MONEY:
                    style = 'money'
                elif col == KERALA_WPS_MOBILE and isinstance(value, int):
                    style = 'mobile'
                elif col == 0:
                    style = 'code'
                else:
                    style = 'text'
                cells.append((index, col, value, style))
        total_row = len(rows) + 2
        cells.append((total_row, KERALA_WPS_NET, sum(row[KERALA_WPS_NET] for row in rows), 'money'))
        cells.append((total_row + 14, 1, KERALA_WPS_NOTE, 'note'))
        return cells

    def _export_kerala_wps_xls(self):
        if not xlwt:
            raise UserError(self.env._("The xlwt library is not installed: export the register as .xlsx."))
        border = 'borders: left thin, right thin, top thin, bottom thin;'
        data = 'font: name Arial Narrow, height 160; ' + border + ' align: vert centre'
        styles = {
            'head': xlwt.easyxf('font: name Arial, height 220; ' + border + ' align: wrap on, horiz centre, vert centre'),
            'number': xlwt.easyxf('font: name Arial, height 200; ' + border + ' align: vert bottom'),
            'code': xlwt.easyxf(data + ', horiz centre'),
            'text': xlwt.easyxf(data),
            'date': xlwt.easyxf(data + ', horiz centre', num_format_str='dd/mm/yyyy'),
            'mobile': xlwt.easyxf(data, num_format_str='0'),
            'money': xlwt.easyxf(data + ', horiz right', num_format_str='#,##0.00'),
            'note': xlwt.easyxf('font: name Arial, height 240, bold on'),
        }
        book = xlwt.Workbook(encoding='utf-8')
        sheet = book.add_sheet('Sheet1')
        for row, col, value, style in self._kerala_wps_cells():
            if isinstance(value, date) and not isinstance(value, datetime):
                value = datetime.combine(value, time.min)
            sheet.write(row, col, value, styles[style])
        for col, width in enumerate(KERALA_WPS_WIDTHS):
            sheet.col(col).width = width
        sheet.row(0).height_mismatch = True
        sheet.row(0).height = KERALA_WPS_HEADER_HEIGHT
        buffer = io.BytesIO()
        book.save(buffer)
        return ('salary%s.xls' % self.date_from.strftime('%b%Y').upper(), buffer.getvalue(), 'application/vnd.ms-excel')

    def _export_kerala_wps_xlsx(self):
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True})
        sheet = book.add_worksheet('Sheet1')
        data = {'font_name': 'Arial Narrow', 'font_size': 8, 'border': 1, 'valign': 'vcenter'}
        styles = {
            'head': book.add_format({'font_name': 'Arial', 'font_size': 11, 'border': 1, 'text_wrap': True,
                                     'align': 'center', 'valign': 'vcenter'}),
            'number': book.add_format({'font_name': 'Arial', 'font_size': 10, 'border': 1}),
            'code': book.add_format(dict(data, align='center')),
            'text': book.add_format(data),
            'date': book.add_format(dict(data, align='center', num_format='dd/mm/yyyy')),
            'mobile': book.add_format(dict(data, num_format='0')),
            'money': book.add_format(dict(data, align='right', num_format='#,##0.00')),
            'note': book.add_format({'font_name': 'Arial', 'font_size': 12, 'bold': True}),
        }
        for row, col, value, style in self._kerala_wps_cells():
            if isinstance(value, date):
                moment = value if isinstance(value, datetime) else datetime.combine(value, time.min)
                sheet.write_datetime(row, col, moment, styles[style])
            elif isinstance(value, (int, float)):
                sheet.write_number(row, col, value, styles[style])
            else:
                sheet.write_string(row, col, str(value), styles[style])
        for col, width in enumerate(KERALA_WPS_WIDTHS):
            sheet.set_column(col, col, round(width / 256.0, 1))
        sheet.set_row(0, KERALA_WPS_HEADER_HEIGHT / 20.0)
        sheet.freeze_panes(2, 2)
        book.close()
        return ('salary%s.xlsx' % self.date_from.strftime('%b%Y').upper(), buffer.getvalue(),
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
