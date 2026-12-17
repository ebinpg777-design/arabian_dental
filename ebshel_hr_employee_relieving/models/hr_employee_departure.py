# Part of ebshel_hr_employee_relieving. See LICENSE file for full copyright and licensing details.
from odoo import api, models


class HrEmployeeDeparture(models.Model):
    _inherit = 'hr.employee.departure'

    @api.model_create_multi
    def create(self, vals_list):
        departures = super().create(vals_list)
        departures._set_relieving_date()
        return departures

    def write(self, vals):
        res = super().write(vals)
        if {'departure_date', 'dismissal_date'} & vals.keys():
            self._set_relieving_date()
        return res

    def _set_relieving_date(self):
        """One date, also when the departure was recorded through Odoo's own screen."""
        for departure in self:
            if departure.employee_id.relieving_date != departure.departure_date:
                departure.employee_id.relieving_date = departure.departure_date
