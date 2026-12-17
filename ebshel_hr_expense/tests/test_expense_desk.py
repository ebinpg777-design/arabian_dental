# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
import base64
import json
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import HttpCase, TransactionCase, tagged

# the smallest picture there is: one transparent pixel
PIXEL = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5E'
         'rkJggg==')


class ExpenseDeskCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        group_user = cls.env.ref('base.group_user')
        cls.clerk = Users.create({
            'name': 'Desk Clerk', 'login': 'exd_clerk', 'password': 'exd_clerk',
            'group_ids': [(6, 0, group_user.ids)]})
        cls.other = Users.create({
            'name': 'Desk Other', 'login': 'exd_other', 'group_ids': [(6, 0, group_user.ids)]})
        cls.boss = Users.create({
            'name': 'Desk Boss', 'login': 'exd_boss', 'password': 'exd_boss',
            'group_ids': [(6, 0, [group_user.id, cls.env.ref(
                'hr_expense.group_hr_expense_team_approver').id])]})
        cls.loner = Users.create({
            'name': 'Desk No Employee', 'login': 'exd_loner', 'group_ids': [(6, 0, group_user.ids)]})
        Employee = cls.env['hr.employee']
        department = cls.env['hr.department'].create({'name': 'Desk Department'})
        cls.boss_employee = Employee.create({'name': 'Desk Boss', 'user_id': cls.boss.id})
        cls.clerk_employee = Employee.create({
            'name': 'Desk Clerk', 'user_id': cls.clerk.id, 'parent_id': cls.boss_employee.id,
            'department_id': department.id, 'expense_manager_id': cls.boss.id})
        cls.other_employee = Employee.create({
            'name': 'Desk Other', 'user_id': cls.other.id, 'parent_id': cls.boss_employee.id,
            'expense_manager_id': cls.boss.id})
        Product = cls.env['product.product']
        cls.food = Product.create({
            'name': 'Desk Lunch', 'type': 'service', 'can_be_expensed': True,
            'standard_price': 0.0, 'taxes_id': [(5, 0, 0)], 'supplier_taxes_id': [(5, 0, 0)]})
        cls.courier = Product.create({
            'name': 'Desk Courier', 'type': 'service', 'can_be_expensed': True,
            'standard_price': 0.0, 'taxes_id': [(5, 0, 0)], 'supplier_taxes_id': [(5, 0, 0)]})
        cls.km = Product.create({
            'name': 'Desk Bike Kilometres', 'type': 'service', 'can_be_expensed': True,
            'standard_price': 5.0, 'uom_id': cls.env.ref('uom.product_uom_km').id,
            'taxes_id': [(5, 0, 0)], 'supplier_taxes_id': [(5, 0, 0)]})
        cls.plain = Product.create({'name': 'Desk Not An Expense', 'type': 'service'})
        cls.today = fields.Date.context_today(cls.env['hr.expense'])
        cls.Expense = cls.env['hr.expense']

    def _desk(self, user):
        return self.Expense.with_user(user)

    def _add(self, user=None, **values):
        values.setdefault('product_id', self.food.id)
        values.setdefault('amount', 250)
        data = self._desk(user or self.clerk).desk_add(values)
        return self.Expense.browse(data['added']), data


