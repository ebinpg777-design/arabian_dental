# -*- coding: utf-8 -*-
"""Trials on the Station Board.

A bench of a department that makes trials gets a Trial button on the jobs it
holds; the department's trials out at the clinic sit behind a chip in the
board's header. The final work waiting for a trial is never on a bench's list:
the bench that has it in hand scans it, is asked in one tap what the doctor
said, and the same scan goes on.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

OPEN = ('done', 'cancel')


class TrialWord(UserError):
    """The scanned work waits for the doctor's word on a trial. To a scan it is a
    question (`LabStation.scan`); to every other act that reads a code it is the
    refusal it always was, in the same words."""

    def __init__(self, message, trial):
        super().__init__(message)
        self.trial = trial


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
    def _trial_check_bench(self, workcenter):
        """Whoever is posted at the bench that has the work in hand records the
        doctor's word: "when scanning the real work then ask" (client,
        2027-01-01). It used to be the trial's own department only, and a case
        back at Ceramic could not be touched until CAD had answered for it."""
        role = self.env['mrp.workorder']._bench_role(workcenter)
        if not role:
            raise UserError(_("You are not posted to %s.", workcenter.display_name))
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
        self._trial_check_bench(bench)
        return trial._lab_trial_card(bench)

    @api.model
    def decide_trial(self, trial_id, verdict, resume_id=False, issue_ids=None, feedback=False,
                     via='back', photo=False, workcenter_id=None, person_id=None):
        """The doctor's word, from a bench. Only the verdict is asked for: the
        step the work goes on from follows it unless the bench picks another.

        `rescan`: the work goes on from this very bench, so the scan that asked
        is sent again and the bench takes it. Work sent back for changes or a
        redo is another bench's to take."""
        bench = self._trial_bench(workcenter_id)
        trial = self.env['sale.order'].sudo().browse(int(trial_id)).exists()
        if not trial:
            raise UserError(_("That trial no longer exists."))
        self._trial_check_bench(bench)
        step = self.env['mrp.workorder'].sudo().browse(int(resume_id or 0)).exists() \
            or trial._lab_trial_default_resume(verdict, bench)
        trial._lab_trial_decide(
            verdict, step,
            self.env['lab.trial.check'].sudo().browse([int(c) for c in issue_ids or []]).exists(),
            feedback, via, photo)
        verdict_label = dict(trial._fields['trial_verdict'].selection)[verdict].split(' - ')[0]
        if trial.trial_resume_step:
            message = _("%(trial)s: %(verdict)s. %(job)s goes on from %(step)s.",
                        trial=trial.name, verdict=verdict_label,
                        job=trial.trial_final_job_id.name, step=trial.trial_resume_step)
        else:
            message = _("%(trial)s: %(verdict)s.", trial=trial.name, verdict=verdict_label)
        return {'board': self.get_station(bench.id, person_id), 'message': message,
                'rescan': bool(trial.trial_resume_step and step
                               and step.workcenter_id == bench)}

    @api.model
    def undo_trial(self, trial_id, workcenter_id=None, person_id=None):
        bench = self._trial_bench(workcenter_id)
        trial = self.env['sale.order'].sudo().browse(int(trial_id)).exists()
        if not trial:
            raise UserError(_("That trial no longer exists."))
        self._trial_check_bench(bench)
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
    def scan(self, code, workcenter_id=None, person_id=None, confirmed=False, team=None):
        """A scan of work that waits for a trial is a question, not a refusal:
        what did the doctor say? The board asks it in one tap and sends the same
        scan again, so the bench goes on with the work it has in its hand.
        Nothing is written before the answer."""
        try:
            return super().scan(code, workcenter_id, person_id, confirmed, team)
        except TrialWord as ask:
            bench = self._trial_bench(workcenter_id)
            trial = ask.trial.sudo()
            return {'action': 'trial', 'trial_id': trial.id, 'code': code,
                    'message': str(ask.args[0]), 'card': trial._lab_trial_card(bench),
                    'board': self.get_station(bench.id, person_id)}

    @api.model
    def _trial_word(self, trial, job):
        return TrialWord(_(
            "%(job)s waits for the doctor's word on %(trial)s (%(type)s). Scan it with "
            "Scan, or open Trials, and say what the doctor said.", job=job.name,
            trial=trial.name, type=trial.trial_type_id.name), trial)

    @api.model
    def _workorder_from_code(self, code, workcenter, finished_here=False):
        """Which step a code means, where a trial is involved.

        The trial's job keeps the case's old number and job sheet, and that sheet
        is what comes back with the real work. So the sheet means the trial only
        where the trial still has a step to make at this bench; anywhere else it
        means the case's work: once the doctor has spoken it finds the final
        work's step here, and before that it asks for the word.
        """
        try:
            found = super()._workorder_from_code(code, workcenter, finished_here)
        except UserError:
            if finished_here:
                raise
            trial = self._trial_for_sheet(code)
            if trial and trial._lab_trial_waiting_final():
                raise self._trial_word(trial, trial.trial_final_job_id)
            final = self._trial_final_for_code(code)
            if not final:
                raise
            found = super()._workorder_from_code(final.name, workcenter, finished_here)
        if finished_here:
            return found
        job = found.sudo().production_id
        if job.lab_trial_wait_id:
            raise self._trial_word(job.lab_trial_wait_id, job)
        order = job.sale_id
        if order.trial_of_id and found.workcenter_id != workcenter:
            # the trial's sheet at a bench with nothing of the trial to make
            if order._lab_trial_waiting_final() and not order.trial_verdict \
                    and order.state != 'cancel':
                raise self._trial_word(order, order.trial_final_job_id)
            final = self._trial_final_for_code(code)
            if final:
                try:
                    return super()._workorder_from_code(final.name, workcenter, finished_here)
                except UserError:
                    return found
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
    def _trial_for_sheet(self, code):
        """The undecided trial whose own job the code names."""
        for job in self._trial_jobs_for_code(code):
            trial = job.sale_id
            if trial.trial_of_id and not trial.trial_verdict and trial.state != 'cancel':
                return trial
        return self.env['sale.order'].sudo()

    @api.model
    def _trial_final_for_code(self, code):
        Job = self.env['mrp.production'].sudo()
        jobs = self._trial_jobs_for_code(code)
        for job in jobs.filtered(lambda j: j.sale_id.trial_of_id):
            final = job.sale_id.trial_final_job_id
            if job.sale_id.trial_state == 'decided' and final.state not in OPEN:
                return final
        return Job
