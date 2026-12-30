# -*- coding: utf-8 -*-
"""Quality Check: one screen to find a finished work and say it is right.

The person at the checking table has the work in one hand (client, 2026-12-30:
"a widget for checking the quality of manufactured products ... scan or search the
MOs and mark it Checked, like the confirm order widget ... separate main menu and
user group"). So this is the server half of a screen with one box and one button:
it finds the job from whatever number the sheet or the sticker carries, says in
plain words what the work is and who made it, and writes the check down.

Nothing here needs manufacturing rights: the screen has a group of its own, the
reading is done elevated, and the answer is a fixed list of plain values - no
record the person could not otherwise open is handed to them.

A check never refuses because of where the job stands. The work is on the table;
if an earlier bench forgot to scan it out, that is said, and the check is recorded
all the same.
"""
import logging
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command

_logger = logging.getLogger(__name__)

GROUP = 'lab_quality_check.group_quality_check'
MANAGER_GROUPS = ('base.group_system', 'lab_workcenter_scan.group_production_manager')
# standing at its bench with nothing before it left to do
STANDING = ('ready', 'progress')
CLOSED = ('done', 'cancel')
RUSH = ('emergency', 'urgent')
ARCH = {'upper': 'Upper', 'lower': 'Lower'}
MAX_CARDS = 12
WAITING_DAYS_PARAM = 'lab_quality_check.waiting_days'
FINISH_STEP_PARAM = 'lab_quality_check.finish_final_check_step'
# what goes with a case, as the order form ticks it
BAG = ('is_screw', 'is_bite', 'is_bands', 'is_wires', 'is_teeth', 'is_facebow', 'is_others')


