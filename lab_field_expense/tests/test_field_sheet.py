# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import tagged

from odoo.addons.ebshel_hr_expense.tests.test_expense_desk import ExpenseDeskCommon


@tagged('post_install', '-at_install')
class TestFieldSheet(ExpenseDeskCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (cls.clerk | cls.other).group_ids += cls.env.ref('lab_fieldwork.group_fieldwork_executive')
        cls.day = cls.today - timedelta(days=1)
        cls.manager = cls.env['res.users'].create({
            'name': 'Sheet Manager', 'login': 'sheet_manager',
            'group_ids': [(6, 0, [cls.env.ref('lab_fieldwork.group_fieldwork_ops_manager').id])]})
        cls.trip = cls.env['lab.trip'].create({
            'user_id': cls.clerk.id, 'date': cls.day, 'odo_start': 1000, 'odo_end': 1118, 'rate': 2.3, 'state': 'closed'})
        cls._trail(cls.trip, 100)

    @classmethod
    def _trail(cls, trip, km):
        """The day's trail, as if the phone had measured it."""
        trip.flush_recordset()
        cls.env.cr.execute('UPDATE lab_trip SET gps_km = %s WHERE id = %s', [km, trip.id])
        trip.invalidate_recordset()

    def _sheet(self, user=None):
        return self.env['lab.field.sheet'].with_user(user or self.clerk)

    def _row(self, data=None):
        data = data or self._sheet().sheet(self.day, self.day)
        return data['rows'][0]

    def test_the_days_line(self):
        clinic = self.env['res.partner'].create({'name': 'Sheet Clinic'})
        for mode, amount in (('cash', 1000), ('cheque', 82650), ('online', 7400)):
            self.env['lab.cash.collection'].create({
                'user_id': self.clerk.id, 'partner_id': clinic.id, 'date': self.day, 'pay_mode': mode, 'amount': amount})
        meal = self.env.ref('hr_expense.expense_product_meal')
        for product, amount in ((meal, 50), (self.courier, 30)):
            self.Expense.create({'name': 'x', 'employee_id': self.clerk_employee.id, 'product_id': product.id,
                                 'date': self.day, 'total_amount': amount, 'total_amount_currency': amount})
        data = self._sheet().sheet(self.day, self.day)
        row = self._row(data)
        self.assertEqual((row['cash'], row['cheque'], row['transfer'], row['collected']), (1000, 82650, 7400, 91050))
        self.assertEqual((row['km'], row['food'], row['other']), (118, 50, 30))
        self.assertAlmostEqual(row['km_expense'], 271.4)
        self.assertAlmostEqual(data['totals']['expense'], 351.4)

    def test_the_executive_chooses_the_kilometres(self):
        data = self._sheet().choose_km([self.trip.id], 'gps', self.day, self.day)
        self.assertEqual((data['changed'], self._row(data)['km'], self._row(data)['travel_km']), (1, 100, 118))
        self.assertAlmostEqual(self.trip.amount, 230.0, msg="the claim is what the sheet says")
        self._sheet().choose_km([self.trip.id], 'travel', self.day, self.day)
        self.assertAlmostEqual(self.trip.amount, 271.4)

    def test_no_choice_after_approval_or_without_a_trail(self):
        self._trail(self.trip, 0)
        self.assertEqual(self._sheet().choose_km([self.trip.id], 'gps', self.day, self.day)['changed'], 0)
        self._trail(self.trip, 100)
        self._sheet().choose_km([self.trip.id], 'gps', self.day, self.day)
        self.trip.with_user(self.manager).action_approve()
        self.assertEqual(self._sheet().choose_km([self.trip.id], 'travel', self.day, self.day)['changed'], 0)
        # the trail is measured again after the signature: the claim does not move
        self.trip.sudo().gps_km = 140
        self.env.flush_all()
        self.assertAlmostEqual(self.trip.amount, 230.0)

    def test_nobody_elses(self):
        with self.assertRaises(AccessError):
            self._sheet(self.other).sheet(self.day, self.day, self.clerk.id)
        with self.assertRaises(AccessError):
            self._sheet(self.other).print_sheet(self.day, self.day, self.clerk.id)
        with self.assertRaises(AccessError):
            self.env['report.lab_field_expense.field_sheet'].with_user(self.other)._get_report_values(
                None, {'user_id': self.clerk.id})
        with self.assertRaises(AccessError):
            self._sheet(self.loner).sheet()
        self.assertEqual(self._sheet(self.other).choose_km([self.trip.id], 'gps')['changed'], 0)
        self.assertEqual(self.trip.km_source, 'travel')
        data = self._sheet(self.manager).sheet(self.day, self.day, self.clerk.id)
        self.assertEqual(self._row(data)['km'], 118)
        self.assertIn(self.clerk.id, [p['id'] for p in data['people']])

    def test_a_half_month_to_a_table(self):
        first = (self.today.replace(day=1) - timedelta(days=1)).replace(day=1)
        last = self.today.replace(day=1) - timedelta(days=1)
        values = self.env['report.lab_field_expense.field_sheet'].with_user(self.clerk)._get_report_values(
            None, {'date_from': fields.Date.to_string(first), 'date_to': fields.Date.to_string(last), 'user_id': self.clerk.id})
        self.assertEqual([len(part['rows']) for part in values['parts']], [15, last.day - 15])
        self.assertEqual([values['money'](v) for v in (0, 271.4, 128700, -1234567)], ['', '271.40', '1,28,700', '-12,34,567'])
        with self.assertRaises(UserError):
            self._sheet().sheet(last, first)
        with self.assertRaises(UserError):
            self._sheet().sheet(first - timedelta(days=90), last)

    def test_the_print(self):
        html = self.env['ir.actions.report'].with_user(self.clerk)._render_qweb_html(
            'lab_field_expense.field_sheet', None, data={
                'date_from': fields.Date.to_string(self.day), 'date_to': fields.Date.to_string(self.day), 'user_id': self.clerk.id})[0]
        self.assertIn('271.40', str(html))
