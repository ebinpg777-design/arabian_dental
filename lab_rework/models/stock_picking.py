# -*- coding: utf-8 -*-
import logging

from odoo import models

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _action_done(self):
        """A trial that has gone out is finished with: it is never billed, so the
        delivery is what closes it. Never allowed to fail the transfer itself."""
        res = super()._action_done()
        orders = self.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.state == 'done').sale_id
        trials = orders.sudo().filtered('is_trial')
        if trials:
            try:
                with self.env.cr.savepoint():
                    trials._lab_close_delivered_trials()
            except Exception as exc:                                    # noqa: BLE001
                _logger.warning("closing delivered trials %s failed: %s",
                                trials.mapped('name'), exc)
        return res
