# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import test_python_expr

KINDS = [
    ('earning', 'Earning'),
    ('deduction', 'Deduction'),
    ('employer', 'Employer Contribution'),
]
CODE_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
FORMULA_HELP = """wage                the employee's monthly wage
amounts.CODE        the amount (or rate) set on the employee for a component
rules.CODE          a component computed earlier on this payslip
categories.CODE     the total of a category so far (BASIC, ALW, DED, ...)
inputs.CODE         the other earnings / deductions typed on the payslip
earned.CODE         what a component comes to for the days paid
full.CODE           what a component comes to for a full month
gross, deductions   the totals so far (as printed)
gross_earned        the earnings for the days paid
gross_full          the earnings of a full month
employee.age  employee.service_years  employee.service_months  employee.pay_mode
days.paid  days.lop  days.unpaid  days.basis  days.month  days.ratio
days.worked  days.weekly_off  days.holiday  days.leave_paid  days.overtime_hours
lop_base            the earnings a day of loss of pay is taken from
param('CODE')       a payroll parameter, as in force for the period
slab_amount('CODE', value)   the flat amount of a band table
slab_tax('CODE', value)      a band table taxed band by band
min, max, round, abs, ceil, floor

One line gives the amount:      (rules.BASIC + rules.DA) * 0.12
Several lines end in result:    result = 200 if gross > 15000 else 0"""


def check_code(env, code):
    if not CODE_RE.match(code or ''):
        raise ValidationError(env._(
            "The code \"%s\" must start with a letter and hold only letters, digits and "
            "underscores: formulas read it as a name.", code))


class SalaryRuleCategory(models.Model):
    _name = 'hr.salary.rule.category'
    _description = 'Salary Component Category'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    kind = fields.Selection(KINDS, required=True, default='earning')
    sequence = fields.Integer(default=10)

    _code_unique = models.Constraint('UNIQUE(code)', 'A category with this code exists already.')

    @api.constrains('code')
    def _check_code(self):
        for category in self:
            check_code(self.env, category.code)


class PayrollStructure(models.Model):
    _name = 'hr.payroll.structure'
    _description = 'Salary Structure'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', help="Empty: every company uses it.")
    country_id = fields.Many2one('res.country')
    note = fields.Text(translate=True)
    rule_ids = fields.One2many('hr.salary.rule', 'structure_id', string='Salary Components', copy=True)
    day_basis = fields.Selection(
        [('month', 'The days of the month'), ('30', '30 days'), ('26', '26 days'),
         ('working', 'The working days of the schedule')],
        string='A Month Is', default='month', required=True,
        help="What a day of pay is a fraction of: a month's wage divided by the days of "
             "that month, by 30, by 26, or by the working days of the employee's schedule.")
    lop_mode = fields.Selection(
        [('prorate', 'Each earning is reduced'),
         ('deduct', 'Earnings stay whole, one deduction line')],
        string='Loss of Pay', default='prorate', required=True,
        help="How unpaid days show on the payslip. Reduced: Basic, allowances... are each "
             "paid for the paid days only. One deduction line: the earnings print in full "
             "and a Loss of Pay component (formula on lop_base) takes the unpaid days off.")
    leave_limit = fields.Selection(
        [('company', 'As the company'), ('own', 'Its own limit'), ('none', 'No limit')],
        string='Paid Leave Limit', default='company', required=True,
        help="Leave of a month over the limit is loss of pay. As the company: the limit of the "
             "Payroll settings, when one is set.")
    leave_days = fields.Float('Paid Leave Days a Month', digits=(16, 2))
    employee_count = fields.Integer(compute='_compute_employee_count')

    _leave_days_check = models.Constraint(
        'CHECK(leave_days >= 0)', 'The paid leave days of a month cannot be below zero.')

    def _paid_leave_limit(self, company):
        """Days of leave paid in a month, or None when there is no limit."""
        self.ensure_one()
        if self.leave_limit == 'own':
            return self.leave_days
        if self.leave_limit == 'company' and company.payroll_limit_leave:
            return company.payroll_leave_days
        return None

    def _compute_employee_count(self):
        # a head count, not anyone's pay: also for someone who may not read the field
        counts = dict(self.env['hr.employee'].sudo()._read_group(
            [('payroll_structure_id', 'in', self.ids)], ['payroll_structure_id'], ['__count']))
        for structure in self:
            structure.employee_count = counts.get(structure, 0)

    def copy_data(self, default=None):
        values = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for structure, vals in zip(self, values):
                vals['name'] = self.env._("%s (copy)", structure.name)
        return values

    def action_open_employees(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Employees"),
            'res_model': 'hr.employee', 'view_mode': 'list,form',
            'domain': [('payroll_structure_id', '=', self.id)],
        }


