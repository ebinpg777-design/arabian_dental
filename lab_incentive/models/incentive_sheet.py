# -*- coding: utf-8 -*-
"""One executive's incentive for one month — calculated, approved, disbursed as three
separate, deliberate steps (client rule, 2026-08-09), because a figure that pays out
the moment it is computed has no room for anyone to catch a mistake before the money
moves.
"""
from datetime import datetime, time

import pytz
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .incentive_rule import INCENTIVE_SHEET_BASES
from .product_template import INCENTIVE_BASES

EXCLUDED_STATES = ('draft', 'sent', 'cancel')
MANAGER_GROUP = 'lab_incentive.group_incentive_manager'
ACCOUNTS_GROUP = 'account.group_account_manager'


class LabIncentiveSheet(models.Model):
    _name = 'lab.incentive.sheet'
    _description = 'Incentive Sheet'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'period desc, executive_id'
    _rec_name = 'name'

    name = fields.Char(default=lambda s: _('New'), copy=False, readonly=True)
    executive_id = fields.Many2one('res.users', required=True, tracking=True,
                                   index=True)
    period = fields.Date(
        required=True, tracking=True,
        help="Any date in the month this sheet covers — stored as the 1st.")
    company_id = fields.Many2one('res.company', default=lambda s: s.env.company,
                                 required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    rule_id = fields.Many2one('lab.incentive.rule', readonly=True, copy=False,
                              string='Rule Applied')

    state = fields.Selection(
        [('draft', 'Draft'), ('computed', 'Computed'),
         ('approved', 'Approved'), ('paid', 'Paid')],
        default='draft', required=True, tracking=True, copy=False)

    line_ids = fields.One2many('lab.incentive.sheet.line', 'sheet_id', readonly=True)
    # Written when the sheet is computed: an approved sheet keeps the basis it was
    # approved on if the setting is changed later.
    basis = fields.Selection(
        INCENTIVE_SHEET_BASES, string='Incentive Basis', readonly=True, copy=False,
        help="Billed: what was invoiced in the month. Billed and paid: only invoices the "
             "clinic has paid. Collected: the money received in the month - a cheque in "
             "the month it clears, whenever it was received.")
    total_sales = fields.Monetary(
        'Total Billed', compute='_compute_totals', store=True,
        help="What was billed to the clinics in the month: the posted invoices of the "
             "executive's orders, less their credit notes. On the Collected basis, what "
             "was collected for those invoices in the month, before tax.")
    # The same figure under the name it has on the Collected basis.
    total_collected = fields.Monetary(
        related='total_sales', string='Total Collected',
        help="The executive's part of the money collected in the month, before tax: cash "
             "and bank receipts on their date, cheques on the day they cleared, less "
             "cheques counted earlier that bounced this month.")

    collection_ids = fields.One2many('lab.incentive.collection', 'sheet_id', readonly=True,
                                     string='Receipts')
    collected_gross = fields.Monetary(
        'Received', compute='_compute_collection_totals', store=True,
        help="The money received in the month for the executive's invoices, GST in it "
             "included: cash and bank, and the cheques that cleared.")
    collected_tax_amount = fields.Monetary(
        'GST in It', compute='_compute_collection_totals', store=True,
        help="The GST in the money received, read from each invoice line it paid.")
    adjustment_amount = fields.Monetary(
        'Discounts Booked as Receipts', compute='_compute_collection_totals', store=True,
        help="Receipts whose other side is an income or expense account: discounts and "
             "write-offs. Listed, never counted.")
    collected_cash_bank = fields.Monetary(
        'Cash & Bank', compute='_compute_collection_totals', store=True,
        help="Cash and bank transfers received in the month, the executive's part before tax.")
    collected_cheques = fields.Monetary(
        'Cheques Cleared', compute='_compute_collection_totals', store=True,
        help="Cheques that cleared in the month - received this month or earlier.")
    cheques_cleared_count = fields.Integer(compute='_compute_collection_totals', store=True)
    collected_earlier = fields.Monetary(
        'Of Which Received Earlier', compute='_compute_collection_totals', store=True,
        help="Cheques received in an earlier month that cleared in this one: counted now.")
    cheques_waiting_amount = fields.Monetary(
        'Cheques Not Cleared', compute='_compute_collection_totals', store=True,
        help="Cheques received by the month's end that had not cleared in it. Not counted: "
             "each counts in the month it clears.")
    cheques_waiting_count = fields.Integer(compute='_compute_collection_totals', store=True)
    cheques_bounced_amount = fields.Monetary(
        'Cheques Bounced', compute='_compute_collection_totals', store=True)
    cheques_bounced_count = fields.Integer(compute='_compute_collection_totals', store=True)
    taken_back_amount = fields.Monetary(
        'Taken Back', compute='_compute_collection_totals', store=True,
        help="Cheques counted in an earlier month that bounced in this one.")
    # What the lines add up to, before the month's reworks are taken off.
    base_before_rework = fields.Monetary(
        'Counted', compute='_compute_totals', store=True,
        help="What was counted for the month, before the reworks are taken off.")
    # The month's reworks, in money: typed by accounts, not read from the orders - a
    # rework is made free of charge, so no order says what it cost. (client, 2026-12-17)
    rework_amount = fields.Monetary(
        'Reworks', tracking=True, copy=False,
        help="The value of the month's reworks, entered by accounts. Taken off the "
             "total before the slabs are applied.")
    rework_note = fields.Char('Rework Note', copy=False)
    rework_count = fields.Integer('Rework Orders', readonly=True, copy=False)
    rework_reference = fields.Monetary(
        'Rework Orders at Price List', readonly=True, copy=False,
        help="What the month's rework orders would have been billed at the clinic's "
             "prices, before tax. For reference when the rework amount is entered.")
    # Written when the sheet is computed, like the basis: a sheet keeps the terms it
    # was computed on if its rule is changed later.
    deduct_rework = fields.Boolean(default=True, readonly=True, copy=False)
    tax_included = fields.Boolean('GST Counted', readonly=True, copy=False)
    slab_mode = fields.Selection(
        [('flat', 'Flat'), ('telescopic', 'Telescopic')], readonly=True, copy=False)
    total_base = fields.Monetary(
        compute='_compute_totals', store=True,
        help="What the incentive was actually calculated on: what was counted, less "
             "the month's reworks. It also differs from Total Billed whenever a line's "
             "product is counted on its own incentive price or on the lab's margin.")
    # The rule's slabs as this sheet applied them: the amount that fell in each and
    # the rate it was paid at - which a manager may change here, for this sheet only.
    slab_ids = fields.One2many('lab.incentive.sheet.slab', 'sheet_id', string='Slabs',
                               copy=False)
    rates_edited = fields.Boolean(compute='_compute_rates_edited', store=True)
    # What the slabs gave on the base - the whole of it, kept on the sheet: the lines
    # no longer carry a share of it, which read as if each order earned its own.
    # (client, 2026-10-08)
    slab_amount = fields.Monetary('Slab Incentive', readonly=True, copy=False)
    incentive_amount = fields.Monetary(compute='_compute_totals', store=True)
    # The doors opened this month, and what they were worth. Stored on the sheet
    # rather than recomputed on read, so an approved sheet keeps the figure it was
    # approved on even if a clinic is later moved to another route.
    # (client, 2026-08-27)
    new_clinic_count = fields.Integer('New Clinics', readonly=True, copy=False)
    # The clinics themselves, as counted: the smart button lists these and not a fresh
    # search, so an approved sheet shows the clinics it was approved on.
    new_clinic_ids = fields.Many2many(
        'res.partner', 'lab_incentive_sheet_new_clinic_rel', 'sheet_id', 'partner_id',
        string='New Clinic List', readonly=True, copy=False)
    new_clinic_amount = fields.Monetary('New Clinic Bonus', readonly=True, copy=False,
                                        currency_field='currency_id')

    approved_by_id = fields.Many2one('res.users', readonly=True, copy=False)
    approved_date = fields.Datetime(readonly=True, copy=False)
    paid_date = fields.Datetime(readonly=True, copy=False)
    paid_reference = fields.Char(copy=False)

    _uniq_exec_period = models.Constraint(
        'unique(executive_id, period, company_id)',
        'There is already an incentive sheet for this executive and month.')
    _rework_not_negative = models.Constraint(
        'CHECK(rework_amount >= 0)', 'The rework amount cannot be negative.')

    @api.depends('line_ids.sale_amount', 'line_ids.incentive_base',
                 'slab_amount', 'new_clinic_amount', 'rework_amount', 'deduct_rework')
    def _compute_totals(self):
        for sheet in self:
            sheet.total_sales = sum(sheet.line_ids.mapped('sale_amount'))
            counted = sum(sheet.line_ids.mapped('incentive_base'))
            sheet.base_before_rework = counted
            sheet.total_base = counted - (sheet.rework_amount if sheet.deduct_rework else 0.0)
            # The clinic bonus rides on top of the slabs rather than into the base:
            # putting it into the base would let opening a door push the executive up a
            # sales slab, which is not what a sales slab measures.
            sheet.incentive_amount = (sheet.slab_amount or 0.0) + (sheet.new_clinic_amount or 0.0)

    @api.depends('slab_ids.value', 'slab_ids.rule_value')
    def _compute_rates_edited(self):
        for sheet in self:
            sheet.rates_edited = any(sheet.slab_ids.mapped('edited'))

    # ------------------------------------------------------------------ who may
    @api.model
    def _is_incentive_manager(self):
        return self.env.su or self.env.user.has_group(MANAGER_GROUP)

    def _check_hand_entry(self, manager_only=False):
        """A figure typed on a sheet - the rework amount, a slab's rate - is typed by
        accounts or a manager, on a sheet not yet approved, and never on one's own."""
        if self.env.su:
            return
        manager = self._is_incentive_manager()
        if manager_only and not manager:
            raise AccessError(_("Only an incentive manager may change a rate on a sheet."))
        if not manager and not self.env.user.has_group(ACCOUNTS_GROUP):
            raise AccessError(_(
                "The rework amount is entered by accounts or an incentive manager."))
        for sheet in self:
            if sheet.state in ('approved', 'paid'):
                raise UserError(_(
                    "%s is already approved. Reset it before changing a figure on it.",
                    sheet.name))
            if sheet.executive_id == self.env.user:
                raise UserError(_(
                    "%s is your own sheet: its figures are entered by someone else.",
                    sheet.name))

    def write(self, vals):
        if {'rework_amount', 'rework_note'} & set(vals):
            self._check_hand_entry()
        res = super().write(vals)
        if 'rework_amount' in vals:
            # the base moved: the slabs are applied again, at the rates they have
            self.filtered(lambda sheet: sheet.state == 'computed')._apply_slabs()
        return res

    @api.model
    def _typed_number(self, value):
        """A figure typed in a browser, as a number: `float()` also takes 'nan' and
        'inf', and neither is an amount."""
        try:
            number = float(value or 0.0)
        except (TypeError, ValueError):
            raise UserError(_("%s is not a number.", value))
        if number != number or number in (float('inf'), float('-inf')):
            raise UserError(_("%s is not a number.", value))
        return number

    def set_rework(self, amount, note=None):
        """The month's rework amount, from the desk or the sheet's own widget."""
        self.ensure_one()
        amount = self._typed_number(amount)
        if amount < 0:
            raise UserError(_("The rework amount cannot be negative."))
        vals = {'rework_amount': amount}
        if note is not None:
            vals['rework_note'] = note or False
        self.write(vals)
        return True

    def set_slab_rate(self, slab_id, value):
        self.ensure_one()
        slab = self.slab_ids.filtered(lambda line: line.id == slab_id)
        if not slab:
            raise UserError(_("That slab is not on %s any more: reload the sheet.", self.name))
        slab.write({'value': self._typed_number(value)})
        return True

    def action_reset_rates(self):
        """Back to the rule's own rates."""
        for sheet in self:
            for slab in sheet.slab_ids.filtered('edited'):
                slab.write({'value': slab.rule_value})
        return True

    # ------------------------------------------------------------------ reworks
    def _month_reworks(self):
        """The executive's rework orders of the month: what accounts puts a value on."""
        self.ensure_one()
        start, end = self._month_window(self.period)
        return self.env['sale.order'].sudo().search([
            ('is_rework', '=', True), ('user_id', '=', self.executive_id.id),
            ('state', 'not in', EXCLUDED_STATES), ('company_id', '=', self.company_id.id),
            ('date_order', '>=', start), ('date_order', '<', end)])

    @api.model
    def _rework_reference(self, orders):
        """What `orders` would have been billed at each clinic's prices, before tax: a
        rework carries no price of its own, so this is only a guide for accounts."""
        total = 0.0
        for line in orders.order_line:
            if line.display_type or not line.product_id:
                continue
            order = line.order_id
            price = line.product_id.lst_price
            if order.pricelist_id:
                try:
                    price = order.pricelist_id._get_product_price(
                        line.product_id, line.product_uom_qty or 1.0, date=order.date_order)
                except Exception:  # noqa: BLE001 - a guide figure: the list price will do
                    price = line.product_id.lst_price
            total += price * line.product_uom_qty
        return total

    def action_view_reworks(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Reworks — %s', self.name),
            'res_model': 'sale.order', 'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
            'domain': [('id', 'in', self._month_reworks().ids)],
            'context': {'create': False},
        }

    # ------------------------------------------------------------------ slabs
    def _build_slabs(self, rule):
        """The rule's slabs onto the sheet. A rate a manager changed here is kept when
        the sheet is computed again: recomputing reads the month's money again, it
        does not take a decision back."""
        self.ensure_one()
        sheet = self.sudo()
        rows = sheet._planned_slabs(rule)
        sheet.slab_ids.unlink()
        Slab = self.env['lab.incentive.sheet.slab'].sudo()
        for row in rows:
            Slab.create({
                'sheet_id': sheet.id, 'amount_from': row['amount_from'],
                'amount_to': row['amount_to'], 'incentive_type': row['incentive_type'],
                'rule_value': row['rule_value'], 'value': row['value']})
        sheet._apply_slabs()

    def _planned_slabs(self, rule):
        """The slabs `rule` gives this sheet, as rows: each at the rule's rate, or at
        the rate a manager set on this sheet for the same band."""
        kept = {(slab.amount_from, slab.amount_to, slab.incentive_type): slab.value
                for slab in self.sudo().slab_ids if slab.edited}
        rows = []
        for slab in (rule.sudo().slab_ids.sorted('amount_from') if rule else ()):
            key = (slab.amount_from, slab.amount_to, slab.incentive_type)
            rows.append(dict(slab._as_row(), rule_value=slab.value,
                             value=kept.get(key, slab.value)))
        return rows

    def _apply_slabs(self):
        """The base through the sheet's slabs, at the rates they carry now."""
        Rule = self.env['lab.incentive.rule']
        for sheet in self.sudo():
            slabs = sheet.slab_ids.sorted('amount_from')
            if not slabs and sheet.rule_id.slab_ids:
                # computed before sheets carried their slabs
                sheet._build_slabs(sheet.rule_id)
                continue
            rows = Rule._slab_rows(sheet.slab_mode or sheet.rule_id.slab_mode or 'flat',
                                   [slab._as_row() for slab in slabs], sheet.total_base)
            for slab, row in zip(slabs, rows):
                slab.write({'amount': row['amount'], 'incentive': row['incentive'],
                            'applied': row['applied']})
            sheet.slab_amount = sum(row['incentive'] for row in rows if row['applied'])

    def _new_clinics(self):
        """The clinics this executive brought in that month: customers marked as a
        new lead by their salesperson, whose Salesperson is this executive, registered
        in the month.

        The mark decides, not who typed the clinic in or on whose route it sits: the
        office registers clinics as often as the field does, and nobody on the lab's
        book has a route, so the old rule (creator + own route) counted nothing.
        (client, 2026-10-08)
        """
        self.ensure_one()
        start, end = self._month_window(self.period)
        return self.env['res.partner'].sudo().search([
            ('incentive_new_lead', '=', True),
            ('user_id', '=', self.executive_id.id),
            # the clinic itself, not a doctor or an address filed under it: a ticked
            # contact is not another clinic (2026-10-08)
            ('parent_id', '=', False),
            ('create_date', '>=', start),
            ('create_date', '<', end),
            ('company_id', 'in', (False, self.company_id.id)),
        ])

    def action_view_new_clinics(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('New clinics — %s', self.name),
            'res_model': 'res.partner', 'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
            'domain': [('id', 'in', self.sudo().new_clinic_ids.ids)],
            'context': {'create': False},
        }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'lab.incentive.sheet') or _('New')
            if vals.get('period'):
                # Always the 1st, whatever day was picked — "the month" is the unit,
                # and the uniqueness constraint depends on every sheet for a month
                # landing on the same date.
                vals['period'] = fields.Date.to_date(vals['period']).replace(day=1)
        return super().create(vals_list)

    # ------------------------------------------------------------------ windows
    @api.model
    def _lab_tz(self):
        """The lab's clock: context tz, then the user's, then the company's.

        The user's tz alone fixes nothing here - 129 of 156 users have none - and a
        month read at midnight UTC starts at 05:30 in the lab, so the first hours of
        the 1st were paid in the previous month.
        """
        name = (self.env.context.get('tz') or self.env.user.tz
                or self.env.company.partner_id.tz or 'Asia/Kolkata')
        try:
            return pytz.timezone(name)
        except pytz.UnknownTimeZoneError:
            return pytz.timezone('Asia/Kolkata')

    @api.model
    def _month_window(self, period):
        """(start, end) of the local month holding `period`, as naive UTC datetimes
        for a datetime column like `date_order`; `end` is exclusive."""
        tz = self._lab_tz()
        first = fields.Date.to_date(period).replace(day=1)

        def utc(day):
            return tz.localize(datetime.combine(day, time.min)).astimezone(
                pytz.utc).replace(tzinfo=None)
        return utc(first), utc(first + relativedelta(months=1))

    # ------------------------------------------------------------------ basis
    @api.model
    def _incentive_basis(self):
        """'invoiced' (billed), 'paid' (billed and paid) or 'collected' (the money
        received in the month, a cheque when it clears - client, 2026-11-23). The older
        'confirmed' and 'delivered' read as billed (client, 2026-10-08).

        The generate wizard's preview asks for a basis other than the setting's through
        the context, to show a choice before it is saved."""
        override = self.env.context.get('lab_incentive_basis_override')
        if override in ('invoiced', 'paid', 'collected'):
            return override
        basis = self.env['ir.config_parameter'].sudo().get_str('lab_incentive.basis')
        return basis if basis in ('paid', 'collected') else 'invoiced'

    @api.model
    def _rule_basis(self, rule):
        """What a sheet under `rule` counts: the rule's own basis when it names one,
        else what month-end chose."""
        if rule and rule.basis in ('invoiced', 'paid', 'collected'):
            return rule.basis
        return self._incentive_basis()

    @api.model
    def _paid_invoices(self, invoices, company):
        """The invoices the clinic's receipts have fully reached.

        `payment_state` never reaches 'paid' on this ledger - receipts are plain
        journal entries that are never reconciled - so the Collections countback is
        the only honest answer to "is this paid".
        """
        if not invoices:
            return invoices
        # The countback is raw SQL: what this transaction posted must be written first.
        self.env['account.move'].flush_model()
        self.env['account.move.line'].flush_model()
        open_moves = {d['move_id'] for d in self.env['lab.collection.performance']
                      .sudo()._open_debits(
                          company, partner_ids=invoices.commercial_partner_id.ids)}
        # A cheque not yet cleared is not a payment (client, 2026-11-23): the receipt
        # settles the invoice the day the cheque comes in, but the money is not the
        # lab's until the bank clears it.
        unpaid = self.env['account.partial.reconcile'].sudo().search([
            ('debit_move_id.move_id', 'in', invoices.ids),
            ('credit_move_id.move_id.origin_payment_id.cheque_id.state', 'in',
             ('received', 'deposited')),
        ]).debit_move_id.move_id
        return invoices.filtered(lambda m: m.id not in open_moves and m not in unpaid)

    def _qualifying_lines(self, basis=None):
        """The billed lines this executive's incentive is judged on for the month:
        every product line of a posted customer invoice or credit note dated in the
        month, for an order whose Salesperson is the executive.

        Billed, not ordered: an order counts for what was invoiced on it, a credit
        note takes its amount back, and an order not yet invoiced counts in the month
        it is. Elevated: a manager computing sheets need not hold accounting rights.
        """
        self.ensure_one()
        first = fields.Date.to_date(self.period).replace(day=1)
        lines = self.env['account.move.line'].sudo().search([
            ('move_id.state', '=', 'posted'),
            ('move_id.move_type', 'in', ('out_invoice', 'out_refund')),
            ('move_id.invoice_date', '>=', first),
            ('move_id.invoice_date', '<', first + relativedelta(months=1)),
            # A sheet is one company's promise: without this, company 2's orders
            # were paid under company 1's slabs.
            ('move_id.company_id', '=', self.company_id.id),
            ('display_type', '=', 'product'),
            ('sale_line_ids.order_id.user_id', '=', self.executive_id.id),
            ('sale_line_ids.order_id.state', 'not in', EXCLUDED_STATES),
            ('sale_line_ids.order_id.is_rework', '=', False),
        ], order='date, move_id, id')
        if (basis or self._incentive_basis()) == 'paid':
            invoices = lines.move_id.filtered(lambda m: m.move_type == 'out_invoice')
            paid = self._paid_invoices(invoices, self.company_id)
            # a credit note always counts: it takes back what its invoice billed
            lines = lines.filtered(lambda l: l.move_id.move_type == 'out_refund'
                                   or l.move_id in paid)
        return lines

    def action_compute(self):
        return self._compute_sheets()

    def _compute_sheets(self, collected=None):
        """`collected`: {executive id: receipt rows} already read for the month - by
        month-end, which reads everybody's receipts once instead of once a sheet."""
        for sheet in self:
            if sheet.state == 'paid':
                raise UserError(_("%s is already paid — it cannot be recomputed.",
                                  sheet.name))
            if sheet.state == 'approved':
                raise UserError(_("%s is approved. Reset it before recomputing, so the "
                                  "approval is not lost without anyone noticing.",
                                  sheet.name))
            sheet.line_ids.unlink()
            sheet.collection_ids.unlink()
            # the rule first: the executive's own when one names them, and a product
            # on a margin basis needs the period's fallback
            rule = self.env['lab.incentive.rule']._active_rule(
                sheet.company_id, sheet.period, sheet.executive_id)
            default_margin = rule.default_margin_pct if rule else 0.0
            basis = sheet._rule_basis(rule)
            with_tax = bool(rule) and basis == 'collected' and rule.collected_tax == 'included'
            if basis == 'collected':
                rows = None if collected is None else collected.get(sheet.executive_id.id, [])
                pairs = sheet._collected_values(default_margin, rows, with_tax=with_tax)
                # the receipts in one go, then their lines
                receipts = self.env['lab.incentive.collection'].create(
                    [dict(row, sheet_id=sheet.id) for row, _line_vals in pairs])
                lines = [(0, 0, dict(vals, collection_id=receipt.id))
                         for receipt, (_row, line_vals) in zip(receipts, pairs)
                         for vals in line_vals]
            else:
                lines = [(0, 0, vals)
                         for vals in sheet._billed_line_vals(default_margin, basis)]
            clinics = sheet._new_clinics()
            bonus = len(clinics) * (rule.new_clinic_bonus or 0.0) if rule else 0.0
            reworks = sheet._month_reworks()
            sheet.write({'line_ids': lines, 'state': 'computed', 'rule_id': rule.id,
                         'basis': basis, 'tax_included': with_tax,
                         'slab_mode': rule.slab_mode if rule else False,
                         'deduct_rework': rule.deduct_rework if rule else True,
                         'rework_count': len(reworks),
                         'rework_reference': sheet._rework_reference(reworks),
                         'new_clinic_ids': [(6, 0, clinics.ids)],
                         'new_clinic_count': len(clinics),
                         'new_clinic_amount': bonus})
            # the slabs onto the sheet, at the rule's rates - or the ones a manager
            # set here before - and the base through them
            sheet._build_slabs(rule)
            if not rule:
                sheet.slab_amount = 0.0
                sheet.message_post(body=_(
                    "No incentive rule is active for %s — the incentive amount is "
                    "zero until one is configured.", sheet.period.strftime('%B %Y')))
        return True

    def _billed_line_vals(self, default_margin, basis=None):
        """The sheet lines of the billed bases: one per qualifying invoice line."""
        self.ensure_one()
        lines = []
        for aml in self._qualifying_lines(basis):
            # company currency, signed: a credit note is a negative bill
            billed = -aml.balance
            sign = -1 if billed < 0 else 1
            quantity = abs(aml.quantity) * sign
            product = aml.product_id
            # What the product is counted on (Ortho, 2026-10-08): the billed amount,
            # its incentive price, or the lab's margin on it - signed like the bill, so
            # a credit note takes back the base it gave.
            base = (product._incentive_base(billed, quantity, default_margin)
                    if product else billed)
            lines.append({
                'sale_order_id': aml.sale_line_ids.order_id[:1].id,
                'invoice_id': aml.move_id.id,
                'invoice_date': aml.move_id.invoice_date,
                'product_id': product.id,
                'quantity': quantity,
                'sale_amount': billed,
                'incentive_base': base,
                'incentive_basis': product.incentive_basis or 'sale',
                'used_incentive_price': bool(product) and product._uses_own_incentive_base(),
            })
        return lines

    def action_view_receipts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Receipts — %s', self.name),
            'res_model': 'lab.incentive.collection', 'view_mode': 'list,form',
            'domain': [('sheet_id', '=', self.id)],
            'context': {'create': False, 'search_default_group_status': 1},
        }

    def action_approve(self):
        for sheet in self:
            if sheet.state != 'computed':
                raise UserError(_(
                    "%s must be computed before it can be approved.", sheet.name))
            if not self._is_incentive_manager():
                raise UserError(_(
                    "Only a manager or CEO may approve an incentive sheet."))
            sheet.write({
                'state': 'approved', 'approved_by_id': self.env.uid,
                'approved_date': fields.Datetime.now(),
            })
            sheet.executive_id.partner_id and sheet.message_notify(
                partner_ids=sheet.executive_id.partner_id.ids,
                body=_("Your incentive for %(month)s has been approved: %(amt)s.",
                       month=sheet.period.strftime('%B %Y'),
                       amt=sheet.currency_id.format(sheet.incentive_amount)))
        return True

    def action_disburse(self):
        for sheet in self:
            if sheet.state != 'approved':
                raise UserError(_("%s must be approved before it can be paid.",
                                  sheet.name))
            if not sheet.paid_reference:
                raise UserError(_(
                    "Record a payment reference before marking %s paid — that is "
                    "what the executive's statement points to.", sheet.name))
            sheet.write({'state': 'paid', 'paid_date': fields.Datetime.now()})
        return True

    @api.model
    def _cron_generate_last_month(self):
        """The scheduled path (opt-in, off by default) for the same generation the
        month-end wizard runs by hand."""
        if self.env['ir.config_parameter'].sudo().get_str(
                'lab_incentive.auto_generate') != 'True':
            return
        today = fields.Date.context_today(self)
        period = fields.Date.subtract(today, months=1).replace(day=1)
        self.env['lab.incentive.generate.wizard'].create(
            {'period': period}).action_generate()

    def action_reset_to_draft(self):
        for sheet in self:
            if sheet.state == 'paid':
                raise UserError(_(
                    "%s is already paid and cannot be reopened — raise a "
                    "correction on next month's sheet instead.", sheet.name))
            sheet.write({'state': 'draft', 'approved_by_id': False,
                        'approved_date': False})
        return True


