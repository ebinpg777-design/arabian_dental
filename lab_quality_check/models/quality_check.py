# -*- coding: utf-8 -*-
"""A quality check, written down.

The lab's routes end in a Final Check step that nobody scanned: the work was
looked at, on the way to the packing table, and nothing said by whom or when - so
a doctor's complaint a week later had no name to go back to. A check is therefore
a record of its own: one per look, kept even when the work is sent back and
checked again, so the history of a difficult case can be read off the job.
(client, 2026-12-30)
"""
from odoo import api, fields, models

RESULTS = [('passed', 'Checked'), ('failed', 'Sent Back')]


class LabQualityReason(models.Model):
    _name = 'lab.quality.reason'
    _description = 'Reason a Work Is Sent Back'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class LabQualityCheck(models.Model):
    _name = 'lab.quality.check'
    _description = 'Quality Check'
    _order = 'checked_at desc, id desc'

    production_id = fields.Many2one(
        'mrp.production', string='Job', required=True, index=True, ondelete='cascade')
    sale_id = fields.Many2one(
        'sale.order', string='Order', related='production_id.sale_id', store=True, index=True)
    partner_id = fields.Many2one(
        'res.partner', string='Clinic / Doctor', related='production_id.sale_id.partner_id',
        store=True)
    product_id = fields.Many2one(
        'product.product', string='Work', related='production_id.product_id', store=True)
    categ_id = fields.Many2one(
        'product.category', string='Category', related='production_id.product_id.categ_id',
        store=True)
    company_id = fields.Many2one(
        'res.company', related='production_id.company_id', store=True)
    result = fields.Selection(RESULTS, required=True, index=True)
    reason_id = fields.Many2one('lab.quality.reason', string='Reason', ondelete='restrict')
    note = fields.Char()
    user_id = fields.Many2one(
        'res.users', string='Checked By', required=True, index=True,
        default=lambda self: self.env.user)
    checked_at = fields.Datetime(
        string='Checked On', required=True, index=True, default=fields.Datetime.now)
    # Where a work that is not right goes back to. The bench and the person are kept
    # as their own values: a job started again rebuilds its steps, and the record
    # must still say where it was sent.
    back_workcenter_id = fields.Many2one('mrp.workcenter', string='Sent Back To')
    back_user_id = fields.Many2one('res.users', string='Technician')
    # The job's Final Check steps this check finished, so taking the check back can
    # put them on the bench again.
    step_ids = fields.Many2many(
        'mrp.workorder', 'lab_quality_check_step_rel', 'check_id', 'workorder_id',
        string='Final Check Steps Finished')
    state = fields.Selection(
        [('done', 'Recorded'), ('undone', 'Taken Back')], default='done', required=True,
        index=True)
    undone_by_id = fields.Many2one('res.users', string='Taken Back By')
    undone_at = fields.Datetime(string='Taken Back On')

    @api.depends('production_id', 'result')
    def _compute_display_name(self):
        labels = dict(self._fields['result']._description_selection(self.env))
        for rec in self:
            rec.display_name = ' · '.join(
                part for part in (rec.production_id.name, labels.get(rec.result)) if part)
