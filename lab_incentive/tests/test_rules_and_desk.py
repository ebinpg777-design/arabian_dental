# -*- coding: utf-8 -*-
"""Flexible incentives (client, 2026-12-17): "Total collection ... excludes the
discounts, credit notes and other write-off. Only payments should be considered for
the executives. The GST should be reduced from the payment. Also any reworks in that
period then the total amount should be reduced (rework amount should be entered by
accountant). There should be separate rules for executives. Create sheet with amount
in the slab and manager can edit the percentage in the sheet."
"""
from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import HttpCase, tagged

from .test_collected_basis import CollectedCommon
from .test_ph2_epic_g import IncentiveCommon


class FlexibleCommon(IncentiveCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.accountant = cls.env['res.users'].create({
            'name': 'Flexible Accounts', 'login': 'inc_flex_accounts',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id,
                                  cls.env.ref('account.group_account_manager').id])]})
        # internal salespeople: month-end leaves out share users, and the fixture's
        # executive holds the Field Work group alone
        cls.other = cls.env['res.users'].create({
            'name': 'Flexible Other Exec', 'login': 'inc_flex_other',
            'group_ids': [(6, 0, [cls.env.ref('sales_team.group_sale_salesman').id,
                                  cls.env.ref('lab_fieldwork.group_fieldwork_executive').id])]})
        cls.general = cls.env['res.users'].create({
            'name': 'Flexible General Exec', 'login': 'inc_flex_general',
            'group_ids': [(6, 0, [cls.env.ref('sales_team.group_sale_salesman').id,
                                  cls.env.ref('lab_fieldwork.group_fieldwork_executive').id])]})

    def _computed(self, qty=15, executive=None):
        """A computed sheet on `qty` plain appliances at 1,000: 15 -> a base of 15,000,
        in the fixture's second slab (10% flat)."""
        self._order(self.plain, qty=qty, user=executive)
        sheet = self._sheet(executive=executive)
        sheet.action_compute()
        return sheet


@tagged('post_install', '-at_install')
class TestRulesPerExecutive(FlexibleCommon):

    def _own_rule(self, **vals):
        rule = self.env['lab.incentive.rule'].create(dict({
            'name': 'Own Rule', 'date_from': '2020-01-01', 'slab_mode': 'flat',
            'executive_ids': [(6, 0, self.other.ids)]}, **vals))
        self.env['lab.incentive.rule.slab'].create({
            'rule_id': rule.id, 'amount_from': 0, 'amount_to': 0,
            'incentive_type': 'percent', 'value': 20})
        return rule

    def test_an_executive_named_on_a_rule_is_paid_by_it(self):
        own = self._own_rule()
        mine = self._computed(qty=2)
        theirs = self._computed(qty=2, executive=self.other)
        self.assertEqual(mine.rule_id, self.rule, "nobody named them: the general rule")
        self.assertEqual(mine.incentive_amount, 100.0, "5% of 2,000")
        self.assertEqual(theirs.rule_id, own)
        self.assertEqual(theirs.incentive_amount, 400.0, "20% of 2,000")

    def test_the_general_rule_is_the_one_that_names_nobody(self):
        own = self._own_rule()
        Rule = self.env['lab.incentive.rule']
        today = self._this_month()
        self.assertEqual(Rule._active_rule(self.env.company, today), self.rule)
        self.assertEqual(Rule._active_rule(self.env.company, today, self.executive), self.rule)
        self.assertEqual(Rule._active_rule(self.env.company, today, self.other), own)

    def test_an_executive_is_on_one_rule_at_a_time(self):
        self._own_rule()
        with self.assertRaises(ValidationError):
            self._own_rule(name='Second Own Rule')
        # one that ended before the other started is no clash
        self._own_rule(name='Last Year', date_from='2019-01-01', date_to='2019-12-31')

    def test_a_rule_counts_on_its_own_basis(self):
        """The general rule follows month-end (billed here); the other executive's rule
        says Billed and paid, and nothing of theirs is paid."""
        self._own_rule(basis='paid')
        mine = self._computed(qty=2, executive=self.general)
        theirs = self._computed(qty=2, executive=self.other)
        self.assertEqual((mine.basis, mine.total_sales), ('invoiced', 2000.0))
        self.assertEqual((theirs.basis, theirs.total_sales), ('paid', 0.0))
        wizard = self.env['lab.incentive.generate.wizard'].create({'period': self._this_month()})
        preview = wizard.preview_data
        self.assertTrue(preview['mixed'])
        rows = {row['id']: row for row in preview['rows']}
        self.assertEqual(rows[self.other.id]['basis'], 'paid')
        self.assertTrue(rows[self.other.id]['own_rule'])
        self.assertFalse(rows[self.general.id]['own_rule'])
        self.assertEqual(rows[self.general.id]['basis'], 'invoiced')