@tagged('post_install', '-at_install')
class TestEnteringExpenses(ExpenseDeskCommon):

    def test_an_amount_a_category_and_it_is_saved(self):
        expense, data = self._add()
        self.assertEqual(expense.employee_id, self.clerk_employee)
        self.assertEqual((expense.state, expense.total_amount, expense.date),
                         ('draft', 250.0, self.today))
        self.assertEqual(expense.name, 'Desk Lunch', "no words typed: the category's name")
        self.assertEqual(expense.payment_mode, 'own_account')
        self.assertEqual(data['mine']['total'], 250.0)
        self.assertEqual(data['mine']['waiting']['draft'], {'count': 1, 'amount': 250.0})
        row = data['mine']['days'][0]['rows'][0]
        self.assertEqual((row['id'], row['state'], row['amount']), (expense.id, 'draft', 250.0))
        self.assertTrue(data['mine']['days'][0]['today'])

    def test_a_category_with_a_cost_is_claimed_by_quantity(self):
        expense, _data = self._add(product_id=self.km.id, quantity=12, amount=9999)
        self.assertEqual(expense.quantity, 12.0)
        self.assertEqual(expense.total_amount, 60.0, "12 km at 5")
        categories = {c['id']: c for c in self._desk(self.clerk).desk_data()['categories']}
        self.assertTrue(categories[self.km.id]['has_cost'])
        self.assertEqual(categories[self.km.id]['price'], 5.0)
        self.assertFalse(categories[self.food.id]['has_cost'])
        self.assertNotIn(self.plain.id, categories)

    def test_the_words_the_day_and_who_paid_are_kept(self):
        yesterday = self.today - timedelta(days=1)
        expense, _data = self._add(name='Lunch with the dealer', date=fields.Date.to_string(yesterday),
                                   company_paid=True)
        self.assertEqual((expense.name, expense.date, expense.payment_mode),
                         ('Lunch with the dealer', yesterday, 'company_account'))

    def test_the_bill_is_attached_and_the_expense_submitted_in_one_go(self):
        expense, data = self._add(submit=True, receipt={
            'name': 'bill.png', 'data': PIXEL, 'mimetype': 'image/png'})
        self.assertEqual(expense.state, 'submitted')
        self.assertTrue(expense.message_main_attachment_id)
        self.assertEqual(expense.message_main_attachment_id.mimetype, 'image/png')
        row = data['mine']['days'][0]['rows'][0]
        self.assertEqual(row['receipt'], expense.message_main_attachment_id.id)
        self.assertTrue(row['receipt_image'])
        self.assertEqual(data['mine']['waiting']['submitted']['count'], 1)

    def test_a_bill_added_afterwards(self):
        expense, _data = self._add()
        self.assertFalse(expense.message_main_attachment_id)
        data = expense.with_user(self.clerk).desk_attach({
            'name': 'later.png', 'data': PIXEL, 'mimetype': 'image/png'})
        self.assertTrue(expense.message_main_attachment_id)
        self.assertTrue(data['mine']['days'][0]['rows'][0]['receipt'])

    def test_what_is_not_an_expense_is_refused(self):
        for values in (
                {'amount': 'nan'}, {'amount': 'inf'}, {'amount': 0}, {'amount': -5},
                {'amount': 'lots'}, {'product_id': self.plain.id}, {'product_id': 0},
                {'product_id': self.km.id, 'quantity': 0},
                {'date': fields.Date.to_string(self.today + timedelta(days=2))},
                {'receipt': {'name': 'x.exe', 'data': PIXEL, 'mimetype': 'application/x-msdownload'}},
                {'receipt': {'name': 'x.png', 'data': '%%%not base64%%%', 'mimetype': 'image/png'}}):
            with self.assertRaises(UserError, msg=str(values)):
                self._add(**values)

    def test_a_user_without_an_employee_is_told_so(self):
        data = self._desk(self.loner).desk_data()
        self.assertFalse(data['employee'])
        self.assertFalse(data['mine']['days'])
        with self.assertRaises(UserError):
            self._add(user=self.loner)

    def test_the_categories_claimed_most_come_first(self):
        self._add(product_id=self.courier.id)
        self._add(product_id=self.courier.id)
        self._add(product_id=self.food.id)
        ids = [c['id'] for c in self._desk(self.clerk).desk_data()['categories']]
        self.assertLess(ids.index(self.courier.id), ids.index(self.food.id))
        self.assertLess(ids.index(self.food.id), ids.index(self.km.id))

    def test_a_picture_is_chosen_from_the_name_or_set(self):
        self.assertEqual(self.food.product_tmpl_id._expense_desk_icon(), 'fa-cutlery')
        self.assertEqual(self.courier.product_tmpl_id._expense_desk_icon(), 'fa-truck')
        self.assertEqual(self.plain.product_tmpl_id._expense_desk_icon(), 'fa-file-text-o')
        self.food.expense_desk_icon = 'fa-coffee'
        self.assertEqual(self.food.product_tmpl_id._expense_desk_icon(), 'fa-coffee')

    def test_the_month_is_listed_day_by_day(self):
        self._add(amount=100)
        self._add(amount=40, date=fields.Date.to_string(self.today.replace(day=1)))
        last = self.today.replace(day=1) - timedelta(days=1)
        self._add(amount=70, date=fields.Date.to_string(last))
        data = self._desk(self.clerk).desk_data()
        expected = 140.0 if self.today.day != 1 else 140.0
        self.assertEqual(data['mine']['total'], expected)
        self.assertEqual(sum(day['total'] for day in data['mine']['days']), expected)
        before = self._desk(self.clerk).desk_data(data['previous'])
        self.assertEqual(before['mine']['total'], 70.0)
        self.assertFalse(before['running'])
        self.assertEqual(before['next'], data['period'])
        # what is open is open whatever month is on screen
        self.assertEqual(before['mine']['waiting']['draft']['count'], 3)

    # ------------------------------------------------------------------ my rows
    def test_submit_all_and_take_back(self):
        first, _data = self._add(amount=10)
        second, _data = self._add(amount=20)
        data = self._desk(self.clerk).desk_submit_all()
        self.assertEqual((first.state, second.state), ('submitted', 'submitted'))
        self.assertEqual(data['mine']['waiting']['submitted'], {'count': 2, 'amount': 30.0})
        first.with_user(self.clerk).desk_act('reset')
        self.assertEqual(first.state, 'draft')

    def test_only_a_draft_is_deleted(self):
        draft, _data = self._add(amount=10)
        sent, _data = self._add(amount=20, submit=True)
        with self.assertRaises(UserError):
            sent.with_user(self.clerk).desk_act('delete')
        data = draft.with_user(self.clerk).desk_act('delete')
        self.assertFalse(draft.exists())
        self.assertEqual(data['mine']['count'], 1)

    def test_nobody_touches_a_colleagues_expense(self):
        mine, _data = self._add(submit=True)
        with self.assertRaises((AccessError, UserError)):
            mine.with_user(self.other).desk_act('approve')
        with self.assertRaises((AccessError, UserError)):
            mine.with_user(self.other).desk_act('refuse', reason='no')
        with self.assertRaises((AccessError, UserError)):
            mine.with_user(self.other).desk_act('reset')
        self.assertEqual(mine.state, 'submitted')
        self.assertFalse(self._desk(self.other).desk_data()['mine']['days'])


