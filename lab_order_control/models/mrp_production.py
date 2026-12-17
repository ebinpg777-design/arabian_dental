# -*- coding: utf-8 -*-
"""The doctor call on a job: the bench sees there is a call and which number to ring."""
from odoo import fields, models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    lab_call_pending = fields.Boolean(related='sale_id.call_pending', string='Doctor Call Pending')
    lab_call_doctor_phone = fields.Char(related='sale_id.call_doctor_phone', string="Doctor's Number")
    lab_call_doctor_note = fields.Text(related='sale_id.call_doctor_note', string='What to Ask')
