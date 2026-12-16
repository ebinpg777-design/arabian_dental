# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
"""The pay grid: every employee of a pay run against every earning and deduction,
typed in place.

Three kinds of figure meet on a payslip, and the grid takes all three:

* an ENTRY of the month - incentive, overtime, a fine - typed and gone next month;
* the employee's own SALARY amount - basic, a fixed monthly deduction - changed
  for this month only, or from now on;
* a COMPUTED component - provident fund, professional tax - where one payslip
  needs a figure the formula does not give.

A figure typed for one payslip is kept on it (`hr.payslip.override`) with what it
replaced, so it survives "Compute Again" and can be put back.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount


class HrPayslipOverride(models.Model):
    _name = 'hr.payslip.override'
    _description = 'Payslip Amount Typed for the Month'
    _order = 'slip_id, sequence, id'

    slip_id = fields.Many2one('hr.payslip', required=True, ondelete='cascade', index=True)
    rule_id = fields.Many2one('hr.salary.rule', string='Component', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(related='rule_id.sequence', store=True)
    currency_id = fields.Many2one(related='slip_id.currency_id')
    amount = fields.Monetary('Typed Amount', required=True)
    usual_amount = fields.Monetary('Instead Of', help="What the payslip had before this was typed.")

    _slip_rule_uniq = models.Constraint('unique(slip_id, rule_id)', 'One typed amount per component of a payslip.')


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def _grid_money(self, amount):
        return format_amount(self.env, amount or 0.0, self.currency_id)

    def _type_rule_amount(self, rule, amount, onward=False):
        """`amount` for `rule` on this payslip: for this month (kept on the payslip)
        or, for an amount of the employee's own salary, from now on (written to
        the salary). None puts the usual amount back."""
        self.ensure_one()
        typed = self.override_ids.filtered(lambda o: o.rule_id == rule)
        own = rule.amount_type == 'employee'
        version = self.employee_id.sudo()._get_version(self.date_to)
        salary_line = version.sudo().salary_line_ids.filtered(lambda l: l.rule_id == rule)[:1] if own else False
        usual = (salary_line.amount if salary_line else 0.0) if own else \
            (typed.usual_amount if typed else sum(self.line_ids.filtered(lambda l: l.rule_id == rule).mapped('amount')))
        if amount is None:
            if typed:
                typed.unlink()
                self.message_post(body=self.env._("%(what)s: back to %(usual)s.", what=rule.name,
                                                  usual=self._grid_money(usual)))
            return
        if onward and own:
            if salary_line:
                salary_line.amount = amount
            else:
                self.env['hr.version.salary.line'].sudo().create(
                    {'version_id': version.id, 'rule_id': rule.id, 'amount': amount})
            typed.unlink()
            self.message_post(body=self.env._(
                "%(what)s: %(old)s -> %(new)s on the employee's salary, from this payslip on.",
                what=rule.name, old=self._grid_money(usual), new=self._grid_money(amount)))
            return
        if own and not self.currency_id.compare_amounts(amount, usual):
            typed.unlink()          # typed back to what the salary says: nothing to keep
            return
        if typed:
            typed.amount = amount
        else:
            self.env['hr.payslip.override'].create(
                {'slip_id': self.id, 'rule_id': rule.id, 'amount': amount, 'usual_amount': usual})
        self.message_post(body=self.env._(
            "%(what)s: %(new)s typed for this payslip (instead of %(old)s).",
            what=rule.name, old=self._grid_money(usual), new=self._grid_money(amount)))

    def _type_entry_amount(self, input_type, amount):
        """The month's entry of one type - incentive, a fine - as one figure."""
        self.ensure_one()
        entries = self.input_line_ids.filtered(lambda e: e.input_type_id == input_type and not e.loan_line_id)
        if not amount:
            entries.unlink()
        elif entries:
            entries[0].amount = amount
            entries[1:].unlink()
        else:
            self.env['hr.payslip.input'].create({
                'slip_id': self.id, 'input_type_id': input_type.id, 'name': input_type.name, 'amount': amount})


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    def _grid_can_change_salary(self):
        return self.env.su or self.env.user.has_group('hr.group_hr_manager') \
            or self.env.user.has_group('ebshel_hr_payroll.group_payroll_manager')

    def get_pay_grid(self):
        """Columns (components and entry types), one row per payslip, a cell where
        they meet."""
        self.ensure_one()
        self.check_access('read')
        columns = {}

        def column(key, label, kind, source, sequence):
            return columns.setdefault(key, {
                'key': key, 'label': label, 'kind': kind, 'source': source, 'sequence': sequence,
                'total': 0.0, 'used': False})

        rows = []
        slips = self.slip_ids.filtered(lambda s: s.state != 'cancel').sorted(
            lambda s: (s.department_id.name or '', s.employee_id.name or ''))
        for slip in slips:
            version = slip.version_id or slip.employee_id.sudo()._get_version(slip.date_to)
            standing = version._salary_amounts() if version else {}
            typed = {o.rule_id.id: o for o in slip.override_ids}
            paid = {}
            for line in slip.line_ids:
                if line.rule_id:
                    paid[line.rule_id.id] = paid.get(line.rule_id.id, 0.0) + line.amount
            cells = {}
            for rule in slip.structure_id.rule_ids:
                if rule.kind not in ('earning', 'deduction') or rule.amount_type == 'rate' \
                        or not rule.appears_on_payslip:
                    continue
                own = rule.amount_type == 'employee'
                col = column('r:%s' % rule.code, rule.name, rule.kind, 'salary' if own else 'computed',
                             rule.sequence)
                override = typed.get(rule.id)
                line_amount = paid.get(rule.id, 0.0)
                usual = standing.get(rule.code, 0.0) if own else (override.usual_amount if override else line_amount)
                value = override.amount if override else (usual if own else line_amount)
                cells[col['key']] = {
                    'value': value, 'usual': usual, 'typed': bool(override), 'paid': line_amount,
                    'source': 'salary' if own else 'computed'}
                col['total'] += line_amount
                col['used'] = col['used'] or bool(value) or bool(override)
            for entry in slip.input_line_ids:
                kind_type = entry.input_type_id
                col = column('i:%s' % kind_type.code, kind_type.name, kind_type.kind, 'entry', kind_type.sequence)
                cell = cells.setdefault(col['key'], {'value': 0.0, 'usual': 0.0, 'typed': False, 'paid': 0.0,
                                                     'source': 'entry', 'locked': False})
                cell['value'] += entry.amount
                cell['paid'] += entry.amount
                # an instalment of an advance or a loan is settled on the loan, not typed here
                cell['locked'] = cell['locked'] or bool(entry.loan_line_id)
                col['total'] += entry.amount
                col['used'] = True
            rows.append({
                'id': slip.id, 'employee': slip.employee_id.name, 'department': slip.department_id.name or '',
                'job': slip.job_title or '', 'state': slip.state, 'paid': slip.days_paid, 'basis': slip.days_basis,
                'gross': slip.gross_amount, 'deduction': slip.deduction_amount, 'net': slip.net_amount,
                'cells': cells,
            })
        # every entry type is on offer, used yet or not
        for kind_type in self.env['hr.payslip.input.type'].search([]):
            if kind_type.kind in ('earning', 'deduction'):
                column('i:%s' % kind_type.code, kind_type.name, kind_type.kind, 'entry', kind_type.sequence)
        ordered = sorted(columns.values(), key=lambda c: (c['kind'] != 'earning', c['sequence'], c['label']))
        currency = self.currency_id
        return {
            'run': {'id': self.id, 'name': self.name, 'state': self.state},
            'editable': self.state == 'draft' and self.has_access('write'),
            'can_change_salary': self._grid_can_change_salary(),
            'currency': {'symbol': currency.symbol, 'position': currency.position, 'digits': currency.decimal_places},
            'columns': ordered, 'rows': rows,
            'gross': self.gross_amount, 'deduction': self.deduction_amount, 'net': self.net_amount,
        }

    def set_pay_amounts(self, changes, scope='month'):
        """Cells typed on the grid: [{'slip': id, 'key': 'r:BASIC' | 'i:INCENTIVE',
        'amount': figure, or None for "as usual"}]. `scope` 'onward' writes an amount
        of the employee's own salary to the salary itself. The payslips touched are
        computed again; the grid comes back."""
        self.ensure_one()
        self.check_access('write')
        if self.state != 'draft':
            raise UserError(self.env._("%s is confirmed: reopen it to change its payslips.", self.name))
        onward = scope == 'onward'
        if onward and not self._grid_can_change_salary():
            raise UserError(self.env._(
                "Changing an employee's salary from now on is for the payroll administrator. "
                "Type it for this month only."))
        slips = {slip.id: slip for slip in self.slip_ids}
        types = {t.code: t for t in self.env['hr.payslip.input.type'].search([])}
        touched = self.env['hr.payslip']
        for change in changes or []:
            slip = slips.get(int(change.get('slip') or 0))
            if not slip or slip.state != 'draft':
                raise UserError(self.env._("Only a draft payslip of this pay run can be changed."))
            key = str(change.get('key') or '')
            amount = change.get('amount')
            if amount is not None:
                amount = slip.currency_id.round(float(amount))
                if amount < 0:
                    raise UserError(self.env._(
                        "Type the amount as a positive figure: the column says whether it is paid or deducted."))
            if key.startswith('r:'):
                rule = slip.structure_id.rule_ids.filtered(lambda r: r.code == key[2:])[:1]
                if not rule:
                    raise UserError(self.env._(
                        "%(employee)s's salary structure has no such component.", employee=slip.employee_id.name))
                slip._type_rule_amount(rule, amount, onward)
            elif key.startswith('i:') and key[2:] in types:
                entries = slip.input_line_ids.filtered(lambda e: e.input_type_id == types[key[2:]])
                if entries.filtered('loan_line_id'):
                    raise UserError(self.env._(
                        "%(employee)s: this is an instalment of an advance or a loan - change it on the loan.",
                        employee=slip.employee_id.name))
                slip._type_entry_amount(types[key[2:]], amount or 0.0)
            else:
                raise UserError(self.env._("Unknown column."))
            touched |= slip
        touched.action_compute()
        return self.get_pay_grid()

    def pay_grid_last_month(self, key):
        """{payslip id: the figure of the same column on the employee's payslip
        before this one} - "same as last month" for a column."""
        self.ensure_one()
        self.check_access('read')
        key = str(key or '')
        result = {}
        for slip in self.slip_ids.filtered(lambda s: s.state == 'draft'):
            previous = self.env['hr.payslip'].search([
                ('employee_id', '=', slip.employee_id.id), ('date_to', '<', slip.date_from),
                ('state', '!=', 'cancel')], order='date_to desc, id desc', limit=1)
            if not previous:
                continue
            if key.startswith('r:'):
                lines = previous.line_ids.filtered(lambda l: l.rule_id.code == key[2:])
                if lines:
                    own = lines[0].rule_id.amount_type == 'employee'
                    result[slip.id] = sum(lines.mapped('full_amount' if own else 'amount'))
            else:
                entries = previous.input_line_ids.filtered(
                    lambda e: e.input_type_id.code == key[2:] and not e.loan_line_id)
                if entries:
                    result[slip.id] = sum(entries.mapped('amount'))
        return result