@tagged('post_install', '-at_install')
class TestSlabsOnTheSheet(FlexibleCommon):

    def test_bands_typed_a_rupee_apart_add_up_to_the_base(self):
        """0 - 200,000 then 200,001 - 300,000: the rupee between them belongs to no
        band, and the amounts in the slabs would not add up to the base."""
        slabs = [
            {'amount_from': 0, 'amount_to': 200000, 'incentive_type': 'percent', 'value': 0},
            {'amount_from': 200001, 'amount_to': 300000, 'incentive_type': 'percent', 'value': 10},
            {'amount_from': 300001, 'amount_to': 500000, 'incentive_type': 'percent', 'value': 12},
            {'amount_from': 500001, 'amount_to': 10000000, 'incentive_type': 'percent', 'value': 15},
        ]
        rows = self.env['lab.incentive.rule']._slab_rows('telescopic', slabs, 350000.0)
        self.assertEqual([row['amount'] for row in rows], [200000.0, 100000.0, 50000.0, 0.0])
        self.assertEqual(sum(row['amount'] for row in rows), 350000.0)
        self.assertEqual(sum(row['incentive'] for row in rows), 16000.0)
        self.assertEqual([row['applied'] for row in rows], [True, True, True, False])

    def test_the_sheet_carries_the_amount_in_each_slab(self):
        self.rule.slab_mode = 'telescopic'
        sheet = self._computed()
        slabs = sheet.slab_ids.sorted('amount_from')
        self.assertEqual(slabs.mapped('amount'), [10000.0, 5000.0])
        self.assertEqual(slabs.mapped('incentive'), [500.0, 500.0])
        self.assertEqual(sum(slabs.mapped('amount')), sheet.total_base)
        self.assertEqual(sheet.incentive_amount, 1000.0)
        self.assertEqual(sheet.slab_mode, 'telescopic')

    def test_a_manager_pays_a_slab_at_another_rate_on_the_sheet(self):
        sheet = self._computed()
        self.assertEqual(sheet.incentive_amount, 1500.0, "10% flat on 15,000")
        top = sheet.slab_ids.sorted('amount_from')[-1]
        sheet.with_user(self.manager).set_slab_rate(top.id, 12)
        self.assertEqual(sheet.incentive_amount, 1800.0)
        self.assertTrue(sheet.rates_edited)
        self.assertEqual((top.value, top.rule_value, top.edited), (12.0, 10.0, True))
        self.assertEqual(self.rule.slab_ids.sorted('amount_from')[-1].value, 10.0,
                         "the rule itself is not touched")
        note = sheet.message_ids[0].body
        self.assertIn('rate changed from 10% to 12%', note)
        self.assertEqual(sheet.message_ids[0].author_id, self.manager.partner_id)
        data = sheet.slab_widget_data
        self.assertTrue(data['rates_edited'])
        self.assertEqual(data['slabs'][-1]['rule_label'], '10%')

    def test_computing_again_keeps_the_rate_and_the_rework(self):
        sheet = self._computed(executive=self.general)
        top = sheet.slab_ids.sorted('amount_from')[-1]
        sheet.with_user(self.manager).set_slab_rate(top.id, 12)
        sheet.with_user(self.accountant).set_rework(2000, 'two remakes')
        self.assertEqual(sheet.incentive_amount, 1560.0, "12% of 13,000")
        sheet.action_compute()
        top = sheet.slab_ids.sorted('amount_from')[-1]
        self.assertEqual((top.value, top.rule_value), (12.0, 10.0))
        self.assertEqual((sheet.rework_amount, sheet.rework_note), (2000.0, 'two remakes'))
        self.assertEqual(sheet.incentive_amount, 1560.0)
        # and month-end's preview says the same before anything is written
        wizard = self.env['lab.incentive.generate.wizard'].create({'period': self._this_month()})
        row = next(r for r in wizard.preview_data['rows'] if r['id'] == self.general.id)
        self.assertEqual((row['rework'], row['base'], row['incentive']), (2000.0, 13000.0, 1560.0))
        self.assertTrue(row['rates_edited'])

    def test_back_to_the_rules_rates(self):
        sheet = self._computed()
        top = sheet.slab_ids.sorted('amount_from')[-1]
        sheet.with_user(self.manager).set_slab_rate(top.id, 12)
        sheet.with_user(self.manager).action_reset_rates()
        self.assertFalse(sheet.rates_edited)
        self.assertEqual(sheet.incentive_amount, 1500.0)

    def test_a_rate_that_is_no_rate_is_refused(self):
        sheet = self._computed()
        top = sheet.slab_ids.sorted('amount_from')[-1]
        with self.assertRaises(ValidationError):
            sheet.with_user(self.manager).set_slab_rate(top.id, 120)
        for junk in ('nan', 'inf', 'ten'):
            with self.assertRaises(UserError):
                sheet.with_user(self.manager).set_slab_rate(top.id, junk)
        with self.assertRaises(UserError):
            sheet.with_user(self.accountant).set_rework('nan')
        with self.assertRaises(UserError):
            sheet.with_user(self.accountant).set_rework(-5)

    # ------------------------------------------------------------------ who may
    def test_accounts_enters_the_rework_but_no_rate(self):
        sheet = self._computed()
        top = sheet.slab_ids.sorted('amount_from')[-1]
        sheet.with_user(self.accountant).set_rework(1000)
        self.assertEqual(sheet.rework_amount, 1000.0)
        with self.assertRaises(AccessError):
            sheet.with_user(self.accountant).set_slab_rate(top.id, 12)
        self.assertEqual(top.value, 10.0)

    def test_an_executive_types_nothing(self):
        sheet = self._computed()
        top = sheet.slab_ids.sorted('amount_from')[-1]
        own = sheet.with_user(self.executive)
        with self.assertRaises(AccessError):
            own.set_rework(0)
        with self.assertRaises(AccessError):
            own.set_slab_rate(top.id, 50)
        with self.assertRaises(AccessError):
            top.with_user(self.executive).write({'value': 50})
        sheet.with_user(self.manager).action_approve()   # shown to its executive from here
        self.env.invalidate_all()
        self.assertEqual(own.slab_widget_data['can'], {'rework': False, 'rates': False})

    def test_nobody_types_on_their_own_sheet(self):
        sheet = self._computed(executive=self.manager)
        top = sheet.slab_ids.sorted('amount_from')[-1]
        with self.assertRaises(UserError):
            sheet.with_user(self.manager).set_slab_rate(top.id, 50)
        with self.assertRaises(UserError):
            sheet.with_user(self.manager).set_rework(0)
        self.assertEqual(sheet.with_user(self.manager).slab_widget_data['can'],
                         {'rework': False, 'rates': False})

    def test_an_approved_sheet_is_not_typed_on(self):
        sheet = self._computed()
        top = sheet.slab_ids.sorted('amount_from')[-1]
        sheet.with_user(self.manager).action_approve()
        with self.assertRaises(UserError):
            sheet.with_user(self.manager).set_slab_rate(top.id, 12)
        with self.assertRaises(UserError):
            sheet.with_user(self.accountant).set_rework(500)

    def test_only_the_rate_of_a_slab_is_typed(self):
        sheet = self._computed()
        top = sheet.slab_ids.sorted('amount_from')[-1]
        with self.assertRaises(AccessError):
            top.with_user(self.manager).write({'incentive': 99999})
        with self.assertRaises(AccessError):
            top.with_user(self.manager).write({'amount_from': 0, 'value': 10})

    def test_the_widget_says_who_may_type(self):
        sheet = self._computed()
        self.assertEqual(sheet.with_user(self.manager).slab_widget_data['can'],
                         {'rework': True, 'rates': True})
        self.assertEqual(sheet.with_user(self.accountant).slab_widget_data['can'],
                         {'rework': True, 'rates': False})

    # ------------------------------------------------------------------ reworks
    def test_the_rework_amount_comes_off_before_the_slabs(self):
        sheet = self._computed()
        sheet.with_user(self.accountant).set_rework(6000)
        self.assertEqual((sheet.base_before_rework, sheet.total_base), (15000.0, 9000.0))
        self.assertEqual(sheet.incentive_amount, 450.0, "now in the first slab: 5% of 9,000")
        keys = [box['key'] for box in sheet.slab_widget_data['chain']]
        self.assertEqual(keys, ['counted', 'rework', 'base'])

    def test_a_rule_that_does_not_deduct_reworks(self):
        self.rule.deduct_rework = False
        sheet = self._computed()
        sheet.with_user(self.accountant).set_rework(6000)
        self.assertEqual(sheet.total_base, 15000.0)
        self.assertEqual(sheet.incentive_amount, 1500.0)
        self.assertNotIn('rework', [box['key'] for box in sheet.slab_widget_data['chain']])
        self.assertFalse(sheet.with_user(self.accountant).slab_widget_data['can']['rework'])

    def test_the_months_rework_orders_are_a_guide_for_accounts(self):
        rework = self._order(self.plain, qty=3, bill=False)
        rework.is_rework = True
        sheet = self._computed()
        self.assertEqual(sheet.rework_count, 1)
        self.assertEqual(sheet.rework_reference, 3000.0, "3 at the clinic's price")
        self.assertEqual(sheet.rework_amount, 0.0, "a guide: nothing is deducted until typed")
        self.assertEqual(sheet.total_base, 15000.0)
        self.assertEqual(sheet.action_view_reworks()['domain'], [('id', 'in', rework.ids)])


