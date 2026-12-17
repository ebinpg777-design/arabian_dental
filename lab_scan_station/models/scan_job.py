# -*- coding: utf-8 -*-
"""A scan register read off its order's job (where the scan is the order).

Nothing here is typed by anybody: the register's printing status and what its form says
about the job are worked out from the work orders and the machine runs, at the moments
the floor itself records them - a job taken at a bench, handed on, loaded on a machine,
taken off.
"""
from collections import defaultdict

from odoo import _, api, fields, models

# The register statuses this module moves between; never out of Draft, Ordered or Cancelled.
TRACKED = ('confirmed', 'printing', 'in_progress', 'printed')
CLOSED = ('done', 'cancel')


class Scan(models.Model):
    _inherit = 'lab.scan'

    job_count = fields.Integer('Jobs', compute='_compute_job')
    job_where = fields.Char('Now At', compute='_compute_job',
                            help="The bench the job stands at, and who has it.")
    job_machine = fields.Char('On Machine', compute='_compute_job',
                              help="The machine run the job's printing step is loaded on.")
    job_expected_end = fields.Datetime('Expected Off', compute='_compute_job')
    job_progress = fields.Integer('Steps Done (%)', compute='_compute_job')

    # ------------------------------------------------------------------ reading the job
    def _job_productions(self):
        orders = self.sudo().sale_order_id
        if not orders:
            return self.env['mrp.production'].sudo()
        return self.env['mrp.production'].sudo().search(
            [('sale_id', 'in', orders.ids), ('state', '!=', 'cancel')])

    def _job_track(self):
        """{register id: what its jobs are doing}, read in a handful of queries whatever
        the number of registers."""
        out = {scan.id: {'jobs': 0, 'where': '', 'machine': '', 'expected_end': False, 'progress': 0,
                         'printing': 'none', 'step': '', 'technician': ''} for scan in self}
        productions = self._job_productions()
        if not productions:
            return out
        by_order = defaultdict(lambda: self.env['mrp.production'].sudo())
        for mo in productions:
            by_order[mo.sale_id.id] |= mo
        lines = self.env['lab.machine.run.line'].sudo().search(
            [('production_id', 'in', productions.ids), ('result', '=', 'pending'),
             ('run_state', 'in', ('draft', 'running'))])
        run_of = {line.workorder_id.id: line.run_id for line in lines}
        for scan in self:
            mos = by_order.get(scan.sudo().sale_order_id.id)
            if not mos:
                continue
            steps = mos.workorder_ids.filtered(lambda w: w.state != 'cancel')
            done = steps.filtered(lambda w: w.state == 'done')
            printing = steps.filtered(lambda w: w.workcenter_id.run_mode == 'printer')
            open_print = printing - done
            here = self.env['mrp.workorder'].sudo()
            for mo in mos:
                todo = (mo.workorder_ids & (steps - done)).sorted(lambda w: (w.sequence, w.id))
                here |= todo.filtered(lambda w: w.state == 'progress' or w.accepted_at)[:1] or todo[:1]
            first = here[:1]
            crew = first.bench_user_id | first.bench_helper_ids if first else self.env['res.users']
            run = next((run_of[w.id] for w in open_print if w.id in run_of), False)
            if printing and not open_print:
                stage = 'printed'
            elif open_print and (run and run.state == 'running' or any(w.accepted_at for w in open_print)):
                stage = 'in_progress'
            elif open_print & here:
                stage = 'printing'       # it has reached the Printing bench
            else:
                stage = 'before' if printing else 'none'
            where = ''
            if first:
                where = ' · '.join(filter(None, [first.workcenter_id.display_name, ', '.join(crew.mapped('name'))]))
                if len(here) > 1:
                    where += _(' (+%s more)', len(here) - 1)
            elif steps:
                where = _('Finished in the lab')
            out[scan.id] = {
                'jobs': len(mos),
                'where': where,
                'step': first.name or '',
                'technician': ', '.join(crew.mapped('name')),
                'machine': ('%s · %s' % ((run.machine_label or '').split(' · ')[0], run.name)) if run else '',
                'expected_end': run.expected_end if run and run.state == 'running' else False,
                'progress': int(round(100.0 * len(done) / len(steps))) if steps else 0,
                'printing': stage,
            }
        return out

    @api.depends('sale_order_id')
    def _compute_job(self):
        track = self._job_track()
        for scan in self:
            t = track[scan.id]
            scan.job_count = t['jobs']
            scan.job_where = t['where']
            scan.job_machine = t['machine']
            scan.job_expected_end = t['expected_end']
            scan.job_progress = t['progress']

    # ------------------------------------------------------------------ the status follows the job
    def _sync_job_state(self):
        scans = self.sudo().filtered(
            lambda s: s.sale_order_id and s.state in TRACKED and s.company_id.lab_scan_mode == 'job')
        if not scans:
            return
        track = scans._job_track()
        now = fields.Datetime.now()
        for scan in scans:
            stage = track[scan.id]['printing']
            target = {'printed': 'printed', 'in_progress': 'in_progress', 'printing': 'printing',
                      'before': 'confirmed'}.get(stage)
            if not target or target == scan.state:
                continue
            vals = {'state': target}
            if target == 'printing' and not scan.date_print_start:
                vals['date_print_start'] = now
            if target == 'in_progress':
                vals.update(date_in_progress=scan.date_in_progress or now,
                            date_print_start=scan.date_print_start or now)
            if target == 'printed':
                vals.update(date_printed=now, date_in_progress=scan.date_in_progress or now,
                            date_print_start=scan.date_print_start or now)
            scan._move(vals)

    def action_view_jobs(self):
        self.ensure_one()
        jobs = self._job_productions()
        action = {'type': 'ir.actions.act_window', 'name': _('Jobs — %s', self.name),
                  'res_model': 'mrp.production', 'domain': [('id', 'in', jobs.ids)],
                  'view_mode': 'list,form'}
        if len(jobs) == 1:
            action.update(view_mode='form', res_id=jobs.id)
        return action