class LabIncentiveSheetLine(models.Model):
    _name = 'lab.incentive.sheet.line'
    _description = 'Incentive Sheet Line'

    sheet_id = fields.Many2one('lab.incentive.sheet', required=True,
                               ondelete='cascade')
    sale_order_id = fields.Many2one('sale.order', required=True)
    invoice_id = fields.Many2one('account.move', string='Invoice', readonly=True)
    invoice_date = fields.Date(readonly=True)
    # The Collected basis: the receipt this line's share came from, and the day it counted.
    collection_id = fields.Many2one('lab.incentive.collection', string='Receipt Row',
                                    readonly=True, ondelete='cascade', index='btree_not_null')
    receipt_ref = fields.Char(related='collection_id.receipt_ref', string='Receipt')
    receipt_mode = fields.Selection(related='collection_id.mode', string='Paid By')
    counted_date = fields.Date('Date Counted', readonly=True,
                               help="Collected basis: the day this money became the lab's - the receipt's date, or the day its cheque cleared.")
    product_id = fields.Many2one('product.product', required=True)
    quantity = fields.Float(digits='Product Unit', readonly=True)
    sale_amount = fields.Monetary(
        'Billed Amount', currency_field='currency_id',
        help="What this invoice line billed, before tax; negative on a credit note. On the "
             "Collected basis, the line's share of the money received, before tax.")
    # The same figure under the name it has on the Collected basis.
    collected_amount = fields.Monetary(related='sale_amount', string='Collected (before tax)')
    incentive_base = fields.Monetary(
        currency_field='currency_id',
        help="What the incentive was actually computed on for this line.")
    # Written when the sheet is computed, not related to the product: an approved
    # sheet keeps the basis it was approved on if the product is changed later.
    incentive_basis = fields.Selection(
        INCENTIVE_BASES, string='Counted On', readonly=True,
        help="What this product's base was taken from when the sheet was computed.")
    used_incentive_price = fields.Boolean(
        string='Own Base',
        help="This product carries its own incentive base — a fixed price or a "
             "margin — so the base above is not what the doctor was charged.")
    currency_id = fields.Many2one(related='sheet_id.currency_id')


