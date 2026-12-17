# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    # The number payslips are sent to lives on the employee's contact. Shown and typed
    # on the profile, kept in that one place. (client, 2026-12-17)
    whatsapp_number = fields.Char(
        'WhatsApp Number', compute='_compute_whatsapp_number', inverse='_inverse_whatsapp_number',
        search='_search_whatsapp_number', groups='hr.group_hr_user', tracking=True,
        help="Payslips and other WhatsApp messages to the employee go to this number.")

    @api.depends('work_contact_id.whatsapp_number')
    def _compute_whatsapp_number(self):
        for employee in self:
            employee.whatsapp_number = employee.sudo().work_contact_id.whatsapp_number or False

    def _inverse_whatsapp_number(self):
        Template = self.env['epg.whatsapp.template'].sudo()
        for employee in self:
            number = (employee.whatsapp_number or '').strip()
            person = employee.sudo()
            if number:
                if not person.work_contact_id:
                    person._create_work_contacts()
                digits = Template._normalise_number(number, person.work_contact_id) or ''
                if len(re.sub(r'\D', '', digits)) < 10:
                    raise UserError(_("%s is not a full WhatsApp number: it needs ten digits, "
                                      "or the country code and the number.", number))
            if person.work_contact_id:
                person.work_contact_id.whatsapp_number = number or False

    def _search_whatsapp_number(self, operator, value):
        return [('work_contact_id.whatsapp_number', operator, value)]