class MrpWorkorder(models.Model):
    _inherit = 'mrp.workorder'

    def _lab_scans(self):
        """The registers whose order these steps belong to - none, for almost every job,
        found without a search: the order already knows its register."""
        orders = self.sudo().production_id.sale_id
        return orders.scan_id.filtered('sale_order_id') if orders else self.env['lab.scan'].sudo()

    def action_station_accept(self):
        res = super().action_station_accept()
        self._lab_scans()._sync_job_state()
        return res

    def action_station_handover(self):
        scans = self._lab_scans()
        res = super().action_station_handover()
        scans._sync_job_state()
        return res

    def action_station_undo_scan(self):
        scans = self._lab_scans()
        res = super().action_station_undo_scan()
        scans._sync_job_state()
        return res

    def button_finish(self):
        scans = self._lab_scans()
        res = super().button_finish()
        scans._sync_job_state()
        return res


class LabMachineRun(models.Model):
    _inherit = 'lab.machine.run'

    def _lab_scans(self):
        return self.sudo().line_ids.workorder_id._lab_scans()

    def _start(self, steps, users, minutes=0, note=False):
        res = super()._start(steps, users, minutes=minutes, note=note)
        self._lab_scans()._sync_job_state()
        return res

    def _finish(self, failed=None):
        scans = self._lab_scans()
        res = super()._finish(failed=failed)
        scans._sync_job_state()
        return res

    def _cancel(self):
        scans = self._lab_scans()
        res = super()._cancel()
        scans._sync_job_state()
        return res


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_confirm(self):
        res = super().action_confirm()
        # jobs exist from now on: a register confirmed with its order stands where they do
        self.sudo().scan_id.filtered('sale_order_id')._sync_job_state()
        return res
