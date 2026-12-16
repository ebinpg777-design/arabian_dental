import io
from collections import defaultdict

import xlsxwriter

from odoo import api, models
from odoo.exceptions import UserError


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    @api.model
    def _export_formats(self):
        return super()._export_formats() + [
            ('lab_salary_sheet', self.env._("Salary sheet - the lab's monthly workbook (Excel)")),
        ]

    # ------------------------------------------------------------------ the buttons
    def _download(self, code):
        """Make the file through the Export window, so it is kept on the pay run too."""
        self.ensure_one()
        return self.env['hr.payslip.export'].create({'run_id': self.id, 'file_format': code}).action_export()

    def action_export_wps_register(self):
        formats = dict(self._export_formats())
        return self._download('kerala_wps_xls' if 'kerala_wps_xls' in formats else 'kerala_wps_xlsx')

    def action_export_salary_sheet(self):
        return self._download('lab_salary_sheet')

    @api.model
    def _desk_downloads(self, runs):
        """The lab's own salary sheet beside the WPS files on the Payroll desk."""
        files = super()._desk_downloads(runs)
        run = runs.filtered('slip_count')[:1]
        if not run:
            return files
        slips = self.env['hr.payslip'].search([
            ('company_id', '=', run.company_id.id), ('date_from', '=', run.date_from),
            ('date_to', '=', run.date_to), ('state', '!=', 'cancel')])
        return files + [{
            'code': 'lab_salary_sheet',
            'title': self.env._("Salary Sheet"),
            'hint': self.env._("The lab's monthly workbook: permanent, contract, trainees and "
                               "daily wages, executives, staff list"),
            'icon': 'fa-table', 'tone': 'blue', 'ext': '.xlsx',
            'people': len(slips), 'unit': self.env._("payslips"),
            'amount': sum(slips.mapped('net_amount')),
            'empty': self.env._("No payslip this month"),
        }]

    # ------------------------------------------------------------------ the salary sheet
    def _month_slips(self):
        """Every payslip of the company for this period, whichever pay run it is in."""
        self.ensure_one()
        slips = self.env['hr.payslip'].search([
            ('company_id', '=', self.company_id.id), ('date_from', '=', self.date_from),
            ('date_to', '=', self.date_to), ('state', '!=', 'cancel'),
        ])
        if not slips:
            raise UserError(self.env._("%s has no payslip to export.", self.name))
        return slips.sorted(lambda s: (s.employee_id.sudo().barcode or '~', s.employee_id.name or ''))

    @api.model
    def _slip_figures(self, slip):
        """What the salary sheet reads off one payslip."""
        amounts = defaultdict(float)
        for line in slip.line_ids:
            amounts[line.code] += line.amount
        columns = slip._wps_columns()
        version = slip.version_id.sudo()
        salary = sum(line.amount for line in version.salary_line_ids
                     if line.kind == 'earning' and not line.is_rate)
        # paid by the day: a day rate and no monthly wage ("25 DAYS" on the lab's sheet);
        # someone on the same structure with a monthly wage shows the wage
        day_rate = not salary and any(line.is_rate and line.amount for line in version.salary_line_ids)
        return {
            'code': slip.employee_id.sudo().barcode or '',
            'name': slip.employee_id.name or '',
            'salary': salary,
            'days': slip.days_paid,
            'day_rate': day_rate,
            'advance': columns.get('advance', 0.0),
            'welfare': columns.get('welfare', 0.0),
            'insurance': amounts['GROUP_INS'],
            'pt_half_year': slip.employee_id.sudo().l10n_in_pt_amount or 0.0,
            'pt': columns.get('pt', 0.0),
            'fine': columns.get('fine', 0.0),
            'uniform': amounts['UNIFORM'],
            'leave': slip.days_leave,
            'lop': slip.days_lop,
            'basic': amounts['BASIC'],
            'commission': amounts['INCENTIVE'],
            'pf': amounts['EPF'],
            'gross': slip.gross_amount,
            'deduction': slip.deduction_amount,
            'net': slip.net_amount,
        }

    # (heading, figure key, kind) of each tab's columns: the lab's own columns in its
    # order, then what the payslip came to, so the sheet can be checked against it.
    _SHEET_COLUMNS = {
        'salary': [
            ('EMPLOYEE CODE', 'code', 'text'), ('EMPLOYEE NAME', 'name', 'text'),
            ('ADVANCE AMOUNT', 'advance', 'money'), ('WELFARE FUND', 'welfare', 'money'),
            ('INSURANCE', 'insurance', 'money'), ('PROF TAX (HALF YEAR)', 'pt_half_year', 'money'),
            ('PROF TAX (THIS MONTH)', 'pt', 'money'), ('FINE', 'fine', 'money'),
            ('LEAVE', 'leave', 'days'), ('cut', 'lop', 'days'),
            ('GROSS SALARY', 'gross', 'money'), ('DEDUCTIONS', 'deduction', 'money'), ('NET SALARY', 'net', 'money'),
        ],
        'contract': [
            ('EMPLOYEE CODE', 'code', 'text'), ('NAME', 'name', 'text'), ('GROSS SALARY', 'salary', 'money'),
            ('ADVANCE AMOUNT', 'advance', 'money'), ('WELFARE FUND', 'welfare', 'money'),
            ('INSURANCE', 'insurance', 'money'), ('UNIFORM', 'uniform', 'money'), ('FINE', 'fine', 'money'),
            ('LEAVE', 'leave', 'days'), ('cut', 'lop', 'days'),
            ('EARNED', 'gross', 'money'), ('DEDUCTIONS', 'deduction', 'money'), ('NET SALARY', 'net', 'money'),
        ],
        'trainee': [
            ('EMPLOYEE CODE', 'code', 'text'), ('NAME', 'name', 'text'), ('SALARY / DAYS', 'salary', 'salary'),
            ('ADVANCE AMOUNT', 'advance', 'money'), ('UNIFORM', 'uniform', 'money'),
            ('LEAVE', 'leave', 'days'), ('cut', 'lop', 'days'),
            ('EARNED', 'gross', 'money'), ('DEDUCTIONS', 'deduction', 'money'), ('NET SALARY', 'net', 'money'),
        ],
    }
    _SHEET_NAMES = {'salary': 'SALARY', 'contract': 'CONTRACT', 'trainee': 'DAILY & TRAINEE'}

    def _export_lab_salary_sheet(self):
        slips = self._month_slips()
        month = self.date_from.strftime('%b %Y').upper()
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True})
        base = {'font_name': 'Calibri', 'font_size': 11, 'border': 1, 'valign': 'vcenter'}
        styles = {
            'title': book.add_format({'font_name': 'Calibri', 'font_size': 13, 'bold': True}),
            'head': book.add_format(dict(base, bold=True, text_wrap=True, align='center', bg_color='#F2F2F2')),
            'text': book.add_format(base),
            'money': book.add_format(dict(base, num_format='#,##0;-#,##0;""')),
            'days': book.add_format(dict(base, num_format='0.##;-0.##;""', align='center')),
            'salary': book.add_format(dict(base, num_format='#,##0', align='right')),
            'total': book.add_format(dict(base, bold=True, num_format='#,##0;-#,##0;""', bg_color='#F2F2F2')),
            'total_label': book.add_format(dict(base, bold=True, bg_color='#F2F2F2')),
        }

        # people by tab, then by heading: one heading per salary structure, in the
        # order the structures first appear
        tabs = defaultdict(dict)
        for slip in slips:
            structure = slip.structure_id
            heading = (structure.lab_sheet_title or structure.name or '').upper()
            tabs[structure.lab_sheet or 'salary'].setdefault(heading, []).append(self._slip_figures(slip))

        for tab in ('salary', 'contract', 'trainee'):
            if tab not in tabs:
                continue
            sheet = book.add_worksheet(self._SHEET_NAMES[tab])
            columns = self._SHEET_COLUMNS[tab]
            row = 0
            for heading, people in tabs[tab].items():
                sheet.merge_range(row, 0, row, len(columns) - 1, '%s (%s)' % (heading, month), styles['title'])
                row += 1
                for col, (label, _key, _kind) in enumerate(columns):
                    sheet.write(row, col, label, styles['head'])
                row += 1
                sums = defaultdict(float)
                for figures in people:
                    for col, (_label, key, kind) in enumerate(columns):
                        value = figures[key]
                        if kind == 'salary':
                            if figures['day_rate']:
                                sheet.write(row, col, '%g DAYS' % figures['days'], styles['text'])
                            else:
                                sheet.write_number(row, col, value, styles['salary'])
                                sums[key] += value
                        elif kind in ('money', 'days'):
                            sheet.write_number(row, col, value, styles[kind])
                            sums[key] += value
                        else:
                            sheet.write(row, col, value, styles['text'])
                    row += 1
                sheet.write(row, 0, '', styles['total_label'])
                sheet.write(row, 1, self.env._("TOTAL (%s)", len(people)), styles['total_label'])
                for col, (_label, key, _kind) in enumerate(columns[2:], start=2):
                    if key in sums:
                        sheet.write_number(row, col, sums[key], styles['total'])
                    else:
                        sheet.write(row, col, '', styles['total'])
                row += 3
            sheet.set_column(0, 0, 14)
            sheet.set_column(1, 1, 28)
            sheet.set_column(2, len(columns) - 1, 12)
            sheet.set_row(1, 32)

        # the executives' commission (the lab's Sheet1)
        executives = slips.filtered(lambda s: any(l.code == 'INCENTIVE' and l.amount for l in s.line_ids))
        if executives:
            sheet = book.add_worksheet('EXECUTIVES')
            headers = ['SL NO.', 'EXECUTIVE NAME', 'EMPLOYEE CODE', 'BASIC SALARY', 'COMMISSION', 'PF DEDUCTION']
            sheet.merge_range(0, 0, 0, len(headers) - 1, "EXECUTIVES' COMMISSION (%s)" % month, styles['title'])
            for col, label in enumerate(headers):
                sheet.write(1, col, label, styles['head'])
            sums = defaultdict(float)
            for number, slip in enumerate(executives, start=1):
                figures = self._slip_figures(slip)
                sheet.write_number(1 + number, 0, number, styles['days'])
                sheet.write(1 + number, 1, figures['name'], styles['text'])
                sheet.write(1 + number, 2, figures['code'], styles['text'])
                for col, key in ((3, 'basic'), (4, 'commission'), (5, 'pf')):
                    sheet.write_number(1 + number, col, figures[key], styles['money'])
                    sums[key] += figures[key]
            last = 2 + len(executives)
            sheet.write(last, 1, self.env._("TOTAL"), styles['total_label'])
            for col, key in ((3, 'basic'), (4, 'commission'), (5, 'pf')):
                sheet.write_number(last, col, sums[key], styles['total'])
            sheet.set_column(0, 0, 7)
            sheet.set_column(1, 1, 28)
            sheet.set_column(2, 5, 14)

        # every one paid this month, numbered (the lab's Sheet3)
        sheet = book.add_worksheet('STAFF LIST')
        sheet.merge_range(0, 0, 0, 3, 'STAFF (%s)' % month, styles['title'])
        for col, label in enumerate(['SL NO.', 'NAME', 'EMPLOYEE CODE', 'LISTED UNDER']):
            sheet.write(1, col, label, styles['head'])
        for number, slip in enumerate(slips, start=1):
            structure = slip.structure_id
            sheet.write_number(1 + number, 0, number, styles['days'])
            sheet.write(1 + number, 1, slip.employee_id.name or '', styles['text'])
            sheet.write(1 + number, 2, slip.employee_id.sudo().barcode or '', styles['text'])
            sheet.write(1 + number, 3, (structure.lab_sheet_title or structure.name or '').upper(), styles['text'])
        sheet.set_column(0, 0, 7)
        sheet.set_column(1, 1, 28)
        sheet.set_column(2, 3, 22)

        book.close()
        return ('%s.xlsx' % self.date_from.strftime('%b %Y').lower(), buffer.getvalue(),
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
