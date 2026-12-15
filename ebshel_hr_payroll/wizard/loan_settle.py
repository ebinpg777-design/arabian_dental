# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class HrLoanSettle(models.TransientModel):
    _name = 'hr.loan.settle'
    _description = 'Settle or Reschedule an Advance / Loan'

    loan_id = fields.Many2one('hr.loan', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='loan_id.currency_id')
    balance = fields.Monetary(related='loan_id.balance_amount')
    mode = fields.Selection(
        [('direct', 'The employee pays back now'),
         ('salary', 'Recover everything from the next salary'),
         ('plan', 'Spread what is left over new instalments')],
        string='What Happens', default='direct', required=True)
    amount = fields.Monetary(compute='_compute_amount', store=True, readonly=False)
    date = fields.Date(required=True, default=fields.Date.context_today)
    journal_id = fields.Many2one('account.journal', string='Received In', domain="[('type', 'in', ('bank', 'cash'))]")
    posts = fields.Boolean(related='loan_id.company_id.payroll_post_entries')
    instalments = fields.Integer(default=3)
    first_due = fields.Date(
        'First Deduction In', default=lambda self: fields.Date.context_today(self).replace(day=1))

    @api.depends('loan_id')
    def _compute_amount(self):
        for wizard in self:
            wizard.amount = wizard.loan_id.balance_amount

    def _due_lines(self):
        loan = self.loan_id
        loan._check_officer()
        if loan.state != 'running':
            raise UserError(self.env._("%s is not being recovered.", loan.name))
        return loan.line_ids.filtered(lambda l: l.state == 'due').sorted(lambda l: (l.date_due, l.sequence))

    def action_apply(self):
        self.ensure_one()
        lines = self._due_lines().sudo()
        loan = self.loan_id.sudo()
        currency = loan.currency_id
        if self.mode == 'direct':
            if self.amount <= 0 or currency.compare_amounts(self.amount, loan.balance_amount) > 0:
                raise UserError(self.env._("Pay back between 0 and %s.", currency.format(loan.balance_amount)))
            self._post_receipt()
            left = self.amount
            for line in lines:
                if currency.is_zero(left):
                    break
                taken = min(left, line.amount)
                line._take(taken, 'direct', self.date)
                left -= taken
            loan.message_post(body=self.env._("%s paid back directly.", currency.format(self.amount)))
        else:
            count = 1 if self.mode == 'salary' else self.instalments
            if count < 1:
                raise UserError(self.env._("Choose at least one instalment."))
            principal = sum(lines.mapped('principal'))
            interest = sum(lines.mapped('interest'))
            first = (self.first_due or self.date).replace(day=1)
            number = max(loan.line_ids.mapped('sequence') or [0])
            lines.unlink()
            share = currency.round(principal / count)
            for index in range(count):
                last = index == count - 1
                self.env['hr.loan.line'].sudo().create({
                    'loan_id': loan.id, 'sequence': number + index + 1,
                    'date_due': first + relativedelta(months=index),
                    'principal': principal - share * (count - 1) if last else share,
                    'interest': interest if last else 0.0,
                })
            loan.message_post(body=self.env._(
                "What is left (%(amount)s) now falls due in %(count)s instalment(s).",
                amount=currency.format(principal + interest), count=count))
        return {'type': 'ir.actions.act_window_close'}

    def _post_receipt(self):
        loan = self.loan_id
        company = loan.company_id
        if not company.payroll_post_entries:
            return
        if not self.journal_id.default_account_id or not company.payroll_loan_account_id:
            raise UserError(self.env._(
                "Choose the journal the money is received in, and the advances & loans account "
                "in Payroll > Configuration > Settings."))
        partner = loan.employee_id.sudo().work_contact_id
        move = self.env['account.move'].sudo().with_company(company).create({
            'move_type': 'entry', 'journal_id': self.journal_id.id, 'date': self.date,
            'ref': self.env._("%s - paid back", loan.name),
            'line_ids': [
                (0, 0, {'account_id': self.journal_id.default_account_id.id, 'partner_id': partner.id,
                        'name': loan.name, 'debit': self.amount, 'credit': 0.0}),
                (0, 0, {'account_id': company.payroll_loan_account_id.id, 'partner_id': partner.id,
                        'name': loan.name, 'debit': 0.0, 'credit': self.amount}),
            ],
        })
        move.action_post()
