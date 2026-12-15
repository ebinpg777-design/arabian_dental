# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError


class HrPayslipPay(models.TransientModel):
    _name = 'hr.payslip.pay'
    _description = 'Mark Payslips as Paid'

    slip_ids = fields.Many2many('hr.payslip')
    run_id = fields.Many2one('hr.payslip.run')
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    payment_date = fields.Date(required=True, default=fields.Date.context_today)
    reference = fields.Char()
    journal_id = fields.Many2one(
        'account.journal', string='Paid From', check_company=True,
        domain="[('type', 'in', ('bank', 'cash'))]")
    posts = fields.Boolean(related='company_id.payroll_post_entries')
    amount = fields.Monetary(compute='_compute_amount')
    count = fields.Integer(compute='_compute_amount')

    @api.depends('slip_ids')
    def _compute_amount(self):
        for wizard in self:
            slips = wizard.slip_ids.filtered(lambda s: s.state == 'done')
            wizard.amount = sum(slips.mapped('net_amount'))
            wizard.count = len(slips)

    @api.model
    def _open_for(self, slips, run=None):
        slips = slips.filtered(lambda s: s.state == 'done')
        if not slips:
            raise UserError(self.env._("Nothing to pay: confirm the payslips first."))
        wizard = self.create({
            'slip_ids': [(6, 0, slips.ids)], 'run_id': run.id if run else False,
            'company_id': slips[0].company_id.id,
        })
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Mark as Paid"),
            'res_model': self._name, 'res_id': wizard.id, 'view_mode': 'form', 'target': 'new',
        }

    def _post_payment(self, slips):
        company = self.company_id
        Move = self.env['account.move']
        if not company.payroll_post_entries:
            return Move
        if not self.journal_id.default_account_id or not company.payroll_payable_account_id:
            raise UserError(self.env._(
                "Choose the bank or cash journal the salaries are paid from, and the salaries "
                "payable account in Payroll > Configuration > Settings."))
        owed = defaultdict(float)
        for slip in slips:
            owed[slip.employee_id.sudo().work_contact_id.id] += slip.net_amount
        label = self.reference or (self.run_id.name if self.run_id else slips[:1].name)
        lines = [(0, 0, {
            'account_id': company.payroll_payable_account_id.id, 'partner_id': partner, 'name': label,
            'debit': amount if amount > 0 else 0.0, 'credit': -amount if amount < 0 else 0.0,
        }) for partner, amount in owed.items() if not company.currency_id.is_zero(amount)]
        total = sum(owed.values())
        lines.append((0, 0, {
            'account_id': self.journal_id.default_account_id.id, 'name': label,
            'debit': -total if total < 0 else 0.0, 'credit': total if total > 0 else 0.0,
        }))
        move = Move.sudo().with_company(company).create({
            'move_type': 'entry', 'journal_id': self.journal_id.id, 'date': self.payment_date,
            'ref': label, 'line_ids': lines,
        })
        move.action_post()
        return move

    def action_pay(self):
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state == 'done')
        move = self._post_payment(slips)
        slips._mark_paid(self.payment_date, self.reference)
        run = self.run_id
        if run:
            values = {'payment_move_id': move.id or run.payment_move_id.id}
            if not run.slip_ids.filtered(lambda s: s.state == 'done'):
                values.update(state='paid', payment_date=self.payment_date)
            run.write(values)
        return {'type': 'ir.actions.act_window_close'}
