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
        # the order's number finds only work that waits: the scan asks, and writes nothing
        answer = self.Station.with_user(self.cad_tech).scan(order.name, self.designing.id)
        self.assertEqual((answer['action'], answer['trial_id']), ('trial', trial.id))
        self.assertEqual((final.lab_trial_wait_id, final.lab_pending), (trial, True))
        self.assertFalse(trial.trial_verdict)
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
    def test_the_real_work_scanned_asks_for_the_doctors_word(self):
        """The trial went out with its last steps never scanned, and the case came
        back to Ceramic. Whatever the bench scans - the order's number, the final
        work's, or the old job sheet, which carries the trial job's number - it is
        asked what the doctor said, answers in one tap, and the scan goes on.
        (client, 2027-01-01)"""
        order, job = self._order()
        self._do(job, self.designing, self.casting)
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        self.assertEqual(trial.trial_state, 'making', "Polishing and Packing were never scanned")
        Ceramic = self.Station.with_user(self.ceramic_tech)
        for code in (order.name, final.name, job.name):
            answer = Ceramic.scan(code, self.opaque.id)
            self.assertEqual((answer['action'], answer['trial_id'], answer['code']),
                             ('trial', trial.id, code))
        card = answer['card']
        self.assertFalse(card['refusal'], "a trial still being made is no reason to refuse")
        opaque = self._step(final, self.opaque)
        self.assertEqual(card['defaults']['approved'], opaque.id, "after the step it went out after")
        self.assertEqual(card['defaults']['changes'], self._step(final, self.polishing).id)
        self.assertEqual(card['defaults']['redo'], self._step(final, self.casting).id)
        self.assertFalse(trial.trial_verdict, "asking writes nothing")
        self.assertFalse(opaque.accepted_at)
        # one tap, as the board sends it: the verdict and nothing else
        result = call_kw(Ceramic, 'decide_trial',
                         [trial.id, 'approved', False, [], False, 'back', False, self.opaque.id, False], {})
        self.assertEqual((trial.trial_state, trial.trial_verdict), ('decided', 'approved'))
        self.assertEqual(trial.trial_resume_step, 'Opaque')
        self.assertIn('Opaque', result['message'])
        self.assertTrue(result['rescan'], "it goes on from this bench: the same scan is sent again")
        self.assertEqual(trial.trial_decided_by_id, self.ceramic_tech)
        states = self._states(final)
        self.assertEqual([states[n] for n in ('Designing', 'Casting', 'Polishing')], ['cancel'] * 3)
        self.assertNotIn(states['Opaque'], ('cancel', 'done'))
        self.assertFalse(final.lab_trial_wait_id or final.lab_pending)
        # the same scan again - the sheet in hand still carries the trial job's number
        answer = Ceramic.scan(job.name, self.opaque.id)
        self.assertIn(answer['action'], ('accepted', 'needs_person'))
        self.assertTrue(opaque.accepted_at, "the final work's step at Opaque is taken")
        board = Ceramic.get_station(self.opaque.id)
        cards = [c for group in board.values() if isinstance(group, list)
                 for c in group if isinstance(c, dict) and c.get('production') == final.name]
        self.assertTrue(cards and cards[0]['trial_after'], "and it says what the doctor said")

    def test_approved_work_goes_on_from_the_bench_that_has_it(self):
        """The first bench to scan the real work may be well past the step the
        trial went out after: nobody scanned the steps between. Approved, it goes
        on from the bench that has it, and no earlier bench is left waiting for
        work that has already passed."""
        order, job = self._order()
        self._do(job, self.designing)
        trial, _result = self._send(job, bench=self.casting)
        final = trial.trial_final_job_id
        Ceramic = self.Station.with_user(self.ceramic_tech)
        answer = Ceramic.scan(order.name, self.finishing.id)
        self.assertEqual(answer['action'], 'trial')
        defaults = answer['card']['defaults']
        self.assertEqual(defaults['approved'], self._step(final, self.finishing).id)
        self.assertEqual(defaults['changes'], self._step(final, self.casting).id)
        # asked anywhere else, it is the step after the one the trial went out after
        self.assertEqual(trial._lab_trial_card()['defaults']['approved'],
                         self._step(final, self.polishing).id)
        result = Ceramic.decide_trial(trial.id, 'approved', workcenter_id=self.finishing.id)
        self.assertTrue(result['rescan'])
        self.assertEqual(trial.trial_resume_step, 'Finishing')
        states = self._states(final)
        self.assertEqual([states[n] for n in ('Designing', 'Casting', 'Polishing', 'Opaque')],
                         ['cancel'] * 4)
        self.assertNotIn(states['Finishing'], ('cancel', 'done'))
        answer = Ceramic.scan(order.name, self.finishing.id)
        self.assertIn(answer['action'], ('accepted', 'needs_person'))
        self.assertTrue(self._step(final, self.finishing).accepted_at)

    def test_work_sent_back_is_not_taken_by_the_bench_that_asked(self):
        order, job = self._order()
        self._do(job, self.designing, self.casting)
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        result = self.Station.with_user(self.ceramic_tech).decide_trial(
            trial.id, 'changes', workcenter_id=self.opaque.id)
        self.assertEqual(trial.trial_resume_step, 'Polishing')
        self.assertFalse(result['rescan'], "it goes back to Polishing: not this bench's to take")
        self.assertIn('Polishing', result['message'])
        self.assertFalse(self._step(final, self.opaque).accepted_at)

    def test_the_trial_sheet_still_makes_the_trial_where_it_has_a_step(self):
        order, job = self._order()
        self._do(job, self.designing, self.casting)
        trial, _result = self._send(job)
        answer = self.Station.with_user(self.metal_tech).scan(job.name, self.polishing.id)
        self.assertIn(answer['action'], ('accepted', 'needs_person'))
        self.assertTrue(self._step(job, self.polishing).accepted_at, "the trial's own step")
        self.assertFalse(trial.trial_verdict)

    def _with_material(self):
        wax = self.env['product.product'].create(
            {'name': 'TT Wax', 'type': 'consu', 'is_storable': False})
        bom = self.env['mrp.bom'].search(
            [('product_tmpl_id', '=', self.product.product_tmpl_id.id)], limit=1)
        bom.write({'bom_line_ids': [(0, 0, {'product_id': wax.id, 'product_qty': 2.0})]})
        return wax

    def test_the_word_closes_the_trial(self):
        """Nothing of a decided trial is left to make, to deliver or to bill - and
        closing its job takes no material: the case's own job takes it, once."""
        wax = self._with_material()
        order, job = self._order()
        self._do(job, self.designing, self.casting)
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        note = self.env['lab.delivery'].create(
            {'sale_order_id': trial.id, 'scheduled_date': '2027-01-02 10:00:00'})
        self.assertEqual(note.state, 'draft')
        said = []
        self.patch(type(self.env['lab.whatsapp.mixin']), '_whatsapp_send_event',
                   lambda records, event: said.append((records, event)))
        self.Station.with_user(self.ceramic_tech).decide_trial(
            trial.id, 'changes', feedback='Open margin', workcenter_id=self.opaque.id)
        self.assertEqual(trial.trial_resume_step, 'Polishing', "changes: the step it went out after")
        self.assertEqual(trial.trial_feedback, 'Open margin')
        # at once, while the bench waits: no step of the trial is left on any bench,
        # nothing is left to deliver or to bill
        states = self._states(job)
        self.assertEqual((states['Designing'], states['Casting']), ('done', 'done'))
        self.assertEqual((states['Polishing'], states['Packing']), ('cancel', 'cancel'),
                         "steps nobody finished are nobody's work")
        self.assertEqual(note.state, 'cancel')
        self.assertTrue(trial.invoicing_closed)
        self.assertTrue(trial.trial_books_open, "the bookkeeping is the scheduler's, a moment later")
        self.assertNotEqual(job.state, 'done')
        # ... and the scheduler's half: the trial's job is closed as it stands
        self.assertTrue(self.env['sale.order']._cron_lab_trial_close())
        self.assertFalse(trial.trial_books_open)
        self.assertEqual(job.state, 'done')
        taken = job.move_raw_ids.filtered(lambda m: m.product_id == wax and m.state == 'done')
        self.assertFalse(sum(taken.mapped('quantity')), "the close took nothing out of stock")
        own = final.move_raw_ids.filtered(lambda m: m.product_id == wax)
        self.assertTrue(own and all(m.state not in ('done', 'cancel') for m in own),
                        "the case's own job still has its material to take")
        # nothing left to deliver
        notes = self.env['lab.delivery'].search([('sale_order_id', '=', trial.id)])
        self.assertFalse(notes.filtered(lambda d: d.state != 'cancel'), "and none was made by the close")
        out = trial.picking_ids.filtered(
            lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel')
        self.assertTrue(out)
        self.assertEqual(set(out.mapped('state')), {'done'})
        self.assertFalse([records for records, event in said if event == 'dispatch' and records],
                         "the clinic is not told a trial it has tried in has left the lab")
        # nothing to bill, and off the lists of open work
        self.assertEqual(trial.invoice_status, 'invoiced')
        self.assertFalse(trial.invoice_ids)
        # the case itself is untouched by all that
        self.assertFalse(order.invoicing_closed)
        self.assertNotEqual(final.state, 'done')

    def test_a_trial_job_takes_no_material_whoever_closes_it(self):
        """The trial is the case's own piece part-way through; its job closed the
        ordinary way - by the delivery, or by the office - took the whole bill of
        materials, and the case's job took it again."""
        wax = self._with_material()

        def taken(job):
            return sum(job.move_raw_ids.filtered(
                lambda m: m.product_id == wax and m.state == 'done').mapped('quantity'))

        order, job = self._order()
        self._do(job, self.designing, self.casting)
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        self._do(job, self.polishing, self.packing)
        self.assertTrue(job.sudo()._lab_mark_done_quietly(), "closed with no word from the doctor")
        self.assertEqual(job.state, 'done')
        self.assertFalse(taken(job))
        self.assertFalse(trial.trial_verdict)
        # the case's own job takes it, once
        self.assertEqual(final.lab_trial_wait_id, trial)
        trial._lab_trial_decide('approved')
        self._do(final, self.opaque, self.finishing, self.packing)
        self.assertTrue(final.sudo()._lab_mark_done_quietly())
        self.assertEqual(taken(final), 2.0)

    def test_a_trial_in_the_making_never_asks_for_an_invoice(self):
        order, job = self._order()
        trial, _result = self._send(job)
        self.assertEqual(trial.invoice_status, 'no')
        self.assertFalse(trial.order_line.qty_to_invoice)
        self.assertFalse(trial.invoicing_closed, "open until the doctor has spoken")
        self.assertFalse(trial._lab_trial_closes_on_delivery(),
                         "reaching the clinic does not finish a bench's trial")

    def test_words_are_welcome_not_demanded(self):
        order, job = self._order()
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        trial._lab_trial_decide('redo')
        self.assertEqual((trial.trial_verdict, trial.trial_resume_step), ('redo', 'Casting'))
        self.assertFalse(trial.trial_feedback)
        self.assertEqual(self._states(final)['Designing'], 'cancel')
        self.assertNotIn(self._states(final)['Casting'], ('cancel', 'done'))
        with self.assertRaises(UserError, msg="one word per trial"):
            trial._lab_trial_decide('approved')

    def test_the_bench_may_choose_another_step(self):
        order, job = self._order()
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        finishing = self._step(final, self.finishing)
        self.Station.with_user(self.metal_tech).decide_trial(
            trial.id, 'approved', finishing.id, workcenter_id=self.polishing.id)
        self.assertEqual(trial.trial_resume_step, 'Finishing')
        self.assertEqual(self._states(final)['Opaque'], 'cancel')
        with self.assertRaises(UserError, msg="not posted at that bench"):
            self.Station.with_user(self.packer).trial_card(trial.id, self.opaque.id)

    def test_a_trial_of_a_case_already_finished_can_still_be_closed(self):
        """A case finished and billed with its trial never decided: the trial stood
        as being made for good. The word can still be recorded; it only has
        nothing left to send on."""
        order, job = self._order()
        trial, _result = self._send(job)
        final = trial.trial_final_job_id
        final.sudo().action_cancel()
        card = trial._lab_trial_card()
        self.assertFalse(card['refusal'])
        self.assertFalse(card['steps'])
        trial._lab_trial_decide('approved')
        self.assertEqual((trial.trial_state, trial.trial_resume_step), ('decided', False))
        self.assertTrue(trial.invoicing_closed)
        self.env['sale.order']._cron_lab_trial_close()
        self.assertEqual(job.state, 'done')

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
