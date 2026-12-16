# -*- coding: utf-8 -*-
from odoo import fields, models


class LabDelivery(models.Model):
    """A trial on its way to the clinic says so: the executive brings back the
    doctor's word - and the piece."""
    _inherit = 'lab.delivery'

    is_trial = fields.Boolean(related='sale_order_id.is_trial', string='Trial')
    trial_type_id = fields.Many2one(related='sale_order_id.trial_type_id', string='Trial Type')
    trial_of_id = fields.Many2one(related='sale_order_id.trial_of_id', string='Trial Of')
