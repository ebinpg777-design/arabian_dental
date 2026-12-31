# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class HrExpense(models.Model):
    _inherit = 'hr.expense'

    # Made on the phone, once for each expense: an entry whose answer was lost on the
    # way is sent again with the same mark, and is recognised.
    fw_token = fields.Char("Entered on the Field Sheet", copy=False, readonly=True, index=False)
    fw_place = fields.Char("Where", copy=False, help="The clinic or place, as said on the field sheet.")
    fw_refused_reason = fields.Char("Why it was Refused", copy=False, readonly=True)

    _fw_token_unique = models.UniqueIndex(
        "(fw_token) WHERE fw_token IS NOT NULL", "This expense was already entered.")

    def _do_refuse(self, reason):
        res = super()._do_refuse(reason)
        # said on the executive's own list: the chatter is not where they look
        self.filtered('fw_token').sudo().fw_refused_reason = reason
        return res

    @api.model
    def _cron_send_field_expenses(self):
        """The evening: what the executives entered goes to the office by itself. Each
        person's as that person, so that Odoo's rules are applied to them."""
        drafts = self.sudo().search([('fw_token', '!=', False), ('state', '=', 'draft')])
        for employee, expenses in drafts.grouped('employee_id').items():
            user = employee.user_id
            if not user.active:
                continue
            try:
                with self.env.cr.savepoint():
                    self.with_user(user).with_company(employee.company_id or user.company_id).browse(
                        expenses.ids).action_submit()
            except Exception:  # one person's trouble does not keep the others' back
                _logger.exception("Field expenses of employee %s were not sent", employee.id)
