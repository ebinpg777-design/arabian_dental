# -*- coding: utf-8 -*-
from odoo import api, fields, models


class LabImpressionMaterial(models.Model):
    """What a case's impression came in. Several at once: an alginate of one arch and
    a rubber base of the other, or a cast poured beside the impression - so the case,
    the order and the production sheet keep a set of these, not one choice.
    (client, 2026-12-14: "Able to add multiple materials by executives")"""
    _name = 'lab.impression.material'
    _description = 'Impression Material'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    code = fields.Char(help="The key the single-choice Impression Type used, which reports, "
                            "filters and exports may still read.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.model
    def _first_code(self, materials, keys):
        """The single Impression Type a set of materials reads as: the first of them,
        in the list's order, that the field knows."""
        return next((m.code for m in materials.sorted() if m.code in keys), False)

    @api.model
    def _for_code(self, code):
        return self.with_context(active_test=False).search([('code', '=', code)], limit=1) \
            if code else self.browse()
