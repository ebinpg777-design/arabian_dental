# -*- coding: utf-8 -*-
from odoo import models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _whatsapp_send_event(self, event):
        # A trial the doctor has already spoken on: its transfer is closed as
        # bookkeeping when the word is recorded, and "your work has left the lab"
        # would reach the clinic about a piece it has already tried in.
        if event == 'dispatch':
            self = self.filtered(lambda p: not (
                p.sudo().sale_id.trial_of_id and p.sudo().sale_id.trial_verdict))
        return super()._whatsapp_send_event(event)