@tagged('post_install', '-at_install')
class TestPreparingForOthers(ExpenseDeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.preparer = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Desk Preparer', 'login': 'exd_preparer', 'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('ebshel_hr_expense.group_expense_preparer').id])]})
        cls.preparer_employee = cls.env['hr.employee'].create({
            'name': 'Desk Preparer', 'user_id': cls.preparer.id, 'expense_manager_id': cls.boss.id})

    def test_enters_submits_and_takes_back_for_an_employee(self):
        expense, data = self._add(user=self.preparer, employee_id=self.clerk_employee.id, submit=True,
                                  receipt={'name': 'b.png', 'data': PIXEL, 'mimetype': 'image/png'})
        self.assertEqual((expense.employee_id, expense.state), (self.clerk_employee, 'submitted'))
        self.assertEqual(expense.manager_id, self.boss)
        self.assertEqual((data['employee']['name'], data['own']), ('Desk Clerk', False))
        self.assertEqual(data['mine']['count'], 1)
        mine = expense.with_user(self.preparer)
        data = mine.desk_act('reset', employee_id=self.clerk_employee.id)
        self.assertEqual((expense.state, data['employee']['id']), ('draft', self.clerk_employee.id))
        self._desk(self.preparer).desk_submit_all(employee_id=self.clerk_employee.id)
        self.assertEqual(expense.state, 'submitted')
        expense.with_user(self.boss).desk_act('approve')
        self.assertEqual(expense.state, 'approved')

    def test_approves_nobody(self):
        expense, data = self._add(user=self.preparer, employee_id=self.clerk_employee.id, submit=True)
        self.assertFalse(data['approve'])
        for call in (lambda e: e.desk_act('approve'), lambda e: e.desk_act('refuse', reason='x'),
                     lambda e: e.write({'approval_state': 'approved'}), lambda e: e.action_approve()):
            with self.assertRaises((AccessError, UserError)):
                call(expense.with_user(self.preparer))
        self.assertEqual(expense.state, 'submitted')
        own, _data = self._add(user=self.preparer, submit=True)
        self.assertEqual((own.employee_id, own.state), (self.preparer_employee, 'submitted'))

    def test_only_who_has_the_right(self):
        self.assertFalse(self._desk(self.clerk).desk_data()['people'])
        with self.assertRaises(AccessError):
            self._desk(self.clerk).desk_data(employee_id=self.other_employee.id)
        with self.assertRaises(AccessError):
            self._add(employee_id=self.other_employee.id)
        names = [p['name'] for p in self._desk(self.preparer).desk_data()['people']]
        self.assertIn('Desk Other', names)