class LabIncentiveSheetSlab(models.Model):
    """One slab of the rule as a sheet applied it: how much of the base fell in it,
    the rate it was paid at and what that gave.

    The rate is the one thing typed here. A manager may pay a month at a rate other
    than the rule's - for this executive, this month - and the sheet says so: the
    rule's own rate stays beside it and the change is written in the sheet's history.
    (client, 2026-12-17)
    """
    _name = 'lab.incentive.sheet.slab'
    _description = 'Incentive Sheet Slab'
    _order = 'sheet_id, amount_from, id'

    sheet_id = fields.Many2one('lab.incentive.sheet', required=True, ondelete='cascade',
                               index=True)
    amount_from = fields.Monetary(readonly=True, currency_field='currency_id')
    amount_to = fields.Monetary(readonly=True, currency_field='currency_id')
    incentive_type = fields.Selection(
        [('percent', 'Percentage'), ('fixed', 'Fixed Amount')], default='percent',
        required=True, readonly=True)
    rule_value = fields.Float("Rule's Rate", readonly=True)
    value = fields.Float('Rate', required=True)
    amount = fields.Monetary('In This Slab', readonly=True, currency_field='currency_id')
    incentive = fields.Monetary(readonly=True, currency_field='currency_id')
    applied = fields.Boolean(readonly=True)
    edited = fields.Boolean(compute='_compute_edited', store=True)
    currency_id = fields.Many2one(related='sheet_id.currency_id')

    @api.depends('value', 'rule_value')
    def _compute_edited(self):
        for slab in self:
            slab.edited = abs((slab.value or 0.0) - (slab.rule_value or 0.0)) > 1e-9

    @api.constrains('value', 'incentive_type')
    def _check_value(self):
        for slab in self:
            if slab.value < 0 or (slab.incentive_type == 'percent' and slab.value > 100):
                raise ValidationError(_(
                    "A slab's rate is a percentage between 0 and 100, or a fixed amount "
                    "that is not negative (%s).", slab.sheet_id.name))

    def _as_row(self):
        self.ensure_one()
        return {'amount_from': self.amount_from, 'amount_to': self.amount_to,
                'incentive_type': self.incentive_type, 'value': self.value}

    def _band_label(self):
        self.ensure_one()
        return self.sheet_id._band_text(self._as_row(), self.currency_id.sudo().format)

    def _rate_label(self, value=None):
        self.ensure_one()
        value = self.value if value is None else value
        if self.incentive_type == 'percent':
            return '%s%%' % ('%g' % value)
        return self.currency_id.sudo().format(value)

    def write(self, vals):
        if self.env.su:
            return super().write(vals)
        if set(vals) - {'value'}:
            raise AccessError(_("Only the rate of a slab can be changed on a sheet."))
        self.sheet_id._check_hand_entry(manager_only=True)
        before = {slab.id: slab.value for slab in self}
        res = super().write(vals)
        for sheet in self.sheet_id:
            sheet._apply_slabs()
            for slab in self.filtered(lambda line: line.sheet_id == sheet):
                if abs(before[slab.id] - slab.value) < 1e-9:
                    continue
                sheet.message_post(body=_(
                    "Slab %(band)s: rate changed from %(old)s to %(new)s (the rule says "
                    "%(rule)s).", band=slab._band_label(),
                    old=slab._rate_label(before[slab.id]), new=slab._rate_label(),
                    rule=slab._rate_label(slab.rule_value)))
        return res
