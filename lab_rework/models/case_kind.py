# -*- coding: utf-8 -*-
"""Three kinds of case, and the order each one makes.

New work is the order as it always was. A REWORK is the lab remaking an earlier
job (an order with Rework ticked: RE numbers, no charge). A TRIAL is a try-in
sent to the clinic before the work is finished - a wax trial, a jig - also free,
numbered on its own TR sequence so it is never confused with the work it leads to.

Until now only the office could raise either: the executive entered the case as
new work and somebody turned it into a rework afterwards, or did not. The case
says which it is now, and the order it makes is that kind from the start.
(client, 2026-11-27: "In the case entry able to enter the Rework SO with new entry
sequence. Also another type of SO is needed: Trial SOs. Trial also don't have unit
price, it should be zero. Use another sequence for trial SOs. Executive can enter
the Trial and Rework SOs.")

A REPAIR is a denture brought in to be mended. It is charged like any order and keeps
the ordinary numbers; what it changes is the work: an acrylic job of a repair order
goes through Acrylic/Tooth Repaire and Acrylic/Repaire before its trimming
(mrp_production.py). (client, 2026-12-01: "Add an additional type in sale order that
Repair. It can be added in SO form and case entry by executives. No separate sequence
needed for this category like Rework and trial work.")

The TYPE CAN BE PUT RIGHT afterwards, by the executive too: a rework entered as new
work, a trial entered as a rework. "Edit Case" only reached orders the office had not
verified yet, and most case orders are confirmed within the day, so the executive had
no way left. Change Type changes the case and its order together - number, price and
the repair steps follow - until the order is invoiced; after that the invoice has to
be corrected with it, which is the office's. (client, 2026-12-10: "If any executive
enters a rework as fresh work or trial or vice versa, then he can edit the case and SO
and change it to correct type.")
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

CASE_KINDS = [('new', 'New Work'), ('rework', 'Rework'), ('trial', 'Trial'), ('repair', 'Repair')]
KIND_FLAGS = ('is_rework', 'is_trial', 'is_repair')
# the kinds the clinic is not charged for
FREE_KINDS = ('rework', 'trial')
REWORK_DETAILS = ('rework_reason_id', 'rework_responsibility', 'rework_origin_id', 'rework_note')


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    is_trial = fields.Boolean(
        'Trial', copy=False, tracking=True,
        help="A try-in sent to the clinic before the work is finished. Not charged, "
             "and numbered on its own TR sequence.")

    is_repair = fields.Boolean(
        'Repair', copy=False, tracking=True,
        help="A denture brought in to be mended. Charged as usual, on the ordinary "
             "numbers; its acrylic jobs get the two repair steps before trimming.")

    # Why the type cannot be changed from the field any more (False: it can). No
    # groups on it: the executive's order form names it.
    lab_kind_change_block = fields.Char(
        compute='_compute_lab_kind_change_block', compute_sudo=True)

    @api.depends('state', 'invoice_ids.state')
    def _compute_lab_kind_change_block(self):
        for order in self:
            order.lab_kind_change_block = order._lab_kind_change_refusal()

    def _lab_kind(self):
        self.ensure_one()
        return 'rework' if self.is_rework else 'trial' if self.is_trial \
            else 'repair' if self.is_repair else 'new'

    def _lab_kind_change_refusal(self):
        """Why the type of this order cannot be changed from the field, or False.

        Until it is invoiced the number, the price and the jobs simply follow the new
        type. An invoice already says what the clinic was charged: changing the type
        under it would leave the order saying one thing and the invoice another."""
        self.ensure_one()
        order = self.sudo()
        if order.state == 'cancel':
            return _("%s is cancelled.", order.name)
        invoices = order.invoice_ids.filtered(lambda m: m.state != 'cancel')
        if invoices:
            names = [m.name if m.name and m.name != '/' else _("draft invoice")
                     for m in invoices]
            return _("Already invoiced (%s): ask the office, the invoice has to be "
                     "corrected with it.", ', '.join(names))
        return False

    @api.constrains('is_trial', 'is_rework', 'is_repair')
    def _check_trial_or_rework(self):
        if any(order.is_trial + order.is_rework + order.is_repair > 1 for order in self):
            raise ValidationError(_("An order is one of rework, trial or repair, not two."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            trial = vals.get('is_trial') or self.env.context.get('default_is_trial')
            if trial and vals.get('name', _('New')) == _('New'):
                Seq = self.env['ir.sequence']
                if vals.get('company_id'):
                    Seq = Seq.with_company(vals['company_id'])
                vals['name'] = Seq.next_by_code('sale.trial') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        # Rework and Trial each move the order onto numbers of their own and put the
        # old one back when they go. Both in one write - a rework made a trial - had
        # each undo the other: the trial took the RE number as "the one it had" and
        # put it back. The one going is written first, and gives the old number back.
        going = [f for f in ('is_rework', 'is_trial') if f in vals and not vals[f]]
        coming = [f for f in ('is_rework', 'is_trial') if vals.get(f)]
        if going and coming:
            self.with_context(lab_kind_passing=True).write({f: False for f in going})
            vals = {k: v for k, v in vals.items() if k not in going}
        kind_was = {o.id: o._lab_kind() for o in self} \
            if any(f in vals for f in KIND_FLAGS) else {}
        # Ticking Trial on an order moves it onto the TR numbers, as Rework moves it
        # onto RE; unticking puts the number it had back. Per order: only the ones
        # whose tick really changed.
        trial_was = {o.id: o.is_trial for o in self} if 'is_trial' in vals else {}
        repair_was = {o.id: o.is_repair for o in self} if 'is_repair' in vals else {}
        res = super().write(vals)
        if repair_was:
            # the jobs already made follow the order: marked Repair after it was
            # confirmed, its acrylic jobs get the repair steps; unmarked, the ones
            # nobody has started go again
            flipped = self.filtered(lambda o: o.is_repair != repair_was[o.id])
            if flipped:
                jobs = self.env['mrp.production'].sudo().search([
                    ('sale_line_id.order_id', 'in', flipped.ids),
                    ('state', 'not in', ('done', 'cancel'))])
                jobs._lab_add_repair_steps()
                jobs._lab_drop_repair_steps()
        if trial_was:
            Seq = self.env['ir.sequence']
            for order in self.filtered(lambda o: o.is_trial and not trial_was[o.id]):
                if (order.name or '').startswith('TR') or not order.name:
                    continue
                new_name = Seq.with_company(order.company_id).next_by_code('sale.trial')
                if new_name:
                    order._lab_rename(order.name, new_name, keep_prev=True)
            self.filtered(lambda o: not o.is_trial and trial_was[o.id])._lab_restore_number()
        if kind_was:
            self._lab_after_kind_change(kind_was)
        return res

    def _lab_after_kind_change(self, kind_was):
        """What follows an order whose type changed, however it changed: the rework
        details go with Rework, the price comes back with the charge, and the case
        the order came from says the same type as the order."""
        changed = self.filtered(lambda o: o._lab_kind() != kind_was[o.id])
        if not changed:
            return
        changed.filtered(lambda o: kind_was[o.id] == 'rework') \
            .write(dict.fromkeys(REWORK_DETAILS, False))
        changed.filtered(
            lambda o: kind_was[o.id] in FREE_KINDS and o._lab_kind() not in FREE_KINDS
        )._lab_charge_again()
        # a trial that was closed and turns out to be work the clinic pays for
        # is open for its bill again
        reopened = changed.filtered(
            lambda o: kind_was[o.id] == 'trial' and o.invoicing_closed)
        if reopened:
            reopened.invoicing_closed = False
        changed._lab_case_follows_order()

    def _lab_charge_again(self):
        """Prices back on an order that is charged again (a rework or trial that was
        new work after all). The zero a rework set reads to core as a price somebody
        typed, which it never resets, so each line is priced afresh. Lines already
        invoiced keep theirs."""
        for order in self:
            lines = order.order_line.filtered(
                lambda l: l.product_id and not l.display_type and not l.qty_invoiced
                and not l.is_downpayment and not l.is_urgent_service)
            for line in lines:
                line._reset_price_unit()
            # the urgent charge is a share of the urgent work, priced again with it
            # (sale_custom.compute_emergency's rule, without replacing the line)
            service = order.order_line.filtered(
                lambda l: l.is_urgent_service and not l.qty_invoiced)
            perc = order.company_id.emergency_service_perc
            if service and perc:
                urgent = order.order_line.filtered(
                    lambda l: l.is_urgent and not l.is_urgent_service)
                service.write({'price_unit': sum(urgent.mapped('price_total')) * perc / 100})

    def _lab_case_follows_order(self):
        """The case says the type its order is: changed on the order (the office's
        toggles, Change Type), the case follows, and a later correction of the case
        does not quietly turn the order back."""
        cases = self.env['lab.case'].sudo().search([('sale_order_id', 'in', self.ids)])
        for case in cases:
            order = case.sale_order_id
            kind = order._lab_kind()
            if case.case_kind == kind:
                continue
            vals = {'case_kind': kind}
            if kind == 'rework':
                vals.update({
                    'rework_reason_id': order.rework_reason_id.id or False,
                    'rework_origin_id': order.rework_origin_id.id or False,
                    'rework_note': order.rework_note or False,
                })
            else:
                vals.update(dict.fromkeys(
                    ('rework_reason_id', 'rework_origin_id', 'rework_note'), False))
            case.write(vals)

    def _lab_change_kind(self, kind, reason=None, origin=None, note=False):
        """Make this order (and its case) a `kind` order: the one way Change Type
        goes, from the case or from the order."""
        self.ensure_one()
        refusal = self._lab_kind_change_refusal()
        if refusal:
            raise UserError(refusal)
        if kind == 'rework' and not reason:
            raise UserError(_("A rework needs its reason: why is it being made again?"))
        order = self.sudo()
        was, old_name = order._lab_kind(), order.name
        vals = {'is_rework': kind == 'rework', 'is_trial': kind == 'trial',
                'is_repair': kind == 'repair'}
        if kind == 'rework':
            vals.update({
                'rework_reason_id': reason.id,
                'rework_responsibility': reason.responsibility_default or False,
                'rework_origin_id': origin.id if origin else False,
                'rework_note': note or False,
            })
        order.write(vals)
        if was == kind:
            return order
        labels = dict(CASE_KINDS)
        number = _(" (%(old)s → %(new)s)", old=old_name, new=order.name) \
            if order.name != old_name else ''
        order.message_post(body=_(
            "Type changed from %(was)s to %(now)s%(number)s by %(user)s.",
            was=labels[was], now=labels[kind], number=number, user=self.env.user.name))
        return order

    def action_change_kind(self):
        """Change Type, from the order."""
        self.ensure_one()
        case = self.env['lab.case'].sudo().search([('sale_order_id', '=', self.id)], limit=1)
        return self.env['lab.kind.change']._open(order=self, case=case)

    # -- A trial is never billed ("The trials don't need invoicing", client,
    #    2027-01-01; and of reworks and trials both, 2026-12-23). Nothing on it
    #    waits for an invoice (the lines below), and once it is finished with it
    #    is closed the way core closes an order that will not be billed any
    #    further - so it leaves every list of work that is still open.
    def _lab_trial_closes_on_delivery(self):
        """A trial entered as a case is finished with once it has gone out. (One
        sent from a bench waits for the doctor's word instead: lab_trial.)"""
        self.ensure_one()
        return bool(self.is_trial)

    def _lab_close_delivered_trials(self):
        for order in self.sudo():
            if order.state != 'sale' or order.invoicing_closed \
                    or not order._lab_trial_closes_on_delivery():
                continue
            transfers = order.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel')
            if transfers and all(p.state == 'done' for p in transfers):
                order.invoicing_closed = True


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    # A trial is not charged, the same rule a rework has: price zero on screen, on
    # save and on the invoice.
    @api.depends('order_id.is_trial')
    def _compute_price_unit(self):
        super()._compute_price_unit()
        for line in self:
            if line.order_id.is_trial and not line.display_type:
                line.price_unit = 0.0

    # Nothing of a trial is ever "to invoice": a product billed on what is ordered
    # made its trial ask for an invoice from the day it was confirmed.
    @api.depends('order_id.is_trial')
    def _compute_qty_to_invoice(self):
        super()._compute_qty_to_invoice()
        for line in self:
            if line.order_id.is_trial and line.qty_to_invoice:
                line.qty_to_invoice = 0.0

    def _lab_zero_rework_prices(self):
        super()._lab_zero_rework_prices()
        charged = self.filtered(
            lambda l: l.order_id.is_trial and not l.display_type and l.price_unit)
        if charged:
            # writing price 0 comes back here once and finds nothing left to zero
            charged.write({'price_unit': 0.0})

    def _prepare_invoice_line(self, **optional_values):
        vals = super()._prepare_invoice_line(**optional_values)
        if self.order_id.is_trial and not self.display_type:
            vals['price_unit'] = 0.0
        return vals


class LabCase(models.Model):
    _inherit = 'lab.case'

    case_kind = fields.Selection(
        CASE_KINDS, string='Type of Case', default='new', required=True, tracking=True,
        help="New work, a rework of an earlier job (not charged, RE number), a trial "
             "sent for try-in (not charged, TR number) or a repair (charged, ordinary "
             "number; acrylic jobs get the repair steps).")
    rework_reason_id = fields.Many2one(
        'lab.rework.reason', string='Rework Reason',
        help="Why the work is being made again.")
    rework_origin_id = fields.Many2one(
        'sale.order', string='Original Order',
        domain="[('is_rework', '=', False), ('partner_id', '=?', partner_id)]",
        help="The earlier order being remade, if you know it. Optional.")
    rework_note = fields.Char('What Came Back')

    kind_change_block = fields.Char(compute='_compute_kind_change_block')

    @api.depends('state', 'sale_order_id')
    def _compute_kind_change_block(self):
        for case in self:
            order = case.sudo().sale_order_id
            case.kind_change_block = order._lab_kind_change_refusal() if order else False

    def action_change_kind(self):
        """Change Type, from a case already submitted."""
        self.ensure_one()
        return self.env['lab.kind.change']._open(order=self.sudo().sale_order_id, case=self)

    @api.onchange('case_kind')
    def _onchange_case_kind(self):
        if self.case_kind != 'rework':
            self.rework_reason_id = False
            self.rework_origin_id = False
            self.rework_note = False

    def _check_ready(self):
        super()._check_ready()
        for case in self:
            if case.case_kind == 'rework' and not case.rework_reason_id:
                raise UserError(_(
                    "%s is a rework: say why it is being made again (Rework Reason).",
                    case.patient))

    def _order_values(self):
        vals = super()._order_values()
        kind = self.case_kind
        vals['is_rework'] = kind == 'rework'
        vals['is_trial'] = kind == 'trial'
        vals['is_repair'] = kind == 'repair'
        if kind == 'rework':
            reason = self.rework_reason_id
            vals.update({
                'rework_reason_id': reason.id,
                'rework_responsibility': reason.responsibility_default or False,
                'rework_origin_id': self.sudo().rework_origin_id.id or False,
                'rework_note': self.rework_note or False,
            })
        return vals

    # A rework, a trial or a repair IS the same patient again: no "same patient
    # recently" notice on the case, and none on the order.
    def _compute_duplicates(self):
        super()._compute_duplicates()
        for case in self.filtered(lambda c: c.case_kind in ('rework', 'trial', 'repair')):
            case.duplicate_warning = False

    def _repeat_note(self, order):
        if self.case_kind in ('rework', 'trial', 'repair'):
            return False
        return super()._repeat_note(order)
