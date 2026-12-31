# Part of ebshel_purchase_amendment. See LICENSE file for full copyright and licensing details.
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    amendment_count = fields.Integer("Amendments", readonly=True, copy=False)
    amended_on = fields.Datetime("Last Amended", readonly=True, copy=False)

    def _check_can_amend(self):
        self.ensure_one()
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise AccessError(_("Only a Purchase Administrator can amend a confirmed order."))
        if self.state != "purchase":
            raise UserError(_("%s is not a confirmed order: change it directly.", self.name))
        if self.locked:
            raise UserError(_("%s is locked. Unlock it first.", self.name))
        # An order made straight from a purchase request is confirmed by a request
        # administrator where the company approves awards; an amendment is no way round it.
        if (
            "pr_direct" in self._fields
            and self.pr_direct
            and self.company_id.pr_require_po_approval
            and not self.env.user.has_group("ebshel_purchase_request.group_pr_admin")
        ):
            raise AccessError(_(
                "%s was made straight from a purchase request, so a Purchase Request "
                "administrator amends it.", self.name))

    def action_amend(self):
        self._check_can_amend()
        amend = self.env["purchase.order.amend"].create({
            "order_id": self.id,
            "line_ids": [
                fields.Command.create(line._amend_line_vals())
                for line in self.order_line
                if not line.display_type and not line.is_downpayment
            ],
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Amend %s", self.name),
            "res_model": "purchase.order.amend",
            "res_id": amend.id,
            "view_mode": "form",
            "target": "new",
            "context": {"dialog_size": "extra-large"},
        }


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    def _amend_is_fixed(self):
        """Something has arrived or been billed: the product is what it was."""
        self.ensure_one()
        return bool(
            self.qty_received
            or self.invoice_lines.filtered(lambda l: l.parent_state != "cancel")
            or self.move_ids.filtered(lambda m: m.state == "done")
        )

    def _amend_line_vals(self):
        self.ensure_one()
        return {
            "order_line_id": self.id,
            "sequence": self.sequence,
            "product_id": self.product_id.id,
            "name": self.name,
            "product_qty": self.product_qty,
            "uom_id": self.uom_id.id,
            "price_unit": self.price_unit,
            "discount": self.discount,
            "tax_ids": [fields.Command.set(self.tax_ids.ids)],
            "old_product_id": self.product_id.id,
            "old_name": self.name,
            "old_qty": self.product_qty,
            "old_uom_id": self.uom_id.id,
            "old_price_unit": self.price_unit,
            "old_discount": self.discount,
            "old_tax_ids": [fields.Command.set(self.tax_ids.ids)],
            "fixed": self._amend_is_fixed(),
            "billed": bool(self.qty_invoiced),
            "min_qty": max(self.qty_received, self.qty_invoiced, 0.0),
        }

    def _amend_keeps_link(self):
        """A line another document counts on goes to zero instead of away."""
        self.ensure_one()
        return bool("request_line_ids" in self._fields and self.sudo().request_line_ids)

    def _create_or_update_picking(self):
        # while a line changes product the amendment moves the receipt itself
        if self.env.context.get("amending_product"):
            return None
        return super()._create_or_update_picking()

    @api.ondelete(at_uninstall=False)
    def _unlink_except_purchase(self):
        if self.env.context.get("amending_lines"):
            return None
        return super()._unlink_except_purchase()

    def _amend_open_moves(self):
        return self.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))

    def _amend_drop_moves(self, moves):
        """Take moves nobody has received off their receipt."""
        # what waited for them downstream still needs its product, from stock
        waiting = moves.move_dest_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        moves.write({"move_dest_ids": [fields.Command.clear()]})
        if waiting:
            waiting.write({"procure_method": "make_to_stock"})
            waiting._recompute_state()
        moves.with_context(cancel_backorder=False)._action_cancel()
        emptied = moves.picking_id.filtered(lambda p: not (p.move_ids - moves))
        # a receipt with nothing else on it stays, cancelled, with what it was for
        moves.filtered(lambda m: m.picking_id not in emptied).unlink()

    def _amend_replace(self, vals):
        """Another product (or unit) on a line of which nothing has arrived."""
        self.ensure_one()
        old_moves = self._amend_open_moves()
        picking = old_moves.picking_id[:1] or self.order_id.picking_ids.filtered(
            lambda p: p.state not in ("done", "cancel") and p.picking_type_code == "incoming")[:1]
        old_moves.write({"purchase_line_id": False})
        self.write({"move_dest_ids": [fields.Command.clear()]})
        line = self.with_context(amending_product=True)
        line.write(vals)
        # the product and unit bring their own price and taxes; the ones agreed win
        agreed = {k: vals[k] for k in ("price_unit", "discount", "tax_ids", "name") if k in vals}
        line.write({**agreed, "technical_price_unit": vals["price_unit"]})
        self.env.flush_all()
        if self.product_id.type == "consu" and self.product_qty > 0:
            moves = self._create_stock_moves(picking)
            moves.with_context(move_picking_partner_id=self.partner_id)._action_confirm()._action_assign()
        self._amend_drop_moves(old_moves)
        self._compute_qty_received_method()

    def _amend_remove(self):
        self.ensure_one()
        if self._amend_keeps_link():
            self._amend_drop_moves(self._amend_open_moves())
            self.with_context(amending_product=True).write({"product_qty": 0.0})
            return
        self._amend_drop_moves(self._amend_open_moves())
        self.with_context(amending_lines=True).unlink()
