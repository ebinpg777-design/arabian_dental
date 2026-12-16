# -*- coding: utf-8 -*-
from odoo import api, models


class ReportLabFloor(models.AbstractModel):
    """A case's final work waiting for a trial's feedback is not in the lab's hands:
    it is off every bench and every floor count until the department decides."""
    _inherit = 'report.lab.floor'

    @api.model
    def _lab_trial_waiting_ids(self):
        return set(self.env['mrp.production'].sudo().search(
            [('lab_trial_wait_id', '!=', False), ('state', 'not in', ('done', 'cancel'))]).ids)

    @api.model
    def _live_domain(self):
        if self.env.context.get('lab_live_ids') is not None:
            return super()._live_domain()
        return super()._live_domain() + [('lab_trial_wait_id', '=', False)]

    @api.model
    def _remember_live(self, records):
        known = records.env.context.get('lab_live_ids') is not None
        records = super()._remember_live(records)
        if known:
            return records
        waiting = self._lab_trial_waiting_ids()
        if not waiting:
            return records
        live = tuple(i for i in records.env.context['lab_live_ids'] if i not in waiting)
        return records.with_context(lab_live_ids=live)
