# -*- coding: utf-8 -*-
import io
import json
from datetime import datetime

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import TransactionCase

WIRE = 'Movement Wire'


class SummaryCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = False
        cls.env.company.partner_id.tz = False
        cls.env.user.group_ids += cls.env.ref('stock.group_stock_user')
        cls.summary = cls.env['stock.movement.summary']
        Location = cls.env['stock.location']
        cls.store, cls.bench = Location.create([
            {'name': 'Test Store', 'usage': 'internal'}, {'name': 'Test Bench', 'usage': 'internal'}])
        cls.spent = Location.create({'name': 'Test Spent', 'usage': 'inventory'})
        cls.supplier = cls.env.ref('stock.stock_location_suppliers')
        cls.categ = cls.env['product.category'].create({'name': 'Movement Test Brand'})
        cls.product = cls.env['product.product'].create({
            'name': WIRE, 'is_storable': True, 'categ_id': cls.categ.id, 'standard_price': 10.0})

    def _move(self, qty, when, start=None, end=None):
        move = self.env['stock.move'].create({
            'product_id': self.product.id, 'product_uom_qty': qty, 'uom_id': self.product.uom_id.id,
            'location_id': (start or self.supplier).id, 'location_dest_id': (end or self.store).id})
        move._action_confirm()
        move.quantity = qty
        move.picked = True
        move._action_done()
        move.date = when
        return move

    def _rows(self, date_from, date_to):
        data = self.summary.get_summary(date_from, date_to)
        return {r[0]: dict(zip(data['columns'], r[2])) for r in data['rows'] if r[1] == self.product.id}, data


