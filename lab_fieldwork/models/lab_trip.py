# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

VEHICLES = [('bike', 'Two Wheeler'), ('car', 'Four Wheeler'), ('public', 'Public Transport')]


class LabTrip(models.Model):
    """A day's travel: two odometer readings and what the lab owes for it.

    One record per person per day, enforced by a constraint. That single rule removes a
    whole class of confusion — there is never a question of which trip today's
    kilometres belong to, and the executive cannot accidentally open a second one.
    """
    _name = 'lab.trip'
    _description = 'Day Trip'
    _order = 'date desc, id desc'
    _inherit = ['lab.lock.mixin', 'lab.own.record.mixin', 'mail.thread']

    _lock_states = ('approved', 'cancel')
    _lock_exempt_fields = ('note',)
    _lock_bypass_groups = ('lab_fieldwork.group_fieldwork_manager',)

    name = fields.Char(default=lambda self: _('New'), copy=False, readonly=True)
    state = fields.Selection(
        [('draft', 'Not Started'), ('open', 'On the Road'), ('closed', 'Submitted'),
         ('approved', 'Approved'), ('cancel', 'Cancelled')],
        default='draft', required=True, tracking=True, copy=False)

    user_id = fields.Many2one(
        'res.users', string='Executive',
        domain="[('fw_is_field_person', '=', True)]", required=True, index=True,
        default=lambda self: self.env.user, tracking=True)
    date = fields.Date(required=True, index=True,
                       default=fields.Date.context_today, tracking=True)
    vehicle = fields.Selection(VEHICLES, default='bike', required=True)

    odo_start = fields.Float('Start Reading', tracking=True)
    odo_end = fields.Float('End Reading', tracking=True)
    photo_start = fields.Image('Start Photo', max_width=1024, max_height=1024)
    photo_end = fields.Image('End Photo', max_width=1024, max_height=1024)

    distance = fields.Float('Distance (km)', compute='_compute_distance', store=True)
    rate = fields.Float('Rate / km', compute='_compute_rate', store=True, readonly=False)
    amount = fields.Monetary('Claim', compute='_compute_amount', store=True,
                             currency_field='currency_id')
    # Which kilometres the day is paid on: the executive's own choice, until the claim
    # is approved. Both figures stay on the record for the approver. (client, 2026-12-31)
    km_source = fields.Selection(
        [('travel', 'Travel (odometer)'), ('gps', 'GPS (phone)')], string='Paid On',
        default='travel', required=True, tracking=True, copy=False)
    claim_km = fields.Float('Paid Distance (km)', compute='_compute_amount', store=True)
    note = fields.Text('Remarks')
    # The day's distance as the phone's trail measured it, beside the odometer claim
    # (the live layer, 2026-10-19). A claim of 48 km on a trail of 31 km is a question
    # for the approver, not a verdict: a trail has gaps whenever the app was closed.
    gps_km = fields.Float('Distance (phone trail)', digits=(8, 1), readonly=True,
                          compute='_compute_gps_km', store=True)
    km_variance_pct = fields.Float(
        'Claim vs Trail (%)', digits=(6, 0), compute='_compute_gps_km', store=True,
        help="How far the odometer claim exceeds the phone trail. Blank when the day "
             "recorded no trail.")
    auto_closed = fields.Boolean(readonly=True, copy=False,
                                 help="Submitted by the end-of-day job, not by the executive.")
    auto_close_failed = fields.Boolean(
        readonly=True, copy=False, string='Left Open',
        help="Still on the road at the end of the day with no closing reading.")

    visit_count = fields.Integer(compute='_compute_visits')
    # What the day's travel actually produced. A trip that costs the lab money and a
    # trip that brought back eleven cases should not look identical on the form the
    # manager approves.
    case_count = fields.Integer(compute='_compute_visits', string='Cases')
    case_value = fields.Monetary(compute='_compute_visits', string='Case Value',
                                 currency_field='currency_id')
    collected_total = fields.Monetary(compute='_compute_visits', string='Collected',
                                      currency_field='currency_id')
    can_edit_rate = fields.Boolean(compute='_compute_can_edit_rate')
    approved_by = fields.Many2one('res.users', readonly=True, copy=False)
    # Who pressed Cancel and where the trip stood then. An executive may take back
    # their own Cancel, and Reset puts the trip back where it was: a day cancelled
    # On the Road comes back On the Road with both readings, needing only End the
    # Day. (client, 2026-12-23: "reset button is not showing to executives")
    cancelled_by = fields.Many2one('res.users', readonly=True, copy=False)
    cancelled_from = fields.Selection(
        [('draft', 'Not Started'), ('open', 'On the Road'), ('closed', 'Submitted'),
         ('approved', 'Approved')], readonly=True, copy=False)
    can_reset = fields.Boolean(compute='_compute_can_reset')
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id', readonly=True)

    _one_per_day = models.Constraint(
        'unique(user_id, date, company_id)',
        'There is already a trip for this person on this date.')

    @api.depends('vehicle')
    def _compute_rate(self):
        params = self.env['ir.config_parameter'].sudo()
        rates = {
            'bike': float(params.get_str('lab_fieldwork.rate_bike', 4.0)),
            'car': float(params.get_str('lab_fieldwork.rate_car', 9.0)),
            'public': float(params.get_str('lab_fieldwork.rate_public', 0.0)),
        }
        for trip in self:
            trip.rate = rates.get(trip.vehicle, 0.0)

    @api.depends('odo_start', 'odo_end')
    def _compute_distance(self):
        for trip in self:
            trip.distance = max(0.0, (trip.odo_end or 0.0) - (trip.odo_start or 0.0))

    # Apart from the distance: the trail is measured again whenever that moves, and
    # choosing what to be paid on must not touch either measurement.
    @api.depends('distance', 'rate', 'km_source', 'gps_km')
    def _compute_amount(self):
        for trip in self:
            if trip.km_source != 'gps':
                trip.claim_km = trip.distance
            elif trip.state == 'approved':
                # the trail is read again long after the day; what was signed stays
                trip.claim_km = trip.claim_km
            else:
                trip.claim_km = trip.gps_km
            trip.amount = trip.claim_km * (trip.rate or 0.0)

    @api.depends('user_id', 'date', 'state', 'distance')
    def _compute_gps_km(self):
        figures = self._gps_km_figures()
        for trip in self:
            trip.gps_km, trip.km_variance_pct = figures[trip.id]

    def _gps_km_figures(self):
        """{trip id: (gps_km, km_variance_pct)} as the day's trail measures them."""
        Ping = self.env['lab.location.ping'].sudo()
        # the day's travel km when the caller already read the day (a batch, the upgrade)
        known = self.env.context.get('fw_trail_km') or {}
        figures = {}
        for trip in self:
            key = '%s/%s' % (trip.user_id.id, fields.Date.to_string(trip.date)) if trip.date else None
            if key in known:
                km = known[key]
            else:
                km = Ping._trail_km_for(trip.user_id, trip.date) if trip.user_id and trip.date else 0.0
            figures[trip.id] = (round(km, 1), round((trip.distance - km) / km * 100.0)
                                if km >= 1.0 and trip.distance else 0.0)
        return figures

    def _refresh_gps_km(self):
        """The trail figures read again, written only on a trip whose figures moved.

        Every phone batch and the five-minute road job read the day again; writing
        the same km back each time rewrote every open trip, and the job and the
        phones kept colliding on those rows ("could not serialize access", 131 job
        runs lost on 2026-12-10). A phone standing still changes nothing."""
        figures = self._gps_km_figures()
        for trip in self:
            gps_km, variance = figures[trip.id]
            if round(trip.gps_km or 0.0, 1) != gps_km or round(trip.km_variance_pct or 0.0) != variance:
                trip.write({'gps_km': gps_km, 'km_variance_pct': variance})

    def _day_visits(self):
        """The visits this day's travel paid for.

        A trip and its visits are joined by person-and-date rather than by a foreign
        key: there is exactly one trip per person per day by constraint, so the join is
        already unambiguous and a link field would be a second thing to keep in step.
        """
        self.ensure_one()
        return self.env['lab.visit'].search([
            ('user_id', '=', self.user_id.id), ('date', '=', self.date),
            ('state', '=', 'done')])

    def _compute_visits(self):
        """All the day's visits for every trip on the page, in one query.

        `_day_visits()` is still the single definition of the join; it is just not run
        once per row any more — on the travel-approval list that was a query per claim.
        """
        dated = self.filtered(lambda t: t.user_id and t.date)
        buckets = {}
        if dated:
            visits = self.env['lab.visit'].search([
                ('user_id', 'in', dated.user_id.ids),
                ('date', 'in', list(set(dated.mapped('date')))),
                ('state', '=', 'done')])
            for v in visits:
                buckets.setdefault((v.user_id.id, v.date), self.env['lab.visit'])
                buckets[(v.user_id.id, v.date)] |= v
        for trip in self:
            visits = buckets.get((trip.user_id.id, trip.date), self.env['lab.visit'])
            trip.visit_count = len(visits)
            trip.case_count = sum(visits.mapped('order_count'))
            trip.case_value = sum(visits.mapped('order_value'))
            trip.collected_total = sum(visits.mapped('collected'))

    @api.constrains('odo_start', 'odo_end')
    def _check_odometer(self):
        for trip in self:
            if trip.odo_end and trip.odo_end < trip.odo_start:
                raise ValidationError(_(
                    "The closing reading (%(end)s) is below the opening one (%(start)s).",
                    end=trip.odo_end, start=trip.odo_start))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'lab.trip') or _('New')
        return super().create(vals_list)

    # ------------------------------------------------------------------ workflow
    def action_start(self):
        self.ensure_one()
        if not self.odo_start:
            raise UserError(_("Enter the opening odometer reading."))
        if self._photo_required() and not self.photo_start:
            raise UserError(_("A photo of the opening reading is required."))
        self.state = 'open'

    def action_close(self):
        self.ensure_one()
        if not self.odo_end:
            raise UserError(_("Enter the closing odometer reading."))
        if self._photo_required() and not self.photo_end:
            raise UserError(_("A photo of the closing reading is required."))
        self.state = 'closed'

    MANAGER_GROUP = 'lab_fieldwork.group_fieldwork_manager'

    def write(self, vals):
        """The two fields that decide what a claim is worth, and whether it is signed.

        `can_edit_rate` and a hidden button are UI, and UI is not a control: both this
        model's fields are reachable over RPC by the executive who owns the record. The
        rate is policy and the approval is somebody else's signature, so both are
        checked here, where the write actually happens. Closing the day still writes
        `state` — that is the executive's own transition and stays theirs.
        (client, 2026-08-27)
        """
        if not (self.env.su
                or self.env.user.has_group(self.MANAGER_GROUP)):
            if 'rate' in vals and not self.env.user.has_group(
                    'lab_fieldwork.group_fieldwork_admin'):
                raise UserError(_(
                    "The mileage rate is set by the lab, not on the claim. Ask a field "
                    "work administrator to change it."))
            if 'approved_by' in vals or vals.get('state') == 'approved':
                raise UserError(_(
                    "A travel claim is approved by a field work manager, not by the "
                    "person who made the journey."))
            if 'cancelled_by' in vals or 'cancelled_from' in vals:
                raise UserError(_("Who cancelled a trip is recorded by the Cancel button."))
            # The buttons check who may undo a claim; a plain write of `state`
            # stepped around them, so the same rule stands here.
            if 'state' in vals and self.filtered(
                    lambda t: t.state != vals['state'])._undo_needs_manager():
                raise UserError(_(
                    "Only a field work manager can change a submitted, approved or "
                    "manager-cancelled travel claim."))
        return super().write(vals)

    def _check_may_approve(self, what):
        """Approving a travel claim is a manager's act, checked in the METHOD.

        The button is hidden from an executive, and hiding a button is not a control:
        `action_approve` is reachable over RPC by anybody who can read the record, so
        without this an executive could approve their own mileage — and, with `rate`
        editable, set what it was worth first. (client, 2026-08-27)
        """
        if self.env.su or self.env.user.has_group(self.MANAGER_GROUP):
            return
        raise UserError(_(
            "Only a field work manager can %s a travel claim. Yours goes to them when "
            "you close the day.", what))

    def action_approve(self):
        self._check_may_approve(_('approve'))
        # Only a closed day can be approved: approving an open one signs off a reading
        # the executive has not finished taking.
        wrong = self.filtered(lambda t: t.state != 'closed')
        if wrong:
            raise UserError(_(
                "Only a closed trip can be approved. %s is still %s.",
                wrong[0].display_name, wrong[0].state))
        self.write({'state': 'approved', 'approved_by': self.env.user.id})

    def action_reject(self):
        self._check_may_approve(_('reject'))
        # Back to the executive rather than cancelled: a wrong reading is corrected,
        # not thrown away, and the day's travel still happened.
        self.write({'state': 'open'})

    def _undo_needs_manager(self):
        """The trips only a manager may move back: submitted, approved, or
        cancelled by anybody but the executive now asking. The executive's own
        Cancel, pressed before the day was submitted, is theirs to take back."""
        user = self.env.user
        return self.filtered(lambda t: t.state in ('approved', 'closed') or (
            t.state == 'cancel' and not (
                t.cancelled_by == user and t.cancelled_from in ('draft', 'open'))))

    def _check_may_undo(self, what):
        """Undoing a submitted or signed claim is the approver's call.

        Reset and Cancel had no check, so an executive could put their own
        approved claim back to draft, change the odometer and resubmit - with
        the old approver's name still on it. (2026-09-15)
        """
        if self._undo_needs_manager():
            self._check_may_approve(what)

    @api.depends('state', 'cancelled_by', 'cancelled_from')
    @api.depends_context('uid')
    def _compute_can_reset(self):
        """Managers reset any trip that has started; an executive sees Reset only
        on a trip they cancelled themselves."""
        manager = self.env.user.has_group(self.MANAGER_GROUP)
        theirs = self.filtered(lambda t: t.state == 'cancel') - self._undo_needs_manager()
        for trip in self:
            trip.can_reset = trip.state != 'draft' and (manager or trip in theirs)

    def action_cancel(self):
        self._check_may_undo(_('cancel'))
        todo = self.filtered(lambda t: t.state != 'cancel')
        for state in set(todo.mapped('state')):
            # sudo: the write guard keeps these two fields from everyone else
            todo.filtered(lambda t: t.state == state).sudo().write({
                'cancelled_by': self.env.user.id, 'cancelled_from': state})
        todo.write({'state': 'cancel'})

    def action_reset(self):
        """Back to Not Started; a cancelled trip back to where it stood when it
        was cancelled (an approved one to Submitted, to be approved again)."""
        self._check_may_undo(_('reset'))
        for trip in self:
            back = trip.cancelled_from if trip.state == 'cancel' else False
            trip.write({'state': 'closed' if back == 'approved' else back or 'draft'})
        # A claim moved back is unsigned: whoever approved it approved
        # different readings. sudo, because the write guard refuses the field
        # to an executive resetting a trip that was only ever rejected.
        signed = self.filtered('approved_by')
        if signed:
            signed.sudo().write({'approved_by': False})
        stamped = self.filtered(lambda t: t.cancelled_by or t.cancelled_from)
        if stamped:
            stamped.sudo().write({'cancelled_by': False, 'cancelled_from': False})

    @api.model
    def _fill_cancelled_from_tracking(self):
        """Who cancelled the trips cancelled before the two fields existed, and
        from where, read from the state change in each trip's chatter. A trip whose
        change cannot be read is left blank, and only a manager may reset it.

        In Odoo 20 the changes are kept only while the optional `mail_tracking`
        module is installed (it is on the live server); without it there is
        nothing to read."""
        if 'mail.tracking.value' not in self.env:
            return 0
        self.env.flush_all()
        self.env.cr.execute("""
            UPDATE lab_trip t
               SET cancelled_by = u.id,
                   cancelled_from = CASE last.old_label
                       WHEN 'Not Started' THEN 'draft' WHEN 'On the Road' THEN 'open'
                       WHEN 'Submitted' THEN 'closed' WHEN 'Approved' THEN 'approved' END
              FROM (SELECT DISTINCT ON (m.res_id) m.res_id, m.author_id,
                           v.old_value_char AS old_label
                      FROM mail_message m
                      JOIN mail_tracking_value v ON v.mail_message_id = m.id
                      JOIN ir_model_fields f ON f.id = v.field_id
                     WHERE m.model = 'lab.trip' AND f.model = 'lab.trip'
                       AND f.name = 'state' AND v.new_value_char = 'Cancelled'
                     ORDER BY m.res_id, m.id DESC) last
              JOIN res_users u ON u.partner_id = last.author_id
             WHERE t.id = last.res_id AND t.state = 'cancel'
               AND t.cancelled_by IS NULL AND t.cancelled_from IS NULL
               AND last.old_label IN ('Not Started', 'On the Road', 'Submitted', 'Approved')
        """)
        filled = self.env.cr.rowcount
        self.invalidate_model(['cancelled_by', 'cancelled_from'])
        return filled

    def action_view_visits(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Visits that day'),
            'res_model': 'lab.visit', 'view_mode': 'list,form',
            'domain': [('user_id', '=', self.user_id.id), ('date', '=', self.date)],
        }

    def _photo_required(self):
        return self.env['ir.config_parameter'].sudo().get_str(
            'lab_fieldwork.require_odo_photo', 'True') in ('True', 'true', '1')

    def _compute_can_edit_rate(self):
        """The rate is policy, so only the configuration role may override it.

        A computed flag rather than two group-gated copies of the field: with the roles
        parallel an administrator holds Manager too, so two <field> elements would both
        render and the form would show the rate twice.
        """
        allowed = self.env.user.has_group('lab_fieldwork.group_fieldwork_admin')
        for trip in self:
            trip.can_edit_rate = allowed

    def action_view_cases(self):
        self.ensure_one()
        orders = self._day_visits().mapped('order_ids')
        return {
            'type': 'ir.actions.act_window', 'name': _('Cases from this Day'),
            'res_model': 'sale.order', 'view_mode': 'list,form',
            'domain': [('id', 'in', orders.ids)],
        }

    def action_view_collections(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Cash Taken this Day'),
            'res_model': 'lab.cash.movement', 'view_mode': 'list,form',
            'domain': [('visit_id', 'in', self._day_visits().ids)],
            'context': {'create': False},
        }