@tagged('post_install', '-at_install')
class TestApprovingExpenses(ExpenseDeskCommon):

    def test_the_tab_is_for_whoever_approves(self):
        self.assertIs(self._desk(self.clerk).desk_data()['approve'], False)
        waiting = self._desk(self.boss).desk_data()['approve']
        self.assertEqual((waiting['count'], waiting['people']), (0, []))

    def test_submitted_expenses_wait_person_by_person(self):
        self._add(amount=100, submit=True)
        self._add(amount=50, submit=True)
        self._add(user=self.other, amount=30, submit=True)
        self._add(amount=999)                      # not submitted: not waiting
        waiting = self._desk(self.boss).desk_data()['approve']
        self.assertEqual((waiting['count'], waiting['amount']), (3, 180.0))
        people = {person['name']: person for person in waiting['people']}
        self.assertEqual(set(people), {'Desk Clerk', 'Desk Other'})
        self.assertEqual(people['Desk Clerk']['amount'], 150.0)
        self.assertEqual(people['Desk Clerk']['department'], 'Desk Department')
        self.assertEqual(len(people['Desk Clerk']['rows']), 2)

    def test_approve_in_the_row_and_a_whole_list(self):
        first, _data = self._add(amount=100, submit=True)
        second, _data = self._add(amount=50, submit=True)
        third, _data = self._add(amount=25, submit=True)
        data = first.with_user(self.boss).desk_act('approve')
        self.assertIn(first.state, ('approved', 'posted'))
        self.assertEqual(first.manager_id, self.boss)
        self.assertEqual(data['approve']['count'], 2)
        data = (second | third).with_user(self.boss).desk_act('approve')
        self.assertEqual(data['approve']['count'], 0)
        mine = self._desk(self.clerk).desk_data()['mine']['waiting']
        self.assertEqual(mine['reimburse'], {'count': 3, 'amount': 175.0})

    def test_a_refusal_says_why(self):
        expense, _data = self._add(submit=True)
        with self.assertRaises(UserError):
            expense.with_user(self.boss).desk_act('refuse', reason='   ')
        self.assertEqual(expense.state, 'submitted')
        expense.with_user(self.boss).desk_act('refuse', reason='No bill attached')
        self.assertEqual(expense.state, 'refused')
        self.assertTrue(any('No bill attached' in (message.body or '')
                            for message in expense.message_ids))
        data = self._desk(self.clerk).desk_data()
        self.assertEqual(data['mine']['refused']['count'], 1)
        self.assertEqual(data['mine']['total'], 0.0, "a refused expense is not in the month's total")

    def test_nobody_approves_their_own_claim_for_want_of_an_approver(self):
        """Odoo approves an expense on its own when the employee has no approver.
        The desk keeps it waiting for someone who approves everyone's."""
        self.other_employee.write({'parent_id': False, 'expense_manager_id': False})
        expense, data = self._add(user=self.other, submit=True)
        self.assertEqual(expense.state, 'submitted', "not approved by the one who claimed it")
        self.assertFalse(expense.account_move_id)
        row = data['mine']['days'][0]['rows'][0]
        self.assertTrue(row['waits_for'])
        # the boss approves a team, not everyone: this one is not theirs
        self.assertNotIn(expense.id, [r['id'] for p in self._desk(self.boss).desk_data()['approve']['people']
                                      for r in p['rows']])
        officer = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Desk Officer', 'login': 'exd_officer', 'group_ids': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('hr_expense.group_hr_expense_user').id])]})
        waiting = self._desk(officer).desk_data()['approve']
        self.assertIn(expense.id, [r['id'] for p in waiting['people'] for r in p['rows']])
        expense.with_user(officer).desk_act('approve')
        self.assertEqual(expense.state, 'approved')

    def test_the_employee_reads_who_it_waits_for(self):
        _expense, data = self._add(submit=True)
        self.assertEqual(data['mine']['days'][0]['rows'][0]['waits_for'], 'Desk Boss')
        # a manager with no right to approve expenses is not who it waits for
        plain = self.env['hr.employee'].create({'name': 'Desk Lead', 'user_id': self.loner.id})
        self.other_employee.write({'parent_id': plain.id, 'expense_manager_id': False})
        expense, data = self._add(user=self.other, submit=True)
        self.assertEqual(expense.state, 'submitted')
        self.assertNotEqual(data['mine']['days'][0]['rows'][0]['waits_for'], 'Desk No Employee')

    def test_a_possible_duplicate_is_marked(self):
        self._add(amount=75, submit=True)
        self._add(amount=75, submit=True)
        rows = self._desk(self.boss).desk_data()['approve']['people'][0]['rows']
        self.assertEqual([row['duplicate'] for row in rows], [True, True])