class LabQualityDesk(models.AbstractModel):
    _name = 'lab.quality.desk'
    _description = 'Quality Check screen'

    # ------------------------------------------------------------------ access
    @api.model
    def _check_desk(self):
        user = self.env.user
        if not (user.has_group(GROUP) or user.has_group('base.group_system')):
            raise AccessError(_("The Quality Check screen is not open to you."))

    @api.model
    def _is_manager(self):
        return any(self.env.user.has_group(group) for group in MANAGER_GROUPS)

    @api.model
    def _number(self, key, default):
        raw = self.env['ir.config_parameter'].sudo().get_str(key)
        if raw in (None, False, ''):
            return default
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------------ opening
    @api.model
    def boot(self):
        """Everything the screen needs when it opens, in one call."""
        self._check_desk()
        reasons = self.env['lab.quality.reason'].sudo().search([])
        return dict(
            self.lists(),
            who=self.env.user.name,
            reasons=[{'id': reason.id, 'name': reason.name} for reason in reasons])

    @api.model
    def lists(self):
        self._check_desk()
        return {'waiting': self._waiting(), 'sent_back': self._sent_back(),
                'today': self._today()}

    # ------------------------------------------------------------------ finding
    @api.model
    def _like(self, text):
        """Typed text as a LIKE pattern that matches only itself: a bare "%" must
        not name every job in the lab."""
        return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')

    @api.model
    def _jobs_named(self, text):
        """The jobs a scanned or typed number names.

        The job sheet carries the job's own number, the case sticker carries the
        ORDER's, and what is typed is usually just the digits - all three are the
        same work to the person holding it. An order with several works gives
        every one of them.
        """
        Job = self.env['mrp.production'].sudo()
        code = re.sub(r'\s+', '', text or '')
        if not code:
            return Job
        pattern = self._like(code)
        jobs = Job.search([('name', '=ilike', pattern)])
        if jobs:
            return jobs
        Step = self.env['mrp.workorder'].sudo()
        if 'barcode' in Step._fields:
            step = Step.search([('barcode', '=', code)], limit=1)
            if step:
                return step.production_id
        orders = self.env['sale.order'].sudo().search([('name', '=ilike', pattern)])
        if not orders:
            orders, jobs = self.env['lab.station']._cases_by_number(code)
            if jobs:
                return jobs
        if orders:
            return Job.search([('sale_id', 'in', orders.ids)], order='id')
        return Job

    @api.model
    def _jobs_by_words(self, raw):
        """Works found by a patient's or a clinic's name, or a part of a number:
        the newest first, for the person to pick from."""
        if len(raw) < 3:
            return self.env['mrp.production'].sudo()
        like = '%' + self._like(raw) + '%'
        return self.env['mrp.production'].sudo().search(
            [('state', '!=', 'cancel'), '|', '|', '|',
             ('sale_id.patient', '=ilike', like),
             ('sale_id.partner_id.name', '=ilike', like),
             ('sale_id.name', '=ilike', like),
             ('name', '=ilike', like)], order='id desc', limit=MAX_CARDS)

    @api.model
    def find(self, text):
        self._check_desk()
        raw = (text or '').strip()
        if not raw:
            return {'jobs': [], 'choices': []}
        jobs = self._jobs_named(raw)
        if jobs:
            # a cancelled work is only shown when nothing else carries the number
            shown = (jobs.filtered(lambda j: j.state != 'cancel') or jobs).sorted('id')
            return {'jobs': [self._card(job) for job in shown[:MAX_CARDS]],
                    'more': max(0, len(shown) - MAX_CARDS), 'choices': []}
        return {'jobs': [], 'choices': [self._row(job) for job in self._jobs_by_words(raw)],
                'query': raw}

    @api.model
    def open_jobs(self, job_ids):
        self._check_desk()
        jobs = self.env['mrp.production'].sudo().browse(
            [int(job_id) for job_id in (job_ids or [])]).exists()
        return {'jobs': [self._card(job) for job in jobs[:MAX_CARDS]], 'choices': []}

    # ------------------------------------------------------------------ the lists
    @api.model
    def _check_benches(self):
        return self.env['mrp.workcenter'].sudo().with_context(active_test=False).search(
            [('sheet_position', '=', 'check')])

    @api.model
    def _waiting(self, limit=40):
        """Works standing at their Final Check step and not checked yet: every
        step before it has been scanned out, so the work is on its way to the
        checking table. Rushed work first, then first in, first checked.

        Only the last few days: a work that left the lab unchecked before this
        screen existed still stands at that step, and listing it would bury
        today's under a backlog nobody can check any more.
        """
        benches = self._check_benches()
        if not benches:
            return {'count': 0, 'rows': [], 'days': 0}
        days = max(1, self._number(WAITING_DAYS_PARAM, 3))
        self.env.flush_all()
        self.env.cr.execute("""
            SELECT p.id, max(coalesce(d.handed_over_at, d.date_finished)) AS arrived
              FROM mrp_production p
              JOIN mrp_workorder fc ON fc.production_id = p.id
                                   AND fc.workcenter_id = ANY(%s) AND fc.state = ANY(%s)
              JOIN mrp_workorder d ON d.production_id = p.id AND d.state = 'done'
              LEFT JOIN sale_order so ON so.id = p.sale_id
             WHERE p.state NOT IN ('done', 'cancel')
               AND p.quality_state IS NULL
               AND p.company_id = ANY(%s)
             GROUP BY p.id, so.priority
            HAVING max(coalesce(d.handed_over_at, d.date_finished)) >= %s
             ORDER BY CASE so.priority WHEN 'emergency' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END,
                      arrived, p.id
        """, [benches.ids, list(STANDING), self.env.companies.ids,
              fields.Datetime.now() - timedelta(days=days)])
        found = self.env.cr.fetchall()
        arrived = dict(found)
        rows = []
        for job in self.env['mrp.production'].sudo().browse([row[0] for row in found[:limit]]):
            rows.append(dict(self._row(job), since=self._when(arrived[job.id])))
        return {'count': len(found), 'rows': rows, 'days': days}

    @api.model
    def _sent_back(self, limit=30):
        """Works sent back and not checked again yet."""
        Job = self.env['mrp.production'].sudo()
        domain = [('quality_state', '=', 'failed'), ('state', 'not in', CLOSED),
                  ('company_id', 'in', self.env.companies.ids)]
        rows = [dict(self._row(job), since=self._when(job.quality_date),
                     why=job.quality_note or '')
                for job in Job.search(domain, order='quality_date desc, id desc', limit=limit)]
        return {'count': Job.search_count(domain), 'rows': rows}

    @api.model
    def _today(self):
        """Today's checks: how many by this person and by everybody, and this
        person's own, newest first, to take one back from."""
        Station = self.env['lab.station']
        start, end = Station._day_window(Station._lab_today())
        Check = self.env['lab.quality.check'].sudo()
        domain = [('state', '=', 'done'), ('checked_at', '>=', start), ('checked_at', '<', end)]
        mine = {'passed': 0, 'failed': 0}
        everyone = {'passed': 0, 'failed': 0}
        for user, result, count in Check._read_group(domain, ['user_id', 'result'], ['__count']):
            everyone[result] += count
            if user == self.env.user:
                mine[result] += count
        rows = []
        for check in Check.search(domain + [('user_id', '=', self.env.uid)], limit=25):
            job = check.production_id
            rows.append({
                'id': check.id,
                'job_id': job.id,
                'job': job.name or '',
                'order': job.sale_id.name or '',
                'clinic': self._clinic(job.sale_id),
                'result': check.result,
                'why': check.reason_id.name or check.note or '',
                'at': self._when(check.checked_at),
                'can_undo': job.quality_check_id == check,
            })
        return {'mine': mine, 'all': everyone, 'rows': rows}

    # ------------------------------------------------------------------ the acts
    @api.model
    def check(self, job_ids, note=None):
        """Mark these works Checked. Never raises for a reason the person should
        read: what could not be marked comes back as words."""
        self._check_desk()
        jobs = self.env['mrp.production'].sudo().browse(
            [int(job_id) for job_id in (job_ids or [])]).exists()
        done, problems = [], []
        for job in jobs:
            if job.state == 'cancel':
                problems.append(_("%s is cancelled, so it was not marked.", job.name))
                continue
            if job.quality_state == 'passed':
                problems.append(_("%(job)s was already checked by %(who)s.",
                                  job=job.name, who=job.quality_user_id.name or _("somebody")))
                continue
            check = self._record(job, 'passed', note=note)
            steps = self._finish_final_check(job)
            if steps:
                check.step_ids = [Command.set(steps.ids)]
            done.append(job.name)
        return {'jobs': [self._card(job) for job in jobs], 'done': done,
                'problems': problems, 'today': self._today()}

    @api.model
    def reject(self, job_id, reason_id=None, note=None, step_id=None):
        """This work is not right: send it back, with the reason and - where the
        person says so - the bench it has to return to."""
        self._check_desk()
        job = self.env['mrp.production'].sudo().browse(int(job_id or 0)).exists()
        if not job:
            return {'error': _("That job no longer exists."), 'jobs': []}
        if job.state == 'cancel':
            return {'error': _("%s is cancelled.", job.name), 'jobs': [self._card(job)]}
        reason = self.env['lab.quality.reason'].sudo().browse(int(reason_id or 0)).exists()
        note = (note or '').strip()
        if not reason and not note:
            return {'error': _("Say what is wrong: pick a reason or write a note."),
                    'jobs': [self._card(job)]}
        step = self.env['mrp.workorder'].sudo().browse(int(step_id or 0)).exists()
        if step.production_id != job:
            step = step.browse()
        self._record(job, 'failed', note=note, reason=reason, step=step)
        # 'returned', not 'sent_back': that key is the list of the same name in
        # lists(), and the screen takes every list an answer carries
        return {'jobs': [self._card(job)], 'returned': job.name, 'today': self._today()}

    @api.model
    def undo(self, job_id):
        """Take back this job's latest check - the one made on the wrong work."""
        self._check_desk()
        job = self.env['mrp.production'].sudo().browse(int(job_id or 0)).exists()
        if not job:
            return {'error': _("That job no longer exists."), 'jobs': []}
        check = job.quality_check_id
        if not check or check.state != 'done':
            return {'error': _("There is no check to take back on %s.", job.name),
                    'jobs': [self._card(job)]}
        if check.user_id != self.env.user and not self._is_manager():
            return {'error': _(
                "%(job)s was checked by %(who)s. Only they, or a production manager, can "
                "take that back.", job=job.name, who=check.user_id.name),
                'jobs': [self._card(job)]}
        check.write({'state': 'undone', 'undone_by_id': self.env.uid,
                     'undone_at': fields.Datetime.now()})
        self._reopen_final_check(check)
        previous = self.env['lab.quality.check'].sudo().search(
            [('production_id', '=', job.id), ('state', '=', 'done')], limit=1)
        job.write(self._job_values(previous))
        job.message_post(body=_("Quality check taken back by %s.", self.env.user.name))
        return {'jobs': [self._card(job)], 'undone': job.name, 'today': self._today()}

    # ------------------------------------------------------------------ writing it down
    @api.model
    def _job_values(self, check):
        """What the job says about its quality check, from its latest standing check."""
        if not check:
            return {'quality_state': False, 'quality_user_id': False, 'quality_date': False,
                    'quality_note': False, 'quality_check_id': False}
        words = ' - '.join(part for part in (check.reason_id.name, check.note) if part)
        return {'quality_state': check.result, 'quality_user_id': check.user_id.id,
                'quality_date': check.checked_at, 'quality_note': words or False,
                'quality_check_id': check.id}

    @api.model
    def _record(self, job, result, note=None, reason=None, step=None):
        user = self.env.user
        vals = {'production_id': job.id, 'result': result, 'user_id': user.id,
                'checked_at': fields.Datetime.now(), 'note': (note or '').strip() or False}
        back = ''
        if result == 'failed':
            vals['reason_id'] = reason.id if reason else False
            if step:
                people = self._people(step)
                vals.update(back_workcenter_id=step.workcenter_id.id,
                            back_user_id=people[:1].id)
                back = ' - '.join(part for part in (
                    step.workcenter_id.name, ', '.join(people.mapped('name'))) if part)
        check = self.env['lab.quality.check'].sudo().create(vals)
        values = self._job_values(check)
        job.write(values)
        if result == 'passed':
            body = _("Quality check: checked by %s.", user.name)
        else:
            body = _("Quality check: sent back by %s.", user.name)
        for extra in (values['quality_note'], back and _("Back to %s.", back)):
            if extra:
                body = '%s %s' % (body, extra)
        job.message_post(body=body)
        return check

    @api.model
    def _finishes_step(self):
        raw = self.env['ir.config_parameter'].sudo().get_str(FINISH_STEP_PARAM)
        return str(raw).strip().lower() not in ('false', '0') if raw not in (None, False, '') else True

    @api.model
    def _finish_final_check(self, job):
        """Finish the job's Final Check step under the checker's name.

        The route already ends in that step, and every screen that says who did
        what reads it. Only a step the work is really standing at is finished - one
        still waiting on an earlier bench is left alone, because finishing it would
        say the work passed through benches that never scanned it out.

        The board's own two acts are used, elevated: the checker is not posted to
        the bench and does not need to be. A step that refuses does not stop the
        check; the check is the record, the step follows it where it can.
        """
        steps = self.env['mrp.workorder'].sudo()
        if not self._finishes_step():
            return steps
        standing = job.workorder_ids.filtered(
            lambda s: s.workcenter_id.sheet_position == 'check' and s.state in STANDING)
        for step in standing:
            try:
                with self.env.cr.savepoint():
                    if not step.bench_user_id:
                        step.bench_user_id = self.env.user
                    if step.workcenter_id.is_finisher and not step.finisher_user_id:
                        step.finisher_user_id = self.env.user
                    if not step.accepted_at:
                        step.action_station_accept()
                    step.action_station_handover()
                steps |= step
            except (UserError, ValidationError, AccessError) as error:
                _logger.warning("lab_quality_check: %s checked, its step %s was left open: %s",
                                job.name, step.id, error)
        return steps

    @api.model
    def _reopen_final_check(self, check):
        """Put back on the bench the steps a check finished - while the next
        bench has not taken the work on."""
        for step in check.step_ids.exists():
            if step.state != 'done' or step.production_id.state in CLOSED:
                continue
            try:
                with self.env.cr.savepoint():
                    step.action_station_undo_scan()
                    if step.accepted_by_id == check.user_id:
                        step.action_station_undo_scan()
                    if step.bench_user_id == check.user_id:
                        step.bench_user_id = False
            except (UserError, ValidationError, AccessError) as error:
                _logger.info("lab_quality_check: check on %s taken back, step %s stays: %s",
                             check.production_id.name, step.id, error)

    # ------------------------------------------------------------------ words
    @api.model
    def _when(self, value):
        """A moment as the lab says it: "14:05" today, "29 Dec 14:05" any other day."""
        if not value:
            return ''
        Station = self.env['lab.station']
        local = Station._lab_time(value)
        if local.date() == Station._lab_today():
            return local.strftime('%H:%M')
        return local.strftime('%d %b %H:%M')

    @api.model
    def _clinic(self, order):
        partner = order.partner_id
        return partner.commercial_partner_id.display_name or partner.display_name or ''

    @api.model
    def _people(self, step):
        people = step.bench_user_id | step.bench_helper_ids | step.finisher_user_id
        if not people and step.state == 'done':
            people = step.handed_over_by_id or step.accepted_by_id
        return people

    @api.model
    def _rush(self, job):
        order, line = job.sale_id, job.sale_line_id
        if order and 'priority' in order._fields and order.priority in RUSH:
            return order.priority
        return 'urgent' if line and 'is_urgent' in line._fields and line.is_urgent else ''

    @api.model
    def _arch(self, job):
        if 'ul' not in job._fields or not job.ul:
            return ''
        return dict(job._fields['ul']._description_selection(self.env)).get(job.ul, '')

    @api.model
    def _row(self, job):
        order = job.sale_id
        return {
            'id': job.id,
            'name': job.name or '',
            'order': order.name or '',
            'clinic': self._clinic(order),
            'patient': order.patient or '',
            'product': (job.product_id.name or '').strip(),
            'arch': self._arch(job),
            'rush': self._rush(job),
            'quality': job.quality_state or '',
        }

    @api.model
    def _card(self, job):
        """One work, in plain values - the fixed list the screen draws."""
        job.ensure_one()
        Station = self.env['lab.station']
        order, line = job.sale_id, job.sale_line_id
        steps = job.workorder_ids.filtered(lambda s: s.state != 'cancel').sorted(
            lambda s: (s.sequence, s.id))
        final = steps.filtered(lambda s: s.workcenter_id.sheet_position in ('check', 'packed'))
        checks = final.filtered(lambda s: s.workcenter_id.sheet_position == 'check')
        trail = []
        for step in steps - final:
            people = self._people(step)
            when = step.handed_over_at or (step.state == 'done' and step.date_finished) or False
            trail.append({
                'id': step.id,
                'name': step.workcenter_id.name or step.name or '',
                'arch': ARCH.get(step.arch, '') if 'arch' in step._fields and step.arch else '',
                'done': step.state == 'done',
                'people': ', '.join(people.mapped('name')),
                'at': self._when(when),
            })

        due = order and ('date_due' in order._fields and order.date_due
                         or order.commitment_date) or False
        due = due and fields.Date.to_date(due)
        today = Station._lab_today()
        rush = self._rush(job)
        flags = []
        if job.state == 'cancel':
            flags.append({'tone': 'danger', 'text': _("This job is cancelled.")})
        elif job.state == 'done':
            flags.append({'tone': 'info', 'text': _("This job is already closed.")})
        if rush == 'emergency':
            flags.append({'tone': 'danger', 'text': _("EMERGENCY - the patient is waiting")})
        elif rush == 'urgent':
            flags.append({'tone': 'warning', 'text': _("Urgent")})
        if order and 'is_rework' in order._fields and order.is_rework:
            flags.append({'tone': 'info', 'text': _("Rework")})
        if order and 'is_trial' in order._fields and order.is_trial:
            flags.append({'tone': 'info', 'text': _("Trial")})
        if order and 'has_amendment' in order._fields and order.has_amendment:
            flags.append({'tone': 'warning', 'text': ' '.join(part for part in (
                _("The order was amended."), order.amendment_note or '') if part)})
        if 'lab_pending' in job._fields and job.lab_pending and job.state not in CLOSED:
            flags.append({'tone': 'warning', 'text': ' '.join(part for part in (
                _("Marked as waiting."), job.lab_pending_reason or '') if part)})
        if 'lab_redo_count' in job._fields and job.lab_redo_count:
            flags.append({'tone': 'warning', 'text': ' '.join(part for part in (
                _("Started again %s time(s).", job.lab_redo_count),
                job.lab_redo_reason_id.name or '') if part)})

        notes = []
        if order:
            for name in ('instruction', 'modification', 'lab_note'):
                if name in order._fields and order[name]:
                    notes.append({'label': order._fields[name]._description_string(self.env),
                                  'text': str(order[name]).strip()})
            bag = [order._fields[name]._description_string(self.env)
                   for name in BAG if name in order._fields and order[name]]
        else:
            bag = []

        last = job.quality_check_id
        history = []
        # searched, not read off the job: a check written a moment ago sits at the END
        # of the relation as the cache holds it, and the newest has to come first
        for check in self.env['lab.quality.check'].sudo().search(
                [('production_id', '=', job.id)], limit=6):
            history.append({
                'id': check.id,
                'result': check.result,
                'by': check.user_id.name or '',
                'at': self._when(check.checked_at),
                'why': ' - '.join(part for part in (check.reason_id.name, check.note) if part),
                'back_to': ' - '.join(part for part in (
                    check.back_workcenter_id.name, check.back_user_id.name) if part),
                'undone': check.state == 'undone',
            })
        teeth = job._lab_sheet_teeth(line.teeth) if line and 'teeth' in line._fields else {}
        return {
            'id': job.id,
            'name': job.name or '',
            'order': order.name or '',
            'state': job.state,
            'state_label': dict(job._fields['state']._description_selection(self.env)).get(
                job.state, ''),
            'can_check': job.state != 'cancel',
            'can_open': self.env.user.has_group('mrp.group_mrp_user'),
            'clinic': self._clinic(order),
            'patient': order.patient or '',
            'product': (job.product_id.name or '').strip(),
            'category': job.product_id.categ_id.name or '',
            'qty': ('%.2f' % job.product_qty).rstrip('0').rstrip('.'),
            'uom': job.uom_id.name or '',
            'arch': self._arch(job),
            'teeth': teeth if any(teeth.values()) else False,
            'trays': (job.lab_trays or '') if 'lab_trays' in job._fields else '',
            'shade': job.color_scheme or '',
            'due': due and due.strftime('%d %b') or '',
            'due_state': (('overdue' if due < today else 'today' if due == today else 'later')
                          if due else ''),
            'rush': rush,
            'flags': flags,
            'notes': notes,
            'bag': ', '.join(bag),
            'steps': trail,
            # earlier benches that never scanned the work out: said, never a reason to refuse
            'open_steps': [step['name'] for step in trail if not step['done']],
            'at_final': bool(checks.filtered(lambda s: s.state in STANDING)),
            'quality': {
                'state': job.quality_state or '',
                'by': job.quality_user_id.name or '',
                'at': self._when(job.quality_date),
                'why': job.quality_note or '',
                'back_to': ' - '.join(part for part in (
                    last.back_workcenter_id.name, last.back_user_id.name) if part)
                if last and last.result == 'failed' else '',
                'can_undo': bool(last) and last.state == 'done'
                and (last.user_id == self.env.user or self._is_manager()),
            },
            'history': history,
        }
