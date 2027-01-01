# Part of ebshel_purchase_amendment. See LICENSE file for full copyright and licensing details.
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAmend(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env["res.partner"].create({"name": "Amend Vendor"})
        Product = cls.env["product.product"]
        cls.resin, cls.wax, cls.disc = Product.create([
            {"name": name, "type": "consu", "is_storable": True, "standard_price": cost,
             "supplier_taxes_id": [Command.clear()]}
            for name, cost in (("Amend Resin", 100), ("Amend Wax", 40), ("Amend Disc", 700))
        ])
        cls.env["product.supplierinfo"].create({
            "partner_id": cls.vendor.id, "product_tmpl_id": cls.wax.product_tmpl_id.id, "price": 55})
        cls.manager = new_test_user(
            cls.env, "amend_manager",
            groups="purchase.group_purchase_manager,stock.group_stock_user")
        if "ebshel.purchase.request" in cls.env:
            cls.env.company.pr_po_enforcement = "off" if "off" in dict(
                cls.env["res.company"]._fields["pr_po_enforcement"]._description_selection(cls.env)
            ) else cls.env.company.pr_po_enforcement
        cls.po = cls._order([(cls.resin, 3, 100), (cls.disc, 2, 700)])

    @classmethod
    def _order(cls, rows):
        po = cls.env["purchase.order"].create({
            "partner_id": cls.vendor.id,
            "order_line": [
                Command.create({"product_id": p.id, "product_qty": q, "price_unit": c})
                for p, q, c in rows],
        })
        po.button_confirm()
        return po

    def _amend(self, po=None, user=None):
        po = (po or self.po).with_user(user or self.manager)
        amend = self.env["purchase.order.amend"].with_user(user or self.manager).browse(
            po.action_amend()["res_id"])
        amend.reason = "Vendor has another brand"
        return amend

    def _receive(self, po, qty):
        receipt = po.picking_ids.filtered(lambda p: p.state == "assigned")
        for move in receipt.move_ids:
            move.quantity = qty.get(move.product_id, 0)
            move.picked = bool(move.quantity)
        action = receipt.button_validate()
        if isinstance(action, dict):
            Form.from_action(self.env, action).save().process()

    def _open(self, po):
        return {
            m.product_id: m.product_uom_qty
            for m in po.picking_ids.move_ids if m.state not in ("done", "cancel")}

    def test_another_product_on_the_same_receipt(self):
        receipt = self.po.picking_ids
        amend = self._amend()
        with Form(amend) as form, form.line_ids.edit(0) as line:
            line.product_id = self.wax
            self.assertEqual(line.price_unit, 55, "the vendor's price for the new product")
            self.assertEqual(line.product_qty, 3)
            self.assertEqual(line.change, "changed")
            line.product_qty = 5
            line.price_unit = 50
        self.assertEqual(amend.new_total, 1650)
        amend.action_apply()
        line = self.po.order_line[0]
        self.assertRecordValues(line, [{
            "product_id": self.wax.id, "product_qty": 5, "price_unit": 50}])
        self.assertIn("Amend Wax", line.name)
        self.assertEqual(self.po.picking_ids, receipt)
        self.assertEqual(self._open(self.po), {self.wax: 5, self.disc: 2})
        self.assertEqual(line.move_ids.price_unit, 50)
        self.assertNotIn(self.resin, receipt.move_ids.product_id)
        self.assertEqual(self.po.amount_untaxed, 1650)
        self.assertEqual(self.po.amendment_count, 1)
        note = self.po.message_ids.filtered(lambda m: "Amendment 1" in (m.body or ""))
        self.assertIn("Vendor has another brand", note.body)
        self.assertIn("Amend Resin", note.body)
        self.assertIn("Amendment 1", receipt.message_ids[0].body)
        # and what was amended can be received
        self._receive(self.po, {self.wax: 5, self.disc: 2})
        self.assertEqual(self.po.order_line.mapped("qty_received"), [5, 2])
        self.assertEqual(self.po.receipt_status, "full")
        self.assertEqual(self.wax.qty_available, 5)
        self.assertFalse(self.resin.qty_available)

    def test_the_only_line_changes_product(self):
        po = self._order([(self.resin, 3, 100)])
        receipt = po.picking_ids
        amend = self._amend(po)
        with Form(amend) as form, form.line_ids.edit(0) as line:
            line.product_id = self.disc
        amend.action_apply()
        self.assertEqual(po.picking_ids, receipt)
        self.assertEqual(receipt.state, "assigned")
        self.assertEqual(self._open(po), {self.disc: 3})
        self.assertEqual(po.order_line.price_unit, 700)

    def test_add_and_remove(self):
        amend = self._amend()
        with Form(amend) as form:
            form.line_ids.remove(0)
            with form.line_ids.new() as line:
                line.product_id = self.wax
                line.product_qty = 4
                self.assertEqual(line.change, "new")
        amend.action_apply()
        self.assertEqual(self.po.order_line.product_id, self.disc | self.wax)
        self.assertEqual(len(self.po.picking_ids), 1)
        self.assertEqual(self._open(self.po), {self.disc: 2, self.wax: 4})

    def test_quantity_and_price_only(self):
        amend = self._amend()
        amend.line_ids[0].write({"product_qty": 8, "price_unit": 90})
        amend.line_ids[1].product_qty = 1
        amend.action_apply()
        self.assertEqual(self.po.order_line.mapped("product_qty"), [8, 1])
        self.assertEqual(self.po.order_line.mapped("price_unit"), [90, 700])
        self.assertEqual(self._open(self.po), {self.resin: 8, self.disc: 1})

    def test_received_keeps_its_product(self):
        self._receive(self.po, {self.resin: 1})
        amend = self._amend()
        self.assertEqual(amend.line_ids.mapped("fixed"), [True, False])
        self.assertEqual(amend.line_ids[0].min_qty, 1)
        amend.line_ids[0].product_id = self.wax
        with self.assertRaises(UserError):
            amend.action_apply()
        amend.line_ids[0].write({"product_id": self.resin.id, "product_qty": 0.5})
        with self.assertRaises(UserError):
            amend.action_apply()
        # the two that did not come are ordered as wax
        amend.line_ids[0].product_qty = 1
        with Form(amend) as form, form.line_ids.new() as line:
            line.product_id = self.wax
            line.product_qty = 2
        amend.action_apply()
        self.assertEqual(self._open(self.po), {self.disc: 2, self.wax: 2})
        self.assertEqual(self.po.order_line.filtered(
            lambda l: l.product_id == self.resin).qty_received, 1)

    def test_received_cannot_be_removed(self):
        self._receive(self.po, {self.resin: 3})
        amend = self._amend()
        amend.line_ids[0].unlink()
        with self.assertRaises(UserError):
            amend.action_apply()

    def test_billed_keeps_price_and_product(self):
        self._receive(self.po, {self.resin: 3, self.disc: 2})
        self.po.action_create_invoice()
        amend = self._amend()
        self.assertTrue(all(amend.line_ids.mapped("billed")))
        amend.line_ids[0].price_unit = 1
        with self.assertRaises(UserError):
            amend.action_apply()

    def test_received_meanwhile(self):
        amend = self._amend()
        amend.line_ids[0].product_id = self.wax
        self._receive(self.po, {self.resin: 3, self.disc: 2})
        with self.assertRaises(UserError):
            amend.action_apply()
        self.assertEqual(self.po.order_line[0].product_id, self.resin)

    def test_refusals(self):
        amend = self._amend()
        with self.assertRaises(UserError):     # nothing changed
            amend.action_apply()
        amend.line_ids[0].product_qty = 9
        amend.reason = " "
        with self.assertRaises(UserError):     # no reason
            amend.action_apply()
        amend.reason = "x"
        amend.line_ids.product_qty = 0
        with self.assertRaises(UserError):     # nothing left
            amend.action_apply()
        buyer = new_test_user(self.env, "amend_buyer", groups="purchase.group_purchase_user")
        with self.assertRaises(AccessError):
            self.po.with_user(buyer).action_amend()
        self.po.locked = True
        with self.assertRaises(UserError):
            self.po.with_user(self.manager).action_amend()
        draft = self.po.copy()
        self.assertFalse(draft.amendment_count)
        with self.assertRaises(UserError):
            draft.with_user(self.manager).action_amend()

    def test_an_order_made_from_a_request_is_amended_by_whoever_has_the_button(self):
        """It used to want a purchase request administrator as well, and the person
        with the button in front of them was turned away."""
        if "pr_direct" not in self.po._fields:
            self.skipTest("ebshel_purchase_request is not installed")
        self.po.pr_direct = True
        self.po.company_id.pr_require_po_approval = True
        self.assertFalse(self.manager.has_group("ebshel_purchase_request.group_pr_admin"))
        action = self.po.with_user(self.manager).action_amend()
        self.assertEqual(action["res_model"], "purchase.order.amend")
        amend = self.env["purchase.order.amend"].with_user(self.manager).browse(action["res_id"])
        amend.line_ids[0].product_qty = 5
        amend.reason = "Two more"
        amend.action_apply()
        self.assertEqual(self.po.order_line[0].product_qty, 5)
        self.assertEqual(self.po.amendment_count, 1)

    def test_what_waited_downstream_takes_stock(self):
        warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1)
        waiting = self.env["stock.move"].create({
            "product_id": self.resin.id, "product_uom_qty": 3, "uom_id": self.resin.uom_id.id,
            "location_id": warehouse.lot_stock_id.id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            "procure_method": "make_to_order",
            "move_orig_ids": [Command.set(self.po.order_line[0].move_ids.ids)],
        })
        waiting._action_confirm()
        amend = self._amend()
        with Form(amend) as form, form.line_ids.edit(0) as line:
            line.product_id = self.wax
        amend.action_apply()
        self.assertNotEqual(waiting.state, "cancel")
        self.assertEqual(waiting.procure_method, "make_to_stock")
        self.assertFalse(waiting.move_orig_ids)

    def test_from_a_purchase_request(self):
        if "ebshel.purchase.request" not in self.env:
            self.skipTest("ebshel_purchase_request is not installed")
        line = self.po.order_line[0]
        request = self.env["ebshel.purchase.request"].create({
            "description": "Resin",
            "line_ids": [Command.create({"product_id": self.resin.id, "name": "Resin", "qty": 3})]})
        line.request_line_ids = request.line_ids
        amend = self._amend()
        amend.line_ids[0].unlink()
        amend.action_apply()
        self.assertTrue(line.exists())
        self.assertEqual(line.product_qty, 0)
        self.assertEqual(line.request_line_ids, request.line_ids)
        self.assertEqual(self._open(self.po), {self.disc: 2})
