# Part of ebshel_hr_employee_relieving. See LICENSE file for full copyright and licensing details.
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import plaintext2html


class HrEmployeeRelieve(models.TransientModel):
    _name = 'hr.employee.relieve'
    _description = "Relieve an Employee"

    employee_id = fields.Many2one('hr.employee', required=True, readonly=True, ondelete='cascade')
    relieving_date = fields.Date(
        string="Relieving Date", required=True, help="The last working day.",
        compute='_compute_relieving_date', store=True, readonly=False)
    reason_id = fields.Many2one('hr.departure.reason', string="Reason", required=True)
    remark = fields.Text(string="Remarks")
    is_later = fields.Boolean(compute='_compute_is_later')
    login = fields.Char(string="Login to Close", compute='_compute_login')

    @api.depends('employee_id')
    def _compute_relieving_date(self):
        for wizard in self:
            wizard.relieving_date = wizard.employee_id.relieving_date or fields.Date.context_today(self)

    @api.depends('relieving_date')
    def _compute_is_later(self):
        today = fields.Date.context_today(self)
        for wizard in self:
            wizard.is_later = bool(wizard.relieving_date and wizard.relieving_date > today)

    @api.depends('employee_id')
    def _compute_login(self):
        for wizard in self:
            user = wizard.employee_id.sudo().user_id
            others = user.employee_ids.filtered('active') - wizard.employee_id.sudo()
            wizard.login = user.login if user.active and not others else False

    def action_relieve(self):
        self.ensure_one()
        employee = self.employee_id
        employee.check_access('write')
        if employee.user_id and employee.user_id == self.env.user:
            raise UserError(_("You cannot relieve yourself: ask another HR user."))
        if not employee.active or employee.departure_id:
            raise UserError(_("%s has been relieved already.", employee.name))
        last_day = self.relieving_date
        self._date_employee_before(last_day)
        departure = self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'departure_reason_id': self.reason_id.id,
            'departure_description': plaintext2html(self.remark) if self.remark else False,
            'dismissal_date': last_day,
            'departure_date': last_day,
            # over already: archive now. Still to come: Odoo's daily job does it the day after.
            'action_date': last_day + relativedelta(days=1) if self.is_later else last_day,
        })
        if self.is_later:
            return {'type': 'ir.actions.act_window_close'}
        return departure.action_register()

    def _date_employee_before(self, day):
        """Odoo refuses a departure on or before the day an employee's record starts.
        For someone entered in Odoo long after they joined that day is only the day of
        typing, so the first version is dated back - to the joining date when known."""
        employee = self.employee_id.sudo()
        first = employee.version_ids.sorted('date_version')[:1]
        if not first or first.date_version < day:
            return
        start = day - relativedelta(days=1)
        joined = employee.joining_date if 'joining_date' in employee._fields else False
        if joined and joined < start:
            start = joined
        first.date_version = start
