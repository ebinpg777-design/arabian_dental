# -*- coding: utf-8 -*-
import logging
from datetime import timedelta

from odoo import _, api, fields, models

from .stock_picking import CLOSABLE

_logger = logging.getLogger(__name__)


class MrpProduction(models.Model):
    """A job you can point a camera at.

    The station board's scan resolves a manufacturing reference, so the code printed on
    the job card IS the reference — no second numbering scheme for the bench to know
    about, and an existing job card with the MO number on it already works.
    """
    _inherit = 'mrp.production'

    qr_image = fields.Binary('Job QR', compute='_compute_qr_image')

    # TWO PIECES, TWO JOBS. A case sold as "UL" is one appliance in two
    # parts: the upper and the lower are bent, acrylised, trimmed and
    # polished separately, often days apart, and either can be remade
    # without the other. One chain of work orders made that impossible - the
    # bench could not hand on the upper while the lower was still at the
    # wire. The routing is therefore doubled into an UPPER chain and a LOWER
    # chain, banded so that walking one arch never steps into the other.
    #
    # The lower chain starts a hundred on, or as many hundreds as it takes to
    # clear the upper chain, which keeps the two apart under every ordering that
    # reads (sequence, id). (client, 2026-09-12) A hundred was wider than any
    # routing when the routings were six steps; the acrylic sheet is thirteen rows
    # now, numbered past a hundred, and a lower chain a flat hundred on landed on
    # the upper chain's numbers. Core renumbers the whole job when two steps share
    # a number (mrp.workorder.create), which shuffled the two arches together.
    # (2026-12-01)
    ARCH_BAND = 100

    @api.depends('name')
    def _compute_qr_image(self):
        for mo in self:
            # Odoo 20: a Binary takes a base64 str (or BinaryValue), never bytes.
            mo.qr_image = self.env['mrp.workcenter']._qr_png(mo.name).decode() if mo.name else False

    def action_confirm(self):
        """Confirm, then give a two-arch case its second chain.

        AFTER the confirmation, deliberately. Core rebuilds `workorder_ids`
        from the routing only while the job is draft (mrp_production.py, the
        `if production.state != 'draft': continue` at the top of
        `_compute_workorder_ids`), so a chain added here cannot be collapsed
        or deleted by that recompute - which matters, because the two chains
        share their operations and that compute keys work orders by
        `operation_id`. (client, 2026-09-12)
        """
        res = super().action_confirm()
        self._lab_split_arches()
        return res

    def _lab_split_arches(self):
        """Turn one chain of steps into an Upper chain and a Lower chain.

        Only for a case the order says is UL, only once (a job that already
        carries an arch has been through here), and never for a case whose
        routing is empty - a job that is only a quantity has nothing to
        split. Re-runnable by construction, which is what lets the same
        method fix the jobs already on the floor.
        """
        Workorder = self.env['mrp.workorder']
        made = Workorder.browse()
        for production in self:
            if production.ul != 'ul':
                continue
            steps = production.workorder_ids.sorted(lambda w: (w.sequence, w.id))
            if not steps or any(step.arch for step in steps):
                continue
            steps.arch = 'upper'
            numbers = steps.mapped('sequence')
            band = self.ARCH_BAND
            while max(numbers) >= min(numbers) + band:
                band += self.ARCH_BAND
            for step in steps:
                made |= Workorder.create({
                    'name': step.name,
                    'production_id': production.id,
                    'workcenter_id': step.workcenter_id.id,
                    'operation_id': step.operation_id.id or False,
                    'duration_expected': step.duration_expected,
                    'sequence': step.sequence + band,
                    'state': step.state,
                    'arch': 'lower',
                })
        return made

    # ------------------------------------------------------------------ speed
    def _calculate_expected_finished_date(self, date_start):
        """No walk through the bench calendars for an expected finish.

        Core finds the first free slot on each step's bench, step by step, to say
        when a job would end if it were planned. The lab does not plan jobs (sale_custom
        stopped planning at confirm, 2026-11-23), and the walk was a quarter of every
        order confirm since each product got its steps: 60 slot searches for an order
        of two crowns. Returning False is core's own "cannot tell" answer, and core
        then takes the start plus the steps' minutes. (client, 2026-11-25: "fix the
        loading issues")
        """
        return False

    @api.depends('state', 'reservation_state', 'move_raw_ids', 'move_raw_ids.state',
                 'move_raw_ids.product_uom_qty')
    def _compute_components_availability(self):
        """Material available or not, from what is reserved or on hand - not core's
        dated forecast.

        Core builds the stock forecast of every material on the job to say "Exp Nov
        28" or "Late": for the lab's materials - wax, plaster, alloy, used by every
        open job - that is the forecast of over a thousand open lines, rebuilt each
        time a job is opened (three seconds a form on live). The lab draws material
        from the shelf, not against dated receipts, so the date said nothing; whether
        it is there still says something. (client, 2026-11-25)
        """
        running = self.filtered(lambda p: p.state not in ('cancel', 'done', 'draft'))
        (self - running).components_availability = False
        (self - running).components_availability_state = False
        moves = running.move_raw_ids.filtered(
            lambda m: m.state not in ('done', 'cancel') and m.product_id.is_storable)
        free = {product.id: product.free_qty for product in moves.product_id}
        for production in running:
            short = any(
                move.state != 'assigned'
                and move.product_id.uom_id.compare(
                    free.get(move.product_id.id, 0.0) + move.quantity, move.product_qty) < 0
                for move in moves.filtered(lambda m: m.raw_material_production_id == production))
            production.components_availability_state = 'unavailable' if short else 'available'
            production.components_availability = _('Not Available') if short else _('Available')

    def action_print_job_labels(self):
        return self.env.ref(
            'lab_workcenter_scan.action_report_job_label').report_action(self)

    def _compute_state(self):
        """Keep a job out of "To Close" while any step is still on a bench.

        Core's rule is that a job with work orders is only ready to close once every
        one of them is done or cancelled — but it cannot always see them. Two of core's
        own computes write inside themselves (`mrp.workorder._compute_state` calls
        `write`), and `mrp.production.state` depends on `workorder_ids.state` while
        `mrp.workorder.production_state` is related back to `mrp.production.state`.
        That circle means `_compute_state` sometimes runs against a moment where
        `workorder_ids` reads empty, and the branch meant for jobs that HAVE no work
        orders fires instead:

            elif not production.workorder_ids and ... qty_producing >= product_qty:
                production.state = 'to_close'

        `qty_producing` is already the full quantity by then, because `button_start`
        sets it on the FIRST step (`if wo.qty_producing == 0: wo.qty_producing =
        wo.qty_remaining`). So accepting step one is enough to strand the whole job in
        "To Close" with four steps still to do, and the stored value never corrects
        itself because nothing dirties it again.

        The station reads that state to decide what a bench may pick up, so a job that
        claims to be finished drops out of scanning altogether. Rather than reorder
        core's computes, the invariant is restated here: with work orders present and
        any of them still open, the job is not closeable. (client, 2026-08-29)

        The steps are counted in SQL when the relation reads empty. An earlier version
        of this asked `production.workorder_ids` — the very relation whose blank reading
        causes the misfire — so it went blind at exactly the moment it was needed and
        two jobs still reached the floor stranded. (client, 2026-09-09)

        And no step closes a job either, not even the last one. In this lab a case is
        closed by its DELIVERY - the picking marks its jobs done when it goes out, and
        the backlog cron does the same for what went out before that rule existed. So
        "To Close" was a state nothing here ever moved a job out of: the bench had
        finished, the case had not left the building, and the job sat in a limbo the
        scanning board treats as finished and will not show. A job with steps therefore
        never reads To Close; it stays in progress until the delivery closes it.
        (client, 2026-09-09)
        """
        super()._compute_state()
        stranded = self.filtered(
            lambda p: p.state == 'to_close' and isinstance(p.id, int))
        if not stranded:
            return
        steps = stranded._lab_step_states()
        for production in stranded:
            states = steps.get(production.id)
            # No steps at all is core's other branch and none of our business: a job
            # that is only a quantity is closeable the moment the quantity is made.
            if not states:
                continue
            production.state = production._lab_open_state(states)

    def _lab_step_states(self):
        """The state of every step of these jobs, seen past the empty relation.

        `workorder_ids` is authoritative when it holds anything — it can carry states
        this transaction has not written down yet. It is only when it reads blank that
        the rows are counted in SQL, because a job whose steps have vanished from the
        relation is precisely the case the caller exists to catch.
        """
        by_job, blank = {}, []
        for production in self:
            workorders = production.workorder_ids
            if workorders:
                by_job[production.id] = workorders.mapped('state')
            else:
                blank.append(production.id)
        if blank:
            self.env.cr.execute(
                "SELECT production_id, state FROM mrp_workorder "
                "WHERE production_id IN %s", (tuple(blank),))
            for job_id, state in self.env.cr.fetchall():
                by_job.setdefault(job_id, []).append(state)
        return by_job

    def _lab_open_state(self, states):
        """The state a job with unfinished steps should be reading.

        Core's own test for "work has begun", so a corrected job lands on the state it
        would have had if the branch had never misfired.
        """
        self.ensure_one()
        # Odoo 20 dropped `qty_producing` from this test (it no longer means work
        # began), so it is dropped here too.
        if (any(s in ('progress', 'done') for s in states)
                or any(self.move_raw_ids.mapped('picked'))):
            return 'progress'
        return 'confirmed'

    # ------------------------------------------------------------ closing finished work
    # Two ways a job is finished and still sitting open, neither of which the
    # delivery rule catches. (client, 2026-09-25)
    #
    # The lab asked for these as a scheduler rather than as hooks, and that is
    # the right shape: both are statements about a job that became true some
    # time ago - the last step was scanned, the invoice aged past its grace -
    # and neither has a moment to hang an override on.
    CLOSE_FINISHED_PARAM = 'lab_workcenter_scan.close_finished_mo'
    CLOSE_INVOICED_DAYS_PARAM = 'lab_workcenter_scan.close_invoiced_days'
    CLOSE_BATCH_PARAM = 'lab_workcenter_scan.close_finished_batch'

    @api.model
    def _lab_close_finished_enabled(self):
        """On unless the lab says otherwise.

        A key nobody has saved reads empty (Odoo 20's get_str: '', where 19's
        get_param gave False and str(False) is 'False'), so a naive read would
        turn the default off.
        """
        raw = self.env['ir.config_parameter'].sudo().get_str(
            self.CLOSE_FINISHED_PARAM)
        if raw in (None, False, ''):
            return True
        return str(raw).strip().lower() not in ('false', '0')

    @api.model
    def _lab_close_finished_settings(self):
        """(grace days before an invoiced job closes, jobs per run)."""
        get = self.env['ir.config_parameter'].sudo().get_str

        def number(key, default):
            raw = get(key)
            if raw in (None, False, ''):
                return default
            try:
                return int(float(raw))
            except (TypeError, ValueError):
                return default
        return (number(self.CLOSE_INVOICED_DAYS_PARAM, 2),
                number(self.CLOSE_BATCH_PARAM, 500))

    def _lab_every_step_done(self):
        """The jobs here whose every step has been scanned through.

        Read through `_lab_step_states`, NEVER by asking the relation
        directly: `workorder_ids` reads blank inside core's circular compute
        (see _lab_repair_premature_to_close), and `all()` over an empty list
        is True - so the obvious one-liner would close a job with five open
        steps precisely when the bug that hides them is biting. A job with no
        steps AT ALL is not "all its steps are done" either; it is a job nobody
        gave any work to, and it is left for the delivery rule.
        """
        states = self._lab_step_states()
        return self.filtered(
            lambda job: states.get(job.id)
            and all(s in ('done', 'cancel') for s in states[job.id])
            and any(s == 'done' for s in states[job.id]))

    def _lab_invoiced_and_settled(self, grace_days):
        """The jobs here whose order is fully invoiced and past its grace.

        The wait is the point. An invoice raised this morning can still be
        corrected, credited or re-issued this afternoon, and a job closed
        underneath that is work the lab can no longer put back. Only once the
        paperwork has stood untouched for `grace_days` is the case treated as
        over.
        """
        if grace_days < 0 or not self:
            return self.browse()
        cutoff = fields.Date.context_today(self) - timedelta(days=grace_days)
        settled = self.browse()
        for job in self:
            order = job.sale_id
            if not order or order.invoice_status != 'invoiced':
                continue
            bills = order.invoice_ids.filtered(
                lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
            # No posted bill means "nothing to be late about", not "settled".
            if not bills:
                continue
            if all(b.create_date and b.create_date.date() <= cutoff for b in bills):
                settled |= job
        return settled

    @api.model
    def _cron_close_finished_jobs(self):
        """Close what the floor and the office have both finished with.

        Batched on purpose: the first run on a lab that has never had this meets
        a backlog - 1,506 of 3,479 open jobs on the live database - and one
        transaction that long is a lock nobody wants across a working day. It
        drains over successive runs instead.
        """
        if not self._lab_close_finished_enabled():
            return 0
        grace_days, batch = self._lab_close_finished_settings()
        Production = self.sudo()
        candidates = Production.search(
            [('state', 'in', CLOSABLE)], order='date_start, id')
        if not candidates:
            return 0
        steps_done = candidates._lab_every_step_done()
        due = steps_done | candidates._lab_invoiced_and_settled(grace_days)
        closed = 0
        for job in due[:batch]:
            # No finished_on: unlike the delivery rule there is no shipping date
            # to borrow, and dating a close by the invoice would put the job's
            # finish before its last step. Now is the honest answer.
            #
            # The chatter says WHY: the shared close otherwise writes "delivered to
            # the doctor", which neither rule here knows to be true.
            note = (_("Closed automatically: every step of this job is done.")
                    if job in steps_done else
                    _("Closed automatically: the order is invoiced and the invoice "
                      "has stood %s day(s) unchanged.", grace_days))
            if job._lab_mark_done_quietly(note=note):
                closed += 1
        if closed:
            _logger.info("lab_workcenter_scan: closed %s finished job(s) of %s due",
                         closed, len(due))
        return closed

    @api.model
    def _lab_repair_premature_to_close(self, job_ids=None):
        """Put back any job stored as "To Close" while a step is still open.

        The compute above closes the hole for jobs it is asked about, but a job already
        stranded is stranded for good: nothing dirties `state` again, and until it is
        rewritten the floor sees a finished job it cannot work on. So the correction is
        also available as a plain pass over the stored rows — run by the scan, and by
        the migration, where everything has been written down and there is no compute
        to be blinded by.

        Returns the jobs it moved.
        """
        Production = self.env['mrp.production'].sudo()
        domain = [('state', '=', 'to_close')]
        if job_ids is not None:
            if not job_ids:
                return Production.browse()
            domain.append(('id', 'in', list(job_ids)))
        stranded = Production.search(domain)
        moved = Production.browse()
        for production in stranded:
            states = production.workorder_ids.mapped('state')
            # Steps all finished counts too: a job with steps is never To Close in
            # this lab, whichever step was the last. (client, 2026-09-09)
            if not states:
                continue
            corrected = production._lab_open_state(states)
            # Written, not assigned: `state` is stored-computed, and the point of this
            # pass is that no recompute is coming to save the row.
            production.write({'state': corrected})
            moved |= production
        return moved


class MrpProductionTracking(models.Model):
    """Everything this job is connected to, reachable from the job.

    A manufacturing order sits in the middle of the chain — the order that sold it, the
    visit that collected it, the clinic it goes back to, the operations that make it —
    and until now none of those were one click away in either direction.
    """
    _inherit = 'mrp.production'

    workorder_open_count = fields.Integer(compute='_compute_tracking')
    # A BOOLEAN, not a Many2one to lab.visit. Declaring the comodel would make this
    # manufacturing module require the field-work app — `Field ... with unknown
    # comodel_name` at load if it is absent. The button resolves the record when it is
    # pressed, so the link exists when the field app does and simply is not shown when
    # it does not.
    has_field_visit = fields.Boolean(compute='_compute_tracking')
    clinic_id = fields.Many2one(
        'res.partner', compute='_compute_tracking', string='Clinic')

    def _compute_tracking(self):
        for mo in self:
            order = mo.sale_id if 'sale_id' in mo._fields else False
            mo.workorder_open_count = len(mo.workorder_ids.filtered(
                lambda w: w.state not in ('done', 'cancel')))
            mo.has_field_visit = bool(
                order and 'visit_id' in order._fields and order.visit_id)
            mo.clinic_id = order.partner_id if order else False

    def _field_visit(self):
        self.ensure_one()
        order = self.sale_id if 'sale_id' in self._fields else False
        if order and 'visit_id' in order._fields:
            return order.visit_id
        return None

    def action_view_open_workorders(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Operations Left'),
            'res_model': 'mrp.workorder', 'view_mode': 'list,form',
            'domain': [('production_id', '=', self.id),
                       ('state', 'not in', ('done', 'cancel'))],
        }

    def action_view_visit(self):
        self.ensure_one()
        visit = self._field_visit()
        if not visit:
            return False
        return {
            'type': 'ir.actions.act_window', 'res_model': visit._name,
            'res_id': visit.id, 'view_mode': 'form',
        }

    def action_view_clinic(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'res.partner',
            'res_id': self.clinic_id.id, 'view_mode': 'form',
        }


class MrpProductionCaseColumns(models.Model):
    """The case behind the job, and every bench it passes through.

    A list of manufacturing orders named by product and reference is unreadable
    on this floor: the lab says a job out loud by its sales order, its doctor
    and its patient. The same four columns the Work Orders list already carries,
    on the jobs themselves. (client, 2026-09-25)
    """
    _inherit = 'mrp.production'

    # No customer field here: `MrpProductionTracking.clinic_id` above already
    # computes `sale_id.partner_id`, and two fields with one meaning is a trap
    # in a filter and worse in an export.
    #
    # Not stored: a related over a table this size is a migration, and a list
    # reads these rather than sorts by them. Same reasoning as the work order's
    # own case columns.
    patient = fields.Char(
        related='sale_id.patient', string='Patient', readonly=True)
    order_date = fields.Date(
        compute='_compute_order_date', string='Ordered',
        help="The day the case was ordered, in the lab's own time.")

    @api.depends('sale_id.date_order')
    def _compute_order_date(self):
        # The DAY, in the lab's time, not the order's UTC timestamp: the list is
        # read for which day a case came in, and a midnight-UTC boundary puts a
        # 9pm order on tomorrow's date.
        for mo in self:
            when = mo.sale_id.date_order if 'sale_id' in mo._fields else False
            mo.order_date = self.env['lab.station']._lab_time(when).date() \
                if when else False

    # EVERY bench this job passes through, so the list can be filtered by one.
    # A many2many and not "the bench it is at now": the question the floor asks
    # is "how many jobs are to be done or have been done in Ceramic", and a job
    # routed Wax Up -> CAD/CAM -> Metal -> Ceramic is all four departments'
    # business in turn. Stored, because a search panel filters and counts in
    # SQL and cannot do either through a computed field that is not there.
    workcenter_ids = fields.Many2many(
        'mrp.workcenter', 'mrp_production_workcenter_rel',
        'production_id', 'workcenter_id',
        string='Work Centres', compute='_compute_workcenter_ids',
        store=True, readonly=True,
        help="Every work centre this job has an operation at.")

    @api.depends('workorder_ids.workcenter_id')
    def _compute_workcenter_ids(self):
        for mo in self:
            mo.workcenter_ids = mo.workorder_ids.workcenter_id
