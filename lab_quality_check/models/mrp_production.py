# -*- coding: utf-8 -*-
from odoo import fields, models

from .quality_check import RESULTS


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    # Where the job stands with the quality check: written by the Quality Check
    # screen from the job's latest check, never typed.
    quality_state = fields.Selection(
        RESULTS, string='Quality Check', readonly=True, copy=False, index='btree_not_null')
    quality_user_id = fields.Many2one(
        'res.users', string='Checked By', readonly=True, copy=False)
    quality_date = fields.Datetime(
        string='Checked On', readonly=True, copy=False, index='btree_not_null')
    quality_note = fields.Char(string='Quality Note', readonly=True, copy=False)
    quality_check_id = fields.Many2one(
        'lab.quality.check', string='Latest Quality Check', readonly=True, copy=False)
    quality_check_ids = fields.One2many(
        'lab.quality.check', 'production_id', string='Quality Checks', readonly=True)

    def _lab_sheet(self):
        """ "Final Checked by" at the foot of the production report.

        The sheet reads it off the Final Check step. A work checked while an
        earlier step was never scanned has no name on that step, so the check
        itself answers.
        """
        data = super()._lab_sheet()
        checked = data.get('checked') or {}
        if self.quality_state == 'passed' and self.quality_user_id and not checked.get('technician'):
            when = self.quality_date and self.env['lab.station']._lab_time(self.quality_date)
            data['checked'] = dict(
                checked,
                label=checked.get('label') or 'Final Check',
                technician=self.quality_user_id.name,
                date=when.strftime('%d-%m-%Y') if when else '',
                time=when.strftime('%H:%M') if when else '',
                remarks=checked.get('remarks') or '',
                done=True)
        return data
