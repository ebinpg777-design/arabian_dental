# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
import math
from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round, format_date
from odoo.tools.safe_eval import safe_eval

from .hr_version import PAY_MODES
from .salary_structure import KINDS


class Bag(dict):
    """What a formula reads: a missing name is 0, and names read as attributes."""

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return self.get(name, 0.0)

    def __getitem__(self, name):
        return self.get(name, 0.0)


class HrPayslip(models.Model):
    _name = 'hr.payslip'
    _description = 'Payslip'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, employee_id'

    name = fields.Char(compute='_compute_name', store=True, readonly=False)
    number = fields.Char('Reference', readonly=True, copy=False, index='btree_not_null')
    employee_id = fields.Many2one(
        'hr.employee', required=True, index=True, tracking=True,
        domain="[('company_id', 'in', [company_id, False])]")
    version_id = fields.Many2one('hr.version', string='Contract', readonly=True, copy=False)
    structure_id = fields.Many2one(
        'hr.payroll.structure', string='Salary Structure', compute='_compute_structure_id',
        store=True, readonly=False, precompute=True)
    department_id = fields.Many2one('hr.department', readonly=True, index='btree_not_null')
    job_title = fields.Char(readonly=True)
    company_id = fields.Many2one(
        'res.company', required=True, index=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(
        required=True, index=True, tracking=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(
        required=True, tracking=True,
        default=lambda self: fields.Date.context_today(self) + relativedelta(day=31))
    run_id = fields.Many2one('hr.payslip.run', string='Pay Run', index='btree_not_null', ondelete='cascade', copy=False)
    state = fields.Selection(
        [('draft', 'Draft'), ('done', 'Confirmed'), ('paid', 'Paid'), ('cancel', 'Cancelled')],
        default='draft', required=True, tracking=True, copy=False, index=True)
    line_ids = fields.One2many('hr.payslip.line', 'slip_id', copy=False)
    override_ids = fields.One2many('hr.payslip.override', 'slip_id', string='Typed for This Payslip', copy=False)
    input_line_ids = fields.One2many('hr.payslip.input', 'slip_id', string='Other Earnings & Deductions', copy=True)

    # the days the pay is counted on
    days_month = fields.Float('Days of the Period', digits=(16, 2), readonly=True)
    days_basis = fields.Float('Pay Days of a Month', digits=(16, 2), readonly=True)
    days_out = fields.Float('Days Not in Service', digits=(16, 2), readonly=True)
    days_worked = fields.Float('Working Days', digits=(16, 2), readonly=True)
    days_weekly_off = fields.Float('Weekly Days Off', digits=(16, 2), readonly=True)
    days_holiday = fields.Float('Public Holidays', digits=(16, 2), readonly=True)
    days_leave_paid = fields.Float('Paid Time Off', digits=(16, 2), readonly=True)
    days_leave_unpaid = fields.Float('Unpaid Time Off', digits=(16, 2), readonly=True)
    days_leave_over = fields.Float(
        'Leave Over the Limit', digits=(16, 2), readonly=True,
        help="Leave of the month over the paid leave days allowed: counted as loss of pay, "
             "unless the loss of pay days were typed.")
    days_absent = fields.Float('Absent', digits=(16, 2), readonly=True)
    days_lop = fields.Float('Loss of Pay Days', digits=(16, 2), tracking=True)
    days_paid = fields.Float('Paid Days', digits=(16, 2), tracking=True)
    days_manual = fields.Boolean(
        'Days Typed by Hand', copy=False,
        help="The loss of pay days were typed: computing the payslip again keeps them.")
    # Leave taken in the month, paid or not. Counted from Time Off; typed when the
    # leave was kept on paper (a monthly leave sheet), and then kept on computing again.
    days_leave = fields.Float('Leave Taken', digits=(16, 2), tracking=True)
    leave_manual = fields.Boolean(
        'Leave Typed by Hand', copy=False,
        help="The leave days were typed: computing the payslip again keeps them.")
    overtime_hours = fields.Float(digits=(16, 2))
    leave_summary = fields.Char(readonly=True)

    gross_amount = fields.Monetary('Earnings', readonly=True, tracking=True)
    deduction_amount = fields.Monetary('Deductions', readonly=True)
    net_amount = fields.Monetary('Net Pay', readonly=True, tracking=True)
    employer_amount = fields.Monetary('Employer Contributions', readonly=True)
    previous_net = fields.Monetary(compute='_compute_previous_net')
    net_in_words = fields.Char(compute='_compute_net_in_words')
    issue = fields.Char('To Check', readonly=True, copy=False)

    pay_mode = fields.Selection(PAY_MODES, string='Paid By')
    bank_account_id = fields.Many2one('res.partner.bank', string='Bank Account', readonly=True)
    payment_date = fields.Date(readonly=True, copy=False, tracking=True)
    payment_ref = fields.Char('Payment Reference', copy=False)
    move_id = fields.Many2one('account.move', string='Journal Entry', readonly=True, copy=False)
    note = fields.Text()
    statement = fields.Json(compute='_compute_statement')

    _dates_check = models.Constraint('CHECK(date_from <= date_to)', 'A payslip ends after it starts.')

    # ------------------------------------------------------------------ computes
    @api.depends('employee_id', 'date_from')
    def _compute_name(self):
        for slip in self:
            if slip.employee_id and slip.date_from:
                slip.name = self.env._(
                    "Salary Slip - %(employee)s - %(month)s", employee=slip.employee_id.name,
                    month=format_date(self.env, slip.date_from, date_format='MMMM y'))

    @api.depends('employee_id', 'date_to')
    def _compute_structure_id(self):
        for slip in self:
            if slip.employee_id and slip.date_to and not slip.line_ids:
                version = slip.employee_id.sudo()._get_version(slip.date_to)
                slip.structure_id = version.payroll_structure_id
            else:
                slip.structure_id = slip.structure_id

    def _compute_previous_net(self):
        for slip in self:
            previous = self.search([
                ('employee_id', '=', slip.employee_id.id), ('state', 'in', ('done', 'paid')),
                ('date_from', '<', slip.date_from), ('id', '!=', slip.id or 0),
            ], order='date_from desc', limit=1)
            slip.previous_net = previous.net_amount

    @api.depends('net_amount', 'currency_id')
    def _compute_net_in_words(self):
        for slip in self:
            slip.net_in_words = slip.currency_id.amount_to_text(max(slip.net_amount, 0.0)) if slip.currency_id else ''

    @api.depends('line_ids.amount', 'state')
    def _compute_statement(self):
        """What the statement widget and the printed payslip lay out."""
        for slip in self:
            columns = {kind: [] for kind, _label in KINDS}
            for line in slip.line_ids:
                if line.appears_on_payslip:
                    columns[line.kind].append({
                        'id': line.id, 'name': line.name, 'amount': line.amount, 'note': line.note or ''})
            slip.statement = {
                'earnings': columns['earning'], 'deductions': columns['deduction'],
                'employer': columns['employer'],
                'gross': slip.gross_amount, 'deduction': slip.deduction_amount,
                'net': slip.net_amount, 'employer_total': slip.employer_amount,
                'words': slip.net_in_words, 'computed': bool(slip.line_ids),
            }

    @api.onchange('days_lop')
    def _onchange_days_lop(self):
        if self._origin.days_lop != self.days_lop:
            self.days_manual = True
            self.days_paid = max(0.0, self._paid_days(self.days_basis, self.days_month, self.days_out, self.days_lop))

    @api.onchange('days_leave')
    def _onchange_days_leave(self):
        if self._origin.days_leave != self.days_leave:
            self.leave_manual = True

    @api.onchange('days_paid')
    def _onchange_days_paid(self):
        if self._origin.days_paid != self.days_paid and self.days_basis:
            self.days_manual = True
            full = self._paid_days(self.days_basis, self.days_month, self.days_out, 0.0)
            self.days_lop = max(0.0, full - self.days_paid)

    # ------------------------------------------------------------------ the days
    @api.model
    def _paid_days(self, basis, month, out, lop):
        """Paid days of a month of `basis` pay days: the part of the month in service,
        less the loss of pay days."""
        in_service = basis * (1.0 - (out / month if month else 0.0))
        return in_service - lop

    def _service_span(self, version):
        """(first, last) day the employee is in service; None = open."""
        version = version.sudo()
        last = version.contract_date_end or self.employee_id.sudo().departure_date or None
        return version.contract_date_start or None, last

    def _calendar_days(self, calendar, tz, first, last):
        """(scheduled working dates, public holiday dates) of `calendar` in the period."""
        dates = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        start = datetime.combine(first, time.min, tzinfo=tz)
        stop = datetime.combine(last, time.max, tzinfo=tz)
        if not calendar or calendar._is_fully_flexible():
            scheduled = set(dates)
        else:
            resource = self.employee_id.sudo().resource_id
            intervals = calendar._attendance_intervals_batch(
                start, stop, resources_per_tz={tz: resource})[resource.id]
            scheduled = {interval[0].astimezone(tz).date() for interval in intervals}
        holidays = set()
        utc = ZoneInfo('UTC')
        for leave in self.env['resource.calendar.leaves'].sudo().search([
            ('resource_id', '=', False), ('company_id', 'in', [False, self.company_id.id]),
            ('calendar_id', 'in', [False, calendar.id]),
            ('date_from', '<=', stop.astimezone(utc).replace(tzinfo=None)),
            ('date_to', '>=', start.astimezone(utc).replace(tzinfo=None)),
        ]):
            day = leave.date_from.replace(tzinfo=utc).astimezone(tz).date()
            end = leave.date_to.replace(tzinfo=utc).astimezone(tz).date()
            while day <= end:
                if first <= day <= last:
                    holidays.add(day)
                day += timedelta(days=1)
        return scheduled, holidays

    def _leave_days(self, scheduled, holidays, hours_per_day):
        """{date: [paid, unpaid]} of the approved time off in the period, and the
        days of each time off type."""
        by_date = defaultdict(lambda: [0.0, 0.0])
        by_type = defaultdict(float)
        first, last = self.date_from, self.date_to
        for leave in self.env['hr.leave'].sudo().search([
            ('employee_id', '=', self.employee_id.id), ('state', '=', 'validate'),
            ('request_date_from', '<=', last), ('request_date_to', '>=', first),
        ]):
            kind = leave.work_entry_type_id
            calendar_days = kind.count_days_as == 'calendar'
            weekly_out = not calendar_days or getattr(leave, 'skip_weekly_offs', False)
            holidays_out = (not kind.include_public_holidays_in_duration
                            or getattr(leave, 'skip_public_holidays', False))
            unit = leave.work_entry_type_request_unit
            single_day = leave.request_date_from == leave.request_date_to
            parts = {}
            day = leave.request_date_from
            while day <= leave.request_date_to:
                part = 1.0
                if unit == 'hour' and single_day:
                    part = min(1.0, leave.number_of_hours / hours_per_day) if hours_per_day else 1.0
                elif unit in ('half_day', 'hour'):
                    if day == leave.request_date_from and leave.request_date_from_period == 'pm':
                        part = 0.5
                    if day == leave.request_date_to and leave.request_date_to_period == 'am':
                        part = 0.5
                if (day in holidays and holidays_out) or (day not in scheduled and day not in holidays and weekly_out):
                    part = 0.0
                parts[day] = part
                day += timedelta(days=1)
            # Odoo's own count of a request is the reference: the parts follow it
            counted = sum(parts.values())
            scale = leave.number_of_days / counted if counted and not (unit == 'hour' and single_day) else 1.0
            for day, part in parts.items():
                if part and first <= day <= last:
                    by_date[day][1 if kind.unpaid else 0] += part * scale
                    by_type[kind.name] += part * scale
        return by_date, by_type

    def _present_dates(self, tz, first, last):
        utc = ZoneInfo('UTC')
        start = datetime.combine(first, time.min, tzinfo=tz).astimezone(utc).replace(tzinfo=None)
        stop = datetime.combine(last, time.max, tzinfo=tz).astimezone(utc).replace(tzinfo=None)
        attendances = self.env['hr.attendance'].sudo().search([
            ('employee_id', '=', self.employee_id.id), ('check_in', '>=', start), ('check_in', '<=', stop)])
        return {a.check_in.replace(tzinfo=utc).astimezone(tz).date() for a in attendances}

    def _day_facts(self, version):
        """Count the days of the period: in service, worked, off, on leave, unpaid."""
        self.ensure_one()
        employee = self.employee_id.sudo()
        tz = ZoneInfo(employee._get_tz() or 'UTC')
        first, last = self.date_from, self.date_to
        dates = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        start, end = self._service_span(version)
        calendar = version.sudo().resource_calendar_id or self.company_id.resource_calendar_id
        scheduled, holidays = self._calendar_days(calendar, tz, first, last)
        if start and first < start <= last and self.company_id.payroll_pay_days_off_before_joining:
            # Joining on the first working day: the weekly days off and holidays before
            # it are paid too (joined Monday the 2nd after a Sunday the 1st = the whole month).
            day = start
            while day > first and (day - timedelta(days=1) not in scheduled
                                   or day - timedelta(days=1) in holidays):
                day -= timedelta(days=1)
            if day == first:
                start = first
        in_service = [d for d in dates if (not start or d >= start) and (not end or d <= end)]
        by_date, by_type = self._leave_days(scheduled, holidays, calendar.hours_per_day or 8.0)
        from_attendance = bool(version.sudo().attendance_based and self.company_id.payroll_absence_is_lop)
        present = self._present_dates(tz, first, last) if from_attendance else set()
        today = fields.Date.context_today(self)
        facts = defaultdict(float)
        for day in in_service:
            paid, unpaid = by_date.get(day, (0.0, 0.0))
            taken = min(1.0, paid + unpaid)
            facts['leave_paid'] += min(paid, taken)
            facts['leave_unpaid'] += taken - min(paid, taken)
            rest = 1.0 - taken
            if day in holidays:
                facts['holiday'] += rest
            elif day not in scheduled:
                facts['weekly_off'] += rest
            elif from_attendance and day <= today and day not in present:
                facts['absent'] += rest
            else:
                facts['worked'] += rest
        month = float(len(dates))
        out = month - len(in_service)
        # Over the paid leave allowed in a month: loss of pay. Unpaid time off is that already.
        limit = self.structure_id._paid_leave_limit(self.company_id)
        taken = self.days_leave if self.leave_manual else facts['leave_paid'] + facts['leave_unpaid']
        facts['leave_over'] = 0.0 if limit is None else max(0.0, taken - facts['leave_unpaid'] - limit)
        lop = self.days_lop if self.days_manual else (
            facts['leave_unpaid'] + facts['absent'] + facts['leave_over'])
        basis_kind = self.structure_id.day_basis
        if basis_kind == 'working':
            basis = float(len(scheduled))
            paid = basis - len([d for d in scheduled if d not in in_service]) - lop
        else:
            basis = month if basis_kind == 'month' else float(basis_kind)
            paid = self._paid_days(basis, month, out, lop)
        facts.update(
            month=month, basis=basis, out=out, lop=lop, paid=max(0.0, paid),
            leave_summary=', '.join('%s %g' % (name, round(days, 2)) for name, days in sorted(by_type.items())),
        )
        return facts

    # ------------------------------------------------------------------ the amounts
    def _employee_facts(self, version):
        """Plain facts about the employee a formula may test (never a record)."""
        employee = self.employee_id.sudo()
        start = version.sudo().contract_date_start
        birthday = employee.birthday
        return Bag(
            age=relativedelta(self.date_to, birthday).years if birthday else 0,
            service_years=relativedelta(self.date_to, start).years if start else 0,
            service_months=(relativedelta(self.date_to, start).years * 12 + relativedelta(self.date_to, start).months) if start else 0,
            pay_mode=self.pay_mode or version.sudo().pay_mode or 'bank',
        )

    def _formula_context(self, version, facts):
        """The names a formula sees. Only plain values and helper functions: a record
        here would hand the ORM to whoever writes formulas."""
        self.ensure_one()
        parameters = self.env['hr.payroll.parameter']._values_on(self.date_to)
        Slab = self.env['hr.payroll.slab'].sudo()
        state = self.company_id.state_id
        days = Bag({key: value for key, value in facts.items() if isinstance(value, (int, float))})
        days['unpaid'] = max(0.0, facts['basis'] - facts['paid'])
        days['ratio'] = facts['paid'] / facts['basis'] if facts['basis'] else 0.0
        days['overtime_hours'] = self.overtime_hours
        return {
            'wage': version.sudo().wage or 0.0,
            'amounts': Bag(version._salary_amounts()),
            # amounts typed for THIS payslip on the pay grid, by component
            'typed': {typed.rule_id.id: typed.amount for typed in self.override_ids},
            'rules': Bag(), 'categories': Bag(),
            'inputs': Bag(),
            'days': days, 'employee': self._employee_facts(version),
            'gross': 0.0, 'deductions': 0.0, 'lop_base': 0.0,
            'earned': Bag(), 'full': Bag(), 'gross_full': 0.0, 'gross_earned': 0.0,
            'month': self.date_to.month, 'year': self.date_to.year,
            'param': lambda code, default=0.0: parameters.get(code, default),
            'slab_amount': lambda code, value: Slab._find(code, self.date_to, state)._band_amount(value),
            'slab_tax': lambda code, value: Slab._find(code, self.date_to, state)._progressive(value),
            'min': min, 'max': max, 'round': round, 'abs': abs,
            'ceil': math.ceil, 'floor': math.floor,
        }

    def _round(self, amount, how):
        if how == 'nearest':
            return float_round(amount, precision_digits=0)
        if how == 'up':
            return float(math.ceil(round(amount, 6)))
        if how == 'down':
            return float(math.floor(round(amount, 6)))
        return self.currency_id.round(amount)

    def _rule_amount(self, rule, context):
        """(amount, amount of a full month) of one component, or None when it does not apply."""
        if rule.amount_type == 'rate':
            return None
        typed = context.get('typed', {}).get(rule.id)
        try:
            if typed is not None:
                # Typed for this payslip (the pay grid): the employee's own amount,
                # the formula and its condition stand aside for this month.
                amount = typed
            elif rule.condition and not safe_eval(rule.condition.strip(), dict(context)):
                return None
            elif rule.amount_type == 'employee':
                amount = context['amounts'][rule.code]
            elif rule.amount_type == 'fixed':
                amount = rule.amount_fixed
            elif rule.amount_type == 'percent':
                amount = (safe_eval((rule.percent_base or '0').strip(), dict(context)) or 0.0) * rule.percent / 100.0
            elif rule._formula_mode() == 'exec':
                scope = dict(context, result=0.0)
                safe_eval(rule.formula.strip(), scope, mode='exec')
                amount = scope.get('result') or 0.0
            else:
                amount = safe_eval(rule.formula.strip(), dict(context)) or 0.0
        except Exception as error:  # noqa: BLE001 - a formula can fail in any way
            raise UserError(self.env._(
                "The component \"%(rule)s\" of %(structure)s cannot be computed for %(employee)s:\n%(error)s",
                rule=rule.name, structure=rule.structure_id.name, employee=self.employee_id.name,
                error=error)) from error
        amount = float(amount)
        full = amount
        earned = amount
        if rule.prorate:
            earned = amount * context['days']['ratio']
            if rule.structure_id.lop_mode == 'prorate':
                amount = earned
            elif rule.kind == 'earning':
                context['lop_base'] += amount
        context['earned'][rule.code] = self._round(earned, rule.rounding)
        return self._round(amount, rule.rounding), self._round(full, rule.rounding)

    def _evaluate(self, version, facts):
        """The lines of the payslip: components and typed entries, in sequence."""
        self.ensure_one()
        context = self._formula_context(version, facts)
        for entry in self.input_line_ids:
            context['inputs'][entry.input_type_id.code] += entry.amount
        steps = [(rule.sequence, 0, rule.id, rule) for rule in self.structure_id.rule_ids]
        steps += [(e.input_type_id.sequence, 1, e.id, e) for e in self.input_line_ids]
        lines = []
        for _sequence, is_entry, _id, step in sorted(steps, key=lambda s: s[:3]):
            if is_entry:
                kind_type = step.input_type_id
                values = {
                    'name': step.name or kind_type.name, 'code': kind_type.code,
                    'category_id': kind_type.category_id.id, 'kind': kind_type.kind,
                    'sequence': kind_type.sequence, 'input_line_id': step.id,
                    'input_type_id': kind_type.id, 'appears_on_payslip': True,
                }
                amount = full = self.currency_id.round(step.amount)
                context['earned'][kind_type.code] += amount
                category = kind_type.category_id
            else:
                result = self._rule_amount(step, context)
                if result is None:
                    continue
                amount, full = result
                category = step.category_id
                values = {
                    'name': step.name, 'code': step.code, 'category_id': category.id,
                    'kind': step.kind, 'sequence': step.sequence, 'rule_id': step.id,
                    'appears_on_payslip': step.appears_on_payslip,
                }
                context['rules'][step.code] = amount
            context['categories'][category.code] += amount
            context['full'][values['code']] += full
            if category.kind == 'earning':
                context['gross'] += amount
                context['gross_full'] += full
                context['gross_earned'] += context['earned'][values['code']]
            elif category.kind == 'deduction':
                context['deductions'] += amount
            if amount:
                lines.append(dict(values, amount=amount, full_amount=full))
        return lines

    def _round_off_line(self, net):
        """The line that brings `net` to the amount the company pays, or None."""
        how, step = self.company_id.payroll_net_rounding, self.company_id.payroll_net_rounding_to or 1
        if how == 'none' or net <= 0:
            return None
        method = {'nearest': 'HALF-UP', 'up': 'UP', 'down': 'DOWN'}[how]
        amount = self.currency_id.round(
            float_round(self.currency_id.round(net), precision_rounding=step, rounding_method=method) - net)
        if self.currency_id.is_zero(amount):
            return None
        kind = 'earning' if amount > 0 else 'deduction'
        category = self.env.ref(
            'ebshel_hr_payroll.category_allowance' if amount > 0 else 'ebshel_hr_payroll.category_deduction')
        return {'name': self.env._("Round Off"), 'code': 'ROUND_OFF', 'category_id': category.id, 'kind': kind,
                'sequence': 490, 'amount': abs(amount), 'full_amount': abs(amount), 'appears_on_payslip': True}

    def _sync_loan_inputs(self):
        """The instalments of advances and loans that fall due: one entry each."""
        Entry = self.env['hr.payslip.input']
        for slip in self:
            due = self.env['hr.loan.line'].sudo().search([
                ('loan_id.employee_id', '=', slip.employee_id.id), ('loan_id.state', '=', 'running'),
                ('state', '=', 'due'), ('date_due', '<=', slip.date_to),
            ])
            mine = slip.input_line_ids.filtered('loan_line_id')
            mine.filtered(lambda e: e.loan_line_id not in due).unlink()
            taken = Entry.sudo().search([
                ('loan_line_id', 'in', due.ids), ('slip_id', '!=', slip.id),
                ('slip_id.state', '!=', 'cancel')]).loan_line_id
            for line in due - mine.loan_line_id - taken:
                loan = line.loan_id
                Entry.create({
                    'slip_id': slip.id,
                    'input_type_id': self.env.ref(
                        'ebshel_hr_payroll.input_type_advance' if loan.kind == 'advance'
                        else 'ebshel_hr_payroll.input_type_loan').id,
                    'name': self.env._(
                        "%(loan)s - instalment %(number)s of %(count)s", loan=loan.name,
                        number=line.sequence, count=len(loan.line_ids)),
                    'amount': line.amount, 'loan_line_id': line.id,
                })

    def _issues(self, version):
        issues = []
        if self.net_amount < 0:
            issues.append(self.env._("Net pay is below zero"))
        if not self.gross_amount:
            issues.append(self.env._("Nothing to pay"))
        if self.pay_mode == 'bank' and not self.bank_account_id:
            issues.append(self.env._("No bank account"))
        return ' · '.join(issues) or False

    def _compute_one(self):
        self.ensure_one()
        employee = self.employee_id.sudo()
        version = employee._get_version(self.date_to)
        if not self.structure_id:
            self.structure_id = version.payroll_structure_id
        if not self.structure_id:
            raise UserError(self.env._(
                "%s has no salary structure. Set it on the employee, on the Payroll tab.", employee.name))
        if not self.pay_mode:
            self.pay_mode = version.pay_mode or 'bank'
        self._sync_loan_inputs()
        facts = self._day_facts(version)
        lines = self._evaluate(version, facts)
        totals = defaultdict(float)
        for line in lines:
            totals[line['kind']] += line['amount']
        round_off = self._round_off_line(totals['earning'] - totals['deduction'])
        if round_off:
            lines.append(round_off)
            totals[round_off['kind']] += round_off['amount']
        self.line_ids.unlink()
        self.write({
            'version_id': version.id,
            'department_id': version.department_id.id, 'job_title': version.job_title,
            'bank_account_id': employee.primary_bank_account_id.id,
            'days_month': facts['month'], 'days_basis': facts['basis'], 'days_out': facts['out'],
            'days_worked': facts['worked'], 'days_weekly_off': facts['weekly_off'],
            'days_holiday': facts['holiday'], 'days_leave_paid': facts['leave_paid'],
            'days_leave_unpaid': facts['leave_unpaid'], 'days_leave_over': facts['leave_over'],
            'days_absent': facts['absent'],
            'days_lop': facts['lop'], 'days_paid': facts['paid'],
            'days_leave': self.days_leave if self.leave_manual else facts['leave_paid'] + facts['leave_unpaid'],
            'leave_summary': facts['leave_summary'],
            'gross_amount': totals['earning'], 'deduction_amount': totals['deduction'],
            'employer_amount': totals['employer'],
            'net_amount': totals['earning'] - totals['deduction'],
            'line_ids': [(0, 0, line) for line in lines],
        })
        self.issue = self._issues(version)

    # ------------------------------------------------------------------ actions
    def action_compute(self):
        for slip in self:
            if slip.state != 'draft':
                raise UserError(self.env._("%s is confirmed: set it back to draft to compute it again.", slip.name))
            slip._compute_one()
        return True

    def action_reset_days(self):
        """Forget the days typed by hand and count them again."""
        self.write({'days_manual': False, 'leave_manual': False})
        return self.action_compute()

    def _confirm(self):
        """Lock the payslips: number them and settle the instalments they recover."""
        for slip in self:
            if slip.state != 'draft':
                continue
            if not slip.line_ids:
                slip._compute_one()
            for entry in slip.input_line_ids.filtered('loan_line_id'):
                entry.loan_line_id.sudo()._recover(slip, entry.amount)
            slip.write({
                'state': 'done',
                'number': slip.number or self.env['ir.sequence'].with_company(slip.company_id).next_by_code('hr.payslip'),
            })

    def action_confirm(self):
        self._confirm()
        for slip in self.filtered(lambda s: not s.run_id and not s.move_id):
            slip.move_id = slip._post_entry(slip.name, slip.date_to)
        return True

    def action_open_pay(self):
        return self.env['hr.payslip.pay']._open_for(self)

    def _mark_paid(self, payment_date, reference=False):
        self.filtered(lambda s: s.state == 'done').write({
            'state': 'paid', 'payment_date': payment_date,
            **({'payment_ref': reference} if reference else {}),
        })

    def _release(self):
        """Undo what confirming did: the instalments are due again."""
        for slip in self:
            for entry in slip.input_line_ids.filtered('loan_line_id'):
                entry.loan_line_id.sudo()._release(slip)

    def action_draft(self):
        for slip in self:
            if slip.run_id and slip.run_id.state != 'draft':
                raise UserError(self.env._(
                    "%(slip)s belongs to the pay run %(run)s: reopen the pay run first.",
                    slip=slip.name, run=slip.run_id.name))
            if slip.state in ('done', 'paid'):
                slip._release()
                slip._drop_entry()
            slip.write({'state': 'draft', 'payment_date': False})
        return True

    def action_cancel(self):
        for slip in self:
            if slip.run_id and slip.run_id.state != 'draft':
                raise UserError(self.env._(
                    "%(slip)s belongs to the pay run %(run)s: reopen the pay run first.",
                    slip=slip.name, run=slip.run_id.name))
            if slip.state in ('done', 'paid'):
                slip._release()
                slip._drop_entry()
        self.write({'state': 'cancel'})
        return True

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(slip.state in ('done', 'paid') for slip in self):
            raise UserError(self.env._("A confirmed payslip cannot be deleted: cancel it."))

    def action_print(self):
        return self.env.ref('ebshel_hr_payroll.action_report_payslip').report_action(self)

    def action_send(self):
        """E-mail each payslip to its employee; returns how many went."""
        template = self.env.ref('ebshel_hr_payroll.mail_template_payslip')
        sent = 0
        for slip in self.filtered(lambda s: s.state in ('done', 'paid')):
            if slip.employee_id.sudo().work_email:
                template.send_mail(slip.id, email_values={'model': False, 'res_id': False})
                sent += 1
        return sent

    def action_send_one(self):
        sent = self.action_send()
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'success' if sent else 'warning',
                'message': self.env._("Payslip sent.") if sent else self.env._(
                    "Nothing sent: the payslip must be confirmed and the employee needs a work e-mail."),
            },
        }

    # ------------------------------------------------------------------ accounting
    def _entry_lines(self):
        """{(account, partner, label): balance} of these payslips, debit positive."""
        company = self.company_id
        balances = defaultdict(float)
        missing = set()

        def add(account, amount, label, partner=False):
            if not account:
                missing.add(label)
                return
            balances[(account.id, partner and partner.id or False, label)] += amount

        for slip in self:
            partner = slip.employee_id.sudo().work_contact_id
            for line in slip.line_ids:
                rule, entry_type = line.rule_id, line.input_type_id
                if line.kind == 'earning':
                    add(rule.account_debit_id or entry_type.account_id or company.payroll_expense_account_id,
                        line.amount, line.name)
                elif line.kind == 'deduction':
                    loan_line = line.input_line_id.loan_line_id
                    if loan_line:
                        add(company.payroll_loan_account_id, -line.amount, loan_line.loan_id.name, partner)
                    else:
                        add(rule.account_credit_id or entry_type.account_id or company.payroll_deduction_account_id,
                            -line.amount, line.name)
                else:
                    add(rule.account_debit_id or company.payroll_expense_account_id, line.amount, line.name)
                    add(rule.account_credit_id or company.payroll_deduction_account_id, -line.amount, line.name)
            add(company.payroll_payable_account_id, -slip.net_amount, self.env._("Net pay"), partner)
        if missing:
            raise UserError(self.env._(
                "No account for: %s.\nName one on the salary component, or set the default "
                "accounts in Payroll > Configuration > Settings.", ', '.join(sorted(missing))))
        return balances

    def _post_entry(self, label, date):
        """One journal entry for these payslips; False when the company does not post."""
        company = self.company_id
        if not self or not company.payroll_post_entries:
            return self.env['account.move']
        company.ensure_one()
        if not company.payroll_journal_id:
            raise UserError(self.env._("Choose the salary journal in Payroll > Configuration > Settings."))
        lines = []
        for (account, partner, name), balance in self._entry_lines().items():
            if company.currency_id.is_zero(balance):
                continue
            lines.append((0, 0, {
                'account_id': account, 'partner_id': partner, 'name': name,
                'debit': balance if balance > 0 else 0.0, 'credit': -balance if balance < 0 else 0.0,
            }))
        move = self.env['account.move'].sudo().with_company(company).create({
            'move_type': 'entry', 'journal_id': company.payroll_journal_id.id,
            'date': date, 'ref': label, 'line_ids': lines,
        })
        move.action_post()
        return move

    def _drop_entry(self):
        for slip in self.filtered('move_id'):
            self.env['hr.payslip.run']._undo_move(slip.move_id)
            slip.move_id = False


