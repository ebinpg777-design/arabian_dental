# Part of ebshel_hr_employee_relieving. See LICENSE file for full copyright and licensing details.
from odoo import _, fields, models
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    # Kept on the employee: Odoo's departure date exists only once a departure has been
    # recorded, and the last working day is often known long before that.
    relieving_date = fields.Date(
        string="Relieving Date", tracking=True, copy=False, groups="hr.group_hr_user",
        help="The employee's last working day.")

    def action_relieve(self):
        self.ensure_one()
        if not self.active:
            raise UserError(_("%s is archived already.", self.name))
        if self.departure_id:
            raise UserError(_("%(name)s is already being relieved on %(date)s.",
                              name=self.name, date=self.departure_date))
        return {
            'type': 'ir.actions.act_window', 'name': _("Relieve %s", self.name),
            'res_model': 'hr.employee.relieve', 'view_mode': 'form', 'target': 'new',
            'context': {'default_employee_id': self.id},
        }

    def action_undo_relieving(self):
        """Back as an active employee. A login that was closed stays closed: opening
        one is for whoever manages users."""
        self.ensure_one()
        if not self.departure_id:
            raise UserError(_("%s has not been relieved.", self.name))
        self.action_cancel_departure()
        self.relieving_date = False
