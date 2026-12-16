# -*- coding: utf-8 -*-
"""Trials sent from a bench (client, 2026-12-16): "When technician creates trial order
from SO then the MO of SO will link to new trial order and another MO will be created
and linked to the SO and technician can continue trial with the job sheet he has."
"""
from odoo.exceptions import UserError
from odoo.service.model import call_kw
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestTrial(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ref = cls.env.ref
        groups = [(6, 0, [ref('base.group_user').id, ref('mrp.group_mrp_user').id,
                          ref('lab_workcenter_scan.group_workcenter_bound').id])]

        def user(name):
            return cls.env['res.users'].create({'name': name, 'login': name.lower().replace(' ', '_'),
                                                'group_ids': groups})

        cls.cad_tech = user('Trial Cad')
        cls.metal_tech = user('Trial Metal')
        cls.ceramic_tech = user('Trial Ceramic')
        cls.packer = user('Trial Packer')
        Bench = cls.env['mrp.workcenter']

        def bench(name, dept, people):
            return Bench.create({'name': name, 'scan_confirm': False,
                                 'department_id': ref(dept).id,
                                 'users': [(6, 0, people.ids)], 'head_user_ids': [(6, 0, people.ids)]})

        cls.designing = bench('TT Designing', 'lab_masters.dept_cadcam', cls.cad_tech)
        cls.casting = bench('TT Casting', 'lab_masters.dept_metal', cls.metal_tech)
        cls.polishing = bench('TT Polishing', 'lab_masters.dept_metal', cls.metal_tech)
        cls.opaque = bench('TT Opaque', 'lab_masters.dept_ceramic', cls.ceramic_tech)
        cls.finishing = bench('TT Finishing', 'lab_masters.dept_ceramic', cls.ceramic_tech)
        cls.packing = bench('TT Packing', 'lab_masters.dept_packing', cls.packer)
        cls.resin = ref('lab_trial.type_resin')
        cls.metal = ref('lab_trial.type_metal')
        cls.bisque = ref('lab_trial.type_bisque')
        (cls.resin | cls.metal | cls.bisque).write({'keep_workcenter_ids': [(6, 0, cls.packing.ids)]})

        mto = ref('stock.route_warehouse0_mto')
        mto.active = True
        cls.product = cls.env['product.product'].create({
            'name': 'TT Metal Ceramic Crown', 'type': 'consu', 'is_storable': False, 'sale_ok': True,
            'list_price': 1500,
            'route_ids': [(6, 0, [mto.id, ref('mrp.route_warehouse0_manufacture').id])]})
        ops = [(cls.designing, 'Designing'), (cls.casting, 'Casting'), (cls.polishing, 'Polishing'),
               (cls.opaque, 'Opaque'), (cls.finishing, 'Finishing'), (cls.packing, 'Packing')]
        cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.product.product_tmpl_id.id, 'product_qty': 1.0,
            'operation_ids': [(0, 0, {'name': name, 'workcenter_id': wc.id, 'sequence': 10 * (i + 1)})
                              for i, (wc, name) in enumerate(ops)],
        })
        cls.clinic = cls.env['res.partner'].create({'name': 'TT Clinic', 'is_clinic': True})
        cls.Station = cls.env['lab.station']

    # ------------------------------------------------------------------ helpers
    def _order(self):
        order = self.env['sale.order'].create({
            'partner_id': self.clinic.id, 'patient': 'TT Patient',
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 1})],
        })
        vals = {'company_warning': True}
        if 'verification_state' in order._fields:
            vals['verification_state'] = 'verified'
        order.write(vals)
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        job = order.mrp_production_ids
        self.assertEqual(len(job), 1)
        return order, job

    def _step(self, job, bench):
        return job.workorder_ids.filtered(lambda w: w.workcenter_id == bench)

    def _do(self, job, *benches):
        for bench in benches:
            step = self._step(job, bench).sudo()
            step.button_start()
            step.button_finish()

    def _send(self, job, bench=None, kind=None, user=None, out_after=None):
        bench = bench or self.polishing
        step = self._step(job, bench)
        result = self.Station.with_user(user or self.metal_tech).send_trial(
            step.id, (kind or self.metal).id, (out_after or step).id, [], 'Check the margins',
            bench.id)
        trial = self.env['sale.order'].browse(result['trial_id'])
        return trial, result

    def _states(self, job):
        return {w.name: w.state for w in job.workorder_ids}

    # ------------------------------------------------------------------ send
    def test_the_job_in_hand_becomes_the_trial(self):
        order, job = self._order()
        self._do(job, self.designing, self.casting)
        number = job.name
        trial, result = self._send(job)
        final = trial.trial_final_job_id
        self.assertTrue(trial.is_trial and trial.name.startswith('TR'))
        self.assertEqual(trial.trial_of_id, order)
        self.assertEqual((trial.trial_job_id, job.name), (job, number), "same job, same sheet")
        self.assertEqual(job.sale_id, trial)
        self.assertEqual(final.sale_id, order)
        self.assertEqual(order.mrp_production_ids, final)
        self.assertEqual(trial.mrp_production_ids, job)
        self.assertEqual(trial.amount_total, 0.0, "a trial is not charged")
        self.assertEqual(trial.state, 'sale')
        self.assertEqual(trial.trial_state, 'making')
        self.assertEqual((final.lab_trial_wait_id, final.lab_pending), (trial, True))
        self.assertIn(trial.name, result['message'])
        # the trial goes out after Polishing, through Packing; ceramic comes off it
        states = self._states(job)
        self.assertEqual((states['Opaque'], states['Finishing']), ('cancel', 'cancel'))
        self.assertNotIn(states['Packing'], ('cancel', 'done'))
        self.assertNotIn(states['Polishing'], ('cancel', 'done'))
        # the stock chain follows: each piece goes to its own order's delivery
        piece = job.move_finished_ids.filtered(lambda m: m.product_id == self.product)
        self.assertEqual(piece.move_dest_ids.picking_id.sale_id, trial)
        fresh_piece = final.move_finished_ids.filtered(lambda m: m.product_id == self.product)
        self.assertEqual(fresh_piece.move_dest_ids.picking_id.sale_id, order)
        self.assertEqual(order.trial_count, 1)

    def test_the_waiting_final_work_is_off_every_bench(self):
        order, job = self._order()
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        Floor = self.env['report.lab.floor']
        live = self.env['mrp.production'].search(Floor._live_domain() + [('id', 'in', (job | final).ids)])
        self.assertEqual(live, job, "the trial is made; the final work waits")
        board = self.Station.with_user(self.cad_tech).get_station(self.designing.id)
        self.assertNotIn(final.name, [c['production'] for c in board['incoming']])
        with self.assertRaises(UserError, msg="the order's number finds only work that waits"):
            self.Station.with_user(self.cad_tech).scan(order.name, self.designing.id)
        with self.assertRaises(UserError):
            final.with_user(self.metal_tech).action_lab_resume()

    def test_only_the_trials_of_the_bench_department(self):
        order, job = self._order()
        step = self._step(job, self.designing)
        with self.assertRaises(UserError):
            self.Station.with_user(self.cad_tech).send_trial(step.id, self.metal.id, step.id, [], False,
                                                             self.designing.id)
        preview = self.Station.with_user(self.cad_tech).trial_preview(step.id, self.designing.id)
        self.assertEqual([t['id'] for t in preview['types']], self.resin.ids)
        card = next(c for c in self.Station.with_user(self.cad_tech).get_station(
            self.designing.id)['incoming'] if c['production'] == job.name)
        self.assertTrue(card['can_trial'])
        with self.assertRaises(UserError, msg="not posted at the bench"):
            self.Station.with_user(self.ceramic_tech).send_trial(
                step.id, self.resin.id, step.id, [], False, self.designing.id)

    def test_the_trial_goes_out_after_the_step_in_hand(self):
        """Live jobs are worked out of order: Designing still open while the job is at
        Casting. The trial goes out after the card's step, not the first open one."""
        order, job = self._order()
        casting = self._step(job, self.casting)
        preview = self.Station.with_user(self.metal_tech).trial_preview(casting.id, self.casting.id)
        self.assertEqual(preview['types'][0]['default_out'], casting.id)

    # ------------------------------------------------------------------ decide
    def test_the_department_decides_and_the_final_work_goes_on(self):
        order, job = self._order()
        self._do(job, self.designing, self.casting)
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        with self.assertRaises(UserError, msg="still being made"):
            trial._lab_trial_decide('approved', self._step(final, self.opaque))
        self._do(job, self.polishing, self.packing)
        self.assertEqual(trial.trial_state, 'ready')
        # the trial's own sheet, scanned back at a Metal bench, asks for the word
        answer = self.Station.with_user(self.metal_tech).scan(job.name, self.polishing.id)
        self.assertEqual((answer['action'], answer['trial_id']), ('trial', trial.id))
        card = self.Station.with_user(self.metal_tech).trial_card(trial.id, self.polishing.id)
        self.assertFalse(card['refusal'])
        opaque = self._step(final, self.opaque)
        self.assertEqual(card['defaults']['approved'], opaque.id, "after the step it went out after")
        self.assertEqual(card['defaults']['changes'], self._step(final, self.polishing).id)
        self.assertEqual(card['defaults']['redo'], self._step(final, self.casting).id)
        # Ceramic does not decide a metal trial
        other = self.Station.with_user(self.ceramic_tech).trial_card(trial.id, self.opaque.id)
        self.assertIn('Metal', other['refusal'])
        with self.assertRaises(UserError):
            self.Station.with_user(self.ceramic_tech).decide_trial(
                trial.id, 'approved', opaque.id, workcenter_id=self.opaque.id)
        self.Station.with_user(self.metal_tech).decide_trial(
            trial.id, 'approved', opaque.id, [], 'Fit is good', 'phone',
            workcenter_id=self.polishing.id)
        self.assertEqual((trial.trial_state, trial.trial_verdict), ('decided', 'approved'))
        self.assertEqual(trial.trial_resume_step, 'Opaque')
        states = self._states(final)
        self.assertEqual([states[n] for n in ('Designing', 'Casting', 'Polishing')], ['cancel'] * 3)
        self.assertNotIn(states['Opaque'], ('cancel', 'done'))
        self.assertFalse(final.lab_trial_wait_id or final.lab_pending)
        # Ceramic sees it, with what the doctor said
        board = self.Station.with_user(self.ceramic_tech).get_station(self.opaque.id)
        card = next(c for c in board['incoming'] if c['production'] == final.name)
        self.assertEqual(card['trial_after']['feedback'], 'Fit is good')
        # and the trial's job sheet still works: it finds the final work
        answer = self.Station.with_user(self.ceramic_tech).scan(job.name, self.opaque.id)
        # a lead's scan accepts it and asks who is doing it
        self.assertIn(answer['action'], ('accepted', 'needs_person'))
        self.assertTrue(opaque.accepted_at, "the final work's step at Opaque is taken")

    def test_changes_need_words(self):
        order, job = self._order()
        trial, _result = self._send(job)
        self._do(job, self.designing, self.casting, self.polishing, self.packing)
        final = trial.trial_final_job_id
        with self.assertRaises(UserError):
            trial._lab_trial_decide('changes', self._step(final, self.polishing))
        trial._lab_trial_decide('redo', self._step(final, self.casting), feedback='Open margin')
        self.assertEqual(self._states(final)['Designing'], 'cancel')
        self.assertNotIn(self._states(final)['Casting'], ('cancel', 'done'))

    def test_a_second_trial_from_the_final_work(self):
        order, job = self._order()
        trial, _result = self._send(job)
        self._do(job, self.designing, self.casting, self.polishing, self.packing)
        final = trial.trial_final_job_id
        trial._lab_trial_decide('approved', self._step(final, self.opaque))
        second, _result = self._send(final, self.opaque, self.bisque, self.ceramic_tech)
        self.assertEqual((second.trial_seq, second.trial_of_id), (2, order))
        self.assertEqual(second.trial_job_id, final)
        self.assertEqual(order.trial_count, 2)
        journey = order.trial_journey
        self.assertEqual([s['type'] for s in journey['steps']], ['Metal Trial', 'Bisque Trial'])
        self.assertTrue(journey['final_waiting'])
        with self.assertRaises(UserError, msg="a trial job is not sent for a trial"):
            self._send(final, self.opaque, self.bisque, self.ceramic_tech)

    # ------------------------------------------------------------------ the board's calls
    def test_the_board_calls_reach_the_bench_over_rpc(self):
        """The board calls these by RPC: a model method without @api.model there
        takes its first argument for record ids, and the station was lost - every
        board fell back to "choose your station"."""
        order, job = self._order()
        Station = self.Station.with_user(self.metal_tech)
        board = call_kw(Station, 'get_station', [self.polishing.id, False, False, '', 'oldest'], {})
        self.assertEqual(board['workcenter']['id'], self.polishing.id)
        self.assertEqual([t['name'] for t in board['trial_types']], ['Metal Trial'])
        self._do(job, self.designing, self.casting)
        answer = call_kw(Station, 'scan', [job.name, self.polishing.id, False, True, False], {})
        self.assertIn(answer['action'], ('accepted', 'needs_person'))
        for method in ('trial_preview', 'send_trial', 'trial_card', 'decide_trial', 'undo_trial',
                       'trials_here'):
            self.assertTrue(getattr(getattr(type(Station), method), '_api_model', False), method)

    # ------------------------------------------------------------------ undo
    def test_a_mistaken_trial_is_undone(self):
        order, job = self._order()
        self._do(job, self.designing)
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        self.Station.with_user(self.metal_tech).undo_trial(trial.id, self.polishing.id)
        self.assertEqual(job.sale_id, order)
        self.assertEqual(order.mrp_production_ids.filtered(lambda m: m.state != 'cancel'), job)
        self.assertEqual((final.state, trial.state, trial.trial_state), ('cancel', 'cancel', 'cancelled'))
        states = self._states(job)
        self.assertNotIn(states['Opaque'], ('cancel', 'done'), "the route comes back")
        piece = job.move_finished_ids.filtered(lambda m: m.product_id == self.product and m.state != 'cancel')
        self.assertEqual(piece.move_dest_ids.picking_id.sale_id, order)

    def test_the_floor_is_not_slowed_by_trials(self):
        """Every step that changes state asks which trial its job belongs to: that
        look-up reads an index, never the whole of sale_order."""
        Order = self.env['sale.order']
        for name in ('trial_job_id', 'trial_final_job_id', 'trial_of_id'):
            self.assertTrue(Order._fields[name].index, name)
        self.env.cr.execute(
            "SELECT count(*) FROM pg_indexes WHERE tablename = 'sale_order' "
            "AND indexdef LIKE '%(trial_job_id)%'")
        self.assertTrue(self.env.cr.fetchone()[0], "the index exists in the database")

    def test_a_trial_stays_a_trial(self):
        order, job = self._order()
        trial, _result = self._send(job)
        with self.assertRaises(UserError):
            trial.write({'is_trial': False})
        self.assertTrue(trial._lab_kind_change_refusal())