class HrPayslipLine(models.Model):
    _name = 'hr.payslip.line'
    _description = 'Payslip Line'
    _order = 'slip_id, sequence, id'

    slip_id = fields.Many2one('hr.payslip', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=100)
    name = fields.Char(required=True)
    code = fields.Char(required=True, index=True)
    category_id = fields.Many2one('hr.salary.rule.category', required=True)
    kind = fields.Selection(KINDS, required=True, index=True)
    rule_id = fields.Many2one('hr.salary.rule', string='Component', ondelete='restrict', index='btree_not_null')
    input_type_id = fields.Many2one('hr.payslip.input.type', ondelete='restrict')
    input_line_id = fields.Many2one('hr.payslip.input', ondelete='set null')
    appears_on_payslip = fields.Boolean(default=True)
    currency_id = fields.Many2one(related='slip_id.currency_id')
    amount = fields.Monetary()
    full_amount = fields.Monetary("A Full Month's Amount")
    note = fields.Char()
    # for the analysis
    employee_id = fields.Many2one(related='slip_id.employee_id', store=True, index=True)
    department_id = fields.Many2one(related='slip_id.department_id', store=True)
    date_from = fields.Date(related='slip_id.date_from', store=True, index=True)
    company_id = fields.Many2one(related='slip_id.company_id', store=True)
    state = fields.Selection(related='slip_id.state', store=True)
    run_id = fields.Many2one(related='slip_id.run_id', store=True)