@tagged('post_install', '-at_install')
class TestStockMovementSummary(SummaryCommon):

    def test_periods_follow_the_local_day(self):
        # 1 Mar 20:00 UTC is 2 Mar 01:30 in Kolkata: it belongs to 2 March.
        self._move(5, datetime(2026, 3, 1, 20, 0))
        row = self._rows('2026-03-02', '2026-03-02')[0][self.store.id]
        self.assertEqual((row['opening'], row['purchase'], row['closing']), (0, 5, 5))
        self.assertFalse(self._rows('2026-03-01', '2026-03-01')[0], "the move is not on 1 March locally")

    def test_the_period_ends_at_local_midnight(self):
        # 18:29 UTC on 31 Mar is 23:59 in Kolkata; 19:00 UTC is 1 April there.
        self._move(3, datetime(2026, 3, 31, 18, 29))
        self._move(2, datetime(2026, 3, 31, 19, 0))
        row = self._rows('2026-03-01', '2026-03-31')[0][self.store.id]
        self.assertEqual((row['purchase'], row['closing']), (3, 3))

    def test_archived_products_are_reported(self):
        self._move(4, datetime(2026, 3, 10, 6, 0))
        self.product.action_archive()
        rows, data = self._rows('2026-03-01', '2026-03-31')
        self.assertEqual(rows[self.store.id]['closing'], 4)
        self.assertTrue(data['products'][self.product.id]['archived'])

    def test_every_column_adds_up_to_the_closing(self):
        self._move(20, datetime(2026, 2, 10, 6, 0))
        self._move(5, datetime(2026, 3, 1, 6, 0))
        self._move(8, datetime(2026, 3, 2, 6, 0), self.store, self.bench)
        self._move(3, datetime(2026, 3, 3, 6, 0), self.bench, self.spent)
        self._move(1, datetime(2026, 3, 4, 6, 0), self.store, self.supplier)
        rows, data = self._rows('2026-03-01', '2026-03-31')
        store, bench = rows[self.store.id], rows[self.bench.id]
        self.assertEqual((store['opening'], store['purchase'], store['transfer_out'], store['closing']), (20, 4, -8, 16))
        self.assertEqual((bench['transfer_in'], bench['used'], bench['adjust'], bench['closing']), (8, -3, 0, 5))
        for row in rows.values():
            self.assertEqual(row['closing'], sum(row[c] for c in data['columns'][:-1]))
        routes = [r for r in data['routes'] if r[2] == self.product.id]
        self.assertEqual(routes, [[self.store.id, self.bench.id, self.product.id, 8.0, 1]])
        self.assertTrue(data['products'][self.product.id]['tracked'])

    def test_a_count_is_an_adjustment_and_not_use(self):
        self._move(20, datetime(2026, 2, 10, 6, 0))
        self._move(2, datetime(2026, 3, 1, 6, 0), self.store, self.spent).is_inventory = True
        row = self._rows('2026-03-01', '2026-03-31')[0][self.store.id]
        self.assertEqual((row['adjust'], row['used']), (-2, 0))

    def test_another_unit_is_counted_in_the_products_own(self):
        dozen = self.env.ref('uom.product_uom_dozen')
        move = self.env['stock.move'].create({
            'product_id': self.product.id, 'product_uom_qty': 2, 'uom_id': dozen.id,
            'location_id': self.supplier.id, 'location_dest_id': self.store.id})
        move._action_confirm()
        move.quantity = 2
        move.picked = True
        move._action_done()
        move.date = datetime(2026, 3, 5, 6, 0)
        self.assertEqual(self._rows('2026-03-01', '2026-03-31')[0][self.store.id]['purchase'], 24)

    def test_the_movements_behind_a_figure(self):
        self._move(20, datetime(2026, 2, 10, 6, 0))
        self._move(8, datetime(2026, 3, 2, 6, 0), self.store, self.bench)
        self._move(2, datetime(2026, 3, 3, 6, 0), self.bench, self.store)
        args = ('2026-03-01', '2026-03-31', self.product.ids, self.store.ids)
        card = self.summary.get_movements(*args)
        self.assertEqual((card['opening'], card['closing'], card['count']), (20, 14, 2))
        self.assertEqual([line['balance'] for line in card['lines']], [12, 14])
        out = self.summary.get_movements(*args, kind='transfer_out')
        self.assertEqual((out['total'], out['value'], out['count']), (-8, -80, 1))
        self.assertEqual((out['lines'][0]['from'], out['lines'][0]['to']), ('Test Store', 'Test Bench'))
        way = self.summary.get_movements(*args, route=[self.bench.id, self.store.id])
        self.assertEqual((way['total'], way['count']), (-2, 1))
        with self.assertRaises(UserError):
            self.summary.get_movements(*args, kind='nothing')

    def test_only_inventory_users_read_it(self):
        user = new_test_user(self.env, 'sms_outsider', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.summary.with_user(user).get_summary('2026-03-01', '2026-03-31')
        with self.assertRaises(AccessError):
            self.summary.with_user(user).get_movements('2026-03-01', '2026-03-31', [], [])
        keeper = new_test_user(self.env, 'sms_keeper', groups='stock.group_stock_user')
        self.assertIn('rows', self.summary.with_user(keeper).get_summary('2026-03-01', '2026-03-31'))


@tagged('post_install', '-at_install')
class TestStockMovementExcel(HttpCase):

    def _ask(self, login):
        new_test_user(self.env, login, groups='stock.group_stock_user' if login == 'sms_x1' else 'base.group_user')
        self.authenticate(login, login)
        return self.url_open('/stock_movement_summary/xlsx', data={
            'csrf_token': self.csrf_token(),
            'data': json.dumps({'title': 'Stock', 'notes': ['March'], 'sheets': [{
                'name': 'Products', 'columns': [{'label': 'Product'}, {'label': 'Opening', 'quantity': True}],
                'rows': [{'cells': ['=1+1', 5]}, {'level': 'total', 'cells': ['Total', 5]}]}]})})

    def test_the_workbook(self):
        import openpyxl
        answer = self._ask('sms_x1')
        self.assertEqual(answer.status_code, 200)
        sheet = openpyxl.load_workbook(io.BytesIO(answer.content))['Products']
        self.assertEqual([c.value for c in sheet[5]], ['=1+1', 5])
        self.assertEqual(sheet['A5'].data_type, 's', "a name is never a formula")

    def test_the_workbook_is_for_inventory_users(self):
        self.assertNotEqual(self._ask('sms_x2').status_code, 200)
