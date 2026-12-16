# -*- coding: utf-8 -*-
from odoo import models


class StockRule(models.Model):
    _inherit = 'stock.rule'

    def _should_auto_confirm_procurement_mo(self, p):
        """A job made for an order is confirmed as it is made, steps and all.

        Core confirms a manufacturing order it makes for a procurement only when it
        has components, or when it has neither components nor steps. The lab's
        bills of materials have been steps alone since 2026-11-24 (the floor
        layout: material is drawn by cost centre, not by bill of materials), so
        every job an order made stayed DRAFT - 1,611 of them on 2026-12-16. A draft
        job never had its two arches split, and starting one at any bench after
        its first rebuilt its steps under the scan ("Record does not exist or has
        been deleted"). The job is the work the order asked for: it is confirmed,
        as every job was before that date. (client, 2026-12-16)
        """
        if super()._should_auto_confirm_procurement_mo(p):
            return True
        return bool(p.picking_type_id.auto_confirm_production and not p.orderpoint_id
                    and not p.move_raw_ids and p.workorder_ids)
