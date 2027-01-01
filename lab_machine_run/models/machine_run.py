# -*- coding: utf-8 -*-
"""A run: many jobs on one machine, started and taken off together.

(client, 2026-12-16: "Sintering and Printing process in work stations are entirely
different from others. They print multiple works together. We need to link the
scan module and print order to this work station process. Sintering also similar")

Starting a run does for every job on it what a scan does for one: the bench
takes it on, under the names of the people running the machine. Taking the run
off hands every job on to its next bench. A piece that failed is not handed on:
it goes back to waiting at the bench, to go on the next run.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [('draft', 'Loading'), ('running', 'Running'), ('done', 'Taken Off'),
          ('cancel', 'Cancelled')]
RESULTS = [('pending', 'On the machine'), ('ok', 'Good'), ('failed', 'Failed')]
CLOSED = ('done', 'cancel')


class LabMachineRun(models.Model):
    _name = 'lab.machine.run'
    _description = 'Machine Run'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Run', default='New', readonly=True, copy=False, index=True)
    state = fields.Selection(STATES, default='draft', required=True, tracking=True, index=True)
    workcenter_id = fields.Many2one('mrp.workcenter', 'Bench', required=True, index=True,
                                    ondelete='restrict')
    printer_id = fields.Many2one('lab.scan.printer', '3D Printer', index=True, ondelete='restrict')
    machine_id = fields.Many2one('lab.machine', 'Machine', index=True, ondelete='restrict')
    machine_label = fields.Char('On', compute='_compute_machine_label', store=True)
    line_ids = fields.One2many('lab.machine.run.line', 'run_id', string='Jobs')
    job_count = fields.Integer('Jobs', compute='_compute_counts', store=True)
    unit_count = fields.Float('Units', compute='_compute_counts', store=True)
    failed_count = fields.Integer('Failed', compute='_compute_counts', store=True)
    user_ids = fields.Many2many('res.users', 'lab_machine_run_user_rel', 'run_id', 'user_id',
                                string='Run By')
    minutes = fields.Integer('Expected (minutes)')
    started_at = fields.Datetime(readonly=True, copy=False)
    started_by_id = fields.Many2one('res.users', 'Started By', readonly=True, copy=False)
    expected_end = fields.Datetime(compute='_compute_expected_end', store=True)
    finished_at = fields.Datetime('Taken Off At', readonly=True, copy=False)
    finished_by_id = fields.Many2one('res.users', 'Taken Off By', readonly=True, copy=False)
    duration_minutes = fields.Integer('Ran (minutes)', compute='_compute_duration', store=True)
    note = fields.Char('Program / Note')

    # one thing on a machine at a time - against two people starting at once
    _one_run_per_printer = models.UniqueIndex("(printer_id) WHERE state = 'running'",
                                              "That 3D printer already has a run on it.")
    _one_run_per_machine = models.UniqueIndex("(machine_id) WHERE state = 'running'",
                                              "That machine already has a run on it.")

    @api.depends('printer_id.code', 'printer_id.name', 'machine_id.code', 'machine_id.name')
    def _compute_machine_label(self):
        for run in self:
            machine = run.printer_id or run.machine_id
            run.machine_label = machine.display_name if machine else False

    @api.depends('line_ids.result', 'line_ids.qty')
    def _compute_counts(self):
        for run in self:
            run.job_count = len(run.line_ids)
            run.unit_count = sum(run.line_ids.mapped('qty'))
            run.failed_count = len(run.line_ids.filtered(lambda l: l.result == 'failed'))

    @api.depends('started_at', 'minutes')
    def _compute_expected_end(self):
        for run in self:
            run.expected_end = run.started_at + timedelta(minutes=run.minutes) \
                if run.started_at and run.minutes else False

    @api.depends('started_at', 'finished_at')
    def _compute_duration(self):
        for run in self:
            run.duration_minutes = int((run.finished_at - run.started_at).total_seconds() // 60) \
                if run.started_at and run.finished_at else 0

    # ------------------------------------------------------------------ helpers
    def _kind_label(self):
        self.ensure_one()
        if self.printer_id:
            return _("Print order")
        if self.machine_id.kind in ('sinter_zr', 'sinter_metal'):
            return _("Sintering order")
        return _("Run")

    def _ensure_machine_free(self):
        """Nothing else on the machine: no other bench run, and on a 3D printer no
        scan plate either."""
        self.ensure_one()
        machine = self.printer_id or self.machine_id
        on_it = self.sudo().search([
            ('id', '!=', self.id), ('state', '=', 'running'),
            ('printer_id', '=', self.printer_id.id) if self.printer_id
            else ('machine_id', '=', self.machine_id.id)])
        on_it._release_finished()
        other = on_it.filtered(lambda r: r.state == 'running')[:1]
        if other:
            raise UserError(_("%(machine)s already has %(run)s on it (%(n)s job(s)). Take that off "
                              "first, or pick another machine.", machine=machine.display_name,
                              run=other.name, n=len(other.line_ids)))
        if self.printer_id:
            self.printer_id.sudo()._ensure_ready()
            plate = self.printer_id.sudo().running_order_id
            if plate:
                raise UserError(_("%(machine)s is printing %(plate)s from the Scans app. Take that "
                                  "plate off first, or pick another machine.",
                                  machine=machine.display_name, plate=plate.name))

    # ------------------------------------------------------------------ acts
    def _start(self, steps, users, minutes=0, note=False):
        """Onto the machine and going: every step is taken on at the bench under the
        names of the people running it. `steps` are checked by the caller to stand
        at this bench."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_("%s has already started.", self.name))
        if not steps:
            raise UserError(_("Put at least one job on the machine."))
        self._ensure_machine_free()
        busy = self.env['lab.machine.run.line'].sudo().search(
            [('workorder_id', 'in', steps.ids), ('result', '=', 'pending'),
             ('run_id.state', '=', 'running')], limit=1)
        if busy:
            raise UserError(_("%(job)s is already on %(run)s.", job=busy.production_id.name,
                              run=busy.run_id.name))
        now = fields.Datetime.now()
        run = self.sudo()
        run.line_ids.unlink()
        run.write({
            'state': 'running', 'started_at': now, 'started_by_id': self.env.uid,
            'minutes': max(0, int(minutes or 0)), 'note': note or False,
            'user_ids': [fields.Command.set(users.ids)],
            'line_ids': [fields.Command.create({'workorder_id': s.id}) for s in steps],
        })
        # as the person at the bench: the same checks a scan makes
        steps.with_context(lab_run_sync=True).action_station_accept()
        if users:
            # naming the people is the lead's act on a single job; a run names the
            # people running the machine, whoever starts it
            steps.sudo().with_context(lab_run_sync=True).action_assign_bench_team(users.ids)
        machine = run.machine_label
        run.message_post(body=_("%(kind)s started on %(machine)s by %(who)s: %(n)s job(s).",
                                kind=run._kind_label(), machine=machine, who=self.env.user.name,
                                n=len(steps)))
        for job in steps.production_id.sudo():
            job.message_post(body=_("On %(machine)s with %(run)s (%(n)s job(s) together).",
                                    machine=machine, run=run.name, n=len(steps)))
        return True

    def _finish(self, failed=None):
        """Off the machine. `failed` is {step id: what went wrong}: those pieces go
        back to waiting at the bench; every other job is handed on."""
        self.ensure_one()
        if self.state != 'running':
            raise UserError(_("%s is not running.", self.name))
        failed = {int(k): (v or '').strip() for k, v in (failed or {}).items()}
        run = self.sudo()
        pending = run.line_ids.filtered(lambda l: l.result == 'pending')
        bad = pending.filtered(lambda l: l.workorder_id.id in failed)
        good = pending - bad
        for line in bad:
            step = line.workorder_id.with_env(self.env)
            why = failed[step.id] or _("failed")
            line.write({'result': 'failed', 'failure_note': why})
            if step.state not in CLOSED and step.accepted_at:
                step.with_context(lab_run_sync=True).action_station_undo_scan()
            step.production_id.sudo().message_post(body=_(
                "Failed on %(machine)s (%(run)s): %(why)s. Back at %(bench)s to run again.",
                machine=run.machine_label, run=run.name, why=why,
                bench=run.workcenter_id.display_name))
        steps = good.workorder_id.with_env(self.env).filtered(lambda s: s.state not in CLOSED)
        if steps:
            steps.with_context(lab_run_sync=True).action_station_handover()
        good.write({'result': 'ok'})
        run.write({'state': 'done', 'finished_at': fields.Datetime.now(),
                   'finished_by_id': self.env.uid})
        run.message_post(body=_("Taken off by %(who)s: %(ok)s handed on, %(bad)s failed.",
                                who=self.env.user.name, ok=len(good), bad=len(bad)))
        return len(good), len(bad)

    def _cancel(self):
        """Nothing was made: every job goes back to waiting at the bench."""
        self.ensure_one()
        if self.state in CLOSED:
            raise UserError(_("%s is already closed.", self.name))
        run = self.sudo()
        for line in run.line_ids.filtered(lambda l: l.result == 'pending'):
            step = line.workorder_id.with_env(self.env)
            if run.state == 'running' and step.state not in CLOSED and step.accepted_at:
                step.with_context(lab_run_sync=True).action_station_undo_scan()
        run.write({'state': 'cancel', 'finished_at': fields.Datetime.now(),
                   'finished_by_id': self.env.uid})
        run.message_post(body=_("Cancelled by %s: the jobs are back at the bench.",
                                self.env.user.name))
        return True

    def _release_finished(self):
        """A job finished or cancelled away from the machine is no longer on it.

        The run is told when a job is handed on or taken back at the bench. A job
        can also be closed from its order - finished with a delivery, closed once
        it is billed, cancelled with its order - and the run then held its machine
        for work nobody could take off (client, 2027-01-01: "unble to make it
        free"). A finished job counts as good, a cancelled one leaves the run, and
        a run with nothing left on it is over."""
        for run in self.sudo().filtered(lambda r: r.state == 'running'):
            gone = run.line_ids.filtered(
                lambda l: l.result == 'pending' and l.workorder_id.state in CLOSED)
            if not gone:
                continue
            made = gone.filtered(lambda l: l.workorder_id.state == 'done')
            made.write({'result': 'ok'})
            (gone - made).unlink()
            run.message_post(body=_(
                "%(n)s job(s) were finished or cancelled away from the machine: no longer on "
                "this run.", n=len(gone)))
            run._close_if_empty()

    def _close_if_empty(self):
        """A run whose every job was handed on or taken back one by one is over."""
        for run in self.sudo().filtered(lambda r: r.state == 'running'):
            if not run.line_ids.filtered(lambda l: l.result == 'pending'):
                run.write({'state': 'done' if run.line_ids else 'cancel',
                           'finished_at': fields.Datetime.now(), 'finished_by_id': self.env.uid})