@tagged('post_install', '-at_install')
class TestOnlyMoneyCounts(CollectedCommon):
    """Collected: what a clinic actually paid, less the GST in it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax = cls.env['account.tax'].create({
            'name': 'Flexible Test 10%', 'amount': 10.0, 'amount_type': 'percent',
            'type_tax_use': 'sale', 'company_id': cls.env.company.id})
        cls.taxed = cls.env['product.product'].create({
            'name': 'Flexible Taxed Appliance', 'type': 'consu', 'list_price': 1000.0,
            'invoice_policy': 'order', 'taxes_id': [(6, 0, cls.tax.ids)]})
        cls.discounts = cls.env['account.account'].create({
            'code': 'ITD900', 'name': 'Incentive Test Discounts', 'account_type': 'expense',
            'company_ids': [(4, cls.env.company.id)]})

    def test_the_gst_is_taken_out_of_the_money_received(self):
        invoice = self._invoice(product=self.taxed, qty=2)
        self.assertEqual(invoice.amount_total, 2200.0)
        self._cash(invoice, 2200.0, self.month + relativedelta(days=3))
        sheet = self._computed(self.month)
        self.assertEqual(sheet.collected_gross, 2200.0)
        self.assertEqual(sheet.collected_tax_amount, 200.0)
        self.assertEqual(sheet.total_sales, 2000.0)
        self.assertFalse(sheet.tax_included)
        self.assertEqual([box['key'] for box in sheet.slab_widget_data['chain']],
                         ['received', 'gst', 'counted', 'rework', 'base'])

    def test_a_rule_may_count_the_gst(self):
        self.rule.collected_tax = 'included'
        invoice = self._invoice(product=self.taxed, qty=2)
        self._cash(invoice, 1100.0, self.month + relativedelta(days=3))     # half of it
        sheet = self._computed(self.month)
        self.assertTrue(sheet.tax_included)
        self.assertEqual(sheet.collected_gross, 1100.0)
        self.assertEqual(sheet.collected_tax_amount, 100.0)
        self.assertEqual(sheet.total_sales, 1100.0, "the full amount received")

    def test_a_discount_booked_as_a_receipt_is_not_money(self):
        """A 'cash' journal whose receipts land on an expense account: a discount
        booked as a payment."""
        journal = self.env['account.journal'].create({
            'name': 'Incentive Test Discount', 'code': 'ITDS', 'type': 'cash',
            'company_id': self.env.company.id})
        journal.inbound_payment_method_line_ids.payment_account_id = self.discounts
        invoice = self._invoice(qty=2)
        payment = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer',
            'partner_id': invoice.partner_id.id, 'amount': 400.0,
            'date': self.month + relativedelta(days=2), 'journal_id': journal.id})
        payment.action_post()
        self.assertEqual(payment.move_id.line_ids.filtered(
            lambda l: l.debit).account_id, self.discounts, "fixture: debited to an expense")
        receivable = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable')
        (payment.move_id.line_ids.filtered(lambda l: l.credit) | receivable).reconcile()
        self._cash(invoice, 1600.0, self.month + relativedelta(days=4))
        sheet = self._computed(self.month)
        rows = {row.status: row for row in sheet.collection_ids}
        self.assertEqual(set(rows), {'adjustment', 'counted'})
        self.assertEqual(rows['adjustment'].counted_amount, 0.0)
        self.assertIn('not money', rows['adjustment'].note)
        self.assertEqual(sheet.adjustment_amount, 400.0)
        self.assertEqual(sheet.total_sales, 1600.0, "only the money")

    def test_the_part_of_a_receipt_written_off_is_not_counted(self):
        invoice = self._invoice(qty=1)
        payment = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer',
            'partner_id': invoice.partner_id.id, 'amount': 900.0,
            'date': self.month + relativedelta(days=2), 'journal_id': self.bank.id,
            'write_off_line_vals': [{
                'name': 'Rounded off', 'account_id': self.discounts.id,
                'partner_id': invoice.partner_id.id,
                'currency_id': self.env.company.currency_id.id,
                'amount_currency': 100.0, 'balance': 100.0}]})
        payment.action_post()
        _liquidity, counterpart, _writeoff = payment._seek_for_lines()
        self.assertEqual(counterpart.credit, 1000.0, "fixture: 900 in the bank, 100 written off")
        receivable = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable')
        (counterpart | receivable).reconcile()
        sheet = self._computed(self.month)
        self.assertEqual(sheet.collection_ids.status, 'counted')
        self.assertEqual(sheet.total_sales, 900.0)
        self.assertIn('written off', sheet.collection_ids.note)

    def test_a_credit_note_is_not_a_payment(self):
        invoice = self._invoice(qty=2)
        refund = invoice._reverse_moves([{'invoice_date': self.month + relativedelta(days=2)}])
        refund.invoice_line_ids.quantity = 1
        refund.action_post()
        receivable = (invoice | refund).line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable')
        receivable.reconcile()
        self._cash(invoice, 1000.0, self.month + relativedelta(days=5))
        sheet = self._computed(self.month)
        self.assertEqual(sheet.total_sales, 1000.0, "the 1,000 paid; the credit note is no money")
        self.assertEqual(len(sheet.collection_ids), 1)

    def test_money_that_came_before_its_invoice_counts_on_the_invoices_date(self):
        """An advance belongs to nobody until it is matched to an invoice: counted on
        the receipt's date it would be missed by a month-end already run."""
        invoice = self._invoice(qty=1, day=self.this_month)
        self._cash(invoice, 1000.0, self.month + relativedelta(days=10))
        self.assertFalse(self._computed(self.month).collection_ids)
        now = self._computed(self.this_month)
        self.assertEqual(now.total_sales, 1000.0)
        self.assertEqual(now.collection_ids.counted_date, self.this_month)
        self.assertIn('before its invoice', now.collection_ids.note)

    def test_what_counted_for_nobody_is_listed(self):
        unsold = self._invoice(qty=1)
        unsold.invoice_line_ids.sale_line_ids.order_id.user_id = False
        self._cash(unsold, 1000.0, self.month + relativedelta(days=6))
        self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer',
            'partner_id': self.clinic.id, 'amount': 750.0,
            'date': self.month + relativedelta(days=7), 'journal_id': self.bank.id}).action_post()
        result = self.env['lab.incentive.sheet'].with_user(self.manager).desk_left_out(self.month)
        blocks = {block['key']: block for block in result['blocks']}
        self.assertEqual(blocks['unowned']['count'], 1)
        self.assertEqual(blocks['unmatched']['count'], 1)
        self.assertIn('750', blocks['unmatched']['amount'])


