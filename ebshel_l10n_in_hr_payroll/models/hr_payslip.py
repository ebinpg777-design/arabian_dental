# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import models


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def _employee_facts(self, version):
        facts = super()._employee_facts(version)
        employee = self.employee_id.sudo()
        facts.update(
            pf=employee.l10n_in_pf_member,
            pf_above_ceiling=employee.l10n_in_pf_above_ceiling,
            esi=employee.l10n_in_esi_member,
            lwf=employee.l10n_in_lwf_member,
            pt_amount=employee.l10n_in_pt_amount or 0.0,
            regime=employee.l10n_in_tax_regime or 'new',
            tds_amount=employee.l10n_in_tds_amount or 0.0,
            tds=not employee.l10n_in_tds_exempt,
            has_uan=bool(employee.l10n_in_uan),
        )
        return facts

    def _wps_columns(self):
        """{register column: amount} of this payslip."""
        self.ensure_one()
        columns = {}
        for line in self.line_ids:
            if line.kind == 'employer':
                continue
            column = line.rule_id.l10n_in_wps_column or line.input_type_id.l10n_in_wps_column
            if not column:
                column = 'other_allowance' if line.kind == 'earning' else 'other_deduction'
            columns[column] = columns.get(column, 0.0) + line.amount
        return columns
