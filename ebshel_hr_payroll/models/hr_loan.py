# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
import math

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import format_date

PLAN_FIELDS = ('amount', 'repay', 'instalments', 'first_due', 'interest_rate', 'interest_method', 'kind')


class HrLoan(models.Model):
    """A salary advance or a loan to an employee, recovered from the salary."""
    _name = 'hr.loan'
    _description = 'Salary Advance / Loan'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char('Reference', readonly=True, copy=False, default='/')
    kind = fields.Selection(
        [('advance', 'Salary Advance'), ('loan', 'Loan')], default='advance', required=True, tracking=True)
    employee_id = fields.Many2one(
        'hr.employee', required=True, index=True, tracking=True,
        default=lambda self: self.env.user.employee_id)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date = fields.Date('Asked On', required=True, default=fields.Date.context_today)
    amount = fields.Monetary(required=True, tracking=True)
    reason = fields.Text()
    repay = fields.Selection(
        [('full', 'In one go, from the next salary'), ('emi', 'In monthly instalments')],
        string='Repayment', default='full', required=True, tracking=True)
    instalments = fields.Integer('Number of Instalments', default=1, tracking=True)
    first_due = fields.Date(
        'First Deduction In', required=True, tracking=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
        help="The salary month of the first deduction.")
    interest_method = fields.Selection(
        [('none', 'No interest'), ('flat', 'Flat rate'), ('reducing', 'On the reducing balance')],
        default='none', required=True)
    interest_rate = fields.Float('Interest % a Year', digits=(16, 4))
    line_ids = fields.One2many('hr.loan.line', 'loan_id', string='Instalments', copy=False)
    state = fields.Selection(
        [('draft', 'Draft'), ('submitted', 'Waiting Approval'), ('approved', 'Approved'),
         ('running', 'Being Recovered'), ('closed', 'Recovered'), ('refused', 'Refused'),
         ('cancel', 'Cancelled')], default='draft', required=True, tracking=True, copy=False, index=True)
    interest_amount = fields.Monetary('Interest', compute='_compute_amounts', store=True)
    total_amount = fields.Monetary('To Recover', compute='_compute_amounts', store=True)
    paid_amount = fields.Monetary('Recovered', compute='_compute_amounts', store=True)
    balance_amount = fields.Monetary('Outstanding', compute='_compute_amounts', store=True)
    progress = fields.Integer(compute='_compute_amounts', store=True)
    emi_amount = fields.Monetary('Monthly Instalment', compute='_compute_amounts', store=True)
    disburse_date = fields.Date('Paid Out On', readonly=True, copy=False, tracking=True)
    journal_id = fields.Many2one(
        'account.journal', string='Paid Out From', check_company=True,
        domain="[('type', 'in', ('bank', 'cash'))]")
    move_id = fields.Many2one('account.move', string='Journal Entry', readonly=True, copy=False)
    approver_id = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False)
    is_officer = fields.Boolean(compute='_compute_is_officer')
    posts_entries = fields.Boolean(related='company_id.payroll_post_entries')
    schedule = fields.Json(compute='_compute_schedule')

    _amount_positive = models.Constraint('CHECK(amount > 0)', 'The amount must be more than zero.')

    def _compute_is_officer(self):
        self.is_officer = self.env.user.has_group('ebshel_hr_payroll.group_payroll_user')

    @api.depends('line_ids.amount', 'line_ids.state', 'line_ids.interest', 'amount')
    def _compute_amounts(self):
        for loan in self:
            lines = loan.line_ids
            loan.interest_amount = sum(lines.mapped('interest'))
            loan.total_amount = sum(lines.mapped('amount')) if lines else loan.amount
            loan.paid_amount = sum(lines.filtered(lambda l: l.state == 'paid').mapped('amount'))
            loan.balance_amount = loan.total_amount - loan.paid_amount
            loan.progress = round(100.0 * loan.paid_amount / loan.total_amount) if loan.total_amount else 0
            due = lines.filtered(lambda l: l.state == 'due')
            loan.emi_amount = due[:1].amount

    @api.depends('line_ids.amount', 'line_ids.state', 'line_ids.date_due')
    def _compute_schedule(self):
        for loan in self:
            loan.schedule = {
                'total': loan.total_amount, 'paid': loan.paid_amount, 'balance': loan.balance_amount,
                'progress': loan.progress,
                'lines': [{
                    'id': line.id, 'label': format_date(self.env, line.date_due, date_format='MMM y'),
                    'amount': line.amount, 'state': line.state, 'how': line.paid_how or '',
                } for line in loan.line_ids],
            }

    @api.onchange('kind')
    def _onchange_kind(self):
        if self.kind == 'loan':
            self.repay = 'emi'
            self.instalments = max(self.instalments, 6)
        else:
            self.interest_method = 'none'

    @api.onchange('repay')
    def _onchange_repay(self):
        if self.repay == 'full':
            self.instalments = 1

    @api.constrains('instalments', 'interest_rate')
    def _check_plan(self):
        for loan in self:
            if loan.instalments < 1 or loan.instalments > 240:
                raise ValidationError(self.env._("Choose between 1 and 240 instalments."))
            if loan.interest_rate < 0:
                raise ValidationError(self.env._("An interest rate cannot be below zero."))

    # ------------------------------------------------------------------ the plan
    def _plan(self):
        """[(due date, principal, interest)] of a fresh repayment plan."""
        self.ensure_one()
        count = 1 if self.repay == 'full' else max(1, self.instalments)
        currency = self.currency_id
        whole = currency.is_zero(self.amount - round(self.amount)) and self.amount >= count
        cut = (lambda value: float(math.floor(value))) if whole else currency.round
        rate = self.interest_rate if self.interest_method != 'none' else 0.0
        plan, balance = [], self.amount
        monthly = rate / 1200.0
        if self.interest_method == 'reducing' and monthly:
            factor = (1 + monthly) ** count
            instalment = cut(self.amount * monthly * factor / (factor - 1))
        for index in range(count):
            last = index == count - 1
            if self.interest_method == 'reducing' and monthly:
                interest = currency.round(balance * monthly)
                principal = balance if last else min(balance, instalment - interest)
            else:
                interest = currency.round(self.amount * rate / 100.0 * count / 12.0 / count)
                principal = balance if last else cut(self.amount / count)
            plan.append((self.first_due.replace(day=1) + relativedelta(months=index), principal, interest))
            balance = currency.round(balance - principal)
        return plan

    def _rebuild_lines(self):
        """Lay the instalments out again; only while nothing is recovered yet."""
        for loan in self:
            if loan.state in ('running', 'closed') or any(l.state == 'paid' for l in loan.line_ids):
                continue
            loan.sudo().line_ids.unlink()
            if loan.amount > 0 and loan.first_due:
                self.env['hr.loan.line'].sudo().create([{
                    'loan_id': loan.id, 'sequence': number, 'date_due': due,
                    'principal': principal, 'interest': interest,
                } for number, (due, principal, interest) in enumerate(loan._plan(), start=1)])

    @api.model_create_multi
    def create(self, vals_list):
        officer = self.env.user.has_group('ebshel_hr_payroll.group_payroll_user')
        for vals in vals_list:
            if not officer and not self.env.su:
                mine = self.env.user.employee_id.id
                if vals.setdefault('employee_id', mine) != mine:
                    raise AccessError(self.env._("You can only ask for yourself."))
            if vals.get('name', '/') == '/':
                code = 'hr.loan.loan' if vals.get('kind') == 'loan' else 'hr.loan.advance'
                vals['name'] = self.env['ir.sequence'].sudo().next_by_code(code) or '/'
        loans = super().create(vals_list)
        loans._rebuild_lines()
        return loans

    def write(self, vals):
        officer = self.env.user.has_group('ebshel_hr_payroll.group_payroll_user')
        if not officer and not self.env.su:
            if set(vals) - {'amount', 'reason', 'repay', 'instalments', 'first_due', 'kind', 'date', 'state'}:
                raise AccessError(self.env._("Only a payroll officer changes this."))
            if any(loan.state not in ('draft', 'submitted') for loan in self) or \
                    vals.get('state', 'draft') not in ('draft', 'submitted', 'cancel'):
                raise AccessError(self.env._("A request that is approved can no longer be changed."))
        result = super().write(vals)
        if set(vals) & set(PLAN_FIELDS):
            self._rebuild_lines()
        return result

    # ------------------------------------------------------------------ actions
    def _check_limits(self):
        for loan in self.filtered(lambda l: l.kind == 'advance'):
            company = loan.company_id
            employee = loan.employee_id.sudo()
            limit = company.payroll_advance_limit_percent
            wage = employee._get_version(loan.date).wage
            if limit and wage and loan.amount > wage * limit / 100.0:
                raise UserError(self.env._(
                    "A salary advance is limited to %(percent)s%% of the monthly wage: at most %(amount)s.",
                    percent='%g' % limit, amount=loan.currency_id.format(wage * limit / 100.0)))
            if company.payroll_single_advance and self.sudo().search_count([
                    ('employee_id', '=', employee.id), ('kind', '=', 'advance'),
                    ('state', 'in', ('submitted', 'approved', 'running')), ('id', '!=', loan.id)]):
                raise UserError(self.env._(
                    "%s has a salary advance that is not recovered yet.", employee.name))

    def action_submit(self):
        self._check_limits()
        self.filtered(lambda l: l.state == 'draft').write({'state': 'submitted'})
        return True

    def _check_officer(self):
        if not self.env.su and not self.env.user.has_group('ebshel_hr_payroll.group_payroll_user'):
            raise AccessError(self.env._("Only a payroll officer does this."))

    def action_approve(self):
        self._check_officer()
        self._check_limits()
        loans = self.filtered(lambda l: l.state in ('draft', 'submitted'))
        loans.write({'state': 'approved', 'approver_id': self.env.user.id})
        for loan in loans:
            if not loan.line_ids:
                loan._rebuild_lines()
        return True

    def action_refuse(self):
        self._check_officer()
        self.filtered(lambda l: l.state in ('submitted', 'approved')).write({'state': 'refused'})
        return True

    def action_disburse(self):
        """The money left the company: recovery starts."""
        self._check_officer()
        for loan in self:
            if loan.state != 'approved':
                raise UserError(self.env._("%s must be approved before it is paid out.", loan.name))
            loan.write({
                'state': 'running', 'disburse_date': loan.disburse_date or fields.Date.context_today(self),
                'move_id': loan._post_disbursement().id,
            })
        return True

    def _post_disbursement(self):
        company = self.company_id
        Move = self.env['account.move']
        if not company.payroll_post_entries:
            return Move
        if not company.payroll_loan_account_id or not self.journal_id.default_account_id:
            raise UserError(self.env._(
                "To post this, choose where it is paid out from (on the request) and the "
                "advances & loans account (Payroll > Configuration > Settings)."))
        partner = self.employee_id.sudo().work_contact_id
        move = Move.sudo().with_company(company).create({
            'move_type': 'entry', 'journal_id': self.journal_id.id,
            'date': fields.Date.context_today(self), 'ref': '%s - %s' % (self.name, self.employee_id.name),
            'line_ids': [
                (0, 0, {'account_id': company.payroll_loan_account_id.id, 'partner_id': partner.id,
                        'name': self.name, 'debit': self.amount, 'credit': 0.0}),
                (0, 0, {'account_id': self.journal_id.default_account_id.id, 'partner_id': partner.id,
                        'name': self.name, 'debit': 0.0, 'credit': self.amount}),
            ],
        })
        move.action_post()
        return move

    def action_cancel(self):
        for loan in self:
            if any(line.state == 'paid' for line in loan.line_ids):
                raise UserError(self.env._("%s is partly recovered already: settle it instead.", loan.name))
            if loan.state == 'running':
                loan._check_officer()
            if loan.move_id:
                self.env['hr.payslip.run']._undo_move(loan.move_id)
        self.write({'state': 'cancel', 'move_id': False})
        return True

    def action_draft(self):
        self.filtered(lambda l: l.state in ('refused', 'cancel')).write({'state': 'draft', 'approver_id': False})
        self._rebuild_lines()
        return True

    def action_postpone(self):
        """Every instalment still due moves one month later."""
        self._check_officer()
        for line in self.line_ids.filtered(lambda l: l.state == 'due'):
            line.date_due += relativedelta(months=1)
        return True

    def action_open_settle(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Settle or Reschedule"),
            'res_model': 'hr.loan.settle', 'view_mode': 'form', 'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    def _check_closed(self):
        for loan in self:
            due = loan.line_ids.filtered(lambda l: l.state == 'due')
            if loan.state == 'running' and not due:
                loan.state = 'closed'
            elif loan.state == 'closed' and due:
                loan.state = 'running'

    @api.ondelete(at_uninstall=False)
    def _unlink_only_new(self):
        if any(loan.state in ('running', 'closed') for loan in self):
            raise UserError(self.env._("An advance or a loan that was paid out cannot be deleted."))


class HrLoanLine(models.Model):
    _name = 'hr.loan.line'
    _description = 'Advance / Loan Instalment'
    _order = 'loan_id, date_due, sequence, id'

    loan_id = fields.Many2one('hr.loan', required=True, ondelete='cascade', index=True)
    employee_id = fields.Many2one(related='loan_id.employee_id', store=True, index=True)
    currency_id = fields.Many2one(related='loan_id.currency_id')
    sequence = fields.Integer('No.', default=1)
    date_due = fields.Date('Salary Month', required=True, index=True)
    principal = fields.Monetary()
    interest = fields.Monetary()
    amount = fields.Monetary(compute='_compute_amount', store=True)
    state = fields.Selection([('due', 'Due'), ('paid', 'Recovered')], default='due', required=True, index=True)
    paid_how = fields.Selection([('salary', 'From the salary'), ('direct', 'Paid back directly')], readonly=True)
    paid_date = fields.Date(readonly=True)
    payslip_id = fields.Many2one('hr.payslip', readonly=True, ondelete='set null', index='btree_not_null')

    @api.depends('principal', 'interest')
    def _compute_amount(self):
        for line in self:
            line.amount = line.principal + line.interest

    def _take(self, amount, how, date, slip=None):
        """Recover `amount` of this instalment; what is left falls due a month after the last one."""
        self.ensure_one()
        currency = self.currency_id
        amount = currency.round(amount)
        if currency.is_zero(amount) or self.state != 'due':
            return
        if currency.compare_amounts(amount, self.amount) < 0:
            interest = min(self.interest, amount)
            principal = amount - interest
            last = max(self.loan_id.line_ids.mapped('date_due'))
            self.copy({
                'principal': self.principal - principal, 'interest': self.interest - interest,
                'date_due': last + relativedelta(months=1),
                'sequence': max(self.loan_id.line_ids.mapped('sequence')) + 1,
            })
            self.write({'principal': principal, 'interest': interest})
        self.write({'state': 'paid', 'paid_how': how, 'paid_date': date, 'payslip_id': slip and slip.id})
        self.loan_id._check_closed()

    def _recover(self, slip, amount):
        self._take(amount, 'salary', slip.date_to, slip)

    def _release(self, slip):
        for line in self.filtered(lambda l: l.payslip_id == slip):
            line.write({'state': 'due', 'paid_how': False, 'paid_date': False, 'payslip_id': False})
        self.loan_id._check_closed()

    def action_postpone(self):
        """This instalment and the ones after it move one month later."""
        self.ensure_one()
        self.loan_id._check_officer()
        for line in self.loan_id.line_ids.filtered(lambda l: l.state == 'due' and l.date_due >= self.date_due):
            line.date_due += relativedelta(months=1)
        return True
