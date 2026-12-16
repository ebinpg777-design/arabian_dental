# Part of ebshel_time_off_approval_limit. See LICENSE file for full copyright and licensing details.
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

LIMITED = 'ebshel_time_off_approval_limit.group_approve_up_to_today'
APPROVED = ('validate', 'validate1')


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    # ------------------------------------------------------------------ the rule
    @api.model
    def _approval_is_limited(self):
        """Whether the person acting approves time off up to today only."""
        return not self.env.su and self.env.user.has_group(LIMITED)

    def _approval_limit_reason(self):
        """Why the person acting may not approve this request, or False.

        Up to today means the LAST day: a request from yesterday to next week is
        still to come, and is the approver's to sanction. Today is the day of the
        person acting, in their time zone.
        """
        self.ensure_one()
        employee = self.sudo().employee_id
        if employee.user_id and employee.user_id == self.env.user:
            return _("You cannot approve your own time off.")
        last = self.request_date_to
        if not last and self.date_to:
            last = fields.Datetime.context_timestamp(self, self.date_to).date()
        if last and last > fields.Date.context_today(self):
            return _("You approve time off up to today. This one runs to %s.",
                     format_date(self.env, last))
        return False

    # ------------------------------------------------------------------ approving
    # The buttons' own fields: they now also turn on the last day and on who is
    # reading, so a date changed on the form takes the button away at once.
    @api.depends('state', 'employee_id', 'department_id', 'request_date_to')
    @api.depends_context('uid')
    def _compute_can_approve(self):
        return super()._compute_can_approve()

    @api.depends('state', 'employee_id', 'department_id', 'request_date_to')
    @api.depends_context('uid')
    def _compute_can_validate(self):
        return super()._compute_can_validate()

    def _check_approval_update(self, state, raise_if_not_possible=True):
        # Behind the Approve / Validate buttons (can_approve, can_validate), the
        # list's Approve and a state written directly: one place for all of them.
        if state in APPROVED and self._approval_is_limited():
            for leave in self:
                reason = leave._approval_limit_reason()
                if reason:
                    if raise_if_not_possible:
                        raise UserError(reason)
                    return False
        return super()._check_approval_update(state, raise_if_not_possible)

    def action_approve(self, check_state=True):
        # the reason, where core would only say "You cannot approve this leave."
        if check_state and self._approval_is_limited():
            for leave in self:
                reason = leave._approval_limit_reason()
                if reason:
                    raise UserError(reason)
        return super().action_approve(check_state)

    # ------------------------------------------------------------------ entering
    def _process_auto_approve_activities(self):
        """Odoo approves whatever an officer enters, as superuser. For somebody who
        approves up to today only, a request running to a later date (or their own)
        is saved To Approve instead, and the approver is told."""
        self.ensure_one()
        if self.validation_type != 'no_validation' and self._approval_is_limited() \
                and self._approval_limit_reason():
            leave = self.sudo()
            leave.add_follower(self.employee_id.id)
            if self.validation_type == 'manager':
                leave.message_subscribe(partner_ids=self.employee_id.leave_manager_id.partner_id.ids)
            if not self.env.context.get('import_file'):
                leave.activity_update()
            return None
        return super()._process_auto_approve_activities()
