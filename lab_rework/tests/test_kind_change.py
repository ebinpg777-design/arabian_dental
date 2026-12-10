# -*- coding: utf-8 -*-
"""A case entered as the wrong type is put right afterwards, case and order together.

(client, 2026-12-10: "If any executive enters a rework as fresh work or trial or vice
versa, then he can edit the case and SO and change it to correct type.")
"""
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestKindChange(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        groups = [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id]
        cls.exec_user = cls.env['res.users'].create({
            'name': 'Type Exec', 'login': 'type_exec', 'group_ids': [(6, 0, groups)]})
        cls.other_exec = cls.env['res.users'].create({
            'name': 'Type Other', 'login': 'type_other', 'group_ids': [(6, 0, groups)]})
        cls.office = cls.env['res.users'].create({
            'name': 'Type Office', 'login': 'type_office',
            'group_ids': [(6, 0, [G('base.group_user').id,
                                  G('sales_team.group_sale_salesman_all_leads').id])]})
        route = cls.env['crm.team'].create({'name': 'Type Route', 'user_id': cls.exec_user.id})
        cls.clinic = cls.env['res.partner'].create({
            'name': 'Type Clinic', 'is_clinic': True, 'team_id': route.id})
        cls.crown = cls.env['product.product'].create(
            {'name': 'ZZ Type Crown', 'sale_ok': True, 'list_price': 1000})
        cls.reason = cls.env['lab.rework.reason'].search([], limit=1)
        cls.Case = cls.env['lab.case'].with_user(cls.exec_user)

    def _case(self, **vals):
        return self.Case.create(dict({
            'received_via': 'courier', 'partner_id': self.clinic.id, 'patient': 'Type Patient',
            'line_ids': [(0, 0, {'product_id': self.crown.id, 'ul': 'upper', 'quantity': 1})],
        }, **vals))

    def _confirmed(self, **vals):
        """A case whose order the office has verified and confirmed: past Edit Case."""
        case = self._case(**vals)
        case.action_submit()
        order = case.sudo().sale_order_id
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        case.invalidate_recordset()
        self.assertFalse(case.order_editable, "Edit Case is over once the order is confirmed")
        return case, order

    def _next_ordinary(self):
        return self.env['ir.sequence'].search(
            [('code', '=', 'sale.order')], limit=1).number_next_actual

    def _change(self, record, kind, user=None, **vals):
        """Change Type as the dialog does it: opened from the case or the order."""
        user = user or self.exec_user
        action = record.with_user(user).action_change_kind()
        wizard = self.env['lab.kind.change'].with_user(user).browse(action['res_id'])
        wizard.write(dict(vals, kind=kind))
        wizard.action_apply()
        record.invalidate_recordset()

    # ------------------------------------------------------------ the executive
    def test_new_work_that_was_a_rework(self):
        case, order = self._confirmed()
        was = order.name
        self.assertEqual(order.order_line.price_unit, 1000)
        self._change(case, 'rework', rework_reason_id=self.reason.id,
                     rework_note='came back loose')
        self.assertTrue(order.is_rework and not order.is_trial and not order.is_repair)
        self.assertTrue(order.name.startswith('RE'), order.name)
        self.assertEqual(order.rework_prev_name, was)
        self.assertEqual(order.rework_reason_id, self.reason)
        self.assertEqual(order.rework_note, 'came back loose')
        self.assertEqual(order.order_line.price_unit, 0.0, "a rework is not charged")
        self.assertEqual(order.amount_total, 0.0)
        self.assertEqual(case.case_kind, 'rework')
        self.assertEqual(case.rework_reason_id, self.reason)
        self.assertEqual(case.order_name, order.name, "the case shows the new number")
        self.assertIn('New Work', order.message_ids[0].body)
        self.assertIn('Type Exec', order.message_ids[0].body, "the order says who changed it")
        self.assertIn(was, order.message_ids[0].body)

    def test_a_rework_that_was_new_work_is_charged_again(self):
        case, order = self._confirmed(case_kind='rework', rework_reason_id=self.reason.id)
        self.assertTrue(order.name.startswith('RE'))
        self.assertEqual(order.order_line.price_unit, 0.0)
        self._change(case, 'new')
        self.assertFalse(order.is_rework or order.is_trial or order.is_repair)
        self.assertFalse(order.name.startswith(('RE', 'TR')),
                         "new work does not carry a rework number: %s" % order.name)
        self.assertEqual(order.order_line.price_unit, 1000, "new work is charged")
        self.assertFalse(order.rework_reason_id, "the rework details go with Rework")
        self.assertEqual(case.case_kind, 'new')
        self.assertFalse(case.rework_reason_id)

    def test_a_trial_that_was_new_work_is_charged_again(self):
        case, order = self._confirmed(case_kind='trial')
        self.assertEqual(order.order_line.price_unit, 0.0)
        self._change(case, 'new')
        self.assertFalse(order.is_trial)
        self.assertEqual(order.order_line.price_unit, 1000)
        # entered as a trial, it never had an ordinary number: it takes the next one
        self.assertFalse(order.name.startswith(('TR', 'RE')), order.name)
        self.assertFalse(order.rework_prev_name)
        self.assertEqual(case.order_name, order.name)

    def test_between_rework_and_trial_each_takes_its_own_number(self):
        case, order = self._confirmed()
        was = order.name
        self._change(case, 'trial')
        self.assertTrue(order.is_trial and order.name.startswith('TR'), order.name)
        self._change(case, 'rework', rework_reason_id=self.reason.id)
        self.assertTrue(order.is_rework and not order.is_trial)
        self.assertTrue(order.name.startswith('RE'), "a rework, on the rework numbers: %s" % order.name)
        self.assertEqual(order.rework_prev_name, was, "the number it started with is kept aside")
        self._change(case, 'trial')
        self.assertTrue(order.is_trial and not order.is_rework)
        self.assertTrue(order.name.startswith('TR'), "a trial, on the trial numbers: %s" % order.name)
        self.assertFalse(order.rework_reason_id)
        self.assertEqual(order.order_line.price_unit, 0.0)
        self._change(case, 'new')
        self.assertEqual(order.name, was, "and its own number comes back")
        self.assertEqual(order.order_line.price_unit, 1000)
        self.assertEqual(case.case_kind, 'new')

    def test_a_repair_keeps_number_and_price(self):
        case, order = self._confirmed()
        was = order.name
        self._change(case, 'repair')
        self.assertTrue(order.is_repair)
        self.assertEqual(order.name, was)
        self.assertEqual(order.order_line.price_unit, 1000)
        self.assertEqual(case.case_kind, 'repair')

    def test_a_price_the_office_set_is_not_touched_by_a_repair(self):
        case, order = self._confirmed()
        order.order_line.price_unit = 750
        self._change(case, 'repair')
        self.assertEqual(order.order_line.price_unit, 750)

    def test_a_rework_needs_its_reason_here_too(self):
        case, order = self._confirmed()
        with self.assertRaises(UserError):
            self._change(case, 'rework')
        self.assertFalse(order.is_rework)
        self.assertEqual(case.case_kind, 'new')

    def test_from_the_order_the_executive_opened(self):
        case, order = self._confirmed()
        self._change(order, 'trial')
        self.assertTrue(order.is_trial)
        self.assertEqual(case.case_kind, 'trial', "the case follows its order")
        # the button is on the form the executive is given, and names nothing they
        # are not given (a field of a narrower group breaks the whole form)
        Order = self.env['sale.order'].with_user(self.exec_user)
        arch = Order.get_view(view_type='form')['arch']
        self.assertIn('action_change_kind', arch)
        self.assertIn('lab_kind_change_block', Order.fields_get())

    def test_not_once_it_is_invoiced(self):
        case, order = self._confirmed()
        order.order_line.qty_delivered = 1
        invoice = order._create_invoices()
        invoice.action_post()
        case.invalidate_recordset()
        self.assertIn(invoice.name, case.kind_change_block)
        with self.assertRaises(UserError) as refused:
            self._change(case, 'rework', rework_reason_id=self.reason.id)
        self.assertIn(invoice.name, str(refused.exception), "it says which invoice")
        self.assertFalse(order.is_rework)
        self.assertEqual(case.case_kind, 'new')
        self.assertEqual(order.order_line.price_unit, 1000)

    def test_a_draft_invoice_stops_it_too(self):
        case, order = self._confirmed()
        order.order_line.qty_delivered = 1
        order._create_invoices()
        case.invalidate_recordset()
        self.assertTrue(case.kind_change_block)
        with self.assertRaises(UserError):
            self._change(case, 'trial')
        self.assertFalse(order.is_trial)

    def test_only_their_own(self):
        case, order = self._confirmed()
        wizard = self.env['lab.kind.change'].with_user(self.other_exec).create({
            'case_id': case.id, 'order_id': order.id, 'kind_was': 'new', 'kind': 'trial'})
        with self.assertRaises(AccessError):
            wizard.action_apply()
        self.assertFalse(order.is_trial)
        # the office may, on anybody's
        self._change(order, 'trial', user=self.office)
        self.assertTrue(order.is_trial)

    def test_before_the_order_is_confirmed_it_does_not_need_edit_case(self):
        case = self._case()
        case.action_submit()
        order = case.sudo().sale_order_id
        self.assertEqual(order.state, 'draft')
        state = order.verification_state
        self._change(case, 'trial')
        self.assertTrue(order.is_trial and order.name.startswith('TR'))
        self.assertEqual(order.verification_state, state, "it stays where it was in the queue")
        self.assertEqual(case.state, 'registered')

    # ------------------------------------------------------------ the office
    def test_the_case_follows_what_the_office_ticks(self):
        case, order = self._confirmed()
        order.with_user(self.office).write({
            'is_rework': True, 'rework_reason_id': self.reason.id})
        case.invalidate_recordset()
        self.assertEqual(case.case_kind, 'rework')
        self.assertEqual(case.rework_reason_id, self.reason)
        order.with_user(self.office).write({'is_rework': False})
        case.invalidate_recordset()
        self.assertEqual(case.case_kind, 'new')
        self.assertEqual(order.order_line.price_unit, 1000, "unticked, it is charged again")

    def test_edit_case_from_rework_to_trial(self):
        """The older way, while the office has not verified: both flags reach the
        order in one write."""
        case = self._case(case_kind='rework', rework_reason_id=self.reason.id)
        case.action_submit()
        order = case.sudo().sale_order_id
        self.assertTrue(order.name.startswith('RE'))
        ordinary = self._next_ordinary()
        case.action_reset_to_draft()
        case.case_kind = 'trial'
        case._onchange_case_kind()
        case.action_submit()
        self.assertTrue(order.is_trial and not order.is_rework)
        self.assertTrue(order.name.startswith('TR'), order.name)
        self.assertFalse(order.rework_prev_name,
                         "an RE number is not kept aside as the order's own")
        self.assertFalse(order.rework_reason_id)
        # and no ordinary number was spent on the way from one to the other
        self.assertEqual(self._next_ordinary(), ordinary)
