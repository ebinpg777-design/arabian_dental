# -*- coding: utf-8 -*-
"""An order changed at the bench, by a technician without Sales rights.

(client, 2026-12-27: "The technicians in the production can able to edit a SO and
add items and other informations, same like they are entering the scans")
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tests.common import TransactionCase

from odoo.addons.lab_whatsapp.models.whatsapp_mixin import LabWhatsappMixin


class OrderEditCase:

    @classmethod
    def _setup_lab(cls, env, prefix):
        groups = env.ref('mrp.group_mrp_user') | env.ref('lab_workcenter_scan.group_workcenter_bound')

        def person(name, login):
            return env['res.users'].create({
                'name': name, 'login': login, 'password': login,
                'group_ids': [(6, 0, (groups | env.ref('base.group_user')).ids)],
            })

        cls.tech = person('%s Tech' % prefix, '%s_tech' % prefix.lower())
        cls.stranger = person('%s Elsewhere' % prefix, '%s_away' % prefix.lower())
        Bench = env['mrp.workcenter']
        cls.model, cls.cast, cls.finish = (
            Bench.create({'name': '%s %s' % (prefix, name), 'scan_confirm': False})
            for name in ('Model', 'Casting', 'Finishing'))
        cls.model.users = [(6, 0, cls.tech.ids)]
        cls.away = Bench.create({'name': '%s Away' % prefix, 'users': [(6, 0, cls.stranger.ids)]})
        manufacture = env.ref('mrp.route_warehouse0_manufacture')
        mto = env.ref('stock.route_warehouse0_mto')
        mto.write({'active': True, 'product_selectable': True})
        routes = manufacture | mto
        manufacture.write({'active': True, 'product_selectable': True})

        def made(name):
            product = env['product.product'].create({
                'name': name, 'type': 'consu', 'list_price': 1000.0, 'invoice_policy': 'order',
                'taxes_id': [(5, 0, 0)], 'route_ids': [(6, 0, routes.ids)]})
            env['mrp.bom'].create({
                'product_tmpl_id': product.product_tmpl_id.id, 'product_qty': 1,
                'operation_ids': [(0, 0, {'name': bench.name, 'workcenter_id': bench.id,
                                          'sequence': index * 10, 'time_mode': 'manual',
                                          'time_cycle_manual': 5})
                                  for index, bench in enumerate(
                                      (cls.model, cls.cast, cls.finish), start=1)]})
            return product

        cls.metal = made('%s Metal Crown' % prefix)
        cls.bridge = made('%s Metal Bridge' % prefix)
        cls.zirconia = made('%s Zirconia Crown' % prefix)
        Colour = env['product.colour']
        cls.a2 = Colour.search([('name', '=', 'A2')], limit=1) or Colour.create({'name': 'A2'})
        cls.a3 = Colour.search([('name', '=', 'A3')], limit=1) or Colour.create({'name': 'A3'})
        cls.clinic = env['res.partner'].create({'name': '%s Clinic' % prefix, 'is_company': True})


@tagged('post_install', '-at_install')
class TestOrderEdit(OrderEditCase, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_lab(cls.env, 'OE')

    # ------------------------------------------------------------ helpers
    def _order(self, lines=None, confirm=True, **head):
        lines = lines or [{'product_id': self.metal.id, 'product_uom_qty': 1,
                           'ul': 'upper', 'teeth': '14'}]
        order = self.env['sale.order'].create(dict({
            'partner_id': self.clinic.id, 'patient': 'Demo Patient', 'color_scheme': self.a2.id,
            'order_line': [(0, 0, vals) for vals in lines]}, **head))
        if confirm:
            order.action_confirm()
        return order

    def _jobs(self, order):
        return self.env['mrp.production'].search(
            [('sale_id', '=', order.id), ('state', '!=', 'cancel')], order='id')

    def _edit(self, user=None):
        return self.env['lab.order.edit'].with_user(user or self.tech)

    def _sheet(self, order, user=None):
        return self._edit(user).open_order(code=order.name, workcenter_id=self.model.id)

    def _row(self, line, **change):
        row = {'id': line.id, 'product_id': line.product_id.id, 'ul': line.ul,
               'teeth': line.teeth or '', 'qty': line.product_uom_qty,
               'shade_id': line.color_scheme.id, 'note': ''}
        row.update(change)
        return row

    def _save(self, order, changes, user=None, **kw):
        sheet = self._sheet(order, user)
        return self._edit(user).save(order.id, changes, token=sheet['token'],
                                     workcenter_id=self.model.id, **kw)

    # ------------------------------------------------------------ who, what is read
    def test_a_technician_without_sales_rights_opens_the_order_and_sees_no_price(self):
        self.assertFalse(self.tech.has_group('sales_team.group_sale_salesman'))
        order = self._order()
        self.assertFalse(self.env['sale.order.line'].with_user(self.tech).has_access('create'),
                         "a technician cannot add an item to an order by themselves")
        job = self._jobs(order)
        sheet = self._edit().open_order(code=job.name, workcenter_id=self.model.id)
        self.assertEqual(sheet['name'], order.name)
        self.assertEqual(sheet['patient'], 'Demo Patient')
        self.assertEqual(sheet['shade']['name'], 'A2')
        self.assertEqual(len(sheet['lines']), 1)
        line = sheet['lines'][0]
        self.assertEqual((line['ul'], line['teeth'], line['qty']), ('upper', '14', 1))
        self.assertEqual(line['job']['names'], job.name)
        text = repr(sheet).lower()
        for word in ('price', 'amount', 'subtotal', 'discount', 'tax'):
            self.assertNotIn(word, text, "the bench is shown no money")
        by_card = self._edit().open_order(workorder_id=job.workorder_ids[:1].id,
                                          workcenter_id=self.model.id)
        self.assertEqual(by_card['id'], order.id)

    def test_somebody_not_posted_to_the_bench_is_refused(self):
        order = self._order()
        with self.assertRaisesRegex(UserError, "not posted"):
            self._edit(self.stranger).open_order(code=order.name, workcenter_id=self.model.id)
        with self.assertRaisesRegex(UserError, "not posted"):
            self._edit(self.stranger).save(order.id, {'head': {'patient': 'X'}},
                                           workcenter_id=self.model.id)
        with self.assertRaisesRegex(UserError, "not posted"):
            self._edit(self.stranger).products(workcenter_id=self.model.id)
        self.assertEqual(order.patient, 'Demo Patient')

    # ------------------------------------------------------------ what is written
    def test_an_added_item_starts_its_own_job_without_amending(self):
        order = self._order()
        before = self._jobs(order)
        amends = order.lab_amend_count
        result = self._save(order, {'lines': [{
            'product_id': self.zirconia.id, 'ul': 'lower', 'teeth': '36, 37', 'qty': 2,
            'shade_id': self.a3.id, 'note': 'Margin on 37 is deep'}]})
        self.assertIn(order.name, result['message'])
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.lab_amend_count, amends, "an added item is no amendment")
        new = order.order_line.filtered(lambda l: l.product_id == self.zirconia)
        self.assertEqual((new.ul, new.teeth, new.product_uom_qty, new.color_scheme),
                         ('lower', '36, 37', 2, self.a3))
        self.assertIn('Margin on 37 is deep', new.name)
        jobs = self._jobs(order)
        self.assertEqual(jobs - before, jobs.filtered(lambda j: j.sale_line_id == new))
        self.assertEqual(len(jobs - before), 1, "the new item is made")
        self.assertEqual(before.state, 'confirmed', "the old job is untouched")
        self.assertIn('OE Model', order.message_ids[:1].body)
        self.assertIn(self.tech.name, order.message_ids[:1].body)

    def test_teeth_shade_patient_and_instructions_are_written_straight(self):
        order = self._order()
        line = order.order_line
        job = self._jobs(order)
        self._save(order, {
            'head': {'patient': 'Demo Patient Two', 'instruction': 'Call before delivery',
                     'modification': 'Shorten pontic', 'lab_note': 'Box has A3 written'},
            'lines': [self._row(line, ul='ul', teeth='14, 36', shade_id=self.a3.id,
                                note='Check the bite')]})
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.lab_amend_count, 0)
        self.assertEqual((order.patient, order.instruction, order.modification, order.lab_note),
                         ('Demo Patient Two', 'Call before delivery', 'Shorten pontic',
                          'Box has A3 written'))
        self.assertEqual((line.ul, line.teeth, line.color_scheme), ('ul', '14, 36', self.a3))
        self.assertEqual(line.name, 'Check the bite')
        self.assertEqual(self._jobs(order), job)
        if 'lab_teeth' in job._fields:
            self.assertEqual(job.lab_teeth, '14, 36', "the job card says it too")
        sheet = self._sheet(order)
        self.assertEqual(sheet['lines'][0]['note'], 'Check the bite')

    def test_the_order_shade_carries_the_items_on_it(self):
        order = self._order([
            {'product_id': self.metal.id, 'product_uom_qty': 1},
            {'product_id': self.bridge.id, 'product_uom_qty': 1, 'color_scheme': self.a3.id}])
        on_order, own = order.order_line.sorted('id')
        self.assertEqual(on_order.color_scheme, self.a2)
        review = self._edit().review(order.id, {'head': {'shade_id': self.a3.id}},
                                     workcenter_id=self.model.id)
        self.assertEqual(len(review['steps']), 1)
        self._save(order, {'head': {'shade_id': self.a3.id},
                           'lines': [self._row(on_order, shade_id=self.a3.id)]})
        self.assertEqual(order.color_scheme, self.a3)
        self.assertEqual(on_order.color_scheme, self.a3)
        self.assertEqual(own.color_scheme, self.a3)

    def test_a_product_change_amends_and_the_running_job_follows(self):
        order = self._order()
        job = self._jobs(order)
        job.action_confirm() if job.state == 'draft' else None
        step = job.workorder_ids.sorted('sequence')[0]
        step.button_start()
        step.button_finish()
        events = []
        original = LabWhatsappMixin._whatsapp_send_event

        def record(records, event):
            events.append(event)
            return original(records, event)

        with patch.object(LabWhatsappMixin, '_whatsapp_send_event', record):
            self._save(order, {'lines': [self._row(order.order_line, product_id=self.bridge.id)]})
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.lab_amend_count, 1, "carried by the order's own amendment")
        self.assertFalse(order.lab_amending)
        self.assertEqual(self._jobs(order), job, "the same job")
        self.assertEqual(job.product_id, self.bridge)
        self.assertEqual(step.state, 'done', "the step done is kept")
        self.assertNotIn('order_confirm', events, "the doctor is not told again")

        with patch.object(LabWhatsappMixin, '_whatsapp_send_event', record):
            self._order()
        self.assertIn('order_confirm', events, "a new order still tells the doctor")

    def test_a_quantity_change_reaches_the_job(self):
        order = self._order()
        job = self._jobs(order)
        self._save(order, {'lines': [self._row(order.order_line, qty=3)]})
        self.assertEqual(order.order_line.product_uom_qty, 3)
        self.assertEqual(self._jobs(order), job)
        self.assertEqual(job.product_qty, 3)

    def test_more_units_after_a_step_is_done_say_the_step_opens_again(self):
        order = self._order()
        job = self._jobs(order)
        if job.state == 'draft':
            job.action_confirm()
        step = job.workorder_ids.sorted('sequence')[0]
        step.button_start()
        step.button_finish()
        review = self._edit().review(order.id, {'lines': [self._row(order.order_line, qty=3)]},
                                     workcenter_id=self.model.id)
        effect = review['steps'][0]['effect']
        self.assertIn('goes back to OE Model', effect, "said before it is saved")
        self.assertTrue(any('goes back' in w for w in review['warnings']))
        fewer = self._edit().review(order.id, {'lines': [self._row(order.order_line, teeth='14 Q1')]},
                                    workcenter_id=self.model.id)
        self.assertFalse(fewer['steps'][0]['effect'], "teeth alone touch no job")

    def test_a_removed_item_stops_its_job_and_the_last_item_stays(self):
        order = self._order([
            {'product_id': self.metal.id, 'product_uom_qty': 1, 'teeth': '14', 'ul': 'upper'},
            {'product_id': self.zirconia.id, 'product_uom_qty': 1, 'teeth': '36', 'ul': 'lower'}])
        keep, drop = order.order_line.sorted('id')
        drop_job = self._jobs(order).filtered(lambda j: j.sale_line_id == drop)
        review = self._edit().review(order.id, {'lines': [{'id': drop.id, 'remove': True}]},
                                     workcenter_id=self.model.id)
        self.assertIn(drop_job.name, review['steps'][0]['effect'])
        self._save(order, {'lines': [{'id': drop.id, 'remove': True}]})
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.order_line, keep)
        self.assertEqual(drop_job.state, 'cancel', "its job is stopped")
        with self.assertRaisesRegex(UserError, "at least one item"):
            self._save(order, {'lines': [{'id': keep.id, 'remove': True}]})

    def test_a_finished_job_cannot_be_changed_but_the_rest_can(self):
        order = self._order([
            {'product_id': self.metal.id, 'product_uom_qty': 1, 'teeth': '14', 'ul': 'upper'},
            {'product_id': self.zirconia.id, 'product_uom_qty': 1, 'teeth': '36', 'ul': 'lower'}])
        done_line, open_line = order.order_line.sorted('id')
        job = self._jobs(order).filtered(lambda j: j.sale_line_id == done_line)
        if job.state == 'draft':
            job.action_confirm()
        for step in job.workorder_ids.sorted('sequence'):
            step.button_start()
            step.button_finish()
        job.button_mark_done()
        self.assertEqual(job.state, 'done')
        sheet = self._sheet(order)
        self.assertTrue([l for l in sheet['lines'] if l['id'] == done_line.id][0]['locked'])
        with self.assertRaisesRegex(UserError, "finished"):
            self._save(order, {'lines': [self._row(done_line, teeth='15')]})
        with self.assertRaisesRegex(UserError, "finished"):
            self._save(order, {'lines': [{'id': done_line.id, 'remove': True}]})
        self._save(order, {'lines': [self._row(open_line, teeth='36, 37')]})
        self.assertEqual(open_line.teeth, '36, 37')
        self.assertEqual(done_line.teeth, '14')

    def test_a_registered_order_is_changed_as_it_is(self):
        order = self._order(confirm=False)
        self._save(order, {'lines': [
            self._row(order.order_line, product_id=self.bridge.id, qty=2),
            {'product_id': self.zirconia.id, 'qty': 1, 'ul': False, 'teeth': '', 'shade_id': False}]})
        self.assertEqual(order.state, 'draft')
        self.assertEqual(order.lab_amend_count, 0)
        self.assertEqual(len(order.order_line), 2)
        self.assertFalse(self._jobs(order), "nothing is made before the order is confirmed")

    # ------------------------------------------------------------ what is refused
    def test_teeth_outside_the_jaw_are_refused(self):
        order = self._order()
        with self.assertRaisesRegex(UserError, "not in the upper jaw"):
            self._save(order, {'lines': [self._row(order.order_line, teeth='14, 36')]})
        self.assertEqual(order.order_line.teeth, '14')
        # extras that are not tooth numbers pass
        self._save(order, {'lines': [self._row(order.order_line, teeth='14 Q1')]})
        self.assertEqual(order.order_line.teeth, '14, Q1')

    def test_a_change_made_meanwhile_is_not_overwritten(self):
        order = self._order()
        sheet = self._sheet(order)
        order.write({'patient': 'Changed At The Office'})
        with self.assertRaisesRegex(UserError, "changed by somebody else"):
            self._edit().save(order.id, {'head': {'patient': 'Mine'}}, token=sheet['token'],
                              workcenter_id=self.model.id)
        self.assertEqual(order.patient, 'Changed At The Office')
        # an item changed elsewhere counts too; the case moving on does not
        sheet = self._sheet(order)
        order.order_line.teeth = '15'
        with self.assertRaisesRegex(UserError, "changed by somebody else"):
            self._edit().save(order.id, {'head': {'patient': 'Mine'}}, token=sheet['token'],
                              workcenter_id=self.model.id)
        sheet = self._sheet(order)
        step = self._jobs(order).workorder_ids.sorted('sequence')[:1]
        step.button_start()
        self._edit().save(order.id, {'head': {'patient': 'Mine'}}, token=sheet['token'],
                          workcenter_id=self.model.id)
        self.assertEqual(order.patient, 'Mine')

    def test_an_item_of_another_order_is_refused(self):
        order, other = self._order(), self._order()
        with self.assertRaisesRegex(UserError, "somebody else"):
            self._save(order, {'lines': [self._row(other.order_line, qty=5)]})
        self.assertEqual(other.order_line.product_uom_qty, 1)

    def test_review_writes_nothing(self):
        order = self._order()
        write_date = order.write_date
        review = self._edit().review(order.id, {
            'head': {'patient': 'Someone Else'},
            'lines': [self._row(order.order_line, product_id=self.bridge.id),
                      {'product_id': self.zirconia.id, 'qty': 1}]},
            workcenter_id=self.model.id)
        kinds = sorted(s['kind'] for s in review['steps'])
        self.assertEqual(kinds, ['add', 'change', 'head'])
        self.assertTrue(any('amendment' in w for w in review['warnings']))
        self.assertEqual(order.patient, 'Demo Patient')
        self.assertEqual(order.order_line.product_id, self.metal)
        self.assertEqual(order.write_date, write_date)
        self.assertEqual(len(order.order_line), 1)

    def test_amendment_done_from_the_save(self):
        order = self._order()
        order._mark_amendment('Doctor asked to add 15')
        self.assertTrue(order.has_amendment)
        sheet = self._sheet(order)
        self.assertEqual(sheet['amendment']['note'], 'Doctor asked to add 15')
        self._save(order, {'lines': [self._row(order.order_line, teeth='14, 15', qty=2)]},
                   amendment_done=True)
        self.assertFalse(order.has_amendment)
        self.assertEqual(order.order_line.teeth, '14, 15')

    def test_the_pickers_put_the_likely_first(self):
        self._order([{'product_id': self.zirconia.id, 'product_uom_qty': 1}])
        self._order([{'product_id': self.zirconia.id, 'product_uom_qty': 1}])
        shelves = self._edit().products(partner_id=self.clinic.id, workcenter_id=self.model.id)
        self.assertEqual(shelves['clinic'][0]['id'], self.zirconia.id)
        found = self._edit().products(query='OE Metal', workcenter_id=self.model.id)
        self.assertEqual({p['id'] for p in found['results']}, {self.metal.id, self.bridge.id})
        shades = self._edit().shades(query='A3', workcenter_id=self.model.id)
        self.assertIn(self.a3.id, [s['id'] for s in shades])


@tagged('post_install', '-at_install')
class TestOrderEditTour(OrderEditCase, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_lab(cls.env, 'OET')
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.clinic.id, 'patient': 'Tour Patient', 'color_scheme': cls.a2.id,
            'order_line': [(0, 0, {'product_id': cls.metal.id, 'product_uom_qty': 1,
                                   'ul': 'upper', 'teeth': '14'})]})
        cls.order.action_confirm()
        cls.order.name = 'OETOUR-1'

    def test_editing_an_order_from_the_board(self):
        self.start_tour('/odoo/action-lab_workcenter_scan.action_station_board',
                        'lab_order_edit_tour', login=self.tech.login)
        order = self.order
        self.assertEqual(order.patient, 'Tour Patient B')
        added = order.order_line.filtered(lambda l: l.product_id == self.zirconia)
        self.assertEqual(len(added), 1, "the item added in the browser")
        self.assertEqual((added.ul, added.teeth, added.product_uom_qty), ('lower', '36, 37', 2))
        self.assertEqual(order.state, 'sale')
