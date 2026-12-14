# -*- coding: utf-8 -*-
"""Products sold at one price for a range of units: the teeth choose the product
and are never the quantity.

(client, 2026-12-14: "Some of the products have single price for multiple units.
When executives add teeth it automatically counts qty, it causes total price issue")
"""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestUnitRanges(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        groups = [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id]
        cls.exec_user = cls.env['res.users'].create({
            'name': 'Range Exec', 'login': 'range_exec', 'group_ids': [(6, 0, groups)]})
        route = cls.env['crm.team'].create({'name': 'Range Route', 'user_id': cls.exec_user.id})
        cls.clinic = cls.env['res.partner'].create({
            'name': 'Range Clinic', 'is_clinic': True, 'team_id': route.id})
        Product = cls.env['product.product']
        make = lambda name, price: Product.create({'name': name, 'sale_ok': True, 'list_price': price})
        cls.one = make('ZZ Flexi SINGLE UNIT', 1500)
        cls.two = make('ZZ Flexi TWO UNITS', 2000)
        cls.few = make('ZZ Flexi THREE TO FIVE UNITS', 2600)
        cls.many = make('ZZ Flexi SIX TO EIGHT UNITS', 3200)
        cls.full = make('ZZ Flexi COMPLETE DENTURE', 3800)
        cls.crown = make('ZZ Range Crown', 1000)
        cls.range = cls.env['lab.unit.range'].create({'name': 'ZZ Flexi', 'line_ids': [
            (0, 0, {'product_id': cls.one.id, 'units_from': 1, 'units_to': 1}),
            (0, 0, {'product_id': cls.two.id, 'units_from': 2, 'units_to': 2}),
            (0, 0, {'product_id': cls.few.id, 'units_from': 3, 'units_to': 5}),
            (0, 0, {'product_id': cls.many.id, 'units_from': 6, 'units_to': 8}),
            (0, 0, {'product_id': cls.full.id, 'units_from': 9, 'units_to': 0}),
        ]})
        cls.Case = cls.env['lab.case'].with_user(cls.exec_user)

    def _case(self, *lines):
        return self.Case.create({
            'received_via': 'courier', 'partner_id': self.clinic.id, 'patient': 'Range Patient',
            'line_ids': [(0, 0, line) for line in lines]})

    def _lines(self, case):
        return [(l.product_id, l.quantity, l.teeth or '', l.ul)
                for l in case.line_ids.sorted(lambda l: (l.sequence, l.id))]

    def test_the_teeth_are_not_the_quantity(self):
        """The order in the client's example: five lower teeth of THREE TO FIVE
        UNITS went in as five dentures."""
        case = self._case({'product_id': self.few.id, 'quantity': 5, 'ul': 'lower',
                           'teeth': '33, 34, 35, 36, 37'})
        self.assertEqual(self._lines(case), [(self.few, 1, '33, 34, 35, 36, 37', 'lower')])
        case.action_submit()
        line = case.sudo().sale_order_id.order_line
        self.assertEqual((line.product_id, line.product_uom_qty, line.price_subtotal),
                         (self.few, 1, 2600))

    def test_the_teeth_choose_the_product(self):
        case = self._case({'product_id': self.few.id, 'ul': 'upper',
                           'teeth': '11, 12, 13, 21, 22, 23'})
        self.assertEqual(self._lines(case), [(self.many, 1, '11, 12, 13, 21, 22, 23', 'upper')])
        self.assertIn('SIX TO EIGHT', ' '.join(case.message_ids.mapped('body')))
        line = case.line_ids
        line.teeth = '11'
        self.assertEqual(line.product_id, self.one, "fewer teeth later: the smaller one")
        line.teeth = '11, 12, 13, 14, 15, 16, 21, 22, 23, 24'
        self.assertEqual((line.product_id, line.quantity), (self.full, 1), "9 and above")

    def test_teeth_in_both_jaws_are_a_denture_each(self):
        case = self._case({'product_id': self.few.id, 'ul': 'ul', 'quantity': 7,
                           'teeth': '11, 12, 13, 31, 32, 41, 42, 43, 44, 45, 46'})
        self.assertEqual(self._lines(case), [
            (self.few, 1, '11, 12, 13', 'upper'),
            (self.many, 1, '31, 32, 41, 42, 43, 44, 45, 46', 'lower')])

    def test_without_teeth_it_is_one_per_jaw(self):
        case = self._case({'product_id': self.few.id, 'ul': 'upper', 'quantity': 4},
                          {'product_id': self.full.id, 'ul': 'ul', 'quantity': 1})
        self.assertEqual(self._lines(case), [(self.few, 1, '', 'upper'), (self.full, 2, '', 'ul')])

    def test_work_sold_by_the_unit_is_left_alone(self):
        case = self._case({'product_id': self.crown.id, 'ul': 'upper', 'quantity': 3,
                           'teeth': '11, 12, 13'})
        self.assertEqual(self._lines(case), [(self.crown, 3, '11, 12, 13', 'upper')])
        self.assertFalse(case.line_ids.unit_range_label)

    def test_the_card_is_told_at_once(self):
        """The onchange the phone's card runs as the teeth are tapped."""
        line = self.env['lab.case.line'].new({'product_id': self.two.id, 'ul': 'lower', 'quantity': 1})
        self.assertEqual(line.unit_range_label, '2 units')
        line.teeth = '31, 32, 33, 34'
        line._onchange_unit_range()
        self.assertEqual((line.product_id, line.quantity, line.unit_range_label),
                         (self.few, 1, '3–5 units'))

    def test_a_product_has_one_range_and_sane_units(self):
        with self.assertRaises(ValidationError):
            self.range.line_ids[0].write({'units_from': 4, 'units_to': 2})
        self.assertEqual(self.full.product_tmpl_id.lab_unit_range_info, '9+ units · ZZ Flexi')
        self.assertFalse(self.crown.product_tmpl_id.lab_unit_range_info)
