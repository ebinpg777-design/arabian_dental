# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
import csv
import io

import xlsxwriter

from odoo import api, fields, models
from odoo.exceptions import UserError


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    # Each format is a method _export_<code>() returning (file name, bytes, mime type).
    @api.model
    def _export_formats(self):
        return [
            ('register_xlsx', self.env._("Salary register (Excel)")),
            ('bank_csv', self.env._("Bank transfer list (CSV)")),
            ('wps_sif', self.env._("WPS salary file (SIF)")),
        ]

    def _export(self, code):
        self.ensure_one()
        if code not in dict(self._export_formats()):
            raise UserError(self.env._("Unknown export."))
        return getattr(self, '_export_%s' % code)()

    def _export_slips(self):
        slips = self.slip_ids.filtered(lambda s: s.state != 'cancel').sorted(
            lambda s: (s.employee_id.sudo().barcode or '', s.employee_id.name or ''))
        if not slips:
            raise UserError(self.env._("%s has no payslip to export.", self.name))
        return slips

    def _file_stamp(self):
        return self.date_from.strftime('%Y_%m')

    # ------------------------------------------------------------------ register
    def _register_columns(self, slips):
        """[(code, label, kind)] of every component printed on these payslips, in order."""
        seen = {}
        for line in slips.line_ids.sorted(lambda l: (l.sequence, l.id)):
            if line.appears_on_payslip:
                seen.setdefault(line.code, (line.code, line.name, line.kind))
        return list(seen.values())

    def _export_register_xlsx(self):
        slips = self._export_slips()
        columns = self._register_columns(slips)
        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True})
        sheet = book.add_worksheet(self.env._("Salary Register")[:31])
        title = book.add_format({'bold': True, 'font_size': 13})
        head = book.add_format({'bold': True, 'bg_color': '#EEF1F4', 'border': 1, 'text_wrap': True, 'valign': 'top'})
        text = book.add_format({'border': 1})
        money = book.add_format({'border': 1, 'num_format': '#,##0.00'})
        total = book.add_format({'border': 1, 'bold': True, 'num_format': '#,##0.00', 'bg_color': '#EEF1F4'})
        days = book.add_format({'border': 1, 'num_format': '0.0#'})
        sheet.write(0, 0, '%s - %s' % (self.company_id.name, self.name), title)
        groups = [
            ('earning', self.env._("Total Earnings"), 'gross_amount'),
            ('deduction', self.env._("Total Deductions"), 'deduction_amount'),
        ]
        headers = [self.env._("Code"), self.env._("Employee"), self.env._("Department"),
                   self.env._("Job"), self.env._("Paid Days"), self.env._("Loss of Pay Days")]
        layout = []
        for kind, label, field in groups:
            for code, name, _kind in [c for c in columns if c[2] == kind]:
                headers.append(name)
                layout.append(('line', code))
            headers.append(label)
            layout.append(('field', field))
        headers.append(self.env._("Net Pay"))
        layout.append(('field', 'net_amount'))
        for code, name, _kind in [c for c in columns if c[2] == 'employer']:
            headers.append(name)
            layout.append(('line', code))
        headers += [self.env._("Paid By"), self.env._("Bank"), self.env._("Account")]
        for col, label in enumerate(headers):
            sheet.write(2, col, label, head)
        sums = [0.0] * len(layout)
        pay_modes = dict(self.env['hr.payslip']._fields['pay_mode']._description_selection(self.env))
        row = 3
        for slip in slips:
            employee = slip.employee_id.sudo()
            amounts = {}
            for line in slip.line_ids:
                amounts[line.code] = amounts.get(line.code, 0.0) + line.amount
            sheet.write(row, 0, employee.barcode or '', text)
            sheet.write(row, 1, employee.name, text)
            sheet.write(row, 2, slip.department_id.name or '', text)
            sheet.write(row, 3, slip.job_title or '', text)
            sheet.write(row, 4, slip.days_paid, days)
            sheet.write(row, 5, slip.days_lop, days)
            for index, (what, key) in enumerate(layout):
                value = amounts.get(key, 0.0) if what == 'line' else slip[key]
                sums[index] += value
                sheet.write(row, 6 + index, value, money)
            end = 6 + len(layout)
            bank = slip.bank_account_id.sudo()
            sheet.write(row, end, pay_modes.get(slip.pay_mode, ''), text)
            sheet.write(row, end + 1, bank.bank_name or '', text)
            sheet.write(row, end + 2, bank.account_number or '', text)
            row += 1
        sheet.write(row, 1, self.env._("Total"), total)
        for index, value in enumerate(sums):
            sheet.write(row, 6 + index, value, total)
        sheet.set_column(0, 0, 11)
        sheet.set_column(1, 3, 24)
        sheet.set_column(4, 5 + len(layout), 13)
        sheet.set_column(6 + len(layout), 8 + len(layout), 20)
        sheet.freeze_panes(3, 2)
        book.close()
        return ('salary_register_%s.xlsx' % self._file_stamp(), buffer.getvalue(),
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    # ------------------------------------------------------------------ bank
    def _bank_slips(self):
        """Payslips paid by bank transfer with something to pay, and the ones that cannot be."""
        slips = self._export_slips().filtered(lambda s: s.pay_mode == 'bank' and s.net_amount > 0)
        without = slips.filtered(lambda s: not s.bank_account_id)
        if without:
            raise UserError(self.env._(
                "No bank account on: %s.\nAdd it on the employee (or change how they are paid) "
                "and compute the payslip again.", ', '.join(without.mapped('employee_id.name'))))
        if not slips:
            raise UserError(self.env._("No payslip of %s is paid by bank transfer.", self.name))
        return slips

    def _export_bank_csv(self):
        slips = self._bank_slips()
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(['Employee Code', 'Beneficiary Name', 'Bank', 'Branch / Clearing Code',
                         'BIC', 'Account Number', 'Amount', 'Currency', 'Reference'])
        for slip in slips:
            employee = slip.employee_id.sudo()
            bank = slip.bank_account_id.sudo()
            writer.writerow([
                employee.barcode or '', bank.holder_name or employee.name, bank.bank_name or '',
                bank.clearing_number or '', bank.bank_bic or '', bank.account_number,
                '%.2f' % slip.net_amount, slip.currency_id.name, slip.number or self.name,
            ])
        return ('bank_transfer_%s.csv' % self._file_stamp(), buffer.getvalue().encode('utf-8-sig'), 'text/csv')

    # ------------------------------------------------------------------ WPS (SIF)
    def _wps_split(self, slip):
        """(fixed, variable) pay of a payslip: its net pay, split as its earnings are
        between the components of the salary and the entries typed for the month."""
        fixed = sum(slip.line_ids.filtered(
            lambda l: l.kind == 'earning' and l.rule_id.amount_type in ('employee', 'fixed')).mapped('amount'))
        gross = slip.gross_amount
        net = slip.currency_id.round(slip.net_amount)
        fixed_net = slip.currency_id.round(net * fixed / gross) if gross else net
        return fixed_net, slip.currency_id.round(net - fixed_net)

    def _export_wps_sif(self):
        """The Salary Information File banks take for a Wage Protection System: one
        EDR line per employee and one SCR line for the employer."""
        company = self.company_id
        if not company.wps_employer_id or not company.wps_bank_routing_code:
            raise UserError(self.env._(
                "Set the WPS employer ID and the employer bank code in Payroll > Configuration > Settings."))
        slips = self._bank_slips()
        incomplete = slips.filtered(lambda s: not s.employee_id.sudo().wps_person_id or not s.employee_id.sudo().wps_agent_id)
        if incomplete:
            raise UserError(self.env._(
                "WPS person ID or bank code missing on: %s.", ', '.join(incomplete.mapped('employee_id.name'))))
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        rows, total = [], 0.0
        for slip in slips:
            employee = slip.employee_id.sudo()
            fixed, variable = self._wps_split(slip)
            total += fixed + variable
            rows.append(','.join([
                'EDR', (employee.wps_person_id or '').zfill(14), (employee.wps_agent_id or '').zfill(9),
                (slip.bank_account_id.sudo().account_number or '').replace(' ', ''),
                slip.date_from.strftime('%Y-%m-%d'), slip.date_to.strftime('%Y-%m-%d'),
                '%d' % round(slip.days_month), '%.2f' % fixed, '%.2f' % variable,
                '%d' % round(slip.days_leave_paid + slip.days_leave_unpaid),
            ]))
        employer = company.wps_employer_id.zfill(13)
        rows.append(','.join([
            'SCR', employer, company.wps_bank_routing_code.zfill(9), now.strftime('%Y-%m-%d'),
            now.strftime('%H%M'), self.date_from.strftime('%m%Y'), '%d' % len(slips), '%.2f' % total,
            company.currency_id.name, (company.wps_employer_reference or self.name)[:35].replace(',', ' '),
        ]))
        return ('%s%s.SIF' % (employer, now.strftime('%y%m%d%H%M%S')),
                '\r\n'.join(rows).encode('ascii', 'replace') + b'\r\n', 'text/plain')
