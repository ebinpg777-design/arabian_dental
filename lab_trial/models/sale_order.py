# -*- coding: utf-8 -*-
"""Trials of an order (client, 2026-12-16).

"The technician can create trial orders from a SO. There may be more than one
trial from a SO. When the technician creates a trial order from the SO, the MO
of the SO links to the new trial order, another MO is created and linked to the
SO, and the technician continues the trial with the job sheet he has. SO and
trial works linked, smart buttons." Resin trial - CAD; Metal trial - Metal;
Bisque - Ceramic; each department decides on the trial's feedback.

A trial is a Trial order (TR, zero price - lab_rework) pointing at the case's
order (`trial_of_id`). Its one job is the job the bench was holding; the case's
order gets a fresh job for the same line that waits for the doctor's word.
"""
import logging

import psycopg2.errors

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

TRIAL_STATES = [
    ('making', 'Being Made'),
    ('ready', 'Ready to Go'),
    ('at_clinic', 'At the Clinic'),
    ('decided', 'Decided'),
    ('cancelled', 'Cancelled'),
]
VERDICTS = [
    ('approved', 'Approved - go on'),
    ('changes', 'Changes - correct and go on'),
    ('redo', 'Redo - from an earlier step'),
]
VIA = [
    ('back', 'Trial back in hand'),
    ('phone', 'Doctor called'),
    ('photo', 'Photo / WhatsApp'),
    ('executive', "Executive's word"),
]
OPEN = ('done', 'cancel')
# days at a stage before the desk warns, and before it calls it late
ALERT_DAYS = {'making': (4, 7), 'ready': (1, 2), 'at_clinic': (3, 6)}


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # ---------------------------------------------------------------- the case side
    trial_ids = fields.One2many('sale.order', 'trial_of_id', string='Trials')
    trial_count = fields.Integer(compute='_compute_trial_count')
    trial_open_count = fields.Integer(compute='_compute_trial_count')
    trial_plan_type_ids = fields.Many2many(
        'lab.trial.type', 'sale_order_trial_plan_rel', 'order_id', 'type_id',
        string='Trials Wanted', copy=False,
        help="The trials the doctor asked for. The benches of each department see "
             "it on the job until the trial is sent.")
    trial_journey = fields.Json(compute='_compute_trial_journey')

    # ---------------------------------------------------------------- the trial side
    trial_of_id = fields.Many2one(
        'sale.order', 'Trial Of', copy=False, index='btree_not_null', readonly=True,
        ondelete='restrict', help="The case's order this trial was sent for.")
    trial_type_id = fields.Many2one('lab.trial.type', 'Trial Type', copy=False,
                                    readonly=True, index='btree_not_null')
    trial_type_color = fields.Char(related='trial_type_id.color')
    trial_type_icon = fields.Char(related='trial_type_id.icon')
    trial_seq = fields.Integer('Trial No.', copy=False, readonly=True,
                               help="First, second... trial of the case.")
    trial_state = fields.Selection(
        TRIAL_STATES, 'Trial Stage', compute='_compute_trial_state', store=True,
        index='btree_not_null', group_expand='_expand_trial_states')
    # INDEXED, both: the trial's stage follows its job's steps, so every step that
    # changes state anywhere on the floor asks "which trial is this job the work
    # of?". Without an index that was a full read of sale_order per change -
    # and once per job on a run of many.
    trial_job_id = fields.Many2one('mrp.production', 'Trial Work', copy=False, readonly=True,
                                   index='btree_not_null',
                                   help="The job sent to the clinic: the bench's job sheet.")
    trial_final_job_id = fields.Many2one(
        'mrp.production', 'Final Work', copy=False, readonly=True, index='btree_not_null',
        help="The case's own job, made when the trial was sent. It waits for the "
             "doctor's word and goes on from the step the department chooses.")
    trial_cut_step_ids = fields.Many2many(
        'mrp.workorder', 'sale_order_trial_cut_rel', 'order_id', 'workorder_id',
        string='Steps Left Off the Trial', copy=False, readonly=True)
    trial_skipped_step_ids = fields.Many2many(
        'mrp.workorder', 'sale_order_trial_skip_rel', 'order_id', 'workorder_id',
        string='Steps Covered by the Trial', copy=False, readonly=True)
    trial_bench_id = fields.Many2one('mrp.workcenter', 'Sent From', copy=False, readonly=True)
    trial_out_after_wc_id = fields.Many2one('mrp.workcenter', 'Goes Out After', copy=False,
                                            readonly=True)
    trial_by_id = fields.Many2one('res.users', 'Sent By', copy=False, readonly=True)
    trial_requested_at = fields.Datetime('Sent On', copy=False, readonly=True)
    trial_check_ids = fields.Many2many(
        'lab.trial.check', 'sale_order_trial_check_rel', 'order_id', 'check_id',
        string='For the Doctor to Check', copy=False)
    trial_request_note = fields.Text('Note to the Doctor', copy=False)
    trial_at_clinic_since = fields.Datetime(compute='_compute_trial_state', store=True)
    trial_verdict = fields.Selection(VERDICTS, 'Verdict', copy=False, readonly=True, tracking=True)
    trial_issue_ids = fields.Many2many(
        'lab.trial.check', 'sale_order_trial_issue_rel', 'order_id', 'check_id',
        string='Not Right', copy=False, readonly=True)
    trial_feedback = fields.Text("Doctor's Feedback", copy=False, readonly=True)
    trial_feedback_via = fields.Selection(VIA, 'Feedback By', copy=False, readonly=True)
    trial_photo = fields.Image('Trial Photo', max_width=1600, max_height=1600, copy=False,
                               attachment=True)
    trial_resume_step = fields.Char('Went On From', copy=False, readonly=True)
    trial_decided_by_id = fields.Many2one('res.users', 'Decided By', copy=False, readonly=True)
    trial_decided_at = fields.Datetime('Decided On', copy=False, readonly=True)
    trial_books_open = fields.Boolean(
        'Trial Closing Pending', copy=False, readonly=True, index='btree_not_null',
        help="The doctor's word is recorded; the trial's job and stock transfer are "
             "closed by the scheduler a moment later, not while the bench waits.")
    trial_stage_days = fields.Integer('Days at Stage', compute='_compute_trial_age')
    trial_alert = fields.Selection([('ok', 'On time'), ('warn', 'Watch'), ('late', 'Late')],
                                   compute='_compute_trial_age')

    # ---------------------------------------------------------------- computes
    @api.depends('trial_ids.state', 'trial_ids.trial_state')
    def _compute_trial_count(self):
        for order in self:
            trials = order.trial_ids.filtered(lambda t: t.trial_state != 'cancelled')
            order.trial_count = len(trials)
            order.trial_open_count = len(trials.filtered(
                lambda t: t.trial_state in ('making', 'ready', 'at_clinic')))

    @api.depends('state', 'trial_of_id', 'trial_verdict', 'trial_job_id.state',
                 'trial_job_id.workorder_ids.state', 'delivery_ids.state',
                 'delivery_ids.delivered_datetime')
    def _compute_trial_state(self):
        for order in self:
            if not order.trial_of_id:
                order.trial_state = False
                order.trial_at_clinic_since = False
                continue
            delivered = order.delivery_ids.filtered(
                lambda d: d.direction == 'out' and d.state == 'delivered')
            order.trial_at_clinic_since = max(delivered.mapped('delivered_datetime'), default=False)
            job = order.trial_job_id
            if order.state == 'cancel':
                order.trial_state = 'cancelled'
            elif order.trial_verdict:
                order.trial_state = 'decided'
            elif job and job.state != 'done' and job.workorder_ids.filtered(
                    lambda w: w.state not in OPEN):
                order.trial_state = 'making'
            elif delivered:
                order.trial_state = 'at_clinic'
            else:
                order.trial_state = 'ready'

    @api.model
    def _expand_trial_states(self, states, domain):
        return [key for key, _label in TRIAL_STATES if key != 'cancelled']

    def _trial_stage_start(self):
        self.ensure_one()
        if self.trial_state == 'at_clinic':
            return self.trial_at_clinic_since
        if self.trial_state == 'decided':
            return self.trial_decided_at
        if self.trial_state == 'ready':
            # not the job's date_finished: core keeps the PLANNED end there until
            # the job closes - when the trial's last step was really done
            done = self.trial_job_id.workorder_ids.filtered(lambda w: w.state == 'done')
            return max([d for d in done.mapped('date_finished') if d], default=False) \
                or self.trial_requested_at or self.create_date
        return self.trial_requested_at or self.create_date

    def _compute_trial_age(self):
        now = fields.Datetime.now()
        for order in self:
            start = order.trial_of_id and order._trial_stage_start()
            days = max(0, (now - start).days) if start else 0
            order.trial_stage_days = days
            warn, late = ALERT_DAYS.get(order.trial_state or '', (None, None))
            order.trial_alert = ('late' if late is not None and days >= late else
                                 'warn' if warn is not None and days >= warn else 'ok')

    @api.depends('trial_ids', 'trial_ids.trial_state', 'trial_ids.trial_verdict',
                 'trial_plan_type_ids', 'trial_of_id')
    def _compute_trial_journey(self):
        for order in self:
            case = order.trial_of_id or order
            if not case.id:
                order.trial_journey = False
                continue
            order.trial_journey = case._lab_trial_journey(current=order)

    def _lab_trial_journey(self, current=None):
        """The case's trials in order, the ones still wanted, and the final work:
        what the journey widget draws."""
        self.ensure_one()
        labels, verdicts = dict(TRIAL_STATES), dict(VERDICTS)
        steps = []
        trials = self.sudo().trial_ids.sorted(lambda t: (t.trial_seq, t.id))
        for trial in trials:
            steps.append({
                'id': trial.id, 'name': trial.name, 'seq': trial.trial_seq,
                'type': trial.trial_type_id.name or _('Trial'),
                'color': trial.trial_type_id.color or '#5b6b7f',
                'icon': trial.trial_type_id.icon or 'fa-flask',
                'state': trial.trial_state or '', 'state_label': labels.get(trial.trial_state, ''),
                'verdict': trial.trial_verdict or '',
                'verdict_label': verdicts.get(trial.trial_verdict, ''),
                'feedback': trial.trial_feedback or '',
                'resume': trial.trial_resume_step or '',
                'days': trial.trial_stage_days, 'alert': trial.trial_alert or 'ok',
                'current': bool(current and trial == current),
            })
        made = trials.filtered(lambda t: t.trial_state != 'cancelled').trial_type_id
        for kind in self.sudo().trial_plan_type_ids - made:
            steps.append({'planned': True, 'type': kind.name, 'color': kind.color,
                          'icon': kind.icon, 'id': False})
        waiting = self.sudo().mrp_production_ids.filtered('lab_trial_wait_id')
        return {
            'order': self.name, 'order_id': self.id, 'steps': steps,
            'final_waiting': bool(waiting),
            'on_case': bool(current and current == self),
        }

    # ---------------------------------------------------------------- guards
    def _verification_required(self):
        # sent from a bench, for an order that has already been checked
        if self.trial_of_id:
            return False
        return super()._verification_required()

    def _check_credit_limit(self):
        # a trial costs the clinic nothing: it adds nothing to what it owes
        return super(SaleOrder, self.filtered(lambda o: not o.trial_of_id))._check_credit_limit()

    def _whatsapp_send_event(self, event):
        # the doctor's order was confirmed once; a trial of it is not a new order
        if event == 'order_confirm':
            self = self.filtered(lambda o: not o.trial_of_id)
        return super()._whatsapp_send_event(event)

    def _lab_kind_change_refusal(self):
        if self.sudo().trial_of_id:
            return _("%(trial)s is a trial of %(order)s, sent from a bench: it stays a trial. "
                     "A mistaken one is undone from the trial itself.",
                     trial=self.name, order=self.sudo().trial_of_id.name)
        return super()._lab_kind_change_refusal()

    def write(self, vals):
        if 'is_trial' in vals and not vals['is_trial'] and \
                self.sudo().filtered('trial_of_id'):
            raise UserError(_("A trial sent from a bench stays a trial. A mistaken one is "
                              "undone from the trial itself (Undo Trial)."))
        return super().write(vals)

    # ---------------------------------------------------------------- send
    @api.model
    def _lab_trial_send_refusal(self, job):
        """Why `job` cannot be sent for a trial, or False."""
        job = job.sudo()
        order = job.sale_id
        if job.state in OPEN:
            return _("%s is closed: a trial is sent while the work is being made.", job.name)
        if not job.sale_line_id or not order:
            return _("%s is not made for an order, so there is no case to send a trial "
                     "for.", job.name)
        if order.trial_of_id or order.is_trial:
            return _("%(job)s is itself a trial (%(order)s). Decide that trial first; the "
                     "case's job can then be sent for the next one.", job=job.name, order=order.name)
        if job.lab_trial_wait_id:
            return _("%(job)s is waiting for the doctor's word on %(trial)s.",
                     job=job.name, trial=job.lab_trial_wait_id.name)
        if order.state != 'sale':
            return _("%s is not a confirmed order.", order.name)
        if order.lab_amending if 'lab_amending' in order._fields else False:
            return _("%s is being amended. Finish the amendment first.", order.name)
        return False

    def _lab_trial_lock(self, job):
        """One trial at a time per job: two benches sending the same job at once
        would make two trials and two final jobs."""
        try:
            with self.env.cr.savepoint(flush=False):
                self.env.cr.execute(
                    "SELECT id FROM mrp_production WHERE id = %s FOR UPDATE NOWAIT", [job.id])
        except (psycopg2.errors.LockNotAvailable, psycopg2.errors.SerializationFailure):
            raise UserError(_("%s is being changed by somebody else right now. Try again "
                              "in a moment.", job.name))

    @api.model
    def _lab_trial_send(self, job, trial_type, out_after=None, checks=None, note=False,
                        bench=False):
        """Send `job` (the case's job in hand) to the clinic as a `trial_type` trial.

        The job becomes the trial: it moves to a new Trial order with its number,
        its job sheet and every step done so far, and goes out after `out_after`
        (then only through the type's way-out benches). The case's order gets a
        fresh job for the same line, waiting for the doctor's word. Returns the
        Trial order."""
        job = job.sudo()
        refusal = self._lab_trial_send_refusal(job)
        if refusal:
            raise UserError(refusal)
        if not trial_type:
            raise UserError(_("Choose which trial it is."))
        self._lab_trial_lock(job)
        if job.state == 'draft':
            job.action_confirm()
        out_after = out_after or job.workorder_ids.filtered(
            lambda w: w.state not in OPEN).sorted(lambda w: (w.sequence, w.id))[:1]
        if not out_after or out_after.production_id != job or out_after.state in OPEN:
            raise UserError(_("Choose a step of %s that is not finished yet: the trial goes "
                              "out after it.", job.name))
        line = job.sale_line_id
        order = line.order_id
        Order = self.sudo()
        seq = len(order.trial_ids) + 1
        line_vals = line.copy_data({
            'price_unit': 0.0, 'discount': 0.0, 'product_uom_qty': job.product_qty,
        })[0]
        line_vals.pop('order_id', None)
        vals = order.copy_data({
            'name': _('New'), 'is_trial': True, 'is_rework': False,
            'origin': order.name, 'date_order': fields.Datetime.now(),
            'order_line': [fields.Command.create(line_vals)],
            'trial_of_id': order.id, 'trial_type_id': trial_type.id, 'trial_seq': seq,
            'trial_bench_id': bench.id if bench else False,
            'trial_out_after_wc_id': out_after.workcenter_id.id,
            'trial_by_id': self.env.uid, 'trial_requested_at': fields.Datetime.now(),
            'trial_check_ids': [fields.Command.set((checks or trial_type.check_ids).ids)],
            'trial_request_note': note or False,
            'trial_plan_type_ids': False,
        })[0]
        for key in [k for k in vals if k.startswith(('rework_', 'lab_amend', 'credit_override'))]:
            vals.pop(key)
        for key in ('is_repair', 'company_warning'):
            if key in Order._fields:
                vals[key] = key == 'company_warning'
        trial = Order.with_context(lab_trial_confirm=True).create(vals)
        trial.with_context(lab_trial_confirm=True).action_confirm()
        if trial.state != 'sale':
            raise UserError(_("%s could not be confirmed.", trial.name))
        fresh = trial.mrp_production_ids.filtered(lambda m: m.state != 'cancel') - job
        if len(fresh) > 1:
            raise UserError(_("%(trial)s made %(n)s jobs; a trial has one.",
                              trial=trial.name, n=len(fresh)))
        if not fresh:
            fresh = self.env['mrp.production'].sudo().create({
                'product_id': job.product_id.id, 'product_qty': job.product_qty,
                'product_uom_id': job.product_uom_id.id, 'bom_id': job.bom_id.id,
                'picking_type_id': job.picking_type_id.id, 'company_id': job.company_id.id,
                'origin': trial.name, 'sale_line_id': trial.order_line[:1].id,
            })
        if fresh.state == 'draft':
            fresh.action_confirm()
        job._lab_trial_swap(fresh)
        cut = job._lab_trial_cut_after(out_after, trial_type.keep_workcenter_ids)
        reason = _("Waiting for the doctor's word on %(trial)s (%(type)s).",
                   trial=trial.name, type=trial_type.name)
        fresh.write({'lab_trial_wait_id': trial.id, 'lab_pending': True,
                     'lab_pending_reason': reason, 'lab_pending_by_id': self.env.uid,
                     'lab_pending_at': fields.Datetime.now()})
        trial.write({'trial_job_id': job.id, 'trial_final_job_id': fresh.id,
                     'trial_cut_step_ids': [fields.Command.set(cut.ids)]})
        who, where = self.env.user.name, (bench or out_after.workcenter_id).display_name
        order.message_post(body=_(
            "%(type)s %(trial)s sent by %(who)s at %(where)s. Job %(job)s goes to the clinic "
            "as the trial, after %(step)s; %(final)s is the final work and waits for the "
            "doctor's word.", type=trial_type.name, trial=trial._get_html_link(), who=who,
            where=where, job=job.name, step=out_after.name, final=fresh._get_html_link()))
        trial.message_post(body=_(
            "%(type)s of %(order)s, sent by %(who)s at %(where)s. The trial work is %(job)s "
            "(the bench's job sheet); it goes out after %(step)s.", type=trial_type.name,
            order=order._get_html_link(), who=who, where=where, job=job._get_html_link(),
            step=out_after.name))
        job.message_post(body=_("Now the trial work of %(trial)s (%(type)s), for %(order)s.",
                                trial=trial.name, type=trial_type.name, order=order.name))
        fresh.message_post(body=_("The final work of %(order)s. %(why)s",
                                  order=order.name, why=reason))
        return trial

    # ---------------------------------------------------------------- decide
    def _lab_trial_decide_refusal(self):
        """Why the doctor's word cannot be recorded on this trial, or False.

        A trial still "being made" is no reason: "the trial's job may not complete
        all its steps" (client, 2027-01-01) - it goes to the clinic with a step or
        two never scanned, and the word comes back all the same."""
        self.ensure_one()
        trial = self.sudo()
        if not trial.trial_of_id:
            return _("%s is not a trial sent from a bench.", trial.name)
        if trial.trial_state in ('decided', 'cancelled'):
            return _("%s is already decided.", trial.name) if trial.trial_state == 'decided' \
                else _("%s was cancelled.", trial.name)
        return False

    def _lab_trial_waiting_final(self):
        """The case's final work, while it still waits for this trial. A case
        finished and billed with its trial never decided has none: the word can
        still be recorded, it only has nothing left to send on."""
        self.ensure_one()
        final = self.sudo().trial_final_job_id
        if final and final.state not in OPEN and final.lab_trial_wait_id == self:
            return final
        return self.env['mrp.production'].sudo()

    def _lab_trial_default_resume(self, verdict, bench=None):
        """The step of the waiting final work a verdict sends it on from - what the
        bench's one tap means (see `_lab_trial_defaults`)."""
        self.ensure_one()
        final = self._lab_trial_waiting_final()
        Step = self.env['mrp.workorder'].sudo()
        if not final:
            return Step
        defaults = self._lab_trial_defaults(self._lab_trial_steps(final), bench)
        return Step.browse(defaults.get(verdict) or []).exists()

    def _lab_trial_decide(self, verdict, resume_step=None, issues=None, feedback=False,
                          via='back', photo=False, bench=None):
        """Record the doctor's word, let the final work go on and close the trial.

        `resume_step`: where the final work goes on from - the steps before it, on
        every piece, are covered by the trial. Left out, it follows the verdict:
        approved goes on to the step after the one the trial went out after - or
        from `bench`, the bench that has the real work in its hand, when its step
        comes later; changes take that step again, redo starts the department's
        steps again.

        The words are welcome, never demanded: the bench that scans the real work
        has the doctor's note in its hand and one tap to give."""
        self.ensure_one()
        trial = self.sudo()
        refusal = trial._lab_trial_decide_refusal()
        if refusal:
            raise UserError(refusal)
        if verdict not in dict(VERDICTS):
            raise UserError(_("Choose what the doctor said."))
        final = trial._lab_trial_waiting_final()
        resume_step = (resume_step or self.env['mrp.workorder']).sudo()
        if final and not resume_step:
            resume_step = trial._lab_trial_default_resume(verdict, bench)
        skipped = self.env['mrp.workorder'].sudo()
        if final:
            still_open = final.workorder_ids.filtered(lambda w: w.state not in OPEN)
            if still_open and (not resume_step or resume_step.production_id != final
                               or resume_step.state in OPEN):
                raise UserError(_("Choose the step of %s the work goes on from.", final.name))
            self._lab_trial_lock(final)
            if resume_step:
                skipped = final._lab_trial_cut_before(resume_step)
            final.write({'lab_trial_wait_id': False})
        verdict_label = dict(VERDICTS)[verdict]
        if final:
            final._lab_resume(_("%(trial)s: %(verdict)s", trial=trial.name, verdict=verdict_label))
        vals = {
            'trial_verdict': verdict, 'trial_feedback': (feedback or '').strip() or False,
            'trial_feedback_via': via or 'back',
            'trial_issue_ids': [fields.Command.set(issues.ids if issues else [])],
            'trial_resume_step': resume_step.name if final and resume_step else False,
            'trial_skipped_step_ids': [fields.Command.set(skipped.ids)],
            'trial_decided_by_id': self.env.uid, 'trial_decided_at': fields.Datetime.now(),
        }
        if photo:
            vals['trial_photo'] = photo
        trial.write(vals)
        said = trial.trial_feedback or ', '.join(trial.trial_issue_ids.mapped('name'))
        values = dict(type=trial.trial_type_id.name, trial=trial.name, verdict=verdict_label,
                      via=dict(VIA).get(trial.trial_feedback_via, ''), who=self.env.user.name,
                      said=(' - "%s"' % said) if said else '')
        if final and resume_step:
            body = _("%(type)s %(trial)s: %(verdict)s (%(via)s, %(who)s)%(said)s. %(final)s goes "
                     "on from %(step)s.", final=final.name, step=resume_step.name, **values)
        else:
            body = _("%(type)s %(trial)s: %(verdict)s (%(via)s, %(who)s)%(said)s.", **values)
        for record in (trial, trial.trial_of_id, final):
            if record:
                record.message_post(body=body)
        trial._lab_trial_close()
        return True

    # ---------------------------------------------------------------- close
    def _lab_trial_close(self):
        """The doctor's word ends a trial: nothing of it is left to make, to hand
        over or to bill.

        "The trials don't need invoicing and the job may not complete all its
        steps" (client, 2027-01-01). Until then a trial whose last steps were
        never scanned stood as being made for good, its case's work could not be
        touched at any bench, and the office had to finish the trial's job by
        hand.

        Two halves. What the floor and the office look at is settled here, while
        the bench waits: the steps nobody finished come off, a delivery nobody
        has set out with is cancelled, and the order leaves the lists of open
        work. The bookkeeping - the job marked done, the stock transfer closed -
        re-values the product's whole stock history, which is seconds nobody
        should spend looking at a Save button: the scheduler does it a moment
        later (`_cron_lab_trial_close`)."""
        Delivery = self.env['lab.delivery'].sudo()
        trials = self.sudo().filtered('trial_of_id')
        for trial in trials:
            trial._lab_trial_clear_job()
            # a note nobody has set out with: the word is in, nothing is left to carry
            idle = Delivery.search([('sale_order_id', '=', trial.id), ('direction', '=', 'out'),
                                    ('state', 'in', ('draft', 'assigned'))])
            if idle:
                idle.action_cancel()
                trial.message_post(body=_(
                    "%(notes)s cancelled: the doctor's word on this trial is recorded, so "
                    "nothing is left to deliver.", notes=', '.join(idle.mapped('name'))))
            vals = {'trial_books_open': True}
            if not trial.invoicing_closed:
                vals['invoicing_closed'] = True
            trial.write(vals)
        if trials:
            cron = self.env.ref('lab_trial.cron_trial_close', raise_if_not_found=False)
            if cron:
                cron.sudo()._trigger()

    def _lab_trial_clear_job(self):
        """The steps nobody finished come off the trial's job - they are not
        counted as anybody's work, and no bench is left holding them."""
        self.ensure_one()
        job = self.trial_job_id
        if not job or job.state in OPEN:
            return
        if job.state == 'draft':
            job.action_confirm()
        unfinished = job.workorder_ids.filtered(lambda w: w.state not in OPEN)
        if unfinished:
            unfinished.action_cancel()
            self.trial_cut_step_ids = [fields.Command.link(step.id) for step in unfinished]
            job.message_post(body=_(
                "%(trial)s: the doctor's word is recorded. Steps not finished on the "
                "trial: %(steps)s.", trial=self.name, steps=', '.join(unfinished.mapped('name'))))

    def _lab_trial_close_books(self):
        """The bookkeeping half of the close: the trial's job marked done as it
        stands, and its transfer closed without a word to the clinic. Never
        raises: what could not be closed is said on the trial, for the office."""
        for trial in self.sudo().filtered('trial_of_id'):
            job = trial.trial_job_id
            if job and job.state not in OPEN:
                finished = [d for d in job.workorder_ids.filtered(
                    lambda w: w.state == 'done').mapped('date_finished') if d]
                job.with_context(mail_notrack=True)._lab_mark_done_quietly(
                    finished_on=max(finished, default=False),
                    note=_("Closed with the doctor's word on %s. A trial's job takes no "
                           "material out of stock: the case's own job takes it, once.",
                           trial.name))
                job.invalidate_recordset(['state'])
                if job.state != 'done':
                    trial.message_post(body=_(
                        "%s could not be closed automatically. Close it from the job.", job.name))
            trial._lab_trial_ship()
            trial.trial_books_open = False

    @api.model
    def _cron_lab_trial_close(self):
        """Close the books of the trials the doctor has spoken on."""
        trials = self.sudo().search([('trial_books_open', '=', True)], order='id')
        for trial in trials:
            trial._lab_trial_close_books()
        if trials:
            _logger.info("lab_trial: books closed on %s", ', '.join(trials.mapped('name')))
        return len(trials)

    def _lab_trial_ship(self):
        """The trial's own transfer, closed without a word to the clinic: the piece
        is not on the lab's shelf, wherever it is, and a "your work has left the
        lab" message about a trial already tried in would be last week's news
        (see stock.picking._whatsapp_send_event). Never allowed to fail the word."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                transfers = self.picking_ids.filtered(
                    lambda p: p.picking_type_code == 'outgoing' and p.state not in OPEN)
                if transfers:
                    transfers.with_context(skip_sms=True, skip_backorder=True).button_validate()
        except Exception as exc:                                        # noqa: BLE001
            _logger.warning("trial %s: could not close its transfer: %s", self.name, exc)
            self.message_post(body=_(
                "The trial's stock transfer could not be closed automatically: %s", exc))

    def _lab_ensure_delivery(self):
        # a trial the doctor has spoken on has nothing left to deliver: closing its
        # job must not put a delivery on an executive's phone
        return super(SaleOrder, self.filtered(
            lambda o: not (o.sudo().trial_of_id and o.sudo().trial_verdict)))._lab_ensure_delivery()

    def _lab_trial_closes_on_delivery(self):
        # sent from a bench: it is over when the doctor has spoken, not when it
        # reaches the clinic
        return super()._lab_trial_closes_on_delivery() and not self.sudo().trial_of_id

    # ---------------------------------------------------------------- undo
    def _lab_trial_undo_refusal(self):
        self.ensure_one()
        trial = self.sudo()
        if not trial.trial_of_id or trial.trial_state != 'making':
            return _("%s has already gone out: record the doctor's word instead.", trial.name) \
                if trial.trial_state in ('ready', 'at_clinic') else \
                _("%s cannot be undone now.", trial.name)
        final = trial.trial_final_job_id
        if final.workorder_ids.filtered(lambda w: w.state in ('done', 'progress') or w.accepted_at):
            return _("Work has started on %s, the final work: it cannot be undone now.", final.name)
        return False

    def _lab_trial_undo(self):
        """A trial sent by mistake: the job goes back to the case's order with its
        route, the fresh job and the Trial order are cancelled."""
        self.ensure_one()
        trial = self.sudo()
        refusal = trial._lab_trial_undo_refusal()
        if refusal:
            raise UserError(refusal)
        job, final, order = trial.trial_job_id, trial.trial_final_job_id, trial.trial_of_id
        self._lab_trial_lock(job)
        job._lab_trial_swap(final)
        job._lab_trial_restore(trial.trial_cut_step_ids)
        final.write({'lab_trial_wait_id': False, 'lab_pending': False,
                     'lab_pending_reason': False, 'lab_pending_by_id': False,
                     'lab_pending_at': False})
        final.action_cancel()
        trial._action_cancel()
        body = _("%(trial)s undone by %(who)s: %(job)s is the case's job again, with its "
                 "route.", trial=trial.name, who=self.env.user.name, job=job.name)
        for record in (trial, order, job):
            record.message_post(body=body)
        return True

    # ---------------------------------------------------------------- screens
    def _lab_trial_steps(self, job, arch=None):
        """One piece's steps of `job`, for the route ribbon."""
        job = job.sudo()
        chains = job._lab_trial_chains()
        if not chains:
            return []
        chain = chains.get(arch if arch is not None else '', None) or next(iter(chains.values()))
        first_open = next((w for w in chain if w.state not in OPEN), None)
        return [{
            'id': w.id, 'name': w.name or w.workcenter_id.name,
            'bench': w.workcenter_id.name or '', 'bench_id': w.workcenter_id.id,
            'dept_id': w.workcenter_id.department_id.id or False,
            'dept': w.workcenter_id.department_id.name or '',
            'state': ('done' if w.state == 'done' else 'cancel' if w.state == 'cancel'
                      else 'progress' if (w.state == 'progress' or w.accepted_at) else 'open'),
            'current': bool(first_open and w == first_open),
        } for w in chain]

    @api.model
    def _lab_trial_type_rows(self, types):
        return [{'id': t.id, 'name': t.name, 'code': t.code, 'color': t.color or '#5b6b7f',
                 'icon': t.icon or 'fa-flask', 'description': t.description or '',
                 'dept_id': t.department_id.id, 'dept': t.department_id.name or '',
                 'checks': t.check_ids.ids,
                 'keep': t.keep_workcenter_ids.mapped('name')} for t in types]

    @api.model
    def _lab_trial_checks(self):
        return [{'id': c.id, 'name': c.name}
                for c in self.env['lab.trial.check'].sudo().search([])]

    @api.model
    def _lab_trial_job_head(self, job):
        job = job.sudo()
        order = job.sale_id
        return {
            'production': job.name, 'production_id': job.id,
            'order': order.name or '', 'order_id': order.id,
            'patient': order.patient or '', 'clinic': order.partner_id.display_name or '',
            'product_name': (job.product_id.name or '').strip(),
            'ul': job.ul or '', 'colour': job.color_scheme or '',
            'two_pieces': len(job._lab_trial_chains()) > 1,
        }

    @api.model
    def _lab_trial_preview(self, job, types, arch=None, here=None):
        """What the Send for Trial panel shows for `job`. `here`: the step on the
        board's card - the one in the technician's hand. A live job is often worked
        out of order (an early step still open while it is at Metal), so its first
        open step is not where the trial is being made."""
        job = job.sudo()
        steps = self._lab_trial_steps(job, arch)
        rows = self._lab_trial_type_rows(types)
        current = next((s for s in steps if here and s['id'] == here.id
                        and s['state'] not in ('done', 'cancel')), None) \
            or next((s for s in steps if s['current']), None)
        for row in rows:
            # out after the step in hand, where the department is making the trial
            # now - a bisque trial before the glaze, a resin one once printed; from
            # the office, after the department's last step
            dept_steps = [s for s in steps if s['dept_id'] == row['dept_id']
                          and s['state'] not in ('done', 'cancel')]
            if current and current['dept_id'] == row['dept_id']:
                row['default_out'] = current['id']
            else:
                row['default_out'] = (dept_steps[-1]['id'] if dept_steps
                                      else current['id'] if current else False)
        order = job.sale_id
        made = order.trial_ids.filtered(lambda t: t.trial_state != 'cancelled')
        return {
            'job': self._lab_trial_job_head(job),
            'steps': steps, 'types': rows, 'checks': self._lab_trial_checks(),
            'seq': len(order.trial_ids) + 1,
            'earlier': [{'name': t.name, 'type': t.trial_type_id.name,
                         'verdict': dict(VERDICTS).get(t.trial_verdict, '')
                         or dict(TRIAL_STATES).get(t.trial_state, '')} for t in made],
            'wanted': (order.trial_plan_type_ids - made.trial_type_id).ids,
            'refusal': self._lab_trial_send_refusal(job) or '',
        }

    def _lab_trial_card(self, bench=None):
        """What the doctor's-word panel shows for this trial. `bench`: the bench
        that asks - the one that scanned the real work."""
        self.ensure_one()
        trial = self.sudo()
        final = trial._lab_trial_waiting_final()
        steps = self._lab_trial_steps(final) if final else []
        defaults = trial._lab_trial_defaults(steps, bench)
        return {
            'trial': {
                'id': trial.id, 'name': trial.name, 'seq': trial.trial_seq,
                'type': trial.trial_type_id.name or '', 'type_id': trial.trial_type_id.id,
                'color': trial.trial_type_id.color or '#5b6b7f',
                'icon': trial.trial_type_id.icon or 'fa-flask',
                'state': trial.trial_state or '',
                'state_label': dict(TRIAL_STATES).get(trial.trial_state, ''),
                'days': trial.trial_stage_days, 'alert': trial.trial_alert or 'ok',
                'checks': trial.trial_check_ids.mapped('name'),
                'check_ids': trial.trial_check_ids.ids,
                'note': trial.trial_request_note or '',
                'sent_by': trial.trial_by_id.name or '',
                'sent_on': trial.trial_requested_at and fields.Date.to_string(
                    fields.Datetime.context_timestamp(self, trial.trial_requested_at)) or '',
                'out_after': trial.trial_out_after_wc_id.name or '',
                'trial_job': trial.trial_job_id.name or '',
                'final_job': final.name or '',
                'verdict': trial.trial_verdict or '',
                'verdict_label': dict(VERDICTS).get(trial.trial_verdict, ''),
                'feedback': trial.trial_feedback or '',
            },
            'job': self._lab_trial_job_head(final or trial.trial_final_job_id or trial.trial_job_id),
            'case_order': trial.trial_of_id.name or '',
            'steps': steps, 'defaults': defaults, 'checks': self._lab_trial_checks(),
            'verdicts': [{'key': k, 'label': v} for k, v in VERDICTS],
            'refusal': trial._lab_trial_decide_refusal() or '',
            'can_undo': not trial._lab_trial_undo_refusal(),
        }

    def _lab_trial_defaults(self, steps, bench=None):
        """Where the final work goes on from, by verdict: approved - the step after
        the one the trial went out after; changes - that step again; redo - the
        first step of the trial's department.

        `bench`: the bench that scanned the real work and is asked the word. An
        approved piece in its hand goes on from there when its step comes later:
        the steps between were never scanned, and left open they would stand on
        those benches' lists as work still to come."""
        self.ensure_one()
        if not steps:
            return {}
        open_steps = [s for s in steps if s['state'] not in ('done', 'cancel')]
        if not open_steps:
            return {}
        out_bench = self.trial_out_after_wc_id.name
        dept = self.trial_type_id.department_id.id
        at = max((i for i, s in enumerate(open_steps) if s['bench'] == out_bench), default=None)
        if at is None:
            dept_at = [i for i, s in enumerate(open_steps) if s['dept_id'] == dept]
            at = dept_at[-1] if dept_at else 0
        after = min(at + 1, len(open_steps) - 1)
        if bench:
            here = next((i for i, s in enumerate(open_steps) if s['bench_id'] == bench.id), None)
            if here is not None and here > after:
                after = here
        first_dept = next((s for s in open_steps if s['dept_id'] == dept), open_steps[0])
        return {'approved': open_steps[after]['id'], 'changes': open_steps[at]['id'],
                'redo': first_dept['id']}

    # ---------------------------------------------------------------- office
    def _lab_trial_office_check(self):
        user = self.env.user
        if self.env.su or any(user.has_group(g) for g in (
                'mrp.group_mrp_user', 'sales_team.group_sale_salesman_all_leads',
                'lab_fieldwork.group_fieldwork_manager',
                'lab_order_control.group_lab_order_checker')):
            return True
        raise UserError(_("Only the production team and the office can do this here. At a "
                          "bench, use the Station Board."))

    @api.model
    def lab_trial_office_preview(self, order_id, job_id=None):
        """The Send for Trial panel opened from the order form."""
        self._lab_trial_office_check()
        order = self.browse(int(order_id)).sudo()
        jobs = order.mrp_production_ids.filtered(
            lambda m: m.state not in OPEN and not m.lab_trial_wait_id)
        if not jobs:
            raise UserError(_("%s has no job in the making to send for a trial.", order.name))
        job = jobs.filtered(lambda m: m.id == int(job_id))[:1] if job_id else jobs[:1]
        types = self.env['lab.trial.type'].sudo().search([])
        preview = self._lab_trial_preview(job or jobs[:1], types)
        preview['jobs'] = [{'id': m.id, 'name': m.name, 'product': (m.product_id.name or '').strip(),
                            'ul': m.ul or ''} for m in jobs]
        return preview

    @api.model
    def lab_trial_office_send(self, job_id, type_id, out_after_id, check_ids=None, note=False):
        self._lab_trial_office_check()
        job = self.env['mrp.production'].sudo().browse(int(job_id)).exists()
        if not job:
            raise UserError(_("That job no longer exists."))
        trial = self._lab_trial_send(
            job, self.env['lab.trial.type'].sudo().browse(int(type_id)).exists(),
            self.env['mrp.workorder'].sudo().browse(int(out_after_id)).exists() if out_after_id else None,
            self.env['lab.trial.check'].sudo().browse([int(c) for c in check_ids or []]).exists(),
            note)
        return {'trial_id': trial.id, 'message': _("%(trial)s sent: %(job)s is the trial work.",
                                                    trial=trial.name, job=job.name)}

    @api.model
    def lab_trial_office_card(self, trial_id):
        self._lab_trial_office_check()
        return self.browse(int(trial_id)).sudo()._lab_trial_card()

    @api.model
    def lab_trial_office_decide(self, trial_id, verdict, resume_id=False, issue_ids=None,
                                feedback=False, via='back', photo=False):
        self._lab_trial_office_check()
        trial = self.browse(int(trial_id)).sudo()
        trial._lab_trial_decide(
            verdict, self.env['mrp.workorder'].sudo().browse(int(resume_id or 0)).exists(),
            self.env['lab.trial.check'].sudo().browse([int(c) for c in issue_ids or []]).exists(),
            feedback, via, photo)
        return {'message': _("%s decided.", trial.name)}

    @api.model
    def lab_trial_office_undo(self, trial_id):
        self._lab_trial_office_check()
        self.browse(int(trial_id)).sudo()._lab_trial_undo()
        return True

    # ---------------------------------------------------------------- buttons
    def action_lab_trial_send(self):
        self.ensure_one()
        self._lab_trial_office_check()
        return {'type': 'ir.actions.client', 'tag': 'lab_trial_send', 'target': 'new',
                'name': _('Send for Trial'), 'params': {'order_id': self.id}}

    def action_lab_trial_decide(self):
        self.ensure_one()
        self._lab_trial_office_check()
        return {'type': 'ir.actions.client', 'tag': 'lab_trial_decide', 'target': 'new',
                'name': _("The Doctor's Word"), 'params': {'trial_id': self.id}}

    def action_lab_trial_undo(self):
        self.ensure_one()
        self._lab_trial_office_check()
        self._lab_trial_undo()
        return True

    def action_view_trials(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Trials of %s', self.name),
            'res_model': 'sale.order', 'view_mode': 'kanban,list,form',
            'views': [(self.env.ref('lab_trial.view_trial_kanban').id, 'kanban'),
                      (self.env.ref('lab_trial.view_trial_list').id, 'list'), (False, 'form')],
            'domain': [('trial_of_id', '=', self.id)],
            'context': {'create': False},
        }

    def action_view_trial_case(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'sale.order',
                'view_mode': 'form', 'res_id': self.trial_of_id.id}

    def _lab_open_job(self, job):
        return {'type': 'ir.actions.act_window', 'res_model': 'mrp.production',
                'view_mode': 'form', 'res_id': job.id} if job else False

    def action_view_trial_job(self):
        self.ensure_one()
        return self._lab_open_job(self.trial_job_id)

    def action_view_final_job(self):
        self.ensure_one()
        return self._lab_open_job(self.trial_final_job_id)
