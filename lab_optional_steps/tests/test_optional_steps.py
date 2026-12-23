# -*- coding: utf-8 -*-
"""Optional steps: the bench before says which the job needs (client, 2026-12-19:
"Printing, Model Creation and Milling are optional ... provide a proper solution
that it never miss a operation")."""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOptionalSteps(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lead = cls.env['res.users'].create({
            'name': 'Optional Lead', 'login': 'opt_lead',
            'group_ids': [(4, cls.env.ref('mrp.group_mrp_user').id)],
        })
        Bench = cls.env['mrp.workcenter']

        def bench(name, optional=False):
            return Bench.create({'name': 'OPT %s' % name, 'optional_step': optional,
                                 'users': [(6, 0, cls.lead.ids)],
                                 'head_user_ids': [(6, 0, cls.lead.ids)],
                                 'scan_confirm': False})

        cls.designing = bench('Designing')
        cls.milling = bench('Milling', True)
        cls.creation = bench('Model Creation', True)
        cls.printing = bench('Printing', True)
        cls.prep = bench('Model Preparation')
        cls.product = cls.env['product.product'].create({'name': 'OPT crown', 'is_storable': True})
        cls.component = cls.env['product.product'].create({'name': 'OPT block', 'is_storable': True})
        cls.bom = cls._bom([cls.designing, cls.milling, cls.creation, cls.printing, cls.prep])

    @classmethod
    def _bom(cls, benches):
        return cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.product.product_tmpl_id.id,
            'product_qty': 1.0,
            'bom_line_ids': [(0, 0, {'product_id': cls.component.id, 'product_qty': 1.0})],
            'operation_ids': [(0, 0, {'name': b.name, 'workcenter_id': b.id, 'sequence': 10 * i})
                              for i, b in enumerate(benches, start=1)],
        })

    def setUp(self):
        super().setUp()
        self.Station = self.env['lab.station'].with_user(self.lead)

    def _job(self, bom=None):
        mo = self.env['mrp.production'].create({
            'product_id': self.product.id, 'bom_id': (bom or self.bom).id, 'product_qty': 1.0})
        mo.action_confirm()
        return mo

    def _steps(self, mo):
        mo.invalidate_recordset()
        return mo.workorder_ids.sorted(lambda w: (w.sequence, w.id))

    def _on_bench(self, step):
        step.write({'accepted_by_id': self.lead.id, 'accepted_at': fields.Datetime.now(),
                    'bench_user_id': self.lead.id})
        step.button_start(raise_on_invalid_state=False)
        return step

    def _step(self, mo, bench):
        return self._steps(mo).filtered(lambda w: w.workcenter_id == bench)

    # ------------------------------------------------------------ the question
    def test_handing_on_after_designing_asks_which_steps(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        answer = self.Station.handover(design.id)
        self.assertEqual(answer.get('action'), 'needs_optional')
        self.assertEqual([s['name'] for s in answer['steps']],
                         ['OPT Milling', 'OPT Model Creation', 'OPT Printing'])
        self.assertTrue(all(s['needed'] for s in answer['steps']), "every step starts needed")
        self.assertEqual(answer['then'], 'OPT Model Preparation')
        self.assertTrue(answer.get('board'), "the board comes with the question")
        self.assertNotEqual(design.state, 'done', "nothing moves before the answer")

    def test_keeping_them_all_hands_on_to_the_first(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        ids = [s['id'] for s in self.Station.handover(design.id)['steps']]
        answer = self.Station.choose_optional_and_handover(design.id, ids)
        self.assertEqual(answer['action'], 'handed')
        self.assertIn('OPT Milling', answer['message'])
        steps = self._steps(mo)
        self.assertEqual(steps.mapped('state'), ['done', 'ready', 'blocked', 'blocked', 'blocked'])
        self.assertFalse(steps.filtered('lab_skipped'))

    def test_a_step_left_out_is_skipped_and_the_chain_goes_round_it(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        milling, creation, printing = (self._step(mo, b) for b in (self.milling, self.creation, self.printing))
        answer = self.Station.choose_optional_and_handover(design.id, [milling.id, printing.id])
        self.assertIn('skipped OPT Model Creation', answer['message'])
        self.assertEqual((creation.state, creation.lab_skipped, creation.lab_skipped_by_id),
                         ('cancel', True, self.lead))
        self.assertEqual(milling.state, 'ready')
        self.assertEqual(printing.blocked_by_workorder_ids, milling,
                         "Printing waits for Milling, not for the skipped step")
        self.assertEqual(printing.state, 'blocked',
                         "a step after a skipped one must not be ready while Milling is open")
        self.assertIn('Skipped: OPT Model Creation', ' '.join(mo.message_ids.mapped('body')))

    def test_the_next_optional_step_asks_again(self):
        """(client: "and after these operation also")"""
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        milling, creation, printing = (self._step(mo, b) for b in (self.milling, self.creation, self.printing))
        self.Station.choose_optional_and_handover(design.id, [milling.id, printing.id])
        self._on_bench(milling)
        again = self.Station.handover(milling.id)
        self.assertEqual(again.get('action'), 'needs_optional')
        self.assertEqual([(s['name'], s['needed']) for s in again['steps']],
                         [('OPT Model Creation', False), ('OPT Printing', True)],
                         "what was chosen before is what is ticked now")
        # Change of mind: Model Creation after all, no Printing.
        self.Station.choose_optional_and_handover(milling.id, [creation.id])
        self.assertEqual((creation.state, creation.lab_skipped), ('ready', False))
        self.assertEqual((printing.state, printing.lab_skipped), ('cancel', True))
        prep = self._step(mo, self.prep)
        self.assertEqual(prep.blocked_by_workorder_ids, creation)
        self.assertEqual(prep.state, 'blocked')

    def test_none_needed_goes_straight_on(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        answer = self.Station.choose_optional_and_handover(design.id, [])
        self.assertIn('OPT Model Preparation', answer['message'])
        steps = self._steps(mo)
        self.assertEqual(steps.mapped('state'), ['done', 'cancel', 'cancel', 'cancel', 'ready'])
        self.assertEqual(len(steps.filtered('lab_skipped')), 3)

    def test_a_skip_survives_core_linking_the_job_again(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        milling, printing = self._step(mo, self.milling), self._step(mo, self.printing)
        self.Station.choose_optional_and_handover(design.id, [milling.id, printing.id])
        mo.workorder_ids._action_confirm()      # what core does whenever a step is added
        self.assertEqual(printing.blocked_by_workorder_ids, milling)
        self.assertEqual(printing.state, 'blocked')

    # ------------------------------------------------------------ never missed
    def test_a_hand_on_from_anywhere_else_keeps_every_step(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        design.with_user(self.lead).action_station_handover()
        steps = self._steps(mo)
        self.assertEqual(steps.mapped('state'), ['done', 'ready', 'blocked', 'blocked', 'blocked'])
        self.assertFalse(steps.filtered('lab_skipped'))

    def test_the_last_optional_step_does_not_ask(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        self.Station.choose_optional_and_handover(design.id, [self._step(mo, self.printing).id])
        printing = self._on_bench(self._step(mo, self.printing))
        answer = self.Station.handover(printing.id)
        self.assertNotEqual(answer.get('action'), 'needs_optional')
        self.assertEqual(printing.state, 'done')
        self.assertEqual(self._step(mo, self.prep).state, 'ready')

    def test_only_the_optional_steps_right_after_are_asked(self):
        bom = self._bom([self.designing, self.milling, self.prep, self.printing])
        mo = self._job(bom)
        design = self._on_bench(self._step(mo, self.designing))
        answer = self.Station.handover(design.id)
        self.assertEqual([s['name'] for s in answer['steps']], ['OPT Milling'])
        self.assertEqual(answer['then'], 'OPT Model Preparation')

    def test_a_scan_asks_and_so_does_a_confirming_bench(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        answer = self.Station.scan(mo.name, self.designing.id)
        self.assertEqual(answer.get('action'), 'needs_optional')
        self.assertNotEqual(design.state, 'done')
        self.designing.scan_confirm = True
        answer = self.Station.scan(mo.name, self.designing.id)
        self.assertEqual(answer.get('action'), 'needs_optional',
                         "the question is the confirmation: not asked twice")

    def test_who_did_it_first_then_the_steps(self):
        mo = self._job()
        design = self._step(mo, self.designing)
        design.write({'accepted_by_id': self.lead.id, 'accepted_at': fields.Datetime.now()})
        first = self.Station.handover(design.id)
        self.assertEqual(first.get('action'), 'needs_person')
        second = self.Station.assign_and_handover(design.id, self.lead.id)
        self.assertEqual(second.get('action'), 'needs_optional')
        self.assertEqual(design.bench_user_id, self.lead)
        self.assertNotEqual(design.state, 'done')

    # ------------------------------------------------------------ bringing back
    def test_the_office_brings_a_skipped_step_back(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        milling, creation, printing = (self._step(mo, b) for b in (self.milling, self.creation, self.printing))
        self.Station.choose_optional_and_handover(design.id, [milling.id, printing.id])
        creation.action_lab_bring_back()
        self.assertEqual((creation.state, creation.lab_skipped), ('blocked', False))
        self.assertEqual(creation.blocked_by_workorder_ids, milling)
        self.assertEqual(printing.blocked_by_workorder_ids, creation)
        self.assertEqual(milling.state, 'ready')

    def test_a_step_the_job_has_gone_past_cannot_come_back(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        creation, printing = self._step(mo, self.creation), self._step(mo, self.printing)
        self.Station.choose_optional_and_handover(design.id, [printing.id])
        self._on_bench(printing)
        with self.assertRaises(UserError):
            creation.action_lab_bring_back()

    def test_starting_again_offers_every_step_again(self):
        mo = self._job()
        design = self._on_bench(self._step(mo, self.designing))
        self.Station.choose_optional_and_handover(design.id, [])
        reason = self.env['lab.redo.reason'].create({'name': 'OPT remake'})
        mo.lab_redo(reason)
        steps = self._steps(mo)
        self.assertFalse(steps.filtered('lab_skipped'))
        self.assertEqual(steps[0].state, 'ready')
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier, later.name)
            self.assertEqual(later.state, 'blocked', later.name)

    # ------------------------------------------------ steps added on the floor
    def test_steps_added_to_a_job_on_the_floor_are_asked_about(self):
        """(client, 2026-12-23: all three wherever a job is designed) A zirconia job
        designed already and waiting at Milling gets Model Creation and Printing
        behind Milling - and Milling's hand-on asks about them."""
        from ..models.mrp_workorder import OptionalStepsQuestion
        ref = lambda x: self.env.ref('lab_masters.%s' % x)      # noqa: E731
        scanning, designing, milling, sintering = (
            ref(x) for x in ('wc_scanning', 'wc_designing', 'wc_milling', 'wc_sintering'))
        creation, printing = ref('wc_model_creation'), ref('wc_resin_printing')
        (milling | creation | printing).write({'optional_step': True})
        mo = self._job(self._bom([scanning, designing, milling, sintering]))
        self._step(mo, designing).write({'state': 'done'})
        Loader = self.env['lab.masters.loader']
        Loader._floor_add_optional_steps()
        self.assertFalse(Loader.add_open_optional_steps(productions=mo))
        self.assertEqual(self._steps(mo).mapped('workcenter_id.id'),
                         [scanning.id, designing.id, milling.id, creation.id, printing.id, sintering.id])
        mill = self._on_bench(self._step(mo, milling))
        self.assertEqual(mill._lab_optional_after().mapped('workcenter_id.id'), [creation.id, printing.id])
        with self.assertRaises(OptionalStepsQuestion):
            mill.with_context(lab_ask_optional=True).action_station_handover()
        # no model wanted: straight to the furnace, which waits for Milling alone
        keep, skip = mill._lab_choose_optional([])
        self.assertFalse(keep)
        self.assertEqual(skip.mapped('workcenter_id.id'), [creation.id, printing.id])
        furnace = self._step(mo, sintering)
        self.assertEqual(furnace.blocked_by_workorder_ids, mill)
        self.assertEqual(furnace.state, 'blocked')
        # and a job that said no is not given the steps a second time
        self.assertFalse(Loader.add_open_optional_steps(productions=mo))
        self.assertEqual(len(self._steps(mo)), 6)
