# Part of ebshel_purchase_amendment. See LICENSE file for full copyright and licensing details.
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang


class PurchaseOrderAmend(models.TransientModel):
    _name = "purchase.order.amend"
    _description = "Amend a Purchase Order"

    order_id = fields.Many2one("purchase.order", required=True, readonly=True, ondelete="cascade")
    partner_id = fields.Many2one(related="order_id.partner_id")
    company_id = fields.Many2one(related="order_id.company_id")
    currency_id = fields.Many2one(related="order_id.currency_id")
    reason = fields.Char(help="Why the order is changed. It is written on the order.")
    line_ids = fields.One2many("purchase.order.amend.line", "amend_id", string="Products")
    old_total = fields.Monetary("Now", related="order_id.amount_untaxed")
    new_total = fields.Monetary("After", compute="_compute_new_total")

    @api.depends("line_ids.subtotal")
    def _compute_new_total(self):
        for amend in self:
            amend.new_total = sum(amend.line_ids.mapped("subtotal"))

    def action_apply(self):
        self.ensure_one()
        order = self.order_id
        order._check_can_amend()
        if not (self.reason or "").strip():
            raise UserError(_("Write the reason for the amendment."))
        lines = self.line_ids.filtered("product_id")
        if not lines.filtered(lambda l: l.product_qty > 0):
            raise UserError(_("Nothing would be left on the order. Cancel the order instead."))
        self._check_unchanged_meanwhile()
        for line in lines:
            line._check_amendment()

        kept = lines.order_line_id
        notes = []
        removed = self._offered_lines() - kept
        for old in removed:
            if old._amend_is_fixed():
                raise UserError(_(
                    "%s has been received or billed, so it stays on the order. Lower its "
                    "quantity to what has arrived instead.", old.product_id.display_name))
        changed = lines.filtered(lambda l: l.order_line_id and l._is_changed())
        added = lines.filtered(lambda l: not l.order_line_id and l.product_qty > 0)
        if not (removed or changed or added):
            raise UserError(_("Nothing has been changed yet."))

        # added first: the open receipt they belong on is still open
        receipts = order.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        for line in added:
            notes.append((_("Added"), False, line._describe()))
            self.env["purchase.order.line"].create({**line._order_line_vals(), "order_id": order.id})
        for line in changed:
            notes.append((_("Changed"), line._describe(old=True), line._describe()))
            line._apply_change()
        for old in removed:
            notes.append((_("Removed"), self._describe(
                old.product_id, old.product_qty, old.uom_id, old.price_unit), False))
            old._amend_remove()
        self.env.flush_all()

        # purchases reserved against a department's budget: reserve and check again
        if hasattr(order, "_apply_budget_commitment"):
            order._apply_budget_commitment()
        order.write({
            "amendment_count": order.amendment_count + 1,
            "amended_on": fields.Datetime.now(),
        })
        body = self._note(notes)
        order.message_post(body=body, subtype_xmlid="mail.mt_note")
        for picking in (receipts | order.picking_ids).filtered(lambda p: p.state != "done"):
            picking.message_post(body=body, subtype_xmlid="mail.mt_note")
        return {"type": "ir.actions.act_window_close"}

    def _offered_lines(self):
        return self.order_id.order_line.filtered(lambda l: not l.display_type and not l.is_downpayment)

    def _check_unchanged_meanwhile(self):
        """Somebody else may have received, billed or edited while this was open."""
        self.ensure_one()
        again = _("%s has changed since this window was opened. Close it and open Amend PO again.",
                  self.order_id.name)
        for line in self.line_ids.filtered("old_product_id"):
            now = line.order_line_id.exists()
            if (
                not now
                or now.product_id != line.old_product_id
                or now.uom_id != line.old_uom_id
                or now.uom_id.compare(now.product_qty, line.old_qty)
                or now.price_unit != line.old_price_unit
                or now._amend_is_fixed() != line.fixed
            ):
                raise UserError(again)
        # a line written after the window opened is not one that was removed in it
        if any(line.create_date > self.create_date for line in self._offered_lines()):
            raise UserError(again)

    def _describe(self, product, qty, uom, price):
        return _(
            "%(product)s: %(qty)s %(uom)s at %(price)s",
            product=product.display_name,
            qty=formatLang(self.env, qty, dp="Product Unit"),
            uom=uom.name or "",
            price=formatLang(self.env, price, currency_obj=self.currency_id),
        )

    def _note(self, notes):
        rows = Markup().join(
            Markup("<li><b>%s</b> %s%s%s</li>") % (
                what, old or "", Markup(" &#8594; ") if old and new else "", new or "")
            for what, old, new in notes
        )
        return Markup("<p><b>%s</b><br/>%s</p><ul>%s</ul>") % (
            _("Amendment %(number)s of %(order)s",
              number=self.order_id.amendment_count, order=self.order_id.name),
            _("Reason: %s", self.reason.strip()),
            rows,
        )


