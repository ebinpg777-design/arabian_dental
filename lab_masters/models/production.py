# -*- coding: utf-8 -*-
"""Where a job is filed, now that acrylic and orthodontic work starts on CAD/CAM."""
from odoo import models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    def _derive_department(self):
        """A denture or a retainer is scanned, designed and printed first (client,
        2026-12-18), but it is still Acrylic's or Orthodontic's job: filed under
        the first bench after the CAD/CAM steps, as it was before they came."""
        department = super()._derive_department()
        cadcam = self.env.ref('lab_masters.dept_cadcam', raise_if_not_found=False)
        loader = self.env['lab.masters.loader']
        if not cadcam or department != cadcam or not self.product_id \
                or not loader._floor_is_digital(self.product_id.product_tmpl_id):
            return department
        order = lambda s: (s.sequence, s.id)  # noqa: E731
        steps = self.workorder_ids.sorted(order) or self.bom_id.operation_ids.sorted(order)
        own = steps.workcenter_id.department_id - cadcam
        return own[:1] or department
