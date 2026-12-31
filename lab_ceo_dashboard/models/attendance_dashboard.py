# -*- coding: utf-8 -*-
from odoo import models

# "Only check they have worked 8 hours in a day" (client, 2027-01-01)
FIELD_DAY_HOURS = 8


class AttendanceDashboard(models.AbstractModel):
    _inherit = 'attendance.dashboard'

    def _flexible_hours(self, employees):
        """The field executives work flexible hours: never late, 8 hours a day. By the
        role given to the person, so a manager who merely implies it is not one."""
        res = super()._flexible_hours(employees)
        executive = self.env.ref('lab_fieldwork.group_fieldwork_executive')
        for employee in employees.sudo():
            if executive in employee.user_id.group_ids:
                res[employee.id] = FIELD_DAY_HOURS
        return res
