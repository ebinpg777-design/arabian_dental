# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.ebshel_hr_expense.tests.test_expense_desk import PIXEL, ExpenseDeskCommon


@tagged('post_install', '-at_install')
class TestFieldExpense(ExpenseDeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (cls.food | cls.courier).write({'fw_expense': True})
        (cls.clerk | cls.other).group_ids += cls.env.ref('lab_fieldwork.group_fieldwork_executive')
        cls.food.fw_expense_label = 'Food'
        cls.bill = {'name': 'bill.png', 'mimetype': 'image/png', 'data': PIXEL}

    def _sheet(self, user=None):
        return self.env['lab.field.expense'].with_user(user or self.clerk)

    def _save(self, token='one', user=None, **values):
        return self._sheet(user).save(dict(
            {'token': token, 'product_id': self.food.id, 'amount': 120}, **values))

    def _made(self, token='one'):
        return self.Expense.search([('fw_token', '=', token)])

    def test_three_taps_are_an_expense(self):
        data = self._save(place='Test Clinic', receipt=self.bill)
        expense = self._made()
        self.assertEqual((expense.employee_id, expense.total_amount, expense.date, expense.state),
                         (self.clerk_employee, 120.0, self.today, 'draft'))
        self.assertEqual((expense.name, expense.payment_mode), ('Food', 'own_account'))
        self.assertIn('Test Clinic', str(expense.description), "the approver reads where it was")
        row = data['days'][0]['rows'][0]
        self.assertEqual((row['token'], row['place'], row['state'], row['note']),
                         ('one', 'Test Clinic', 'draft', ''))
        self.assertEqual(row['bill'], expense.message_main_attachment_id.id)
        self.assertTrue(row['bill_image'])
        self.assertEqual((data['figures']['draft'], data['figures']['month']), (120.0, 120.0))

    def test_sent_twice_is_one_expense(self):
        self._save()
        self._save()
        self.assertEqual(len(self._made()), 1)

    def test_what_it_refuses(self):
        other = self.env.ref('hr_expense.product_product_no_cost')
        for values, words in (
                ({'amount': 0}, 'amount'), ({'amount': 'nan'}, 'not a number'),
                ({'product_id': 0}, 'what the expense is for'),
                ({'product_id': self.plain.id}, 'what the expense is for'),
                ({'product_id': other.id}, 'Say what'),
                ({'date': self.today + timedelta(days=1)}, 'future'),
                ({'date': self.today - timedelta(days=40)}, 'office')):
            with self.subTest(values=values), self.assertRaisesRegex(UserError, words):
                self._save(**values)
        with self.assertRaisesRegex(UserError, 'employee'):
            self._save(user=self.loner)
        self.assertFalse(self._sheet(self.loner).sheet()['employee'])

    def test_only_chosen_categories_and_their_amounts(self):
        self._save('a', amount=80)
        self._save('b', amount=120)
        self._save('c', amount=80)
        buttons = {row['id']: row for row in self._sheet().sheet()['categories']}
        self.assertEqual(buttons[self.food.id]['name'], 'Food')
        self.assertEqual(sorted(buttons[self.food.id]['amounts']), [80.0, 120.0])
        self.assertNotIn(self.km.id, buttons)
        self.km.fw_expense = True
        self.assertNotIn(self.km.id, [row['id'] for row in self._sheet().sheet()['categories']],
                         "kilometres are a quantity, not an amount")

    def test_usual_is_the_same_on_two_days(self):
        self._save('a')
        self._save('b')
        self.assertFalse(self._sheet().sheet()['usual'], "twice in one day is not a habit")
        data = self._save('c', date=self.today - timedelta(days=1))
        self.assertEqual([(row['product_id'], row['amount']) for row in data['usual']],
                         [(self.food.id, 120.0)])

    def test_change_and_remove_until_it_is_sent(self):
        self._save(receipt=self.bill)
        expense = self._made()
        first = expense.message_main_attachment_id
        self._save(id=expense.id, amount=150, note='Lunch')
        self.assertEqual((expense.total_amount, expense.name), (150.0, 'Lunch'))
        self.assertEqual(expense.message_main_attachment_id, first, "the bill stays")
        self._save(id=expense.id, amount=150, receipt=self.bill)
        self.assertFalse(first.exists(), "another photo instead of the first")
        self.assertEqual(len(expense.attachment_ids), 1)
        self._sheet().send()
        self.assertEqual(expense.state, 'submitted')
        for refused in (lambda: self._save(id=expense.id, amount=1),
                        lambda: self._sheet().remove(expense.id)):
            with self.assertRaisesRegex(UserError, 'already has'):
                refused()
        self._sheet().take_back(expense.id)
        self.assertEqual(expense.state, 'draft')
        self._sheet().remove(expense.id)
        self.assertFalse(expense.exists())

    def test_nobody_reaches_another_persons(self):
        self._save()
        expense = self._made()
        for user in (self.other, self.boss):
            self.assertFalse(self._sheet(user).sheet()['days'])
            with self.assertRaisesRegex(UserError, 'no longer there'):
                self._sheet(user).remove(expense.id)
            with self.assertRaisesRegex(UserError, 'no longer there'):
                self._save(user=user, id=expense.id, amount=1)

    def test_the_evening_sends_them(self):
        self._save()
        self._save('other', user=self.other)
        desk, _data = self._add()
        self.Expense._cron_send_field_expenses()
        self.assertEqual((self._made() | self._made('other')).mapped('state'), ['submitted', 'submitted'])
        self.assertEqual(self._made().manager_id, self.boss)
        self.assertEqual(desk.state, 'draft', "the desk's drafts are sent by whoever made them")

    def test_a_refusal_says_why(self):
        self._save()
        self._sheet().send()
        self._desk(self.boss).browse(self._made().id).desk_act('refuse', reason='No bill')
        row = self._sheet().sheet()['days'][0]['rows'][0]
        self.assertEqual((row['state'], row['reason']), ('refused', 'No bill'))
        self.assertEqual(self._sheet().sheet()['figures']['month'], 0.0)

    def test_where_they_were_is_offered(self):
        clinic = self.env['res.partner'].create({'name': 'Test Clinic'})
        self.env['lab.visit'].create({'partner_id': clinic.id, 'user_id': self.clerk.id,
                                      'date': self.today, 'state': 'done'})
        places = self._sheet().sheet()['places']
        self.assertEqual(places, {str(self.today): ['Test Clinic']})

    def test_categories_that_come_with_it(self):
        for name in ('bus_auto', 'parking_toll', 'courier', 'vehicle', 'stay', 'print'):
            product = self.env.ref('lab_field_expense.category_%s' % name)
            self.assertTrue(product.fw_expense and product.can_be_expensed and not product.sale_ok)
        self.assertFalse(self.env.ref('lab_field_expense.category_fuel').fw_expense,
                         "the kilometres already pay for it")
        self.assertTrue(self.env.ref('hr_expense.expense_product_meal').fw_expense)
