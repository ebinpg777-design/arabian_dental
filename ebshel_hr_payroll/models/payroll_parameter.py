# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PayrollParameter(models.Model):
    """A figure the law (or the company) changes from time to time: a ceiling, a
    rate, a flat amount. Formulas read it with ``param('CODE')`` and get the value
    in force on the last day of the pay period."""
    _name = 'hr.payroll.parameter'
    _description = 'Payroll Parameter'
    _order = 'code'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, index=True)
    country_id = fields.Many2one('res.country')
    note = fields.Text(translate=True)
    value_ids = fields.One2many('hr.payroll.parameter.value', 'parameter_id', copy=True)
    current_value = fields.Float(compute='_compute_current_value', digits=(16, 4))

    _code_unique = models.Constraint('UNIQUE(code)', 'A parameter with this code exists already.')

    @api.depends('value_ids.value', 'value_ids.date_from')
    def _compute_current_value(self):
        today = fields.Date.context_today(self)
        for parameter in self:
            values = parameter.value_ids.filtered(lambda v: v.date_from <= today)
            parameter.current_value = max(values, key=lambda v: v.date_from).value if values else 0.0

    @api.model
    def _values_on(self, on_date):
        """{code: value} of every parameter, as in force on `on_date`."""
        self.env['hr.payroll.parameter.value'].flush_model()
        self.flush_model()
        self.env.cr.execute("""
            SELECT DISTINCT ON (p.code) p.code, v.value
              FROM hr_payroll_parameter_value v
              JOIN hr_payroll_parameter p ON p.id = v.parameter_id
             WHERE v.date_from <= %s
             ORDER BY p.code, v.date_from DESC
        """, [on_date])
        return dict(self.env.cr.fetchall())


class PayrollParameterValue(models.Model):
    _name = 'hr.payroll.parameter.value'
    _description = 'Payroll Parameter Value'
    _order = 'date_from desc'

    parameter_id = fields.Many2one('hr.payroll.parameter', required=True, ondelete='cascade', index=True)
    date_from = fields.Date('In Force From', required=True, default=fields.Date.context_today)
    value = fields.Float(required=True, digits=(16, 4))
    note = fields.Char()

    _date_unique = models.Constraint(
        'UNIQUE(parameter_id, date_from)', 'This parameter has a value from that date already.')


class PayrollSlab(models.Model):
    """A table of bands: a professional tax by income, an income tax by slab.
    ``slab_amount('CODE', value)`` gives the flat amount of the band the value
    falls in; ``slab_tax('CODE', value)`` taxes each band at its own rate."""
    _name = 'hr.payroll.slab'
    _description = 'Payroll Slab Table'
    _order = 'code, state_id, date_from desc'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, index=True)
    date_from = fields.Date('In Force From', required=True, default=lambda self: fields.Date.to_date('2000-01-01'))
    country_id = fields.Many2one('res.country')
    state_id = fields.Many2one('res.country.state', domain="[('country_id', '=?', country_id)]")
    period = fields.Selection(
        [('month', 'A month'), ('half_year', 'A half year'), ('year', 'A year')],
        string='Bands Are For', default='month', required=True,
        help="What the band limits measure: the income of a month, of a half year or of a year.")
    active = fields.Boolean(default=True)
    note = fields.Text(translate=True)
    line_ids = fields.One2many('hr.payroll.slab.line', 'slab_id', copy=True)

    @api.model
    def _find(self, code, on_date, state=None):
        """The table of `code` in force on `on_date`: the one of `state` when it has
        its own, else the one without a state."""
        tables = self.search([('code', '=', code), ('date_from', '<=', on_date)], order='date_from desc')
        if state:
            own = tables.filtered(lambda t: t.state_id == state)
            if own:
                return own[:1]
        return tables.filtered(lambda t: not t.state_id)[:1]

    def _band(self, value):
        self.ensure_one()
        band = self.env['hr.payroll.slab.line']
        for line in self.line_ids.sorted('limit_from'):
            if value >= line.limit_from:
                band = line
        return band

    def _band_amount(self, value):
        return self._band(value).amount if self else 0.0

    def _progressive(self, value):
        """Each band taxed at its own rate, up to `value`."""
        if not self:
            return 0.0
        lines = self.line_ids.sorted('limit_from')
        total = 0.0
        for index, line in enumerate(lines):
            if value <= line.limit_from:
                break
            upper = lines[index + 1].limit_from if index + 1 < len(lines) else value
            total += (min(value, upper) - line.limit_from) * line.rate / 100.0
        return total


class PayrollSlabLine(models.Model):
    _name = 'hr.payroll.slab.line'
    _description = 'Payroll Slab Band'
    _order = 'limit_from'

    slab_id = fields.Many2one('hr.payroll.slab', required=True, ondelete='cascade', index=True)
    limit_from = fields.Float('From', required=True, digits=(16, 2))
    rate = fields.Float('Rate %', digits=(16, 4))
    amount = fields.Float('Flat Amount', digits=(16, 2))

    @api.constrains('limit_from')
    def _check_limit(self):
        for line in self:
            if line.limit_from < 0:
                raise ValidationError(self.env._("A band cannot start below zero."))
