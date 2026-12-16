# -*- coding: utf-8 -*-
"""Trials on the Station Board.

A bench of a department that makes trials gets a Trial button on the jobs it
holds; the department's trials out at the clinic sit behind a chip in the
board's header; scanning a trial's job sheet when it comes back opens the
doctor's-word panel. The final work waiting for a trial is never offered to a
bench - a scan of it says what it waits for.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

OPEN = ('done', 'cancel')


class LabStation(models.AbstractModel):
    _inherit = 'lab.station'

    # ------------------------------------------------------------------ helpers
    @api.model
    def _trial_types_at(self, workcenter):
        dept = workcenter.sudo().department_id
        if not dept:
            return self.env['lab.trial.type']
        return self.env['lab.trial.type'].sudo().search([('department_id', '=', dept.id)])

    @api.model
    def _trial_bench(self, workcenter_id):
        workcenter = self.env['mrp.workcenter'].browse(int(workcenter_id)) \
            if workcenter_id else self._default_workcenter()
        if not workcenter:
            raise UserError(_("Choose a station first."))
        return workcenter

    @api.model
    def _trial_check_dept(self, trial, workcenter):
        """The department that made the trial decides on it - at one of its benches,
        posted there. A production manager anywhere."""
        role = self.env['mrp.workorder']._bench_role(workcenter)
        if not role:
            raise UserError(_("You are not posted to %s.", workcenter.display_name))
        if role == 'manager':
            return role
        dept = trial.sudo().trial_type_id.department_id
        if dept and workcenter.sudo().department_id != dept:
            raise UserError(_(
                "%(type)s %(trial)s is decided by %(dept)s: scan it at one of its benches.",
                type=trial.trial_type_id.name, trial=trial.name, dept=dept.name))
        return role

    @api.model
    def _trial_open_here(self, workcenter):
        types = self._trial_types_at(workcenter)
        if not types:
            return self.env['sale.order']
        return self.env['sale.order'].sudo().search(
            [('trial_type_id', 'in', types.ids),
             ('trial_state', 'in', ('making', 'ready', 'at_clinic'))],
            order='trial_requested_at')

    # ------------------------------------------------------------------ board
    @api.model
    def get_station(self, workcenter_id=None, person_id=None, done_day=None,
                    query=None, sort=None):
        data = super().get_station(workcenter_id, person_id, done_day, query, sort)
        workcenter = data.get('workcenter')
        if not workcenter:
            data.update(trial_types=[], trials={})
            return data
        bench = self.env['mrp.workcenter'].browse(workcenter['id'])
        types = self._trial_types_at(bench)
        data['trial_types'] = self.env['sale.order']._lab_trial_type_rows(types)
        trials = self._trial_open_here(bench)
        by_state = {s: len(trials.filtered(lambda t, s=s: t.trial_state == s))
                    for s in ('making', 'ready', 'at_clinic')}
        data['trials'] = dict(by_state, total=len(trials),
                              late=len(trials.filtered(lambda t: t.trial_alert == 'late')))
        return data

    @api.model
    def _card(self, wo, ul_labels=None, usual=None):
        card = super()._card(wo, ul_labels, usual)
        production = wo.production_id.sudo()
        order = production.sale_id
        card['trial'] = False
        card['trial_after'] = False
        card['trial_wanted'] = []
        if not production:
            return card
        if order.trial_of_id:
            kind = order.trial_type_id
            card['trial'] = {'id': order.id, 'name': order.name, 'type': kind.name or _('Trial'),
                             'color': kind.color or '#5b6b7f', 'icon': kind.icon or 'fa-flask',
                             'of': order.trial_of_id.name, 'seq': order.trial_seq}
            return card
        decided = order.trial_ids.filtered(
            lambda t: t.trial_final_job_id == production and t.trial_state == 'decided')[-1:]
        if decided:
            card['trial_after'] = {
                'id': decided.id, 'name': decided.name, 'type': decided.trial_type_id.name,
                'color': decided.trial_type_id.color or '#5b6b7f',
                'verdict': decided.trial_verdict,
                'verdict_label': dict(decided._fields['trial_verdict'].selection).get(
                    decided.trial_verdict, ''),
                'feedback': decided.trial_feedback or '',
                'issues': decided.trial_issue_ids.mapped('name'),
            }
        dept = wo.workcenter_id.sudo().department_id
        if order.trial_plan_type_ids and dept:
            made = order.trial_ids.filtered(lambda t: t.trial_state != 'cancelled').trial_type_id
            card['trial_wanted'] = [
                {'id': t.id, 'name': t.name, 'color': t.color or '#5b6b7f'}
                for t in order.trial_plan_type_ids - made if t.department_id == dept]
        card['can_trial'] = bool(
            production.state not in OPEN and not production.lab_trial_wait_id
            and order.state == 'sale' and not order.is_trial
            and self._trial_types_at(wo.workcenter_id))
        return card

    # ------------------------------------------------------------------ send
    @api.model
    def trial_preview(self, workorder_id, workcenter_id=None):
        wo = self.env['mrp.workorder'].browse(int(workorder_id)).exists()
        if not wo:
            raise UserError(_("That job no longer exists."))
        bench = self._trial_bench(workcenter_id or wo.workcenter_id.id)
        wo._check_bench_access(_('send a trial'), bench)
        types = self._trial_types_at(bench)
        if not types:
            raise UserError(_("%s makes no trials.", bench.display_name))
        preview = self.env['sale.order']._lab_trial_preview(wo.production_id, types, wo.arch or '',
                                                             here=wo)
        preview['workorder_id'] = wo.id
        return preview

    @api.model
    def send_trial(self, workorder_id, type_id, out_after_id=None, check_ids=None, note=False,
                   workcenter_id=None, person_id=None):
        wo = self.env['mrp.workorder'].browse(int(workorder_id)).exists()
        if not wo:
            raise UserError(_("That job no longer exists."))
        bench = self._trial_bench(workcenter_id or wo.workcenter_id.id)
        wo._check_bench_access(_('send a trial'), bench)
        kind = self.env['lab.trial.type'].sudo().browse(int(type_id)).exists()
        if kind not in self._trial_types_at(bench):
            raise UserError(_("%s does not make that trial.", bench.display_name))
        Step = self.env['mrp.workorder'].sudo()
        trial = self.env['sale.order']._lab_trial_send(
            wo.production_id, kind, Step.browse(int(out_after_id)).exists() if out_after_id else None,
            self.env['lab.trial.check'].sudo().browse([int(c) for c in check_ids or []]).exists(),
            note, bench)
        return {
            'board': self.get_station(bench.id, person_id),
            'trial_id': trial.id,
            'message': _("%(trial)s: %(job)s is the %(type)s now - carry on with its job sheet. "
                         "%(order)s waits for the doctor's word.", trial=trial.name,
                         job=trial.trial_job_id.name, type=kind.name.lower(),
                         order=trial.trial_of_id.name),
        }

    # ------------------------------------------------------------------ decide
    @api.model
    def trial_card(self, trial_id, workcenter_id=None):
        bench = self._trial_bench(workcenter_id)
        trial = self.env['sale.order'].sudo().browse(int(trial_id)).exists()
        if not trial or not trial.trial_of_id:
            raise UserError(_("That trial no longer exists."))
        if not self.env['mrp.workorder']._bench_role(bench):
            raise UserError(_("You are not posted to %s.", bench.display_name))
        card = trial._lab_trial_card()
        try:
            self._trial_check_dept(trial, bench)
        except UserError as error:
            card['refusal'] = card['refusal'] or str(error.args[0])
        return card

    @api.model
    def decide_trial(self, trial_id, verdict, resume_id, issue_ids=None, feedback=False,
                     via='back', photo=False, workcenter_id=None, person_id=None):
        bench = self._trial_bench(workcenter_id)
        trial = self.env['sale.order'].sudo().browse(int(trial_id)).exists()
        if not trial:
            raise UserError(_("That trial no longer exists."))
        self._trial_check_dept(trial, bench)
        trial._lab_trial_decide(
            verdict, self.env['mrp.workorder'].sudo().browse(int(resume_id or 0)).exists(),
            self.env['lab.trial.check'].sudo().browse([int(c) for c in issue_ids or []]).exists(),
            feedback, via, photo)
        return {
            'board': self.get_station(bench.id, person_id),
            'message': _("%(trial)s decided: %(job)s goes on from %(step)s.",
                         trial=trial.name, job=trial.trial_final_job_id.name,
                         step=trial.trial_resume_step),
        }

    @api.model
    def undo_trial(self, trial_id, workcenter_id=None, person_id=None):
        bench = self._trial_bench(workcenter_id)
        trial = self.env['sale.order'].sudo().browse(int(trial_id)).exists()
        if not trial:
            raise UserError(_("That trial no longer exists."))
        self._trial_check_dept(trial, bench)
        trial._lab_trial_undo()
        return {'board': self.get_station(bench.id, person_id),
                'message': _("%(trial)s undone: %(job)s is the case's job again.",
                             trial=trial.name, job=trial.trial_job_id.name)}

    @api.model
    def trials_here(self, workcenter_id=None):
        """The department's trials not yet decided, oldest first, and the ones it
        decided this week: the header chip's list."""
        bench = self._trial_bench(workcenter_id)
        if not self.env['mrp.workorder']._bench_role(bench):
            raise UserError(_("You are not posted to %s.", bench.display_name))
        types = self._trial_types_at(bench)
        Order = self.env['sale.order'].sudo()
        week = fields.Datetime.now() - timedelta(days=7)
        open_ = self._trial_open_here(bench)
        decided = Order.search([('trial_type_id', 'in', types.ids), ('trial_state', '=', 'decided'),
                                ('trial_decided_at', '>=', week)],
                               order='trial_decided_at desc', limit=30)
        labels = dict(Order._fields['trial_state'].selection)
        verdicts = dict(Order._fields['trial_verdict'].selection)

        def row(t):
            job = t.trial_final_job_id or t.trial_job_id
            return {'id': t.id, 'name': t.name, 'seq': t.trial_seq,
                    'type': t.trial_type_id.name, 'color': t.trial_type_id.color or '#5b6b7f',
                    'icon': t.trial_type_id.icon or 'fa-flask',
                    'state': t.trial_state, 'state_label': labels.get(t.trial_state, ''),
                    'days': t.trial_stage_days, 'alert': t.trial_alert or 'ok',
                    'order': t.trial_of_id.name, 'patient': t.trial_of_id.patient or '',
                    'clinic': t.partner_id.display_name or '',
                    'product': (job.product_id.name or '').strip(),
                    'trial_job': t.trial_job_id.name or '',
                    'verdict_label': verdicts.get(t.trial_verdict, ''),
                    'feedback': t.trial_feedback or ''}
        return {'open': [row(t) for t in open_], 'decided': [row(t) for t in decided],
                'types': Order._lab_trial_type_rows(types)}

    # ------------------------------------------------------------------ scans
    @api.model
    def _trial_from_code(self, code):
        """The trial a scanned code is waiting on: the trial job's own number once
        it has gone out, or any number of a case whose final work waits for it."""
        code = (code or '').strip()
        if not code:
            return self.env['sale.order']
        jobs = self._trial_jobs_for_code(code)
        for job in jobs:
            trial = job.sale_id if job.sale_id.trial_of_id else self.env['sale.order']
            if trial and trial.trial_state in ('ready', 'at_clinic'):
                return trial
            if job.lab_trial_wait_id and job.state not in OPEN:
                return job.lab_trial_wait_id
        # the order's number: only when every open job of it is waiting - a
        # two-job case still scans its other job by the order's number
        orders = self.env['sale.order'].sudo().search(
            [('name', 'in', list({code, code.upper()}))], limit=5)
        open_jobs = orders.mrp_production_ids.filtered(lambda m: m.state not in OPEN)
        if open_jobs and all(open_jobs.mapped('lab_trial_wait_id')):
            return open_jobs[:1].lab_trial_wait_id
        return self.env['sale.order']

    @api.model
    def scan(self, code, workcenter_id=None, person_id=None, confirmed=False, team=None):
        trial = self._trial_from_code(code)
        if trial:
            bench = self._trial_bench(workcenter_id)
            if trial.trial_state == 'making':
                raise UserError(_(
                    "%(order)s's work waits for %(trial)s, which is still being made "
                    "(%(job)s). Scan the trial's own job sheet.", order=trial.trial_of_id.name,
                    trial=trial.name, job=trial.trial_job_id.name))
            return {'action': 'trial', 'trial_id': trial.id,
                    'message': _("%(trial)s (%(type)s) is waiting for the doctor's word.",
                                 trial=trial.name, type=trial.trial_type_id.name),
                    'board': self.get_station(bench.id, person_id)}
        return super().scan(code, workcenter_id, person_id, confirmed, team)

    @api.model
    def _workorder_from_code(self, code, workcenter, finished_here=False):
        """The trial job's sheet goes on working once the trial is decided - it
        finds the case's final work. The final work waiting for a trial is never
        handed to a bench act."""
        try:
            found = super()._workorder_from_code(code, workcenter, finished_here)
        except UserError:
            if finished_here:
                raise
            final = self._trial_final_for_code(code)
            if not final:
                raise
            found = super()._workorder_from_code(final.name, workcenter, finished_here)
        job = found.sudo().production_id
        if job.lab_trial_wait_id and not finished_here:
            raise UserError(_(
                "%(job)s waits for the doctor's word on %(trial)s (%(type)s). The department "
                "records it first - scan the trial's job sheet, or open Trials.",
                job=job.name, trial=job.lab_trial_wait_id.name,
                type=job.lab_trial_wait_id.trial_type_id.name))
        return found

    @api.model
    def _trial_jobs_for_code(self, code):
        """The jobs a code names - exactly, as printed or typed in capitals or not.
        Asked on every scan, so only indexed, exact look-ups."""
        code = (code or '').strip()
        if not code:
            return self.env['mrp.production']
        names = list({code, code.upper()})
        jobs = self.env['mrp.production'].sudo().search([('name', 'in', names)], limit=5)
        if not jobs:
            jobs = self.env['mrp.workorder'].sudo().search(
                [('barcode', 'in', names)], limit=1).production_id
        return jobs

    @api.model
    def _trial_final_for_code(self, code):
        Job = self.env['mrp.production'].sudo()
        jobs = self._trial_jobs_for_code(code)
        for job in jobs.filtered(lambda j: j.sale_id.trial_of_id):
            final = job.sale_id.trial_final_job_id
            if job.sale_id.trial_state == 'decided' and final.state not in OPEN:
                return final
        return Job