class HrPayslipInput(models.Model):
    _name = 'hr.payslip.input'
    _description = 'Payslip Other Earning / Deduction'
    _order = 'slip_id, sequence, id'

    slip_id = fields.Many2one('hr.payslip', required=True, ondelete='cascade', index=True)
    input_type_id = fields.Many2one('hr.payslip.input.type', string='Type', required=True, ondelete='restrict')
    sequence = fields.Integer(related='input_type_id.sequence', store=True)
    kind = fields.Selection(related='input_type_id.kind')
    name = fields.Char('Description')
    currency_id = fields.Many2one(related='slip_id.currency_id')
    amount = fields.Monetary(required=True)
    loan_line_id = fields.Many2one('hr.loan.line', string='Instalment', readonly=True, ondelete='cascade', index='btree_not_null')

    @api.constrains('amount')
    def _check_amount(self):
        for entry in self:
            if entry.amount < 0:
                raise UserError(self.env._("Type the amount as a positive figure: the type says whether it is paid or deducted."))
            if entry.loan_line_id and entry.currency_id.compare_amounts(entry.amount, entry.loan_line_id.amount) > 0:
                raise UserError(self.env._(
                    "%(name)s: at most %(amount)s is due.", name=entry.name, amount=entry.loan_line_id.amount))
