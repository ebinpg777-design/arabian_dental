# -*- coding: utf-8 -*-
"""Where the scan is the order: the register follows its job, and the board's doors.

(client, 2026-12-17: "need to track the print order and work stations also ... link both
scan and MO process and 3D printing machines together")
"""
from odoo.exceptions import AccessError
from odoo.service.model import call_kw
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestScanStation(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ref = cls.env.ref
        cls.env.company.lab_scan_mode = 'job'
        cls.env.company.lab_scan_confirm_order = False
        floor = [ref('base.group_user').id, ref('mrp.group_mrp_user').id,
                 ref('lab_workcenter_scan.group_workcenter_bound').id]

        def user(name, groups):
            return cls.env['res.users'].create({'name': name, 'login': name.lower().replace(' ', '_'),
                                                'group_ids': [(6, 0, groups)]})

        cls.lead = user('SS Lead', floor)
        cls.tech = user('SS Tech', floor)
        # like the lab's own: registers scans, and has no Sales right
        cls.desk = user('SS Desk', floor + [ref('lab_scan_register.group_scan_user').id])
        # ...and one from the office, who may not even read an order
        cls.clerk = user('SS Clerk', [ref('base.group_user').id, ref('lab_scan_register.group_scan_user').id])
        cls.office = user('SS Office', [ref('base.group_user').id])
        people = cls.lead | cls.tech | cls.desk
        Bench = cls.env['mrp.workcenter']

        def bench(name, mode):
            return Bench.create({'name': name, 'scan_confirm': False, 'run_mode': mode,
                                 'users': [(6, 0, people.ids)], 'head_user_ids': [(6, 0, cls.lead.ids)]})

        cls.designing = bench('SS Designing', 'none')
        cls.printing = bench('SS Printing', 'printer')
        cls.finishing = bench('SS Finishing', 'none')
        cls.printer = cls.env['lab.scan.printer'].create({'name': 'SS Printer One'})
        cls.product = cls.env['product.product'].create({'name': 'SS Crown', 'type': 'consu', 'sale_ok': True})
        cls.bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.product.product_tmpl_id.id, 'product_qty': 1.0,
            'operation_ids': [
                (0, 0, {'name': 'Designing', 'workcenter_id': cls.designing.id, 'sequence': 10}),
                (0, 0, {'name': 'Printing', 'workcenter_id': cls.printing.id, 'sequence': 20}),
                (0, 0, {'name': 'Finishing', 'workcenter_id': cls.finishing.id, 'sequence': 30}),
            ]})
        cls.clinic = cls.env['res.partner'].create({'name': 'SS Clinic', 'is_company': True})
        cls.channel = cls.env['lab.scan.channel'].create({'name': 'SS Cloud', 'kind': 'email'})
        cls.Station = cls.env['lab.station']

    def _scan(self, confirm=True, **vals):
        scan = self.env['lab.scan'].create(dict({
            'channel_id': self.channel.id, 'source': 'email', 'partner_id': self.clinic.id,
            'download_url': 'https://cloud.example.com/case/42',
            'line_ids': [(0, 0, {'patient_name': 'Luqman', 'description': 'upper crown',
                                 'product_id': self.product.id})]}, **vals))
        if confirm:
            scan.action_confirm()
        return scan

    def _job(self, scan):
        """The order's job, as the order's confirmation would have made it."""
        job = self.env['mrp.production'].create({
            'product_id': self.product.id, 'bom_id': self.bom.id, 'product_qty': 1.0,
            'sale_line_id': scan.sale_order_id.order_line[0].id})
        job.action_confirm()
        self.assertEqual(job.sale_id, scan.sale_order_id)
        return job

    def _step(self, job, bench):
        return job.workorder_ids.filtered(lambda w: w.workcenter_id == bench)

    def _hand_on(self, step):
        """Taken at its bench and handed on, the way the floor does it: under a name."""
        step.with_user(self.lead).action_station_accept()
        step.sudo().bench_user_id = self.tech
        step.with_user(self.lead).action_station_handover()

    # ------------------------------------------------------------------ the register follows the job
    def test_the_register_moves_with_its_job_and_its_machine(self):
        scan = self._scan()
        job = self._job(scan)
        scan._sync_job_state()
        self.assertEqual(scan.state, 'confirmed', "still at Designing")
        self.assertIn('SS Designing', scan.job_where)

        design = self._step(job, self.designing)
        self._hand_on(design)
        self.assertEqual(scan.state, 'printing', "it has reached the Printing bench")
        self.assertTrue(scan.date_print_start)

        printing = self._step(job, self.printing)
        result = self.Station.with_user(self.lead).run_start(
            'p%s' % self.printer.id, printing.ids, self.tech.ids, 90, False, self.printing.id)
        run = self.env['lab.machine.run'].browse(result['run_id'])
        self.assertEqual(scan.state, 'in_progress', "loaded on a machine")
        scan.invalidate_recordset()
        self.assertIn(run.name, scan.job_machine)
        self.assertIn('SS Tech', scan.job_where)
        self.assertTrue(scan.job_expected_end)

        self.Station.with_user(self.lead).run_finish(run.id, {}, self.printing.id)
        self.assertEqual(scan.state, 'printed')
        self.assertTrue(scan.date_printed)
        scan.invalidate_recordset()
        self.assertFalse(scan.job_machine)
        self.assertIn('SS Finishing', scan.job_where)

    def test_a_job_with_no_scan_costs_nothing_and_changes_nothing(self):
        job = self.env['mrp.production'].create(
            {'product_id': self.product.id, 'bom_id': self.bom.id, 'product_qty': 1.0})
        job.action_confirm()
        design = self._step(job, self.designing)
        self.assertFalse(design._lab_scans())
        self._hand_on(design)

    def test_the_other_way_is_left_alone(self):
        scan = self._scan()
        job = self._job(scan)
        self.env.company.lab_scan_mode = 'separate'
        design = self._step(job, self.designing)
        self._hand_on(design)
        self.assertEqual(scan.state, 'confirmed')

    # ------------------------------------------------------------------ the desk
    def test_the_desk_is_for_scan_users_where_the_scan_is_the_order(self):
        waiting = self.env['lab.scan'].search_count(
            [('state', '=', 'draft'), ('company_id', '=', self.env.company.id)])
        board = self.Station.with_user(self.desk).get_station(self.designing.id)
        self.assertEqual(board['scan_desk'], {'todo': waiting})
        self.assertFalse(self.Station.with_user(self.tech).get_station(self.designing.id)['scan_desk'])
        with self.assertRaises(AccessError):
            self.Station.with_user(self.tech).scan_desk()
        self.env.company.lab_scan_mode = 'separate'
        self.assertFalse(self.Station.with_user(self.desk).get_station(self.designing.id)['scan_desk'])

    def test_the_desk_lists_what_waits_and_confirms_in_one_tap(self):
        ready = self._scan(confirm=False)
        lacking = self._scan(confirm=False, partner_id=False)
        desk = self.Station.with_user(self.desk)
        data = desk.scan_desk()
        rows = {r['id']: r for r in data['todo']}
        self.assertEqual(rows[ready.id]['missing'], [])
        self.assertEqual(rows[lacking.id]['missing'], ['clinic'])
        self.assertEqual(desk.get_station(self.designing.id)['scan_desk']['todo'], len(data['todo']))
        result = desk.scan_desk_confirm(ready.id)
        self.assertEqual(result['name'], ready.sale_order_id.name)
        self.assertEqual(ready.state, 'confirmed')
        job = self._job(ready)
        self.assertTrue(job)
        lab = {r['id']: r for r in desk.scan_desk()['lab']}
        self.assertIn(ready.id, lab)
        self.assertIn('SS Designing', lab[ready.id]['where'])
        self.assertTrue(lab[ready.id]['quotation'], "its order still waits to be confirmed")

    def test_the_desk_shows_whether_the_route_has_acknowledged(self):
        """Where Field Work asks a doctor's route to acknowledge an order the lab
        made, the desk says whether they have, and who. (client, 2026-12-22)"""
        Order = self.env['sale.order']
        if 'fw_ack_state' not in Order._fields:
            self.skipTest("Field Work is not installed here")
        rep = self.env['res.users'].create({
            'name': 'SS Route Rep', 'login': 'ss_route_rep',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('lab_fieldwork.group_fieldwork_executive').id])]})
        route = self.env['crm.team'].create({'name': 'SS Route', 'user_id': rep.id})
        self.clinic.commercial_partner_id.team_id = route
        scan = self._scan()
        order = scan.sale_order_id
        self.assertEqual(order.fw_ack_state, 'wait', "made at the lab: the route is asked")
        desk = self.Station.with_user(self.desk)
        row = next(r for r in desk.scan_desk()['lab'] if r['id'] == scan.id)
        self.assertEqual((row['ack'], row['route'], row['ack_by']), ('wait', 'SS Route', ''))
        self.assertEqual(self.env['lab.order.inbox'].with_user(rep).summary()['names'], [order.name])
        self.env['lab.order.inbox'].with_user(rep).acknowledge([order.id])
        row = next(r for r in desk.scan_desk()['lab'] if r['id'] == scan.id)
        self.assertEqual((row['ack'], row['ack_by']), ('done', 'SS Route Rep'))
        self.assertTrue(row['ack_when'])

    # ------------------------------------------------------------------ at the bench
    def test_whoever_registers_scans_makes_the_order(self):
        """No Sales right: "You are not allowed to create 'Sales Order'" on the desk
        (client, 2026-12-17). The order is made under the person's own name."""
        Order = self.env['sale.order']
        self.assertFalse(Order.with_user(self.desk).has_access('create'))
        self.assertFalse(Order.with_user(self.clerk).has_access('read'))
        for confirm_order in (False, True):
            self.env.company.lab_scan_confirm_order = confirm_order
            for person in (self.desk, self.clerk):
                with self.subTest(person=person.name, confirm_order=confirm_order):
                    scan = self.env['lab.scan'].with_user(person).create({
                        'partner_id': self.clinic.id,
                        'line_ids': [(0, 0, {'patient_name': 'Sakeena', 'product_id': self.product.id})]})
                    self.env['ir.attachment'].with_user(person).create({
                        'name': 'upper.stl', 'raw': b'solid', 'res_model': 'lab.scan', 'res_id': scan.id})
                    scan.action_confirm()
                    order = scan.sudo().sale_order_id
                    self.assertTrue(order)
                    self.assertEqual(scan.name, order.name)
                    self.assertEqual(order.create_uid, person, "under their own name")
                    self.assertEqual(order.user_id & person, self.env['res.users'], "not its salesperson")
                    # a file that arrives afterwards reaches the order too
                    scan.write({'attachment_ids': [(0, 0, {'name': 'lower.stl', 'raw': b'solid 2'})]})
                    self.assertIn('lower.stl', self.env['ir.attachment'].search(
                        [('res_model', '=', 'sale.order'), ('res_id', '=', order.id)]).mapped('name'))
                    self.assertTrue(scan.action_view_orders())
                    # what the form reads back after the button
                    self.assertTrue(scan.web_read({'name': {}, 'sale_order_id': {'fields': {'display_name': {}}},
                                                   'order_state': {}, 'order_count': {}}))
                    desk = self.env['lab.station'].with_user(person).scan_desk()
                    self.assertIn(order.name, [r['name'] for r in desk['lab']])

    def test_the_register_is_filled_in_with_no_right_on_orders(self):
        for view in ('lab_scan_register.view_scan_form', 'lab_scan_station.view_scan_form_desk'):
            with self.subTest(view=view):
                form = Form(self.env['lab.scan'].with_user(self.clerk), view=view)
                form.partner_id = self.clinic
                with form.line_ids.new() as line:
                    line.patient_name = 'Sakeena'
                    line.product_id = self.product
                scan = form.save()
                scan.action_confirm()
                Form(scan, view=view)        # opens again, with its order
                self.assertTrue(scan.sudo().sale_order_id)

    def test_the_desk_form_asks_for_the_item_and_anything_special_not_a_typed_doctor(self):
        """The New scan dialog: no "Doctor Name" to type; the doctor's route and its
        salesperson shown; an item with its jaw, teeth, quantity and shade; the order's
        "Anything special". All of it reaches the order, entered by somebody with no
        right on orders or on sales routes. (client, 2026-12-22)"""
        from lxml import etree
        arch = etree.fromstring(self.env['lab.scan'].get_view(
            self.env.ref('lab_scan_station.view_scan_form_desk').id, 'form')['arch'])
        names = {node.get('name') for node in arch.iter('field')}
        self.assertNotIn('doctor_name', names)
        for wanted in ('team_id', 'salesperson_id', 'modification', 'instruction', 'note',
                       'teeth', 'quantity', 'shade_id', 'arch'):
            self.assertIn(wanted, names)
        rep = self.env['res.users'].create({
            'name': 'Desk Route Rep', 'login': 'desk_route_rep',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        route = self.env['crm.team'].create({'name': 'Desk Route', 'user_id': rep.id})
        self.clinic.commercial_partner_id.team_id = route
        shade = self.env['product.colour'].create({'name': 'ZZ-DESK-B1'})
        form = Form(self.env['lab.scan'].with_user(self.clerk), view='lab_scan_station.view_scan_form_desk')
        form.partner_id = self.clinic
        self.assertEqual((form.team_id, form.salesperson_id), (route, rep), "shown as soon as the doctor is chosen")
        form.modification = 'extra clasp on 16'
        form.note = 'bite in the box'
        with form.line_ids.new() as line:
            line.patient_name = 'Sakeena'
            line.product_id = self.product
            line.arch = 'lower'
            line.teeth = '36, 37'
            line.quantity = 2
            line.shade_id = shade
        scan = form.save()
        scan.action_confirm()
        order = scan.sudo().sale_order_id
        self.assertEqual((order.team_id, order.user_id), (route, rep))
        self.assertEqual(order.modification, 'extra clasp on 16')
        self.assertEqual(order.order_line.product_uom_qty, 2)
        if 'teeth' in order.order_line._fields:
            self.assertEqual((order.order_line.ul, order.order_line.teeth, order.order_line.color_scheme),
                             ('lower', '36, 37', shade))

    def test_making_the_order_gives_no_other_right(self):
        Order = self.env['sale.order']
        scan = self._scan(confirm=False)
        with self.assertRaises(AccessError):
            Order.with_user(self.desk).create({'partner_id': self.clinic.id})
        with self.assertRaises(AccessError):
            scan.with_user(self.office).action_confirm()
        self.assertFalse(scan.sale_order_id)

    def test_a_scan_with_no_group_becomes_its_order(self):
        """"Arrived From" is optional on the desk's New scan too."""
        for source in ('whatsapp', 'email', 'transfer'):
            with self.subTest(source=source):
                scan = self.env['lab.scan'].create({
                    'source': source, 'partner_id': self.clinic.id,
                    'line_ids': [(0, 0, {'patient_name': 'No group', 'product_id': self.product.id})]})
                scan.action_confirm()
                if not scan.line_ids.sale_order_id:
                    scan.action_create_orders()
                self.assertEqual(scan.line_ids.sale_order_id.name, scan.name)

    def test_a_job_from_a_scan_says_so_and_gives_its_files(self):
        scan = self._scan()
        scan.attachment_ids = [(4, self.env['ir.attachment'].create(
            {'name': 'upper.stl', 'raw': b'x' * 2048, 'res_model': 'lab.scan', 'res_id': scan.id}).id)]
        job = self._job(scan)
        design = self._step(job, self.designing)
        board = self.Station.with_user(self.tech).get_station(self.designing.id)
        cards = [c for group in ('incoming', 'working', 'awaiting') for c in board.get(group) or []]
        mine = [c for c in cards if c.get('production') == job.name]
        self.assertTrue(mine and all(c['scan'] for c in mine))
        files = self.Station.with_user(self.tech).scan_files(design.id)
        self.assertTrue(files['found'])
        self.assertEqual(files['link'], 'https://cloud.example.com/case/42')
        self.assertEqual([f['name'] for f in files['files']], ['upper.stl'])
        self.assertIn('access_token=', files['files'][0]['url'])
        self.assertEqual(set(files), {'found', 'name', 'patient', 'received', 'channel', 'asked', 'note',
                                      'link', 'link_expires', 'files'})
        with self.assertRaises(AccessError):
            self.Station.with_user(self.office).scan_files(design.id)

    def test_the_board_methods_answer_over_rpc(self):
        """An override of an @api.model method must repeat it, or the first RPC argument
        is taken for record ids."""
        for name in ('get_station', '_card', 'scan_desk', 'scan_desk_confirm', 'scan_files'):
            self.assertTrue(getattr(type(self.Station), name)._api_model, name)
        data = call_kw(self.Station.with_user(self.desk), 'get_station', [self.designing.id], {})
        self.assertEqual(data['workcenter']['id'], self.designing.id)
