# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError

CLOSED = ('done', 'cancel')


class OptionalStepsQuestion(Exception):
    """Raised by a hand-on the Station Board asked for, when optional steps come
    next and nobody has said which the job needs. The board catches it and asks
    (lab.station._ask_optional); nothing has been written for the hand-on yet."""

    def __init__(self, workorder):
        super().__init__(workorder.display_name)
        self.workorder = workorder


class MrpWorkorder(models.Model):
    _inherit = 'mrp.workorder'

    # Closed because the job does not need it, said by a person at the bench
    # before - not cancelled for any other reason. A skipped step stays on the job
    # (the case's history shows it was considered) and the chain goes round it.
    lab_skipped = fields.Boolean('Skipped', readonly=True, copy=False)
    lab_skipped_by_id = fields.Many2one('res.users', 'Skipped By', readonly=True, copy=False)
    lab_skipped_at = fields.Datetime('Skipped On', readonly=True, copy=False)

    # ------------------------------------------------------------ the choice
    def _lab_optional_after(self):
        """The optional steps that come right after this one in its chain (the same
        arch), in order, up to the first step that is not optional. A step already
        skipped is among them - it can be brought back - and so is one not started;
        a step somebody has taken or finished ends them: the job is past choosing
        there. Read elevated: the benches after this one are usually not the
        reader's."""
        self.ensure_one()
        this = self.sudo()
        production = this.production_id
        if not production:
            return this.browse()
        arch = this.arch if 'arch' in this._fields else False
        mine = (this.sequence, this.id)
        later = production.workorder_ids.filtered(
            lambda w: (w.sequence, w.id) > mine and (not arch or w.arch == arch)
        ).sorted(lambda w: (w.sequence, w.id))
        run = this.browse()
        for step in later:
            if step.state == 'cancel' and not step.lab_skipped:
                continue        # cancelled for its own reason: not a choice to make
            if not step.workcenter_id.optional_step:
                break
            if step.state in ('progress', 'done') or step.accepted_at:
                break
            run |= step
        return run

    def _lab_after_optional(self, run=None):
        """The first step the job goes to after the optional ones, whatever is
        chosen: the next step of the chain that is not among them."""
        self.ensure_one()
        this = self.sudo()
        run = this._lab_optional_after() if run is None else run
        last = (run[-1:] or this)
        arch = this.arch if 'arch' in this._fields else False
        return this.production_id.workorder_ids.filtered(
            lambda w: (w.sequence, w.id) > (last.sequence, last.id)
            and w.state not in CLOSED and (not arch or w.arch == arch)
        ).sorted(lambda w: (w.sequence, w.id))[:1]

    def _lab_choose_optional(self, keep_ids):
        """This step is about to hand the job on: of the optional steps that come
        next, keep `keep_ids` and skip the others. A skipped step chosen again comes
        back. Said on the job, every time, in the person's name. Returns (kept,
        skipped)."""
        self.ensure_one()
        this = self.sudo()
        run = this._lab_optional_after()
        wanted = {int(i) for i in (keep_ids or [])}
        keep = run.filtered(lambda w: w.id in wanted)
        skip = run - keep
        back = keep.filtered('lab_skipped')
        out = skip.filtered(lambda w: not w.lab_skipped)
        if back:
            back._lab_unskip()
        if out:
            out.write({'lab_skipped': True, 'lab_skipped_by_id': self.env.uid,
                       'lab_skipped_at': fields.Datetime.now()})
            out.action_cancel()
        if back or out:
            this.production_id._link_workorders_and_moves()
        if run and this.production_id:
            none = _('none')    # here, not in names(): _() reads the caller's frame

            def names(steps):
                return ', '.join(steps.mapped('workcenter_id.name')) or none
            this.production_id.message_post(body=Markup('%s<br/>%s<br/>%s') % (
                _("After %(step)s, %(who)s chose the optional steps:",
                  step=this.workcenter_id.display_name, who=self.env.user.name),
                _("Needed: %s", names(keep)),
                _("Skipped: %s", names(skip))))
        return keep, skip

    def _lab_unskip(self):
        """Back on the job: waiting again, the skip forgotten. The caller links the
        chain again (`mrp.production._link_workorders_and_moves`)."""
        skipped = self.filtered(lambda w: w.lab_skipped)
        skipped.write({'lab_skipped': False, 'lab_skipped_by_id': False,
                       'lab_skipped_at': False})
        # State on its own, after the flag: core reads the state as it stands at the
        # start of a write.
        skipped.filtered(lambda w: w.state == 'cancel').write({'state': 'blocked'})
        return skipped

    def action_lab_bring_back(self):
        """The office's undo of a skip, from the manufacturing order: only while the
        job has not gone past the step - then it is simply the next thing to do."""
        for step in self:
            this = step.sudo()
            if not this.lab_skipped:
                raise UserError(_("%s was not skipped.", step.display_name))
            production = this.production_id
            if production.state in ('done', 'cancel'):
                raise UserError(_("%s is closed.", production.name))
            arch = this.arch if 'arch' in this._fields else False
            gone = production.workorder_ids.filtered(
                lambda w: (w.sequence, w.id) > (this.sequence, this.id)
                and (not arch or w.arch == arch)
                and (w.state in ('progress', 'done') or w.accepted_at))
            if gone:
                raise UserError(_(
                    "%(step)s cannot come back: the job has already been taken at "
                    "%(where)s, after it. Start the case again from the board if it "
                    "really needs it.",
                    step=this.workcenter_id.display_name,
                    where=gone.sorted(lambda w: (w.sequence, w.id))[0].workcenter_id.display_name))
            this._lab_unskip()
            production._link_workorders_and_moves()
            production.message_post(body=_("%(step)s brought back by %(who)s.",
                                           step=this.workcenter_id.display_name,
                                           who=self.env.user.name))
        return True

    # ------------------------------------------------------------ the hand-on
    def action_station_handover(self):
        # Asked for by the board only (lab.station): a hand-on from anywhere else -
        # a machine run, the office, a test - keeps every step, so nothing is ever
        # skipped without a person choosing it.
        if self.env.context.get('lab_ask_optional') and len(self) == 1 \
                and self.state not in CLOSED and self.accepted_at \
                and self._lab_optional_after():
            raise OptionalStepsQuestion(self)
        return super().action_station_handover()

    # ------------------------------------------------------------ start again
    def _lab_reset_for_redo(self):
        # The whole case again: every step it may need is offered again.
        if self.lab_skipped:
            self._lab_unskip()
        return super()._lab_reset_for_redo()
