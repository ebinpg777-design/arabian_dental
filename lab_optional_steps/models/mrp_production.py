# -*- coding: utf-8 -*-
from odoo import Command, models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    def _link_workorders_and_moves(self):
        """Core links every step to the one before it, by number, whenever a step is
        added - a skipped step included, and core counts a cancelled step as
        finished. So the step after a skipped one would be ready while the step
        before it is still open. After core has linked the job, a step that waited
        for a skipped one waits for whatever the skipped one waited for."""
        res = super()._link_workorders_and_moves()
        self._lab_link_past_skipped()
        return res

    def _lab_link_past_skipped(self):
        for production in self:
            steps = production.workorder_ids
            skipped = steps.filtered(lambda w: w.lab_skipped and w.state == 'cancel')
            if not skipped:
                continue

            def through(blockers, seen=()):
                out = steps.browse()
                for blocker in blockers:
                    if blocker in skipped:
                        if blocker.id not in seen:
                            out |= through(blocker.blocked_by_workorder_ids,
                                           seen + (blocker.id,))
                    else:
                        out |= blocker
                return out

            for step in steps - skipped:
                if step.blocked_by_workorder_ids & skipped:
                    step.blocked_by_workorder_ids = [
                        Command.set(through(step.blocked_by_workorder_ids).ids)]

    def lab_redo(self, reason, note=False):
        redo = super().lab_redo(reason, note)
        # The skipped steps came back in the reset: link the job again, so each
        # waits for the step before it.
        self._link_workorders_and_moves()
        return redo