class PurchaseOrderAmendLine(models.TransientModel):
    _name = "purchase.order.amend.line"
    _description = "Amend a Purchase Order: Line"
    _order = "sequence, id"

    amend_id = fields.Many2one("purchase.order.amend", required=True, ondelete="cascade")
    order_line_id = fields.Many2one("purchase.order.line", readonly=True, ondelete="cascade")
    sequence = fields.Integer(default=1000)
    company_id = fields.Many2one(related="amend_id.company_id")
    currency_id = fields.Many2one(related="amend_id.currency_id")
    product_id = fields.Many2one(
        "product.product", domain="[('purchase_ok', '=', True)]", check_company=True)
    name = fields.Text("Description")
    product_qty = fields.Float("Quantity", digits="Product Unit", default=1.0)
    uom_id = fields.Many2one("uom.uom", "Unit")
    price_unit = fields.Float("Unit Price", digits="Product Price")
    discount = fields.Float("Disc.%", digits="Discount")
    tax_ids = fields.Many2many(
        "account.tax", "purchase_order_amend_line_tax_rel", string="Taxes", check_company=True,
        domain="[('type_tax_use', '=', 'purchase')]")
    subtotal = fields.Monetary("Amount", compute="_compute_subtotal")

    old_product_id = fields.Many2one("product.product", readonly=True)
    old_name = fields.Text(readonly=True)
    old_qty = fields.Float(digits="Product Unit", readonly=True)
    old_uom_id = fields.Many2one("uom.uom", readonly=True)
    old_price_unit = fields.Float(digits="Product Price", readonly=True)
    old_discount = fields.Float(digits="Discount", readonly=True)
    old_tax_ids = fields.Many2many(
        "account.tax", "purchase_order_amend_line_old_tax_rel", readonly=True)
    fixed = fields.Boolean("Received or billed", readonly=True)
    billed = fields.Boolean(readonly=True)
    min_qty = fields.Float("Received / Billed", digits="Product Unit", readonly=True)
    change = fields.Selection(
        [("same", "No change"), ("changed", "Changed"), ("new", "New")],
        string="Status", compute="_compute_change")

    @api.depends("product_qty", "price_unit", "discount", "tax_ids", "product_id")
    def _compute_subtotal(self):
        for line in self:
            order = line.amend_id.order_id
            base = line.product_qty * line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            if line.tax_ids and base:
                # as on the order: a tax included in the price is not part of the amount
                base = line.tax_ids.compute_all(
                    line.price_unit * (1 - (line.discount or 0.0) / 100.0),
                    currency=line.currency_id, quantity=line.product_qty,
                    product=line.product_id, partner=order.partner_id)["total_excluded"]
            line.subtotal = base

    @api.depends("product_id", "product_qty", "uom_id", "price_unit", "discount", "tax_ids", "name")
    def _compute_change(self):
        for line in self:
            if not line.old_product_id:
                line.change = "new"
            else:
                line.change = "changed" if line._is_changed() else "same"

    def _is_changed(self):
        self.ensure_one()
        return bool(
            self.product_id != self.old_product_id
            or self.uom_id != self.old_uom_id
            or self.product_qty != self.old_qty
            or self.price_unit != self.old_price_unit
            or self.discount != self.old_discount
            or self.tax_ids._origin != self.old_tax_ids._origin
            or (self.name or "") != (self.old_name or "")
        )

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if not self.product_id:
            return
        if self.product_id == self.old_product_id:   # back to what it was
            self.name = self.old_name
            self.uom_id = self.old_uom_id
            self.price_unit = self.old_price_unit
            self.discount = self.old_discount
            self.tax_ids = self.old_tax_ids
            return
        # the order's own rules: the vendor's price if there is one, else the cost
        order = self.amend_id.order_id._origin or self.amend_id.order_id
        probe = self.env["purchase.order.line"].new({
            "order_id": order.id,
            "product_id": self.product_id.id,
        })
        probe.onchange_product_id()
        probe.product_qty = self.product_qty or 1.0
        self.name = probe.name
        self.uom_id = probe.uom_id
        self.price_unit = probe.price_unit
        self.discount = probe.discount
        self.tax_ids = probe.tax_ids._origin

    def _check_amendment(self):
        self.ensure_one()
        product = self.product_id.display_name
        if self.product_qty < 0 or self.price_unit < 0:
            raise UserError(_("%s: the quantity and price cannot be negative.", product))
        if not self.uom_id or not self.uom_id._has_common_reference(self.product_id.uom_id):
            raise UserError(_("%s: choose a unit that fits the product.", product))
        if not self.order_line_id:
            return
        if self.fixed and (self.product_id != self.old_product_id or self.uom_id != self.old_uom_id):
            raise UserError(_(
                "%(product)s has been received or billed, so its line keeps the product. Lower "
                "the quantity to %(qty)s and add the other product on a new line.",
                product=self.old_product_id.display_name,
                qty=formatLang(self.env, self.min_qty, dp="Product Unit")))
        least = max(self.order_line_id.qty_received, self.order_line_id.qty_invoiced, 0.0)
        if self.uom_id.compare(self.product_qty, least) < 0:
            raise UserError(_(
                "%(product)s: %(qty)s received or billed already, the quantity cannot go below that.",
                product=product, qty=formatLang(self.env, least, dp="Product Unit")))
        if self.billed and (
            self.price_unit != self.old_price_unit or self.discount != self.old_discount
            or self.tax_ids != self.old_tax_ids
        ):
            raise UserError(_("%s is billed: its price and taxes stay.", product))

    def _order_line_vals(self):
        self.ensure_one()
        vals = {
            "product_id": self.product_id.id,
            "name": self.name or self.product_id.display_name,
            "product_qty": self.product_qty,
            "uom_id": self.uom_id.id,
            "price_unit": self.price_unit,
            "discount": self.discount,
            "tax_ids": [fields.Command.set(self.tax_ids.ids)],
        }
        if not self.order_line_id:
            order = self.amend_id.order_id
            vals["date_planned"] = order.date_planned or fields.Datetime.now()
            vals["sequence"] = max(order.order_line.mapped("sequence") or [10]) + 1
            vals["technical_price_unit"] = self.price_unit
        return vals

    def _apply_change(self):
        self.ensure_one()
        line = self.order_line_id
        vals = self._order_line_vals()
        if self.product_id != self.old_product_id or self.uom_id != self.old_uom_id:
            line._amend_replace(vals)
            return
        if not self.product_qty and not self.fixed:
            line._amend_drop_moves(line._amend_open_moves())
            line.with_context(amending_product=True).write({"product_qty": 0.0})
            return
        same = {
            "product_id": True, "uom_id": True,
            "name": (self.name or "") == (self.old_name or ""),
            "product_qty": self.product_qty == self.old_qty,
            "price_unit": self.price_unit == self.old_price_unit,
            "discount": self.discount == self.old_discount,
            "tax_ids": self.tax_ids == self.old_tax_ids,
        }
        vals = {k: v for k, v in vals.items() if not same[k]}
        # a quantity makes the order look its price up again; the one agreed stays
        if "product_qty" in vals:
            vals.setdefault("price_unit", self.price_unit)
        line.write(vals)
        if line.price_unit != self.price_unit:
            line.write({"price_unit": self.price_unit})

    def _describe(self, old=False):
        self.ensure_one()
        if old:
            return self.amend_id._describe(
                self.old_product_id, self.old_qty, self.old_uom_id, self.old_price_unit)
        return self.amend_id._describe(self.product_id, self.product_qty, self.uom_id, self.price_unit)
