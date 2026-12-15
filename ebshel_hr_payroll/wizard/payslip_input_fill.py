# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
import re

from odoo import fields, models
from odoo.exceptions import UserError


class HrPayslipInputFill(models.TransientModel):
    """Put one kind of entry (a bonus, an incentive, a fine) on many payslips of a
    pay run at once: the same amount for everyone chosen, or a pasted list."""
    _name = 'hr.payslip.input.fill'
    _description = 'Add an Entry to Many Payslips'

    run_id = fields.Many2one('hr.payslip.run', required=True, ondelete='cascade')
    input_type_id = fields.Many2one('hr.payslip.input.type', string='What', required=True)
    name = fields.Char('Description')
    mode = fields.Selection(
        [('same', 'The same amount for the employees I choose'), ('list', 'A list I paste')],
        default='same', required=True)
    currency_id = fields.Many2one(related='run_id.currency_id')
    amount = fields.Monetary()
    employee_ids = fields.Many2many('hr.employee', string='Employees', help="Empty: everyone in the pay run.")
    pasted = fields.Text(
        'List', help="One employee a line: the badge ID or the name, then the amount. "
                     "Copy two columns from a spreadsheet, or separate them with a comma.")
    replace = fields.Boolean(
        'Replace What Is There', default=True,
        help="An entry of this kind already on a payslip is replaced, not added to.")

    def _amounts(self):
        """{payslip: amount} this wizard asks for."""
        slips = self.run_id.slip_ids.filtered(lambda s: s.state == 'draft')
        if self.mode == 'same':
            if self.employee_ids:
                slips = slips.filtered(lambda s: s.employee_id in self.employee_ids)
            return {slip: self.amount for slip in slips}
        by_key = {}
        for slip in slips:
            employee = slip.employee_id.sudo()
            for key in (employee.barcode, employee.name):
                if key:
                    by_key.setdefault(re.sub(r'\s+', ' ', key).strip().upper(), slip)
        amounts, unknown = {}, []
        for row in (self.pasted or '').splitlines():
            if not row.strip():
                continue
            parts = [p.strip() for p in re.split(r'[\t;,]', row) if p.strip()]
            try:
                amount = float(parts[-1].replace(' ', ''))
            except (ValueError, IndexError):
                unknown.append(row.strip())
                continue
            slip = by_key.get(re.sub(r'\s+', ' ', ' '.join(parts[:-1])).strip().upper())
            if not slip:
                unknown.append(row.strip())
                continue
            amounts[slip] = amounts.get(slip, 0.0) + amount
        if unknown:
            raise UserError(self.env._(
                "These lines match no draft payslip of the pay run (or have no amount):\n%s",
                '\n'.join(unknown[:15])))
        return amounts

    def action_apply(self):
        self.ensure_one()
        if self.run_id.state != 'draft':
            raise UserError(self.env._("%s is confirmed: reopen it first.", self.run_id.name))
        amounts = self._amounts()
        if not amounts:
            raise UserError(self.env._("Nothing to add."))
        Entry = self.env['hr.payslip.input']
        for slip, amount in amounts.items():
            if self.replace:
                slip.input_line_ids.filtered(
                    lambda e: e.input_type_id == self.input_type_id and not e.loan_line_id).unlink()
            if amount:
                Entry.create({
                    'slip_id': slip.id, 'input_type_id': self.input_type_id.id,
                    'name': self.name or self.input_type_id.name, 'amount': amount,
                })
        self.env['hr.payslip'].browse([slip.id for slip in amounts]).action_compute()
        return {'type': 'ir.actions.act_window_close'}
