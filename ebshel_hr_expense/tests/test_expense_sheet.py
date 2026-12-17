# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .test_expense_desk import PIXEL, ExpenseDeskCommon


@tagged('post_install', '-at_install')
class TestExpenseSheet(ExpenseDeskCommon):
    """Employees down, categories across, saved in one go."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.preparer = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Sheet Preparer', 'login': 'exs_preparer', 'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('ebshel_hr_expense.group_expense_preparer').id])]})

    def _cell(self, employee, product=None, **values):
        values.setdefault('amount', 100)
        return dict(values, employee_id=employee.id, product_id=(product or self.food).id)

    def _save(self, lines, user=None, **values):
        data = self._desk(user or self.preparer).desk_add_many(dict(values, lines=lines))
        return self.Expense.browse(data['many']['ids']), data

    def test_one_save_makes_an_expense_for_each_cell(self):
        day = self.today - timedelta(days=1)
        expenses, data = self._save([
            self._cell(self.clerk_employee, amount='1200.50', name='Kochi round'),
            self._cell(self.other_employee, amount=80),
            self._cell(self.other_employee, self.km, amount=0, quantity=12),
        ], date=fields.Date.to_string(day), company_paid=True, submit=True,
            receipt={'name': 'hotel.png', 'data': PIXEL, 'mimetype': 'image/png'})
        self.assertEqual((data['many']['count'], data['many']['people'], data['many']['amount']), (3, 2, 1340.5))
        self.assertEqual(expenses.mapped('total_amount'), [1200.5, 80, 60])
        self.assertEqual(expenses.mapped('name'), ['Kochi round', 'Desk Lunch', 'Desk Bike Kilometres'])
        self.assertEqual(set(expenses.mapped('date')), {day})
        self.assertEqual(set(expenses.mapped('state')), {'submitted'})
        self.assertEqual(set(expenses.mapped('payment_mode')), {'company_account'})
        self.assertEqual(expenses.mapped('nb_attachment'), [1, 1, 1], "the one bill is on each")
        self.assertTrue(all(expenses.mapped('message_main_attachment_id')))
        self.assertEqual(expenses.create_uid, self.preparer)

    def test_a_large_sheet_is_submitted_in_groups(self):
        expenses, data = self._save([self._cell(self.clerk_employee), self._cell(self.other_employee)])
        self.assertEqual((data['many']['sent'], set(expenses.mapped('state'))), (0, {'draft'}))
        with self.assertRaises(AccessError):
            self._desk(self.clerk).desk_submit_many(expenses.ids)
        self.assertEqual(self._desk(self.preparer).desk_submit_many(expenses.ids[:1]), 1)
        self.assertEqual(self._desk(self.preparer).desk_submit_many(expenses.ids), 1, "the one still to go")
        self.assertEqual(set(expenses.mapped('state')), {'submitted'})

    def test_all_of_it_or_none_and_the_employee_is_named(self):
        before = self.Expense.search_count([])
        with self.assertRaisesRegex(UserError, 'Desk Other'), self.env.cr.savepoint():
            self._save([self._cell(self.clerk_employee), self._cell(self.other_employee, amount=-5)])
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._save([self._cell(self.clerk_employee, self.plain)])
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._save([self._cell(self.clerk_employee)], date=fields.Date.to_string(self.today + timedelta(days=1)))
        with self.assertRaises(UserError):
            self._save([])
        self.assertEqual(self.Expense.search_count([]), before)

    def test_the_whole_save_is_taken_back(self):
        expenses, data = self._save([self._cell(self.clerk_employee), self._cell(self.other_employee)], submit=True)
        with self.assertRaises(AccessError):
            self._desk(self.clerk).desk_undo_many(expenses.ids)
        manager = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Sheet Manager', 'login': 'exs_manager', 'group_ids': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('hr_expense.group_hr_expense_manager').id])]})
        with self.assertRaises(UserError):
            self._desk(manager).desk_undo_many(expenses.ids)
        self._desk(self.preparer).desk_undo_many(data['many']['ids'])
        self.assertFalse(expenses.exists())

    def test_an_approver_takes_back_what_was_approved_at_once(self):
        manager = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Sheet Manager', 'login': 'exs_manager', 'group_ids': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('hr_expense.group_hr_expense_manager').id])]})
        self.clerk_employee.write({'expense_manager_id': False, 'parent_id': False})
        expenses, _data = self._save([self._cell(self.clerk_employee)], user=manager, submit=True)
        self.assertEqual(expenses.state, 'approved')
        self._desk(manager).desk_undo_many(expenses.ids)
        self.assertFalse(expenses.exists())

    def test_only_who_enters_for_the_others(self):
        for call in (lambda: self._save([self._cell(self.clerk_employee)], user=self.clerk),
                     lambda: self._desk(self.clerk).desk_many_info(False, self.food.ids)):
            with self.assertRaises(AccessError):
                call()

    def test_what_each_had_before_stands_beside_the_cell(self):
        yesterday = fields.Date.to_string(self.today - timedelta(days=1))
        self._save([self._cell(self.clerk_employee, amount=300)], date=yesterday)
        self._save([self._cell(self.clerk_employee, amount=45), self._cell(self.clerk_employee, amount=5)])
        info = self._desk(self.preparer).desk_many_info(fields.Date.to_string(self.today), self.food.ids)
        key = '%s-%s' % (self.clerk_employee.id, self.food.id)
        self.assertEqual(info['same'], {key: 50})
        self.assertEqual(info['last'][key]['value'], 300)


@tagged('post_install', '-at_install')
class TestExpenseForm(ExpenseDeskCommon):

    def test_the_form_is_filled_by_an_employee(self):
        with Form(self._desk(self.clerk)) as form:
            form.product_id = self.food
            form.total_amount_currency = 370
        expense = form.record
        self.assertEqual((expense.employee_id, expense.name, expense.total_amount),
                         (self.clerk_employee, 'Desk Lunch', 370))

    def test_the_fields_are_moved_not_doubled(self):
        arch = self.env['hr.expense'].get_view(self.env.ref('hr_expense.hr_expense_view_form').id, 'form')['arch']
        self.assertNotIn('position="move"', arch)
        for name in ('name', 'date', 'description', 'payment_method_line_id', 'total_amount_currency', 'product_id'):
            self.assertEqual(arch.count('<field name="%s"' % name), 1, name)

    def test_what_is_claimed_again_and_again(self):
        for _i in range(2):
            self._add(name='Tea for the team', amount=60)
        self._add(name='Parcel', product_id=self.courier.id, amount=90)
        refused, _data = self._add(name='No', amount=500, submit=True)
        refused.with_user(self.boss).desk_act('refuse', reason='no')
        info = self._desk(self.clerk).form_habits(self.clerk_employee.id)
        self.assertEqual([(a['name'], a['times'], a['amount']) for a in info['again']],
                         [('Tea for the team', 2, 60), ('Parcel', 1, 90)])
        self.assertEqual((info['month']['total'], info['month']['count']), (210, 3))
        self.assertFalse(self._desk(self.other).form_habits(self.clerk_employee.id)['again'],
                         "a colleague's habits are not shown")

    def test_a_bill_on_the_form_comes_and_goes(self):
        expense, _data = self._add()
        mine = expense.with_user(self.clerk)
        mine.form_attach({'name': 'b.png', 'data': PIXEL, 'mimetype': 'image/png'})
        bill = mine.form_bills()[0]
        with self.assertRaises(AccessError):
            expense.with_user(self.other).form_bills()
        mine.form_remove_bill(bill['id'])
        self.assertFalse(mine.form_bills())
        mine.form_attach({'name': 'b.png', 'data': PIXEL, 'mimetype': 'image/png'})
        mine.action_submit()
        expense.with_user(self.boss).desk_act('approve')
        with self.assertRaises(UserError):
            expense.form_remove_bill(expense.form_bills()[0]['id'])

    def test_submit_and_new_keeps_the_person_and_the_day(self):
        expense, _data = self._add()
        action = expense.with_user(self.clerk).action_submit_and_new()
        self.assertEqual(expense.state, 'submitted')
        self.assertEqual(action['context']['default_employee_id'], self.clerk_employee.id)
        self.assertEqual(action['context']['default_date'], fields.Date.to_string(expense.date))
