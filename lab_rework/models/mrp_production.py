# -*- coding: utf-8 -*-
"""The repair steps of an acrylic job (client, 2026-12-01: "For acrylic products if
the SO is Repair then add two additional operations Acrylic/Tooth Repair and
Acrylic/Repair additionally in the MOs" - before Acrylic/Trimming, the lab said).

A job is acrylic when its steps go through Acrylic/Trimming: that is where the
denture comes out of the flask, and the repair is done on it before it is trimmed.
Each arch of a two-arch job gets its own pair. The steps are the job's, not its
bill of materials' - the same product made as new work has no repair in it.
"""
from odoo import api, models

TOOTH_REPAIR = 'lab_masters.wc_acr_tooth_repair'
REPAIR = 'lab_masters.wc_acr_repair'
TRIMMING = 'lab_masters.wc_acr_trimming'
FINISHED = ('done', 'cancel')


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    @api.model_create_multi
    def create(self, vals_list):
        # a job made from an order stays a draft until it is confirmed, and is
        # worked as one: it has its steps from the start
        jobs = super().create(vals_list)
        jobs._lab_add_repair_steps()
        return jobs

    def action_confirm(self):
        # after the confirmation, which gives a two-arch job its second chain
        res = super().action_confirm()
        self._lab_add_repair_steps()
        return res

    def _lab_repair_benches(self):
        ref = lambda x: self.env.ref(x, raise_if_not_found=False)   # noqa: E731
        return ref(TOOTH_REPAIR), ref(REPAIR), ref(TRIMMING)

    def _lab_add_repair_steps(self):
        """Tooth Repaire, then Repaire, right before each Acrylic/Trimming step not
        yet done, on the jobs of a repair order. Once per arch: a job that has them
        is left alone, so this can run again. Returns the steps made."""
        tooth, repair, trimming = self._lab_repair_benches()
        made = self.env['mrp.workorder']
        if not (tooth and repair and trimming):
            return made
        Loader = self.env['lab.masters.loader']
        jobs = self.filtered(lambda p: p.state not in FINISHED
                             and p.sale_line_id.order_id.is_repair)
        for job in jobs:
            for trim in job.workorder_ids.filtered(
                    lambda w: w.workcenter_id == trimming and w.state not in FINISHED):
                chain = job.workorder_ids.filtered(lambda w: (w.arch or '') == (trim.arch or ''))
                if chain.filtered(lambda w: w.workcenter_id in (tooth | repair)):
                    continue
                made |= Loader._floor_insert_step_before(trim, tooth, self.env['mrp.routing.workcenter'])
                made |= Loader._floor_insert_step_before(trim, repair, self.env['mrp.routing.workcenter'])
        return made

    def _lab_drop_repair_steps(self):
        """The repair steps nobody has started, off the jobs of an order that is no
        longer a repair."""
        tooth, repair, _trimming = self._lab_repair_benches()
        if not (tooth and repair):
            return
        steps = self.filtered(
            lambda p: p.state not in FINISHED and not p.sale_line_id.order_id.is_repair
        ).workorder_ids.filtered(
            lambda w: w.workcenter_id in (tooth | repair)
            and w.state not in ('done', 'cancel', 'progress'))
        if steps:
            steps.unlink()
