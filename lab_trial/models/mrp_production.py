# -*- coding: utf-8 -*-
"""The jobs of a trial.

The job the bench holds becomes the TRIAL job - same number, same job sheet,
same steps done - and belongs to the Trial order from then on. The case's order
gets a FRESH job for the same line: the final work, which waits for the
doctor's word (`lab_trial_wait_id`) off every bench, and goes on from the step
the department chooses when the word comes.
"""
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError

OPEN = ('done', 'cancel')


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    lab_trial_wait_id = fields.Many2one(
        'sale.order', 'Waiting for Trial', copy=False, readonly=True,
        index='btree_not_null', ondelete='set null',
        help="The final work of a case whose trial is out: nobody works on it until "
             "the department records the doctor's word on that trial.")

    # ------------------------------------------------------------------ close
    def button_mark_done(self):
        """A trial's job takes no material out of stock, whoever closes it.

        The trial is the case's own piece part-way through: the bench sends the
        work in hand, and the case's fresh job carries the same bill of materials
        again. Closing the trial's job the ordinary way took the whole bill out of
        stock for a piece that had only been designed, and the case's job took it
        a second time. So the materials a trial's job has not taken are left in
        stock - the case's own job takes them, once."""
        trials = self.filtered(lambda job: job.sudo().sale_id.trial_of_id)
        if not trials:
            return super().button_mark_done()
        materials = trials.sudo().move_raw_ids.filtered(lambda m: m.state not in OPEN)
        if materials:
            materials.write({'picked': False, 'quantity': 0})
        res = super(MrpProduction, trials.with_context(skip_raw_moves=True)).button_mark_done()
        rest = self - trials
        if rest:
            res = super(MrpProduction, rest).button_mark_done()
        return res

    # ------------------------------------------------------------------ steps
    def _lab_trial_chains(self):
        """The job's steps, one list per piece (arch), in route order."""
        self.ensure_one()
        chains = defaultdict(list)
        for step in self.workorder_ids.sorted(lambda w: (w.sequence, w.id)):
            chains[step.arch or ''].append(step)
        return chains

    @staticmethod
    def _lab_trial_index(chain, step, last):
        """Where `step` stands in `chain`: itself, else the same bench (last or first
        time it comes), else by its place in the route."""
        if step in chain:
            return chain.index(step)
        same = [i for i, w in enumerate(chain) if w.workcenter_id == step.workcenter_id]
        if same:
            return same[-1] if last else same[0]
        before = [i for i, w in enumerate(chain) if w.sequence <= step.sequence]
        if last:
            return before[-1] if before else -1
        return before[-1] + 1 if before else 0

    def _lab_trial_cut_after(self, step, keep):
        """The trial goes out after `step`: every open step after it - on each piece -
        comes off, except the benches it still passes on its way out (`keep`) and a
        step somebody has already taken. Returns the steps cancelled."""
        self.ensure_one()
        cut = self.env['mrp.workorder']
        for chain in self._lab_trial_chains().values():
            at = self._lab_trial_index(chain, step, last=True)
            for later in chain[at + 1:]:
                if later.state in OPEN or later.accepted_at or later.workcenter_id in keep:
                    continue
                cut |= later
        if cut:
            cut.sudo().action_cancel()
        return cut

    def _lab_trial_cut_before(self, step):
        """The final work goes on from `step`: every open step before it - on each
        piece - is covered by the trial and comes off. Returns them."""
        self.ensure_one()
        cut = self.env['mrp.workorder']
        for chain in self._lab_trial_chains().values():
            at = self._lab_trial_index(chain, step, last=False)
            for earlier in chain[:max(at, 0)]:
                if earlier.state in OPEN or earlier.accepted_at:
                    continue
                cut |= earlier
        if cut:
            cut.sudo().action_cancel()
        return cut

    def _lab_trial_restore(self, steps):
        """Put cancelled steps back, waiting: an undone trial gives the job its route
        back. The floor reads a piece as standing at its first unfinished step, so
        waiting is all they need to be."""
        for step in steps.sudo().filtered(lambda w: w.state == 'cancel'):
            step.write({'state': 'blocked'})

    # ------------------------------------------------------------------ the swap
    def _lab_trial_swap(self, other):
        """Exchange what ties each job to its order - the order line, the source,
        the stock references and where the finished piece goes - so the job in the
        bench's hand belongs to the other order and the other job to this one.

        Everything else stays with the job: its number, its steps, who did them.
        """
        self.ensure_one()
        other.ensure_one()
        jobs = (self | other).sudo()
        a, b = jobs[0], jobs[1]

        def piece(job):
            return job.move_finished_ids.filtered(
                lambda m: m.product_id == job.product_id and m.state not in OPEN)

        a_move, b_move = piece(a), piece(b)
        a_vals = {'sale_line_id': a.sale_line_id.id, 'origin': a.origin,
                  'reference_ids': a.reference_ids.ids}
        b_vals = {'sale_line_id': b.sale_line_id.id, 'origin': b.origin,
                  'reference_ids': b.reference_ids.ids}
        a_dest, b_dest = a_move.move_dest_ids, b_move.move_dest_ids
        a_refs, b_refs = a_move.reference_ids, b_move.reference_ids
        a.write({'sale_line_id': b_vals['sale_line_id'], 'origin': b_vals['origin'],
                 'reference_ids': [fields.Command.set(b_vals['reference_ids'])]})
        b.write({'sale_line_id': a_vals['sale_line_id'], 'origin': a_vals['origin'],
                 'reference_ids': [fields.Command.set(a_vals['reference_ids'])]})
        if a_move:
            a_move.write({'sale_line_id': b_vals['sale_line_id'],
                          'move_dest_ids': [fields.Command.set(b_dest.ids)],
                          'reference_ids': [fields.Command.set(b_refs.ids)]})
        if b_move:
            b_move.write({'sale_line_id': a_vals['sale_line_id'],
                          'move_dest_ids': [fields.Command.set(a_dest.ids)],
                          'reference_ids': [fields.Command.set(a_refs.ids)]})

    # ------------------------------------------------------------------ guards
    def action_lab_resume(self):
        # Waiting for a trial is ended by the trial's feedback, which also says
        # where the work goes on from. A plain Resume would put the job back at its
        # first step with nothing decided.
        waiting = self.filtered('lab_trial_wait_id')
        if waiting:
            raise UserError(_(
                "%(job)s waits for the doctor's word on %(trial)s. Record the trial's "
                "feedback instead: it also says where the work goes on from.",
                job=waiting[0].name, trial=waiting[0].lab_trial_wait_id.name))
        return super().action_lab_resume()

    def action_view_lab_trial(self):
        self.ensure_one()
        trial = self.lab_trial_wait_id or (self.sale_id if self.sale_id.trial_of_id else False)
        if not trial:
            return False
        return {'type': 'ir.actions.act_window', 'res_model': 'sale.order',
                'view_mode': 'form', 'res_id': trial.id}