class LabMachineRunLine(models.Model):
    _name = 'lab.machine.run.line'
    _description = 'Job on a Machine Run'
    _order = 'id'

    run_id = fields.Many2one('lab.machine.run', required=True, index=True, ondelete='cascade')
    workorder_id = fields.Many2one('mrp.workorder', 'Step', required=True, index=True,
                                   ondelete='cascade')
    production_id = fields.Many2one(related='workorder_id.production_id', store=True, index=True)
    sale_id = fields.Many2one(related='workorder_id.production_id.sale_id', string='Order')
    product_id = fields.Many2one(related='workorder_id.production_id.product_id')
    qty = fields.Float(related='workorder_id.qty_production', store=True, string='Units')
    result = fields.Selection(RESULTS, default='pending', required=True, index=True)
    failure_note = fields.Char('What Went Wrong')
    run_state = fields.Selection(related='run_id.state', store=True)

    _one_open_run_per_step = models.UniqueIndex(
        "(workorder_id) WHERE result = 'pending' AND run_state = 'running'",
        "That job is already on a machine.")


class MrpWorkorder(models.Model):
    _inherit = 'mrp.workorder'

    def _lab_run_lines(self):
        return self.env['lab.machine.run.line'].sudo().search(
            [('workorder_id', 'in', self.ids), ('result', '=', 'pending'),
             ('run_state', '=', 'running')])

    def write(self, vals):
        res = super().write(vals)
        # every road to finished or cancelled ends in this write; the run's own
        # take-off keeps its lines itself (lab_run_sync)
        if vals.get('state') in CLOSED and not self.env.context.get('lab_run_sync'):
            lines = self._lab_run_lines()
            if lines:
                lines.run_id._release_finished()
        return res

    def unlink(self):
        # its line goes with it: a run left with nothing on it must not keep the machine
        runs = self._lab_run_lines().run_id
        res = super().unlink()
        runs._close_if_empty()
        return res

    def action_station_handover(self):
        # a job on a run handed on by itself (its card, a scan) has come off the
        # machine good: the run knows, and ends when its last job has gone
        lines = self._lab_run_lines() if not self.env.context.get('lab_run_sync') \
            else self.env['lab.machine.run.line']
        res = super().action_station_handover()
        if lines:
            lines.write({'result': 'ok'})
            lines.run_id._close_if_empty()
        return res

    def action_station_undo_scan(self):
        lines = self._lab_run_lines() if not self.env.context.get('lab_run_sync') \
            else self.env['lab.machine.run.line']
        res = super().action_station_undo_scan()
        if lines:
            # taken back by hand: it is no longer on the machine
            gone = lines.filtered(lambda l: not l.workorder_id.accepted_at)
            runs = gone.run_id
            gone.unlink()
            runs._close_if_empty()
        return res