@tagged('post_install', '-at_install')
class TestExpenseReports(ExpenseDeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        desk = cls.Expense.with_user(cls.clerk)
        other = cls.Expense.with_user(cls.other)
        first = cls.today.replace(day=1)
        cls.last_month = first - relativedelta(months=1)
        day = fields.Date.to_string
        ids = [
            desk.desk_add({'product_id': cls.food.id, 'amount': 100, 'date': day(first), 'submit': True})['added'],
            desk.desk_add({'product_id': cls.food.id, 'amount': 60, 'date': day(first)})['added'],
            desk.desk_add({'product_id': cls.courier.id, 'amount': 40, 'date': day(first)})['added'],
            other.desk_add({'product_id': cls.courier.id, 'amount': 200, 'date': day(first), 'submit': True})['added'],
            desk.desk_add({'product_id': cls.food.id, 'amount': 500, 'date': day(cls.last_month)})['added'],
        ]
        cls.expenses = cls.Expense.browse(ids)
        cls.month = {'date_from': day(first), 'date_to': day(first + relativedelta(months=1, days=-1))}

    def _report(self, user=None, **options):
        return self._desk(user or self.boss).desk_report(dict(self.month, **options))

    def _rows(self, report):
        return {row['label']: row for row in report['rows'] if row['label'].startswith('Desk')}

    def test_by_category(self):
        report = self._report()
        rows = self._rows(report)
        self.assertEqual((rows['Desk Lunch']['amount'], rows['Desk Lunch']['count']), (160.0, 2))
        self.assertEqual((rows['Desk Courier']['amount'], rows['Desk Courier']['count']), (240.0, 2))
        self.assertEqual(rows['Desk Lunch']['icon'], 'fa-cutlery')
        self.assertEqual(report['group'], 'category')
        self.assertGreaterEqual(report['total'], 400.0)
        self.assertEqual(report['periods'][0]['key'], 'month')

    def test_by_employee_department_and_status(self):
        rows = self._rows(self._report(group='employee'))
        self.assertEqual(rows['Desk Clerk']['amount'], 200.0)
        self.assertEqual(rows['Desk Other']['amount'], 200.0)
        rows = self._rows(self._report(group='department'))
        self.assertEqual(rows['Desk Department']['amount'], 200.0)
        report = self._report(group='state', employee_id=self.clerk_employee.id)
        self.assertEqual({row['key']: row['amount'] for row in report['rows']},
                         {'draft': 100.0, 'submitted': 100.0})

    def test_by_month_in_order(self):
        report = self._desk(self.boss).desk_report({
            'date_from': fields.Date.to_string(self.last_month), 'date_to': self.month['date_to'],
            'group': 'month', 'employee_id': self.clerk_employee.id})
        self.assertEqual([row['amount'] for row in report['rows']], [500.0, 200.0])
        self.assertEqual([row['key'] for row in report['rows']],
                         [fields.Date.to_string(self.last_month), self.month['date_from']])

    def test_statuses_are_switched_on_and_off(self):
        report = self._report(states=['submitted'], employee_id=self.clerk_employee.id)
        self.assertEqual(report['total'], 100.0)
        chips = {chip['key']: chip for chip in report['states']}
        self.assertTrue(chips['submitted']['on'])
        self.assertFalse(chips['draft']['on'])
        self.assertEqual(chips['draft']['amount'], 100.0, "a chip says what it holds, on or off")

    def test_mine_only(self):
        report = self._report(user=self.clerk, scope='mine')
        self.assertEqual(report['total'], 200.0)
        self.assertEqual(report['people'], 1)

    def test_an_employee_reports_only_what_they_may_see(self):
        report = self._report(user=self.clerk, group='employee')
        self.assertEqual(set(self._rows(report)), {'Desk Clerk'})

    def test_a_row_opens_into_its_expenses(self):
        options = dict(self.month, group='category')
        lines = self._desk(self.boss).desk_report_lines(options, self.courier.id)
        mine = [row for row in lines['rows'] if row['id'] in self.expenses.ids]
        self.assertEqual(sorted(row['amount'] for row in mine), [40.0, 200.0])
        action = self._desk(self.boss).desk_report_open(options, key=self.courier.id)
        found = self.Expense.search(action['domain'])
        self.assertEqual(found & self.expenses, self.expenses.filtered(
            lambda e: e.product_id == self.courier))
        whole = self._desk(self.boss).desk_report_open(options)
        self.assertGreaterEqual(len(self.Expense.search(whole['domain']) & self.expenses), 4)

    def test_a_period_back_to_front_or_too_long(self):
        report = self._desk(self.boss).desk_report({
            'date_from': self.month['date_to'], 'date_to': self.month['date_from']})
        self.assertEqual((report['date_from'], report['date_to']),
                         (self.month['date_from'], self.month['date_to']))
        with self.assertRaises(UserError):
            self._desk(self.boss).desk_report({'date_from': '1990-01-01', 'date_to': '2026-01-01'})
        self.assertEqual(self._desk(self.boss).desk_report({'group': 'nonsense'})['group'], 'category')

    def test_the_workbook_and_the_statement(self):
        name, content = self._desk(self.boss).desk_report_xlsx(dict(self.month, group='employee'))
        self.assertTrue(name.endswith('.xlsx'))
        self.assertEqual(content[:2], b'PK')
        action = self._desk(self.boss).desk_report_print(self.month)
        self.assertEqual(action['type'], 'ir.actions.report')
        html = self.env['ir.actions.report']._render_qweb_html(
            'ebshel_hr_expense.action_report_expense_statement', self.expenses.ids)[0].decode()
        for text in ('Expense Statement', 'Desk Clerk', 'Desk Other', 'Desk Courier', 'Desk Lunch'):
            self.assertIn(text, html)
        with self.assertRaises(UserError):
            self._desk(self.boss).desk_report_print({'date_from': '2001-01-01', 'date_to': '2001-01-31'})


@tagged('post_install', '-at_install')
class TestExpenseDeskScreens(ExpenseDeskCommon, HttpCase):
    """Drawn in a browser: the server tests prove the figures, not the templates."""

    WAIT = """
        const wait = (test, what) => new Promise((resolve, reject) => {
            let n = 0;
            const t = setInterval(() => {
                const found = test();
                if (found) { clearInterval(t); resolve(found); }
                else if (++n > 150) { clearInterval(t); reject(new Error('not drawn: ' + what)); }
            }, 100);
        });
        const type = (input, text) => {
            input.value = text;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
        };
        const button = (text) => [...document.querySelectorAll('.o_exd button')].find(
            (b) => b.textContent.trim().startsWith(text));
    """

    def test_an_expense_is_entered_on_the_desk(self):
        code = self.WAIT + """
            (async () => {
                localStorage.removeItem('ebshel_hr_expense.desk.tab');
                await wait(() => document.querySelector('.o_exd_cat'), 'the categories');
                const lunch = [...document.querySelectorAll('.o_exd_cat')].find((b) => b.textContent.includes('Desk Lunch'));
                if (!lunch) { throw new Error('the category is not a button'); }
                lunch.click();
                const amount = await wait(() => document.querySelector('.o_exd_amount'), 'the amount box');
                type(amount, '345');
                type(document.querySelector('#o_exd_name'), 'Typed on the desk');
                await wait(() => !button('Save for later').disabled, 'Save enabled');
                button('Save for later').click();
                await wait(() => [...document.querySelectorAll('.o_exd_row .o_exd_name')].some(
                    (el) => el.textContent.includes('Typed on the desk')), 'the new row');
                if (!document.querySelector('.o_exd_row .o_exd_amt').textContent.includes('345')) {
                    throw new Error('the amount is not on the row');
                }
                console.log('test successful');
            })().catch((e) => console.error(e.message));
        """
        self.browser_js('/odoo/action-ebshel_hr_expense.action_expense_desk', code,
                        login='exd_clerk', timeout=90)
        expense = self.Expense.search([('name', '=', 'Typed on the desk')])
        self.assertEqual((expense.total_amount, expense.employee_id, expense.state),
                         (345.0, self.clerk_employee, 'draft'))

    def test_an_employee_is_picked_on_the_desk(self):
        self.clerk.group_ids = [(4, self.env.ref('ebshel_hr_expense.group_expense_preparer').id)]
        code = self.WAIT + """
            (async () => {
                localStorage.removeItem('ebshel_hr_expense.desk.tab');
                (await wait(() => document.querySelector('.o_exd_for_b'), 'the employee button')).click();
                type(await wait(() => document.querySelector('.o_exd_people input'), 'the search'), 'desk other');
                (await wait(() => [...document.querySelectorAll('.o_exd_person_b')].length === 1
                    && document.querySelector('.o_exd_person_b'), 'one match')).click();
                await wait(() => document.querySelector('.o_exd_for_other'), 'the other employee');
                [...document.querySelectorAll('.o_exd_cat')].find((b) => b.textContent.includes('Desk Lunch')).click();
                type(await wait(() => document.querySelector('.o_exd_amount'), 'the amount box'), '77');
                await wait(() => !button('Save and submit').disabled, 'Save enabled');
                button('Save and submit').click();
                await wait(() => document.querySelector('.o_exd_b_submitted'), 'the submitted row');
                console.log('test successful');
            })().catch((e) => console.error(e.message));
        """
        self.browser_js('/odoo/action-ebshel_hr_expense.action_expense_desk', code, login='exd_clerk', timeout=90)
        expense = self.Expense.search([('employee_id', '=', self.other_employee.id)])
        self.assertEqual((expense.total_amount, expense.state), (77.0, 'submitted'))

    def test_the_approver_approves_and_reads_the_report(self):
        expense, _data = self._add(amount=120, submit=True, name='To be approved on the desk')
        code = self.WAIT + """
            (async () => {
                localStorage.removeItem('ebshel_hr_expense.desk.tab');
                await wait(() => button('To approve'), 'the approve tab');
                button('To approve').click();
                await wait(() => document.querySelector('.o_exd_row_ap'), 'a waiting expense');
                document.querySelector('.o_exd_row_ap .o_exd_act_ok').click();
                await wait(() => !document.querySelector('.o_exd_row_ap'), 'the row gone');
                button('Reports').click();
                await wait(() => document.querySelector('.o_exd_rrow'), 'a report row');
                button('Employee').click();
                await wait(() => [...document.querySelectorAll('.o_exd_rlabel')].some(
                    (el) => el.textContent.includes('Desk Clerk')), 'the employee row');
                console.log('test successful');
            })().catch((e) => console.error(e.message));
        """
        self.browser_js('/odoo/action-ebshel_hr_expense.action_expense_desk', code,
                        login='exd_boss', timeout=90)
        self.assertIn(expense.state, ('approved', 'posted'))

    def test_the_workbook_is_downloaded_by_its_reader_only(self):
        self._add(amount=80, submit=True)
        options = json.dumps({'group': 'employee'})
        self.authenticate('exd_boss', 'exd_boss')
        response = self.url_open('/ebshel_hr_expense/report.xlsx?options=%s' % options)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content[:2], b'PK')
        self.assertIn('spreadsheetml', response.headers['Content-Type'])
        self.authenticate(None, None)
        response = self.url_open('/ebshel_hr_expense/report.xlsx?options=%s' % options,
                                 allow_redirects=False)
        self.assertNotEqual(response.status_code, 200)
