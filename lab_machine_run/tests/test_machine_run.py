# -*- coding: utf-8 -*-
"""Runs: many jobs on one machine (client, 2026-12-16: "Sintering and Printing process
in work stations are entirely different from others. They print multiple works
together... link the scan module and print order to this work station process")."""
from odoo.exceptions import UserError
from odoo.service.model import call_kw
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMachineRun(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ref = cls.env.ref
        groups = [(6, 0, [ref('base.group_user').id, ref('mrp.group_mrp_user').id,
                          ref('lab_workcenter_scan.group_workcenter_bound').id])]

        def user(name):
            return cls.env['res.users'].create({'name': name, 'login': name.lower().replace(' ', '_'),
                                                'group_ids': groups})

        cls.lead = user('Run Lead')
        cls.tech = user('Run Tech')
        people = cls.lead | cls.tech
        Bench = cls.env['mrp.workcenter']

        def bench(name, mode):
            return Bench.create({'name': name, 'scan_confirm': False, 'run_mode': mode,
                                 'users': [(6, 0, people.ids)], 'head_user_ids': [(6, 0, cls.lead.ids)]})

        cls.printing = bench('MR Printing', 'printer')
        cls.sintering = bench('MR Sintering', 'machine')
        cls.sintering.run_machine_kind = 'sinter_zr'
        cls.metal_sintering = bench('MR Metal Sintering', 'machine')
        cls.metal_sintering.run_machine_kind = 'sinter_metal'
        cls.finishing = bench('MR Finishing', 'none')
        cls.printer = cls.env['lab.scan.printer'].create({'name': 'MR Printer One'})
        cls.product = cls.env['product.product'].create({'name': 'MR Crown', 'type': 'consu'})
        cls.bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.product.product_tmpl_id.id, 'product_qty': 1.0,
            'operation_ids': [
                (0, 0, {'name': 'Printing', 'workcenter_id': cls.printing.id, 'sequence': 10}),
                (0, 0, {'name': 'Sintering', 'workcenter_id': cls.sintering.id, 'sequence': 20}),
                (0, 0, {'name': 'Finishing', 'workcenter_id': cls.finishing.id, 'sequence': 30}),
            ]})
        cls.Station = cls.env['lab.station']

    def _jobs(self, n=3):
        jobs = self.env['mrp.production'].create([
            {'product_id': self.product.id, 'bom_id': self.bom.id, 'product_qty': 1.0} for _i in range(n)])
        jobs.action_confirm()
        return jobs

    def _steps(self, jobs, bench):
        return jobs.workorder_ids.filtered(lambda w: w.workcenter_id == bench)

    def _start(self, jobs, user=None, team=None, bench=None, key=None):
        bench = bench or self.printing
        steps = self._steps(jobs, bench)
        result = self.Station.with_user(user or self.lead).run_start(
            key or 'p%s' % self.printer.id, steps.ids, team or self.tech.ids, 90, 'Tray 2', bench.id)
        return self.env['lab.machine.run'].browse(result['run_id']), steps, result

    # ------------------------------------------------------------------ start
    def test_a_run_takes_its_jobs_on_together(self):
        jobs = self._jobs(3)
        run, steps, result = self._start(jobs)
        self.assertEqual((run.state, run.job_count, run.printer_id), ('running', 3, self.printer))
        self.assertTrue(run.name.startswith('BPO/'))
        self.assertTrue(all(steps.mapped('accepted_at')), "one start takes every job on")
        self.assertEqual(steps.mapped('bench_user_id'), self.tech, "under the name of who runs it")
        self.assertTrue(run.expected_end)
        self.assertIn('3 job', result['message'])
        # the Scans app's printer knows: no plate goes on it meanwhile
        self.printer.invalidate_recordset()
        self.assertTrue(self.printer.is_busy)
        with self.assertRaises(UserError):
            self.printer._ensure_free()
        # and no second run
        with self.assertRaises(UserError):
            self._start(self._jobs(1))
        board = self.Station.with_user(self.tech).get_station(self.printing.id)
        tile = next(t for t in board['machines'] if t['key'] == 'p%s' % self.printer.id)
        self.assertEqual((tile['busy'], tile['run']['jobs']), ('run', 3))
        card = next(c for c in board['working'] if c['production'] == jobs[0].name)
        self.assertEqual(card['run']['name'], run.name)

    def test_a_technician_runs_it_under_their_own_name(self):
        jobs = self._jobs(2)
        run, steps, _result = self._start(jobs, user=self.tech, team=self.lead.ids)
        self.assertEqual(steps.mapped('bench_user_id'), self.tech, "a technician names nobody else")

    def test_the_free_machine_offers_the_jobs_at_the_bench(self):
        jobs = self._jobs(2)
        opened = self.Station.with_user(self.tech).run_open('p%s' % self.printer.id, self.printing.id)
        names = [j['production'] for j in opened['candidates']]
        self.assertTrue(set(jobs.mapped('name')) <= set(names))
        found = self.Station.with_user(self.tech).run_find(jobs[0].name, self.printing.id)
        self.assertEqual(found['id'], self._steps(jobs[0], self.printing).id)

    # ------------------------------------------------------------------ take off
    def test_taking_off_hands_on_and_a_failed_piece_goes_back(self):
        jobs = self._jobs(3)
        run, steps, _result = self._start(jobs)
        bad = steps[0]
        result = self.Station.with_user(self.tech).run_finish(
            run.id, {str(bad.id): 'Came off the plate'}, self.printing.id)
        self.assertEqual((result['good'], result['bad']), (2, 1))
        self.assertEqual(run.state, 'done')
        self.assertTrue(all((steps - bad).mapped('handed_over_at')), "the good ones are handed on")
        self.assertFalse(bad.accepted_at, "the failed one waits at the bench again")
        line = run.line_ids.filtered(lambda l: l.workorder_id == bad)
        self.assertEqual((line.result, line.failure_note), ('failed', 'Came off the plate'))
        self.printer.invalidate_recordset()
        self.assertFalse(self.printer.is_busy)
        opened = self.Station.with_user(self.tech).run_open('p%s' % self.printer.id, self.printing.id)
        again = next(j for j in opened['candidates'] if j['id'] == bad.id)
        self.assertEqual(again['again'], 1, "and says it is going on a second time")

    def test_a_cancelled_run_puts_every_job_back(self):
        jobs = self._jobs(2)
        run, steps, _result = self._start(jobs)
        self.Station.with_user(self.lead).run_cancel(run.id, self.printing.id)
        self.assertEqual(run.state, 'cancel')
        self.assertFalse(any(steps.mapped('accepted_at')))

    def test_jobs_handed_on_one_by_one_end_the_run(self):
        jobs = self._jobs(2)
        run, steps, _result = self._start(jobs)
        steps[0].with_user(self.tech).action_station_handover()
        self.assertEqual(run.state, 'running')
        steps[1].with_user(self.tech).action_station_handover()
        self.assertEqual((run.state, run.line_ids.mapped('result')), ('done', ['ok', 'ok']))

    # ------------------------------------------------------------------ closed away from the machine
    def test_a_job_finished_from_its_order_frees_the_machine(self):
        """(client, 2027-01-01: "Why the machine 01 is is in grey color. unble to make
        it free") - its job had been closed as billed; the run went on holding the
        printer."""
        jobs = self._jobs(2)
        run, steps, _result = self._start(jobs)
        steps[0].button_finish()
        line = run.line_ids.filtered(lambda l: l.workorder_id == steps[0])
        self.assertEqual((line.result, run.state), ('ok', 'running'), "one is off, one still on")
        steps[1].button_finish()
        self.assertEqual((run.state, run.line_ids.mapped('result')), ('done', ['ok', 'ok']))
        self.assertTrue(run.finished_at)
        opened = self.Station.with_user(self.tech).run_open('p%s' % self.printer.id, self.printing.id)
        self.assertFalse(opened['machine']['run'], "the printer is free to load again")

    def test_a_cancelled_job_leaves_its_run(self):
        jobs = self._jobs(2)
        run, steps, _result = self._start(jobs)
        jobs[0].action_cancel()
        self.assertEqual((run.state, run.line_ids.workorder_id), ('running', steps[1]))
        jobs[1].action_cancel()
        self.assertEqual(run.state, 'cancel', "nothing was made on it")
        self.assertFalse(run.line_ids)

    def test_a_run_with_nothing_left_on_it_ends_when_its_machine_is_opened(self):
        """Whatever road closed the job - even one that never told the run."""
        jobs = self._jobs(1)
        run, steps, _result = self._start(jobs)
        self.env.cr.execute("UPDATE mrp_workorder SET state = 'done' WHERE id = %s", [steps.id])
        steps.invalidate_recordset(['state'])
        self.assertEqual(run.state, 'running', "the run was not told")
        opened = self.Station.with_user(self.tech).run_open('p%s' % self.printer.id, self.printing.id)
        self.assertFalse(opened['machine']['run'])
        self.assertEqual((run.state, run.line_ids.result), ('done', 'ok'))

    def test_a_new_run_starts_on_a_machine_whose_jobs_were_closed(self):
        old = self._jobs(1)
        run, steps, _result = self._start(old)
        self.env.cr.execute("UPDATE mrp_workorder SET state = 'done' WHERE id = %s", [steps.id])
        steps.invalidate_recordset(['state'])
        new_run, _steps, _result = self._start(self._jobs(2))
        self.assertEqual((run.state, new_run.state), ('done', 'running'))

    def test_a_run_with_a_job_still_in_work_keeps_its_machine(self):
        jobs = self._jobs(2)
        run, steps, _result = self._start(jobs)
        steps[0].button_finish()
        self.Station.with_user(self.tech).run_open('p%s' % self.printer.id, self.printing.id)
        self.assertEqual(run.state, 'running')
        with self.assertRaises(UserError):
            self._start(self._jobs(1))

    # ------------------------------------------------------------------ the bench that shares the printers
    def test_someone_posted_to_both_benches_takes_the_run_off_from_either_board(self):
        """(client, 2027-01-01, a run started at the other bench: the dialog had
        only Close) - the printers are shared and the same people work both benches."""
        twin = self.env['mrp.workcenter'].create({
            'name': 'MR Models', 'scan_confirm': False, 'run_mode': 'printer',
            'users': [(6, 0, self.tech.ids)]})
        outsider = self.env['res.users'].create({
            'name': 'Run Outsider', 'login': 'run_outsider', 'group_ids': self.tech.group_ids.ids})
        twin.users = [(4, outsider.id)]
        jobs = self._jobs(2)
        run, steps, _result = self._start(jobs)
        key = 'p%s' % self.printer.id
        seen = self.Station.with_user(self.tech).run_open(key, twin.id)['machine']['run']
        self.assertEqual((seen['here'], seen['can'], seen['bench']), (False, True, 'MR Printing'))
        other = self.Station.with_user(outsider).run_open(key, twin.id)['machine']['run']
        self.assertEqual((other['here'], other['can']), (False, False))
        with self.assertRaises(UserError):
            self.Station.with_user(outsider).run_finish(run.id, {}, twin.id)
        self.assertEqual(run.state, 'running')
        result = self.Station.with_user(self.tech).run_finish(run.id, {}, twin.id)
        self.assertEqual((result['good'], run.state), (2, 'done'))
        self.assertEqual(result['board']['workcenter']['id'], twin.id, "and stays on the board it was on")
        self.assertTrue(all(steps.mapped('handed_over_at')))

    # ------------------------------------------------------------------ sintering
    def test_a_furnace_added_from_the_board_runs_the_sintering(self):
        with self.assertRaises(UserError, msg="the lead adds machines"):
            self.Station.with_user(self.tech).machine_add(self.sintering.id, 'Furnace A')
        # (client, 2026-12-16: "two types of sintering machines: metal and zirconium")
        # each bench's machines are its own kind, with nothing to choose
        added = self.Station.with_user(self.lead).machine_add(self.sintering.id, 'Furnace A', None, 40, 480)
        machine = self.env['lab.machine'].browse(int(added['key'][1:]))
        self.assertEqual((machine.kind, machine.code[:3]), ('sinter_zr', 'ZS-'))
        metal = self.Station.with_user(self.lead).machine_add(self.metal_sintering.id, 'Metal Furnace A')
        metal = self.env['lab.machine'].browse(int(metal['key'][1:]))
        self.assertEqual((metal.kind, metal.code[:3]), ('sinter_metal', 'MS-'))
        other = self.Station.with_user(self.tech).get_station(self.metal_sintering.id)
        self.assertEqual([t['code'] for t in other['machines']], [metal.code], "each bench sees its own")
        self.assertEqual(other['run_machine_kind'], 'sinter_metal')
        self.assertEqual((machine.capacity, machine.cycle_minutes), (40, 480))
        jobs = self._jobs(2)
        # past printing first
        for step in self._steps(jobs, self.printing).sudo():
            step.button_start()
            step.button_finish()
        run, steps, _result = self._start(jobs, bench=self.sintering, key=added['key'])
        self.assertTrue(run.name.startswith('RUN/'))
        self.assertEqual(run._kind_label(), 'Sintering order')
        board = self.Station.with_user(self.tech).get_station(self.sintering.id)
        self.assertEqual([t['code'] for t in board['machines']], [machine.code])
        result = self.Station.with_user(self.tech).run_finish(run.id, {}, self.sintering.id)
        self.assertEqual((result['good'], result['bad']), (2, 0))

    # ------------------------------------------------------------------ the board's calls
    def test_the_board_calls_reach_the_bench_over_rpc(self):
        Station = self.Station.with_user(self.tech)
        board = call_kw(Station, 'get_station', [self.printing.id, False, False, '', 'oldest'], {})
        self.assertEqual((board['workcenter']['id'], board['run_mode']), (self.printing.id, 'printer'))
        answer = call_kw(Station, 'scan', [self.printer.code, self.printing.id, False, False, False], {})
        self.assertEqual((answer['action'], answer['machine_key']), ('machine', 'p%s' % self.printer.id))
        for method in ('run_open', 'run_find', 'run_start', 'run_finish', 'run_cancel', 'machine_add',
                       'get_station', 'scan', '_card'):
            self.assertTrue(getattr(getattr(type(Station), method), '_api_model', False), method)
        plain = call_kw(self.Station.with_user(self.tech), 'get_station',
                        [self.finishing.id, False, False, '', 'oldest'], {})
        self.assertEqual((plain['run_mode'], plain['machines']), ('none', []))


@tagged('post_install', '-at_install')
class TestModelCreationRuns(TransactionCase):

    def test_model_creation_runs_on_the_3d_printers(self):
        """(client, 2026-12-18: "Model creation (machines print needed in this stage)
        ... This stage is also similar to printing stage")"""
        bench = self.env.ref('lab_masters.wc_model_creation')
        self.assertEqual(bench.run_mode, 'printer')
        printers, machines = self.env['lab.station']._run_machines(bench)
        self.assertEqual(printers, self.env['lab.scan.printer'].search([('state', '=', 'ready')]))
        self.assertFalse(machines)
