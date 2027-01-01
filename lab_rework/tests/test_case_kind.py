# -*- coding: utf-8 -*-
"""A case is new work, a rework or a trial, and its order is that kind.

(client, 2026-11-27: "In the case entry able to enter the Rework SO with new entry
sequence. Also another type of SO: Trial SOs, unit price zero, another sequence.
Executive can enter the Trial and Rework SOs")
"""
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCaseKind(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        groups = [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id]
        cls.exec_user = cls.env['res.users'].create({
            'name': 'Kind Exec', 'login': 'kind_exec', 'group_ids': [(6, 0, groups)]})
        route = cls.env['crm.team'].create({'name': 'Kind Route', 'user_id': cls.exec_user.id})
        cls.clinic = cls.env['res.partner'].create({
            'name': 'Kind Clinic', 'is_clinic': True, 'team_id': route.id})
        cls.crown = cls.env['product.product'].create(
            {'name': 'ZZ Kind Crown', 'sale_ok': True, 'list_price': 1000})
        cls.reason = cls.env['lab.rework.reason'].search([], limit=1)
        cls.Case = cls.env['lab.case'].with_user(cls.exec_user)

    def _case(self, **vals):
        return self.Case.create(dict({
            'received_via': 'courier', 'partner_id': self.clinic.id, 'patient': 'Kind Patient',
            'line_ids': [(0, 0, {'product_id': self.crown.id, 'ul': 'upper', 'quantity': 2})],
        }, **vals))

    def _order(self, case):
        case.action_submit()
        return case.sudo().sale_order_id

    def test_new_work_is_an_ordinary_charged_order(self):
        order = self._order(self._case())
        self.assertFalse(order.is_rework or order.is_trial)
        self.assertFalse(order.name.startswith(('RE', 'TR')))
        self.assertEqual(order.order_line.price_unit, 1000)

    def test_a_rework_case_makes_a_rework_order(self):
        self.assertTrue(self.reason, "the module ships rework reasons")
        case = self._case(case_kind='rework', rework_reason_id=self.reason.id,
                          rework_note='loose at the margin')
        order = self._order(case)
        self.assertTrue(order.is_rework)
        self.assertTrue(order.name.startswith('RE'), order.name)
        self.assertEqual(order.rework_reason_id, self.reason)
        self.assertEqual(order.rework_note, 'loose at the margin')
        self.assertEqual(order.order_line.price_unit, 0.0, "a rework is not charged")
        self.assertFalse(order.repeat_patient_note, "a rework IS the same patient again")

    def test_a_rework_or_trial_of_tray_work_is_still_free(self):
        """Aligners are priced by the tray; redone or tried in, they cost nothing
        all the same, and the free line is not called a hand-typed price."""
        aligner = self.env['product.product'].create({
            'name': 'ZZ Kind Aligners', 'sale_ok': True, 'list_price': 0.0,
            'tray_priced': True, 'tray_price': 1000.0})
        trays = [(0, 0, {'product_id': aligner.id, 'ul': 'ul',
                         'tray_upper': 10, 'tray_lower': 8})]
        charged = self._order(self._case(line_ids=trays)).order_line
        self.assertEqual(charged.tray_count, 18)
        self.assertTrue(charged.price_unit, "new work is charged by the tray")
        rework = self._order(self._case(
            case_kind='rework', rework_reason_id=self.reason.id, line_ids=trays)).order_line
        self.assertEqual((rework.tray_count, rework.price_unit, rework.price_total), (18, 0.0, 0.0))
        self.assertFalse(rework.tray_off)
        rework.write({'tray_upper': 12})
        self.assertEqual(rework.price_unit, 0.0, "more trays on a rework: still free")
        trial = self._order(self._case(case_kind='trial', line_ids=trays)).order_line
        self.assertEqual((trial.tray_count, trial.price_unit), (18, 0.0))

    def test_a_rework_needs_its_reason(self):
        case = self._case(case_kind='rework')
        with self.assertRaises(UserError):
            case.action_submit()
        self.assertFalse(case.sudo().sale_order_id)

    def test_a_trial_case_makes_a_free_trial_order_on_its_own_numbers(self):
        first = self._order(self._case(case_kind='trial'))
        second = self._order(self._case(case_kind='trial', patient='Kind Patient Two'))
        self.assertTrue(first.is_trial and not first.is_rework)
        self.assertTrue(first.name.startswith('TR') and second.name.startswith('TR'))
        self.assertNotEqual(first.name, second.name)
        self.assertEqual(first.order_line.price_unit, 0.0, "a trial is not charged")
        self.assertEqual(first.amount_total, 0.0)

    def test_the_office_can_tick_trial_too(self):
        order = self.env['sale.order'].create({
            'partner_id': self.clinic.id,
            'order_line': [(0, 0, {'product_id': self.crown.id, 'product_uom_qty': 1})]})
        was = order.name
        self.assertEqual(order.order_line.price_unit, 1000)
        order.is_trial = True
        self.assertTrue(order.name.startswith('TR'))
        self.assertEqual(order.order_line.price_unit, 0.0)
        order.is_trial = False
        self.assertEqual(order.name, was, "the number it had comes back")
        with self.assertRaises(ValidationError):
            order.write({'is_trial': True, 'is_rework': True})

    # -- "The trials don't need invoicing" (client, 2027-01-01) ----------------
    def _confirmed_trial(self):
        """A trial of a product billed on what is ordered: the kind that asked for
        an invoice from the day it was confirmed."""
        product = self.env['product.product'].create({
            'name': 'ZZ Kind Try-in', 'sale_ok': True, 'list_price': 700,
            'type': 'consu', 'is_storable': False, 'invoice_policy': 'order'})
        order = self.env['sale.order'].create({
            'partner_id': self.clinic.id, 'patient': 'Kind Patient', 'is_trial': True,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 2})]})
        vals = {'company_warning': True}
        if 'verification_state' in order._fields:
            vals['verification_state'] = 'verified'
        order.write(vals)
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        return order

    def test_a_trial_never_asks_for_an_invoice(self):
        order = self._confirmed_trial()
        line = order.order_line
        self.assertEqual(line.qty_to_invoice, 0.0)
        self.assertEqual((line.invoice_status, order.invoice_status), ('no', 'no'))
        self.assertFalse(order.lab_has_delivered_to_invoice, "no Invoice & Print on a trial")
        with self.assertRaises(UserError, msg="there is nothing on a trial to invoice"):
            order._create_invoices()
        # the same order as work the clinic pays for asks for its bill again
        order.is_trial = False
        self.assertEqual(line.qty_to_invoice, 2.0)
        self.assertEqual(order.invoice_status, 'to invoice')

    def test_a_delivered_trial_is_finished_with(self):
        order = self._confirmed_trial()
        transfers = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
        if not transfers:
            self.skipTest("this database makes no delivery transfer for the product")
        self.assertFalse(order.invoicing_closed)
        for move in transfers.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        transfers.with_context(skip_sms=True, skip_backorder=True).button_validate()
        self.assertEqual(set(transfers.mapped('state')), {'done'})
        self.assertTrue(order.invoicing_closed, "gone out: nothing is left to do on it")
        self.assertEqual(order.invoice_status, 'invoiced', "so it leaves the lists of open work")
        self.assertFalse(order.invoice_ids, "and it was never billed")
        # turned into charged work after all, it is open for its bill again
        order.is_trial = False
        self.assertFalse(order.invoicing_closed)
        self.assertEqual(order.invoice_status, 'to invoice')

    def test_a_charged_order_is_not_closed_by_its_delivery(self):
        order = self._confirmed_trial()
        order.is_trial = False
        transfers = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
        if not transfers:
            self.skipTest("this database makes no delivery transfer for the product")
        for move in transfers.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
        transfers.with_context(skip_sms=True, skip_backorder=True).button_validate()
        self.assertFalse(order.invoicing_closed)
        self.assertEqual(order.invoice_status, 'to invoice')
