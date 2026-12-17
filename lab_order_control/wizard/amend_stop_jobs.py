# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class LabAmendStopJobs(models.TransientModel):
    """An amendment took work off an order while the floor still has it: asked once,
    naming each job and how far it is, before the job is stopped.

    The job was stopped without a word, and the technician holding the work met
    "Nothing open matches MO08306" at the next bench. (client, 2026-12-17)
    """
    _name = 'lab.amend.stop.jobs'
    _description = 'Stop Work Taken Off an Order'

    order_id = fields.Many2one('sale.order', required=True, readonly=True)
    job_ids = fields.Many2many('mrp.production', compute='_compute_jobs')
    jobs = fields.Text('Work to Stop', compute='_compute_jobs')
    nothing_left = fields.Boolean(compute='_compute_jobs')

    @api.depends('order_id')
    def _compute_jobs(self):
        for wizard in self:
            order = wizard.order_id
            stop = order._lab_removed_jobs()[1].sudo() if order else self.env['mrp.production'].sudo()
            wizard.job_ids = stop
            wizard.jobs = '\n'.join('%s · %s · %s' % (
                job.name, (job.product_id.name or '').strip(), self._how_far(job)) for job in stop)
            wizard.nothing_left = bool(order) and not order.order_line.filtered(
                lambda l: l.product_id and not l.display_type)

    @api.model
    def _how_far(self, job):
        done = job.workorder_ids.filtered(lambda w: w.state in ('done', 'progress')).sorted(
            lambda w: (w.sequence, w.id))[-1:]
        if not done:
            return _("no bench has scanned it yet; its sheet may be on the floor")
        if done.state == 'progress':
            return _("being worked on at %s", done.workcenter_id.display_name)
        return _("last finished at %s", done.workcenter_id.display_name)

    def action_stop(self):
        self.ensure_one()
        return self.order_id.with_context(lab_ask_stop=False).action_confirm() \
            or {'type': 'ir.actions.act_window_close'}