class SalaryRule(models.Model):
    _name = 'hr.salary.rule'
    _description = 'Salary Component'
    _order = 'sequence, id'

    structure_id = fields.Many2one('hr.payroll.structure', required=True, ondelete='cascade', index=True)
    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    sequence = fields.Integer(default=100, help="Components are computed in this order.")
    active = fields.Boolean(default=True)
    category_id = fields.Many2one('hr.salary.rule.category', required=True, ondelete='restrict')
    kind = fields.Selection(related='category_id.kind', store=True)
    amount_type = fields.Selection(
        [('employee', 'Set on each employee'), ('fixed', 'Same amount for everyone'),
         ('percent', 'Percentage'), ('formula', 'Formula'),
         ('rate', 'A rate set on each employee, used by formulas')],
        string='Amount', default='employee', required=True)
    amount_fixed = fields.Float('Fixed Amount', digits='Account')
    percent = fields.Float('Percent', digits=(16, 4))
    percent_base = fields.Char(
        'Percent Of', default='rules.BASIC',
        help="What the percentage is taken of, e.g.  rules.BASIC  or  rules.BASIC + rules.DA  or  wage")
    formula = fields.Text(help=FORMULA_HELP)
    condition = fields.Char(
        'Applies When', help="Empty: always. Else an expression, e.g.  gross <= param('ESI_WAGE_CEILING')")
    prorate = fields.Boolean(
        'Follows the Paid Days', compute='_compute_prorate', store=True, readonly=False, precompute=True,
        help="The amount is a full month's amount: an employee who is not paid every day "
             "of the month gets less of it. Leave it off on components computed from "
             "components that already followed the paid days.")
    rounding = fields.Selection(
        [('currency', 'To the currency'), ('nearest', 'To the nearest whole amount'),
         ('up', 'Up to the next whole amount'), ('down', 'Down to the whole amount')],
        default='currency', required=True)
    appears_on_payslip = fields.Boolean('On the Payslip', default=True)
    account_debit_id = fields.Many2one('account.account', string='Debit Account')
    account_credit_id = fields.Many2one('account.account', string='Credit Account')
    note = fields.Text(translate=True)
    formula_help = fields.Text(compute='_compute_formula_help')

    _code_unique = models.Constraint(
        'UNIQUE(structure_id, code)', 'Two components of one structure cannot share a code.')

    def _compute_formula_help(self):
        self.formula_help = FORMULA_HELP

    @api.depends('amount_type')
    def _compute_prorate(self):
        """An amount of a full month follows the paid days; a percentage or a
        formula is computed from components that already did."""
        for rule in self:
            rule.prorate = rule.amount_type in ('employee', 'fixed')

    @api.constrains('code')
    def _check_code(self):
        for rule in self:
            check_code(self.env, rule.code)

    @api.constrains('formula', 'condition', 'percent_base', 'amount_type')
    def _check_expressions(self):
        for rule in self:
            checks = [(rule.condition, 'eval')]
            if rule.amount_type == 'percent':
                checks.append((rule.percent_base, 'eval'))
            if rule.amount_type == 'formula':
                if not (rule.formula or '').strip():
                    raise ValidationError(self.env._("The component %s needs its formula.", rule.name))
                checks.append((rule.formula, rule._formula_mode()))
            for expression, mode in checks:
                try:
                    error = expression and test_python_expr(expr=expression.strip(), mode=mode)
                except (NameError, ValueError, SyntaxError, TypeError) as failure:
                    error = str(failure)
                if error:
                    raise ValidationError(self.env._("Component %(name)s:\n%(error)s", name=rule.name, error=error))

    def _formula_mode(self):
        """A formula of one expression gives the amount; one that assigns `result` runs."""
        return 'exec' if re.search(r'^\s*result\s*=', self.formula or '', re.M) else 'eval'


class PayslipInputType(models.Model):
    """Something paid or deducted now and then, typed on the payslip: a bonus, a
    fine, an arrear, the instalment of an advance."""
    _name = 'hr.payslip.input.type'
    _description = 'Payslip Other Earning / Deduction'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    category_id = fields.Many2one('hr.salary.rule.category', required=True, ondelete='restrict')
    kind = fields.Selection(related='category_id.kind', store=True)
    sequence = fields.Integer(
        default=150, help="Where it enters the payslip: components computed later see it in their totals.")
    active = fields.Boolean(default=True)
    country_id = fields.Many2one('res.country')
    account_id = fields.Many2one('account.account', string='Account')
    note = fields.Text(translate=True)

    _code_unique = models.Constraint('UNIQUE(code)', 'An entry with this code exists already.')

    @api.constrains('code')
    def _check_code(self):
        for input_type in self:
            check_code(self.env, input_type.code)