@tagged('post_install', '-at_install')
class TestIncentiveDesk(FlexibleCommon):

    def _desk(self, user=None, **kwargs):
        return self.env['lab.incentive.sheet'].with_user(user or self.manager)

    def test_the_month_on_one_screen(self):
        own = self.env['lab.incentive.rule'].create({
            'name': 'Own Rule', 'date_from': '2020-01-01', 'slab_mode': 'flat',
            'executive_ids': [(6, 0, self.other.ids)]})
        self.env['lab.incentive.rule.slab'].create({
            'rule_id': own.id, 'amount_from': 0, 'amount_to': 0,
            'incentive_type': 'percent', 'value': 20})
        self._order(self.plain, qty=15, user=self.general)
        self._order(self.plain, qty=2, user=self.other)
        month = self._this_month()
        empty = self._desk().desk_data(month)
        self.assertEqual((empty['sheets'], empty['groups']), (0, []))
        data = self._desk().desk_generate(month)
        self.assertEqual(data['counts']['computed'], data['sheets'])
        groups = {group['rule']: group for group in data['groups']}
        self.assertEqual(set(groups), {'Test Rule', 'Own Rule'})
        self.assertTrue(groups['Own Rule']['own_rule'])
        self.assertEqual(len(groups['Test Rule']['bands']), 2)
        mine = next(row for row in groups['Test Rule']['rows']
                    if row['executive_id'] == self.general.id)
        self.assertEqual((mine['received'], mine['base'], mine['incentive']),
                         (15000.0, 15000.0, 1500.0))
        self.assertEqual([slab['applied'] for slab in mine['slabs']], [False, True])
        theirs = groups['Own Rule']['rows'][0]
        self.assertEqual(theirs['incentive'], 400.0)
        self.assertEqual(data['can'], {'rates': True, 'approve': True, 'rework': True})

    def test_typing_on_a_row(self):
        sheet = self._computed()
        row = lambda data: data['groups'][0]['rows'][0]
        data = sheet.with_user(self.accountant).desk_update({'rework': 6000})
        self.assertEqual((row(data)['rework'], row(data)['base'], row(data)['incentive']),
                         (6000.0, 9000.0, 450.0))
        self.assertEqual(data['can'], {'rates': False, 'approve': False, 'rework': True})
        first = sheet.slab_ids.sorted('amount_from')[0]
        data = sheet.with_user(self.manager).desk_update({'rates': {str(first.id): 7}})
        self.assertEqual(row(data)['incentive'], 630.0)
        self.assertTrue(row(data)['rates_edited'])
        self.assertTrue(row(data)['slabs'][0]['edited'])
        data = sheet.with_user(self.manager).desk_update({'reset_rates': True})
        self.assertEqual(row(data)['incentive'], 450.0)
        with self.assertRaises(AccessError):
            sheet.with_user(self.accountant).desk_update({'rates': {str(first.id): 9}})

    def test_approving_from_the_desk(self):
        sheet = self._computed()
        with self.assertRaises(UserError):
            sheet.with_user(self.accountant).desk_update({'action': 'approve'})
        data = sheet.with_user(self.manager).desk_update({'action': 'approve'})
        self.assertEqual(data['counts']['approved'], 1)
        self.assertTrue(data['groups'][0]['rows'][0]['locked'])
        data = sheet.with_user(self.manager).desk_update({'action': 'reset'})
        self.assertEqual(sheet.state, 'draft')
        sheet.action_compute()
        data = self._desk().desk_approve(self._this_month())
        self.assertEqual(sheet.state, 'approved')
        self.assertEqual(data['counts']['computed'], 0)

    def test_the_desk_is_not_for_executives(self):
        self._computed()
        with self.assertRaises(AccessError):
            self._desk(self.executive).desk_data(self._this_month())
        with self.assertRaises(AccessError):
            self._desk(self.executive).desk_left_out(self._this_month())

    def test_the_months_statements_in_one_print(self):
        self.assertFalse(self._desk().desk_print(self._this_month()))
        sheet = self._computed()
        action = self._desk().desk_print(self._this_month())
        self.assertEqual(action['type'], 'ir.actions.report')
        html = self.env['ir.actions.report']._render_qweb_html(
            'lab_incentive.action_report_incentive_sheet', sheet.ids)[0].decode()
        self.assertIn('Plain Appliance', html)


