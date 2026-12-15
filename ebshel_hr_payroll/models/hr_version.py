# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models

PAY_MODES = [('bank', 'Bank Transfer'), ('cash', 'Cash'), ('cheque', 'Cheque')]


class HrVersion(models.Model):
    _inherit = 'hr.version'

    # hr.employee inherits every field of its version: each one needs an HR group,
    # or people without HR rights can no longer read an employee at all.
    payroll_structure_id = fields.Many2one(
        'hr.payroll.structure', string='Salary Structure', tracking=True, index='btree_not_null',
        groups='hr.group_hr_user',
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    salary_line_ids = fields.One2many(
        'hr.version.salary.line', 'version_id', string='Salary Components', copy=True,
        groups='hr.group_hr_user')
    pay_mode = fields.Selection(
        PAY_MODES, string='Paid By', default='bank', tracking=True, groups='hr.group_hr_user')

    @api.model
    def _get_whitelist_fields_from_template(self):
        return super()._get_whitelist_fields_from_template() + ['payroll_structure_id', 'pay_mode']

    def _salary_line_commands(self, structure):
        """The lines an employee of `structure` fills: one per component set on each
        employee, keeping the amounts already typed for the same code."""
        typed = {line.rule_id.code: line.amount for line in self.salary_line_ids}
        commands = [(5, 0, 0)]
        for rule in structure.rule_ids.filtered(lambda r: r.amount_type in ('employee', 'rate')):
            commands.append((0, 0, {'rule_id': rule.id, 'amount': typed.get(rule.code, 0.0)}))
        return commands

    @api.onchange('payroll_structure_id')
    def _onchange_payroll_structure_id(self):
        self.salary_line_ids = self._salary_line_commands(self.payroll_structure_id)

    def _salary_amounts(self):
        self.ensure_one()
        return {line.rule_id.code: line.amount for line in self.sudo().salary_line_ids}


class HrVersionSalaryLine(models.Model):
    _name = 'hr.version.salary.line'
    _description = "Employee's Salary Component"
    _order = 'sequence, id'

    version_id = fields.Many2one('hr.version', required=True, ondelete='cascade', index=True)
    rule_id = fields.Many2one(
        'hr.salary.rule', string='Component', required=True, ondelete='cascade', index=True,
        domain="[('amount_type', 'in', ('employee', 'rate'))]")
    sequence = fields.Integer(related='rule_id.sequence', store=True)
    kind = fields.Selection(related='rule_id.kind')
    is_rate = fields.Boolean(compute='_compute_is_rate')
    currency_id = fields.Many2one(related='version_id.currency_id')
    amount = fields.Monetary()

    @api.depends('rule_id.amount_type')
    def _compute_is_rate(self):
        for line in self:
            line.is_rate = line.rule_id.amount_type == 'rate'

    _rule_unique = models.Constraint(
        'UNIQUE(version_id, rule_id)', 'A component is set once on an employee.')
