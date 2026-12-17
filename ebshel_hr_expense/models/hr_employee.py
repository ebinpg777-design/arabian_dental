# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
from odoo import models
from odoo.fields import Domain


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _search_filter_for_expense(self, operator, value):
        """Whoever enters expenses for the others picks any employee on Odoo's form too."""
        if operator == 'in' and self.env.user.has_group('ebshel_hr_expense.group_expense_preparer'):
            return (Domain('company_id', '=', False)
                    | Domain('company_id', 'child_of', self.env.company.root_id.id))
        return super()._search_filter_for_expense(operator, value)
