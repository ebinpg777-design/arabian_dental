# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import UserError

from .mrp_workorder import CLOSED, OptionalStepsQuestion


class LabStation(models.AbstractModel):
    """"What does this job need next?" on the Station Board (client, 2026-12-19:
    "The Operations Printing, Model Creation and Milling are optional. So the
    technician can specify the operation after finishing the operation after
    designing and after these operation also ... provide a proper solution that
    it never miss a operation").

    Every way the board hands a job on - the card's button, the "who did it"
    answers, a scan - is asked here with `lab_ask_optional`. Where optional steps
    come next the hand-on stops before anything moves and comes back as a
    question, after "who did it" and "who finished it" have been answered; the
    answer (choose_optional_and_handover) closes the steps left out and hands the
    job on to the first one kept, or to the step after them all."""
    _inherit = 'lab.station'

    # ------------------------------------------------------------ asking
    @api.model
    def _ask_optional(self, wo, person_id=None):
        this = wo.sudo()
        run = this._lab_optional_after()
        then = this._lab_after_optional(run)
        steps = []
        for step in run:
            bench = step.workcenter_id
            printer = 'run_mode' in bench._fields and bench.run_mode == 'printer'
            steps.append({
                'id': step.id,
                'name': bench.name,
                'code': bench.code or '',
                'department': bench.department_id.name if 'department_id' in bench._fields
                              and bench.department_id else '',
                'icon': 'fa-print' if printer else 'fa-cogs',
                'hint': _("on the 3D printers") if printer else '',
                'needed': not step.lab_skipped,
                'skipped_by': step.lab_skipped_by_id.name or '',
            })
        return {
            'action': 'needs_optional',
            'message': _("Which of these does %s need next?", self._job_label(wo)),
            'job': self._card(wo, self._ul_labels()),
            'step': wo.workcenter_id.display_name,
            'steps': steps,
            'then': then.workcenter_id.display_name or '',
            'board': self.get_station(wo.workcenter_id.id, person_id),
        }

    @api.model
    def _wants_optional(self, wo):
        """A job on the bench, named, about to be handed on, with optional steps next."""
        return wo.state not in CLOSED and bool(wo.accepted_at) \
            and not self._needs_person(wo) and not self._needs_finisher(wo) \
            and bool(wo._lab_optional_after())

    @api.model
    def choose_optional_and_handover(self, workorder_id, keep_ids, person_id=None):
        """The question's one tap: these steps are needed, the rest are not - then
        hand it on. Same right as handing on: a person posted to this bench."""
        wo = self.env['mrp.workorder'].browse(int(workorder_id)).exists()
        if not wo:
            raise UserError(_("That job is no longer on this bench."))
        wo._check_bench_access(_('hand work on'))
        if wo.state in CLOSED:
            raise UserError(_("%s is already finished.", wo.display_name))
        keep, skip = wo._lab_choose_optional(keep_ids)
        workcenter_id = wo.workcenter_id.id
        answer = self.with_context(lab_ask_optional=False).handover(wo.id, person_id)
        if isinstance(answer, dict) and answer.get('action'):
            return answer       # another question still to answer
        wo.invalidate_recordset()
        following = wo.sudo().production_id.workorder_ids.filtered(
            lambda w: w.handed_from_workcenter_id.id == workcenter_id
            and w.state not in CLOSED).sorted(lambda w: (w.sequence, w.id))[:1]
        where = following.workcenter_id.display_name or _('the last step')
        if skip:
            message = _("%(job)s handed to %(where)s — skipped %(skipped)s.",
                        job=self._job_label(wo), where=where,
                        skipped=', '.join(skip.mapped('workcenter_id.name')))
        else:
            message = _("%(job)s handed to %(where)s.", job=self._job_label(wo), where=where)
        return {'action': 'handed', 'message': message, 'board': answer}

    # ------------------------------------------------------------ every hand-on asks
    def _asking(self):
        return self.with_context(lab_ask_optional=True)

    @api.model
    def handover(self, workorder_id, person_id=None):
        if self.env.context.get('lab_ask_optional') is False:
            return super().handover(workorder_id, person_id)
        try:
            return super(LabStation, self._asking()).handover(workorder_id, person_id)
        except OptionalStepsQuestion as question:
            return self._ask_optional(question.workorder.with_env(self.env), person_id)

    @api.model
    def assign_and_handover(self, workorder_id, user_id, person_id=None):
        try:
            return super(LabStation, self._asking()).assign_and_handover(
                workorder_id, user_id, person_id)
        except OptionalStepsQuestion as question:
            return self._ask_optional(question.workorder.with_env(self.env), person_id)

    @api.model
    def assign_finisher_and_handover(self, workorder_id, user_id, person_id=None):
        try:
            return super(LabStation, self._asking()).assign_finisher_and_handover(
                workorder_id, user_id, person_id)
        except OptionalStepsQuestion as question:
            return self._ask_optional(question.workorder.with_env(self.env), person_id)

    @api.model
    def scan(self, code, workcenter_id=None, person_id=None, confirmed=False, team=None):
        try:
            answer = super(LabStation, self._asking()).scan(
                code, workcenter_id, person_id, confirmed, team)
        except OptionalStepsQuestion as question:
            return self._ask_optional(question.workorder.with_env(self.env), person_id)
        # A bench that confirms its scans: "finish and hand on?" is asked by the
        # question itself, which names where the job goes - not twice.
        if isinstance(answer, dict) and answer.get('action') == 'confirm' \
                and answer.get('intent') == 'handover' and answer.get('job'):
            wo = self.env['mrp.workorder'].browse(answer['job']['id'])
            if self._wants_optional(wo):
                return self._ask_optional(wo, person_id)
        return answer
