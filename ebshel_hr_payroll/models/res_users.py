# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
"""Who may be let into Payroll is decided in Payroll.

Anyone with the Settings right can tick any right for any user, themselves included, so
what people are paid would be one click away from every user administrator. Here the
Payroll rights are given only by a Payroll administrator; everything else about users
stays with Settings.
"""
from odoo import _, api, models
from odoo.exceptions import AccessError

RIGHTS = ('ebshel_hr_payroll.group_payroll_user', 'ebshel_hr_payroll.group_payroll_manager')


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model
    def _payroll_rights_open(self):
        """Nothing to guard: the system itself, or a Payroll administrator."""
        return self.env.su or self.env.user.has_group('ebshel_hr_payroll.group_payroll_manager')

    @api.model
    def _payroll_people(self):
        groups = self.env['res.groups'].sudo()
        for xmlid in RIGHTS:
            groups |= self.env.ref(xmlid, raise_if_not_found=False) or groups
        groups.invalidate_recordset(['all_user_ids'])
        return {group.id: set(group.with_context(active_test=False).all_user_ids.ids) for group in groups}

    @api.model
    def _payroll_check_nobody_added(self, before):
        after = self._payroll_people()
        if any(after[group] - before.get(group, set()) for group in after):
            raise AccessError(_("Only a Payroll administrator can give somebody access to Payroll."))

    @api.model_create_multi
    def create(self, vals_list):
        if self._payroll_rights_open():
            return super().create(vals_list)
        before = self._payroll_people()
        users = super().create(vals_list)
        self._payroll_check_nobody_added(before)
        return users

    def write(self, vals):
        if not {'group_ids', 'role'} & vals.keys() or self._payroll_rights_open():
            return super().write(vals)
        before = self._payroll_people()
        res = super().write(vals)
        self._payroll_check_nobody_added(before)
        return res


class ResGroups(models.Model):
    _inherit = 'res.groups'

    @api.model_create_multi
    def create(self, vals_list):
        Users = self.env['res.users']
        if Users._payroll_rights_open():
            return super().create(vals_list)
        before = Users._payroll_people()
        groups = super().create(vals_list)
        Users._payroll_check_nobody_added(before)
        return groups

    def write(self, vals):
        Users = self.env['res.users']
        if not {'user_ids', 'implied_ids', 'implied_by_ids'} & vals.keys() or Users._payroll_rights_open():
            return super().write(vals)
        before = Users._payroll_people()
        res = super().write(vals)
        Users._payroll_check_nobody_added(before)
        return res
