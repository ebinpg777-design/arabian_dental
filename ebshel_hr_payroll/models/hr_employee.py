# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

from .salary_structure import KINDS


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    wps_person_id = fields.Char(
        'WPS Person ID', groups='hr.group_hr_user',
        help="The employee's number with the labour authority (labour card / person code).")
    wps_agent_id = fields.Char(
        'WPS Bank Code', groups='hr.group_hr_user',
        help="Routing code of the bank that holds the employee's account.")
    payslip_count = fields.Integer(compute='_compute_payroll_counts', groups='ebshel_hr_payroll.group_payroll_user')
    loan_balance = fields.Monetary(
        'Advances & Loans Outstanding', compute='_compute_payroll_counts',
        groups='ebshel_hr_payroll.group_payroll_user')
    salary_preview = fields.Json(compute='_compute_salary_preview',
                                 groups='ebshel_hr_payroll.group_payroll_user')

    def _compute_payroll_counts(self):
        slips = dict(self.env['hr.payslip']._read_group(
            [('employee_id', 'in', self.ids), ('state', '!=', 'cancel')], ['employee_id'], ['__count']))
        loans = dict(self.env['hr.loan']._read_group(
            [('employee_id', 'in', self.ids), ('state', '=', 'running')],
            ['employee_id'], ['balance_amount:sum']))
        for employee in self:
            employee.payslip_count = slips.get(employee, 0)
            employee.loan_balance = loans.get(employee, 0.0)

    @api.onchange('payroll_structure_id')
    def _onchange_payroll_structure_id(self):
        self.salary_line_ids = self.version_id._salary_line_commands(self.payroll_structure_id) \
            if self.version_id else [(5, 0, 0)] + [
                (0, 0, {'rule_id': rule.id, 'amount': 0.0})
                for rule in self.payroll_structure_id.rule_ids.filtered(lambda r: r.amount_type in ('employee', 'rate'))]

    @api.depends('payroll_structure_id', 'salary_line_ids.amount', 'salary_line_ids.rule_id', 'wage')
    def _compute_salary_preview(self):
        """A full month of this salary, as the payslip would compute it."""
        Slip = self.env['hr.payslip']
        for employee in self:
            structure = employee.payroll_structure_id
            preview = {'earnings': [], 'deductions': [], 'employer': [], 'gross': 0.0,
                       'deduction': 0.0, 'net': 0.0, 'employer_total': 0.0, 'error': ''}
            if not structure:
                employee.salary_preview = preview
                continue
            first = fields.Date.context_today(self).replace(day=1)
            slip = Slip.new({
                'employee_id': employee._origin.id or False, 'company_id': employee.company_id.id,
                'date_from': first, 'date_to': first + relativedelta(day=31), 'structure_id': structure.id,
            })
            month = float((slip.date_to - slip.date_from).days + 1)
            basis = month if structure.day_basis in ('month', 'working') else float(structure.day_basis)
            facts = {'month': month, 'basis': basis, 'out': 0.0, 'lop': 0.0, 'paid': basis,
                     'worked': basis, 'weekly_off': 0.0, 'holiday': 0.0, 'leave_paid': 0.0,
                     'leave_unpaid': 0.0, 'absent': 0.0}
            try:
                lines = slip._evaluate(_PreviewVersion(employee), facts)
            except Exception as error:  # noqa: BLE001 - shown in the preview, not raised while typing
                preview['error'] = str(error)
                employee.salary_preview = preview
                continue
            keys = {'earning': 'earnings', 'deduction': 'deductions', 'employer': 'employer'}
            totals = dict.fromkeys(dict(KINDS), 0.0)
            for line in lines:
                totals[line['kind']] += line['amount']
                if line.get('appears_on_payslip'):
                    preview[keys[line['kind']]].append({'name': line['name'], 'amount': line['amount']})
            preview.update(
                gross=totals['earning'], deduction=totals['deduction'],
                net=totals['earning'] - totals['deduction'], employer_total=totals['employer'],
                cost=totals['earning'] + totals['employer'])
            employee.salary_preview = preview

    def action_open_payslips(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Payslips"), 'res_model': 'hr.payslip',
            'view_mode': 'list,form', 'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        }

    def action_open_loans(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Advances & Loans"), 'res_model': 'hr.loan',
            'view_mode': 'list,form', 'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        }


class _PreviewVersion:
    """Stands in for the contract while the form is being typed: the engine reads
    the amounts from the screen instead of the database."""

    def __init__(self, employee):
        self._employee = employee
        self.wage = employee.wage
        self.pay_mode = employee.pay_mode
        self.contract_date_start = employee.contract_date_start

    def sudo(self):
        return self

    def _salary_amounts(self):
        return {line.rule_id.code: line.amount for line in self._employee.salary_line_ids if line.rule_id}
