# -*- coding: utf-8 -*-
"""The tray person is for the tray, driven through a real browser.

The floor's report (2026-12-26): the person chosen for one tray came back
after the app was cleared, the "Keep for the next scans" tick was on by itself,
and single jobs scanned later went to that person without anybody being asked.
All of that lived in the phone's storage and the board's buttons, so only a
browser can show it: the tour drives the board, and this checks whose name each
job got.
"""
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestTrayScanning(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        mrp_user = cls.env.ref('mrp.group_mrp_user')

        def person(name, login):
            return cls.env['res.users'].create({
                'name': name, 'login': login, 'password': login,
                'group_ids': [(4, mrp_user.id)],
            })

        cls.lead = person('Tray Lead', 'tray_lead')
        cls.asha = person('Tray Asha', 'tray_asha')
        cls.binu = person('Tray Binu', 'tray_binu')
        product = cls.env['product.product'].create({
            'name': 'Tray Crown', 'is_storable': True})
        component = cls.env['product.product'].create({
            'name': 'Tray Block', 'is_storable': True})
        # No "confirm each scan": a bench clearing trays turns it off, and the
        # question would only stand between the tour and what it checks.
        cls.bench = cls.env['mrp.workcenter'].create({
            'name': 'Tray Bench', 'scan_confirm': False,
            'users': [(6, 0, (cls.lead | cls.asha | cls.binu).ids)],
            'head_user_ids': [(6, 0, cls.lead.ids)],
        })
        after = cls.env['mrp.workcenter'].create({'name': 'Tray After Bench'})
        bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_qty': 1.0,
            'bom_line_ids': [(0, 0, {'product_id': component.id, 'product_qty': 1.0})],
            'operation_ids': [
                (0, 0, {'name': 'Build it', 'workcenter_id': cls.bench.id}),
                (0, 0, {'name': 'Check it', 'workcenter_id': after.id}),
            ],
        })
        cls.steps = {}
        for code in ('TRAYTEST-A', 'TRAYTEST-B', 'TRAYTEST-C'):
            mo = cls.env['mrp.production'].create({
                'product_id': product.id, 'bom_id': bom.id, 'product_qty': 1.0})
            mo.action_confirm()
            mo.name = code
            step = mo.workorder_ids.sorted('sequence')[0]
            assert step.workcenter_id == cls.bench and not step.bench_user_id
            cls.steps[code] = step

    def test_the_tray_person_takes_only_the_tray(self):
        self.start_tour(
            '/odoo/action-lab_workcenter_scan.action_station_board',
            'lab_tray_scanning', login='tray_lead')
        a, b, c = (self.steps[k] for k in ('TRAYTEST-A', 'TRAYTEST-B', 'TRAYTEST-C'))
        self.assertEqual(a.bench_user_id, self.binu, "the first card: answered for the tray")
        self.assertEqual(b.bench_user_id, self.binu, "the next card went to the tray")
        self.assertEqual(c.bench_user_id, self.asha,
                         "a single job goes to whoever the lead named for it, not the tray")
        self.assertTrue(all(s.accepted_at for s in (a, b, c)))