@tagged('post_install', '-at_install')
class TestFlexibleScreens(FlexibleCommon, HttpCase):
    """Drawn in a browser: the desk, and a figure typed on it."""

    def test_the_desk_draws_and_takes_a_rework_amount(self):
        sheet = self._computed()
        code = """
            const wait = (test, what) => new Promise((resolve, reject) => {
                let n = 0;
                const t = setInterval(() => {
                    const found = test();
                    if (found) { clearInterval(t); resolve(found); }
                    else if (++n > 150) { clearInterval(t); reject(new Error('not drawn: ' + what)); }
                }, 100);
            });
            (async () => {
                await wait(() => document.querySelector('.o_incd_table tbody tr'), 'a row');
                const box = await wait(() => document.querySelector('input[data-col=rework]'), 'the rework box');
                if (!document.querySelector('input[data-col=rate0]')) {
                    throw new Error('no rate box for a manager');
                }
                box.value = '6000';
                box.dispatchEvent(new Event('change', { bubbles: true }));
                await wait(() => document.querySelector('.o_incd_total').textContent.includes('450'), 'the new incentive');
                console.log('test successful');
            })().catch((e) => console.error(e.message));
        """
        self.browser_js('/odoo/action-lab_incentive.action_incentive_desk', code,
                        login='admin', timeout=90)
        self.assertEqual(sheet.rework_amount, 6000.0)

    def test_the_sheet_draws_the_calculation_and_takes_a_rate(self):
        sheet = self._computed()
        code = """
            const wait = (test, what) => new Promise((resolve, reject) => {
                let n = 0;
                const t = setInterval(() => {
                    const found = test();
                    if (found) { clearInterval(t); resolve(found); }
                    else if (++n > 150) { clearInterval(t); reject(new Error('not drawn: ' + what)); }
                }, 100);
            });
            (async () => {
                await wait(() => document.querySelector('.o_inc_chain .o_inc_box_base'), 'the strip');
                const boxes = await wait(() => {
                    const found = document.querySelectorAll('.o_inc_ladder .o_inc_rate_in input');
                    return found.length === 2 ? found : null;
                }, 'two rate boxes');
                boxes[1].value = '12';
                boxes[1].dispatchEvent(new Event('change', { bubbles: true }));
                await wait(() => document.querySelector('.o_inc_ladder tr.o_inc_edited'), 'the edited mark');
                await wait(() => document.querySelector('.o_inc_total').textContent.includes('1,800'), 'the new incentive');
                console.log('test successful');
            })().catch((e) => console.error(e.message));
        """
        self.browser_js('/odoo/action-lab_incentive.action_incentive_sheet/%s' % sheet.id,
                        code, login='admin', timeout=90)
        self.assertTrue(sheet.rates_edited)
