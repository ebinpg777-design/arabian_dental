# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date


class HrPayslipRun(models.Model):
    _name = 'hr.payslip.run'
    _description = 'Pay Run'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, id desc'

    name = fields.Char(compute='_compute_name', store=True, readonly=False, required=True, precompute=True)
    # the name made from the period and the filters: while the name still is this one it
    # follows them; a name typed by hand stays
    name_auto = fields.Char(copy=False, readonly=False)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(
        required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(
        required=True, default=lambda self: fields.Date.context_today(self) + relativedelta(day=31))
    structure_ids = fields.Many2many(
        'hr.payroll.structure', string='Only These Structures',
        help="Empty: every employee with a salary structure.")
    department_ids = fields.Many2many('hr.department', string='Only These Departments')
    state = fields.Selection(
        [('draft', 'In Preparation'), ('done', 'Confirmed'), ('paid', 'Paid'), ('cancel', 'Cancelled')],
        default='draft', required=True, tracking=True, copy=False)
    slip_ids = fields.One2many('hr.payslip', 'run_id', string='Payslips')
    slip_count = fields.Integer(compute='_compute_totals')
    issue_count = fields.Integer(compute='_compute_totals')
    gross_amount = fields.Monetary('Earnings', compute='_compute_totals')
    deduction_amount = fields.Monetary('Deductions', compute='_compute_totals')
    net_amount = fields.Monetary('Net Pay', compute='_compute_totals')
    employer_amount = fields.Monetary('Employer Contributions', compute='_compute_totals')
    payment_date = fields.Date(readonly=True, copy=False, tracking=True)
    move_id = fields.Many2one('account.move', string='Salary Entry', readonly=True, copy=False)
    payment_move_id = fields.Many2one('account.move', string='Payment Entry', readonly=True, copy=False)
    note = fields.Text()
    sheet = fields.Json(compute='_compute_sheet')

    _dates_check = models.Constraint('CHECK(date_from <= date_to)', 'A pay run ends after it starts.')

    def _make_name(self):
        """Salary December 2026 - Contract Staff, Trainees - Ceramic"""
        self.ensure_one()
        first = format_date(self.env, self.date_from, date_format='MMMM y')
        last = format_date(self.env, self.date_to, date_format='MMMM y') if self.date_to else first
        parts = [self.env._("Salary %s", first) if last == first else
                 self.env._("Salary %(first)s to %(last)s", first=first, last=last)]
        for records in (self.structure_ids, self.department_ids):
            names = [name for name in records.mapped('name') if name]
            if len(names) > 3:
                names = names[:2] + [self.env._("%s more", len(names) - 2)]
            if names:
                parts.append(', '.join(names))
        return ' - '.join(parts)

    @api.depends('date_from')
    def _compute_name(self):
        for run in self:
            if run.date_from and not run.name:
                run.name = run._make_name()

    @api.onchange('date_from')
    def _onchange_date_from(self):
        """Another month: the period ends with it. A longer period is typed afterwards."""
        if self.date_from and (not self.date_to or self.date_to < self.date_from
                               or (self.date_to.year, self.date_to.month) != (self.date_from.year, self.date_from.month)):
            self.date_to = self.date_from + relativedelta(day=31)

    @api.onchange('date_from', 'date_to', 'structure_ids', 'department_ids')
    def _onchange_name(self):
        if not self.date_from or self.state != 'draft':
            return
        made = {self.name_auto, self._make_name()}
        if self._origin.date_from:
            made.add(self._origin._make_name())
        if not self.name or self.name in made:
            self.name = self.name_auto = self._make_name()

    @api.depends('slip_ids.net_amount', 'slip_ids.state', 'slip_ids.issue')
    def _compute_totals(self):
        for run in self:
            slips = run.slip_ids.filtered(lambda s: s.state != 'cancel')
            run.slip_count = len(slips)
            run.issue_count = len(slips.filtered('issue'))
            run.gross_amount = sum(slips.mapped('gross_amount'))
            run.deduction_amount = sum(slips.mapped('deduction_amount'))
            run.net_amount = sum(slips.mapped('net_amount'))
            run.employer_amount = sum(slips.mapped('employer_amount'))

    @api.depends('slip_ids.net_amount', 'slip_ids.state', 'slip_ids.days_lop', 'slip_ids.days_leave', 'slip_ids.issue')
    def _compute_sheet(self):
        """The pay sheet the form shows: one row per payslip, its lines as chips."""
        for run in self:
            rows = []
            totals = {}
            for slip in run.slip_ids.filtered(lambda s: s.state != 'cancel').sorted(
                    lambda s: (s.department_id.name or '', s.employee_id.name or '')):
                lines = []
                for line in slip.line_ids:
                    if not line.appears_on_payslip:
                        continue
                    lines.append({'name': line.name, 'kind': line.kind, 'amount': line.amount})
                    total = totals.setdefault(line.code, {
                        'name': line.name, 'kind': line.kind, 'amount': 0.0, 'sequence': line.sequence})
                    total['amount'] += line.amount
                rows.append({
                    'id': slip.id, 'employee': slip.employee_id.name,
                    'department': slip.department_id.name or '', 'job': slip.job_title or '',
                    'paid': slip.days_paid, 'lop': slip.days_lop, 'leave': slip.days_leave,
                    'basis': slip.days_basis,
                    'gross': slip.gross_amount, 'deduction': slip.deduction_amount,
                    'net': slip.net_amount, 'previous': slip.previous_net,
                    'issue': slip.issue or '', 'state': slip.state, 'lines': lines,
                    'pay_mode': slip.pay_mode or '',
                })
            run.sheet = {
                'rows': rows,
                'totals': sorted(totals.values(), key=lambda t: (t['kind'] != 'earning', t['kind'] == 'employer', t['sequence'])),
                'gross': run.gross_amount, 'deduction': run.deduction_amount, 'net': run.net_amount,
                'employer': run.employer_amount, 'editable': run.state == 'draft',
            }

    # ------------------------------------------------------------------ who is paid
    def _employee_domain(self):
        self.ensure_one()
        domain = [('company_id', '=', self.company_id.id)]
        if self.department_ids:
            domain.append(('department_id', 'child_of', self.department_ids.ids))
        return domain

    def _employees_to_pay(self):
        """Employees with a salary structure in the period who have no payslip in it yet."""
        self.ensure_one()
        Employee = self.env['hr.employee'].sudo().with_context(active_test=False)
        employees = Employee.browse()
        for employee in Employee.search(self._employee_domain()):
            version = employee._get_version(self.date_to)
            structure = version.payroll_structure_id
            if not structure or (self.structure_ids and structure not in self.structure_ids):
                continue
            start = version.contract_date_start
            end = version.contract_date_end or employee.departure_date
            if (start and start > self.date_to) or (end and end < self.date_from):
                continue
            if not employee.active and not (end and end >= self.date_from):
                continue
            employees |= employee
        paid = self.env['hr.payslip'].sudo().search([
            ('employee_id', 'in', employees.ids), ('state', '!=', 'cancel'),
            ('date_from', '<=', self.date_to), ('date_to', '>=', self.date_from),
        ]).employee_id
        return employees - paid

    # ------------------------------------------------------------------ actions
    def action_generate(self):
        """Make the payslips of everyone not paid yet for the period, and compute them all."""
        for run in self:
            if run.state != 'draft':
                raise UserError(self.env._("%s is confirmed: reopen it to add payslips.", run.name))
            employees = run._employees_to_pay()
            self.env['hr.payslip'].create([{
                'employee_id': employee.id, 'run_id': run.id, 'company_id': run.company_id.id,
                'date_from': run.date_from, 'date_to': run.date_to,
            } for employee in employees])
            run.slip_ids.filtered(lambda s: s.state == 'draft').action_compute()
        return True

    def action_compute(self):
        self.slip_ids.filtered(lambda s: s.state == 'draft').action_compute()
        return True

    def action_confirm(self):
        for run in self:
            slips = run.slip_ids.filtered(lambda s: s.state == 'draft')
            if not run.slip_ids.filtered(lambda s: s.state != 'cancel'):
                raise UserError(self.env._("%s has no payslip: prepare the payslips first.", run.name))
            slips._confirm()
            confirmed = run.slip_ids.filtered(lambda s: s.state == 'done' and not s.move_id)
            run.write({'state': 'done', 'move_id': confirmed._post_entry(run.name, run.date_to).id})
        return True

    def action_open_pay(self):
        self.ensure_one()
        return self.env['hr.payslip.pay']._open_for(self.slip_ids, run=self)

    def action_draft(self):
        """Reopen: the payslips are drafts again, the entries are undone."""
        for run in self:
            slips = run.slip_ids.filtered(lambda s: s.state in ('done', 'paid'))
            slips._release()
            slips._drop_entry()
            slips.write({'state': 'draft', 'payment_date': False})
            for move in (run.payment_move_id, run.move_id):
                if move:
                    self._undo_move(move)
            run.write({'state': 'draft', 'move_id': False, 'payment_move_id': False, 'payment_date': False})
        return True

    def action_cancel(self):
        self.action_draft()
        self.slip_ids.write({'state': 'cancel'})
        self.write({'state': 'cancel'})
        return True

    @api.model
    def _undo_move(self, move):
        """A posted entry is reversed (the books keep both); a draft one is deleted."""
        move = move.sudo()
        if move.state == 'posted':
            move._reverse_moves([{
                'date': fields.Date.context_today(self),
                'ref': self.env._("Reversal of %s", move.ref or move.name),
            }], cancel=True)
        elif move.exists():
            move.unlink()

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(run.state in ('done', 'paid') for run in self):
            raise UserError(self.env._("A confirmed pay run cannot be deleted: reopen or cancel it."))

    def action_open_slips(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'hr.payslip',
            'view_mode': 'list,form', 'domain': [('run_id', '=', self.id)],
            'context': {'default_run_id': self.id, 'default_date_from': self.date_from,
                        'default_date_to': self.date_to},
        }

    def action_open_issues(self):
        action = self.action_open_slips()
        action['domain'] = [('run_id', '=', self.id), ('issue', '!=', False)]
        return action

    def action_export(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Export"),
            'res_model': 'hr.payslip.export', 'view_mode': 'form', 'target': 'new',
            'context': {'default_run_id': self.id},
        }

    def action_send_payslips(self):
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state in ('done', 'paid'))
        sent = slips.action_send()
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'success' if sent else 'warning',
                'message': self.env._(
                    "%(sent)s payslip(s) sent by e-mail; %(skipped)s employee(s) have no work e-mail.",
                    sent=sent, skipped=len(slips) - sent),
            },
        }

    def action_print_payslips(self):
        self.ensure_one()
        return self.env.ref('ebshel_hr_payroll.action_report_payslip').report_action(
            self.slip_ids.filtered(lambda s: s.state != 'cancel'))

    def set_lop(self, slip_id, days):
        """The pay sheet typed the loss of pay days of one payslip."""
        self.ensure_one()
        slip = self.slip_ids.filtered(lambda s: s.id == slip_id and s.state == 'draft')
        if not slip:
            raise UserError(self.env._("Only a draft payslip of this pay run can be changed."))
        slip.write({'days_lop': max(0.0, float(days or 0.0)), 'days_manual': True})
        slip.action_compute()
        return True

    def set_leave(self, slip_id, days):
        """The pay sheet typed the leave taken by one payslip's employee. Days over the
        paid leave limit become loss of pay, unless that was typed beside it."""
        self.ensure_one()
        slip = self.slip_ids.filtered(lambda s: s.id == slip_id and s.state == 'draft')
        if not slip:
            raise UserError(self.env._("Only a draft payslip of this pay run can be changed."))
        slip.write({'days_leave': max(0.0, float(days or 0.0)), 'leave_manual': True})
        slip.action_compute()
        return True

    # ------------------------------------------------------------------ the desk
    @api.model
    def get_desk(self, month=None):
        """Everything the Payroll desk shows for a month ('YYYY-MM'; this month when empty)."""
        today = fields.Date.context_today(self)
        first = date(int(month[:4]), int(month[5:7]), 1) if month else today.replace(day=1)
        last = first + relativedelta(day=31)
        company = self.env.company
        officer = self.env.user.has_group('ebshel_hr_payroll.group_payroll_user')
        result = {
            'month': first.strftime('%Y-%m'), 'label': format_date(self.env, first, date_format='MMMM y'),
            'previous': (first - relativedelta(months=1)).strftime('%Y-%m'),
            'next': (first + relativedelta(months=1)).strftime('%Y-%m'),
            'is_current': first == today.replace(day=1),
            'today': format_date(self.env, today, date_format='EEEE, d MMMM y'),
            'currency': {'symbol': company.currency_id.symbol, 'position': company.currency_id.position,
                         'digits': company.currency_id.decimal_places},
            'officer': officer, 'manager': self.env.user.has_group('ebshel_hr_payroll.group_payroll_manager'),
            'runs': [], 'history': [], 'requests': [], 'loans': {}, 'setup': {}, 'mine': {},
            'downloads': [],
        }
        employee = self.env.user.employee_id
        if employee:
            my_slips = self.env['hr.payslip'].search([
                ('employee_id', '=', employee.id), ('state', 'in', ('done', 'paid'))],
                order='date_from desc', limit=6)
            my_loans = self.env['hr.loan'].search([
                ('employee_id', '=', employee.id), ('state', 'in', ('submitted', 'approved', 'running'))])
            result['mine'] = {
                'slips': [{'id': s.id, 'label': format_date(self.env, s.date_from, date_format='MMM y'),
                           'net': s.net_amount, 'state': s.state} for s in my_slips],
                'loans': [{'id': l.id, 'name': l.name, 'kind': l.kind, 'state': l.state,
                           'amount': l.amount, 'balance': l.balance_amount, 'progress': l.progress}
                          for l in my_loans],
            }
        if not officer:
            return result
        runs = self.search([
            ('company_id', '=', company.id), ('state', '!=', 'cancel'),
            ('date_from', '<=', last), ('date_to', '>=', first)])
        result['runs'] = [{
            'id': run.id, 'name': run.name, 'state': run.state, 'slips': run.slip_count,
            'issues': run.issue_count, 'gross': run.gross_amount, 'deduction': run.deduction_amount,
            'net': run.net_amount, 'employer': run.employer_amount,
            'paid_on': run.payment_date and format_date(self.env, run.payment_date) or '',
            'period': '%s - %s' % (format_date(self.env, run.date_from, date_format='d MMM'),
                                   format_date(self.env, run.date_to, date_format='d MMM y')),
        } for run in runs]
        result['downloads'] = self._desk_downloads(runs) if runs else []
        Employee = self.env['hr.employee'].sudo()
        active = Employee.search([('company_id', '=', company.id)])
        ready = active.filtered('payroll_structure_id')
        period_slips = self.env['hr.payslip'].search([
            ('company_id', '=', company.id), ('state', '!=', 'cancel'),
            ('date_from', '<=', last), ('date_to', '>=', first)])
        unpaid = ready - period_slips.employee_id
        without = active - ready
        result['setup'] = {
            'employees': len(active), 'ready': len(ready), 'without': len(without),
            'without_names': without[:6].mapped('name'),
            'to_pay': len(unpaid), 'to_pay_names': unpaid[:6].mapped('name'),
            'structures': self.env['hr.payroll.structure'].search_count(
                [('company_id', 'in', [False, company.id])]),
        }
        history = self.search([
            ('company_id', '=', company.id), ('state', 'in', ('done', 'paid')),
            ('date_from', '<', first)], order='date_from desc', limit=6)
        peak = max(history.mapped('net_amount') + [sum(r['net'] for r in result['runs'])] + [1.0])
        result['history'] = [{
            'id': run.id, 'label': format_date(self.env, run.date_from, date_format='MMM y'),
            'net': run.net_amount, 'slips': run.slip_count, 'state': run.state,
            'share': round(100.0 * run.net_amount / peak),
        } for run in history]
        Loan = self.env['hr.loan']
        requests = Loan.search([('company_id', '=', company.id), ('state', 'in', ('submitted', 'approved'))],
                               order='date desc', limit=8)
        result['requests'] = [{
            'id': loan.id, 'name': loan.name, 'employee': loan.employee_id.name, 'kind': loan.kind,
            'amount': loan.amount, 'state': loan.state, 'instalments': loan.instalments,
            'date': format_date(self.env, loan.date, date_format='d MMM'),
        } for loan in requests]
        running = Loan.search([('company_id', '=', company.id), ('state', '=', 'running')])
        result['loans'] = {
            'count': len(running), 'balance': sum(running.mapped('balance_amount')),
            'due': sum(running.line_ids.filtered(
                lambda l: l.state == 'due' and l.date_due <= last).mapped('amount')),
            'waiting': Loan.search_count([('company_id', '=', company.id), ('state', '=', 'submitted')]),
        }
        return result

    # ------------------------------------------------------------------ downloads
    @api.model
    def _desk_downloads(self, runs):
        """The month's files the desk hands over in one tap, beside its pay runs:
        [{code, title, hint, icon, tone, people, amount, empty}]. `code` is a format of
        the Export window; `people` and `amount` say what is in the file, `empty` why
        there is nothing in it. A country or company module adds its own."""
        return []

    @api.model
    def desk_download(self, month, code):
        """Make one of the desk's files for a month ('YYYY-MM'), as the Export window
        makes it: kept on the month's pay run, handed to the browser."""
        if not self.env.user.has_group('ebshel_hr_payroll.group_payroll_user'):
            raise UserError(self.env._("Only payroll officers can download the month's files."))
        first = date(int(month[:4]), int(month[5:7]), 1)
        last = first + relativedelta(day=31)
        runs = self.search([
            ('company_id', '=', self.env.company.id), ('state', '!=', 'cancel'),
            ('date_from', '<=', last), ('date_to', '>=', first)], order='date_from, id')
        if not runs:
            raise UserError(self.env._("There is no pay run for %s yet.",
                                       format_date(self.env, first, date_format='MMMM y')))
        if code not in {item['code'] for item in self._desk_downloads(runs)}:
            raise UserError(self.env._("That file is not offered for this month."))
        run = runs.filtered('slip_count')[:1] or runs[:1]
        return self.env['hr.payslip.export'].create(
            {'run_id': run.id, 'file_format': code}).action_export()

    @api.model
    def desk_start(self, month):
        """Prepare the payslips of a month: the draft pay runs of the month take the
        employees they cover; anyone left gets a pay run of their own."""
        first = date(int(month[:4]), int(month[5:7]), 1)
        last = first + relativedelta(day=31)
        runs = self.search([
            ('company_id', '=', self.env.company.id), ('state', '=', 'draft'),
            ('date_from', '<=', last), ('date_to', '>=', first)])
        runs.action_generate()
        if not runs or any(run._employees_to_pay() for run in runs[:1]) or not runs.filtered(
                lambda r: not r.structure_ids and not r.department_ids):
            spare = self.new({'date_from': first, 'date_to': last, 'company_id': self.env.company.id})
            if spare._employees_to_pay():
                run = self.create({'date_from': first, 'date_to': last})
                run.action_generate()
                runs |= run
        return runs[-1:].id or runs[:1].id
