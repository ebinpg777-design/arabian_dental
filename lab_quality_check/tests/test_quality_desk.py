# -*- coding: utf-8 -*-
"""The Quality Check screen, read off its server half."""
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

CARD_KEYS = {
    'id', 'name', 'order', 'state', 'state_label', 'can_check', 'can_open', 'clinic', 'patient',
    'product', 'category', 'qty', 'uom', 'arch', 'teeth', 'trays', 'shade', 'due', 'due_state',
    'rush', 'flags', 'notes', 'bag', 'steps', 'open_steps', 'at_final', 'quality', 'history'}
ROW_KEYS = {'id', 'name', 'order', 'clinic', 'patient', 'product', 'arch', 'rush', 'quality'}


@tagged('post_install', '-at_install')
class TestQualityDesk(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        group = G('lab_quality_check.group_quality_check')
        make = cls.env['res.users'].with_context(no_reset_password=True).create
        # the checker holds the screen's group and NOTHING of manufacturing
        cls.checker = make({'name': 'QC Checker', 'login': 'qc_checker',
                            'group_ids': [(6, 0, [G('base.group_user').id, group.id])]})
        cls.second = make({'name': 'QC Second', 'login': 'qc_second',
                           'group_ids': [(6, 0, [G('base.group_user').id, group.id])]})
        cls.stranger = make({'name': 'QC Stranger', 'login': 'qc_stranger',
                             'group_ids': [(6, 0, [G('base.group_user').id])]})
        cls.tech = make({'name': 'QC Technician', 'login': 'qc_technician',
                         'group_ids': [(6, 0, [G('base.group_user').id, G('mrp.group_mrp_user').id])]})
        cls.clinic = cls.env['res.partner'].create({'name': 'QC Test Clinic Zz'})
        Bench = cls.env['mrp.workcenter']
        cls.bench_a = Bench.create({'name': 'QC Test Shaping', 'sheet_position': 'section'})
        cls.bench_b = Bench.create({'name': 'QC Test Glazing', 'sheet_position': 'section'})
        cls.bench_check = Bench.create({'name': 'QC Test Final Check', 'sheet_position': 'check'})
        cls.bench_pack = Bench.create({'name': 'QC Test Packing', 'sheet_position': 'packed'})
        cls.product = cls.env['product.product'].create({
            'name': 'QC Test Crown', 'is_storable': True, 'type': 'consu'})
        cls.bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.product.product_tmpl_id.id, 'product_qty': 1,
            'operation_ids': [
                (0, 0, {'name': 'QC Test Shaping', 'workcenter_id': cls.bench_a.id, 'sequence': 10}),
                (0, 0, {'name': 'QC Test Glazing', 'workcenter_id': cls.bench_b.id, 'sequence': 20}),
                (0, 0, {'name': 'QC Test Final Check', 'workcenter_id': cls.bench_check.id, 'sequence': 30}),
                (0, 0, {'name': 'QC Test Packing', 'workcenter_id': cls.bench_pack.id, 'sequence': 40}),
            ]})
        cls.reason = cls.env['lab.quality.reason'].create({'name': 'QC Test Reason'})
        # a step is finished here as the lab finishes it: under a technician's name
        cls.env['ir.config_parameter'].sudo().set_str(
            'lab_quality_check.finish_final_check_step', '1')

    # ------------------------------------------------------------------ helpers
    def desk(self, user=None):
        return self.env['lab.quality.desk'].with_user(user or self.checker)

    def _waiting_ids(self):
        """Every work waiting for the check, not only the first screenful: the
        list is cut short and oldest first, so on a database with real works
        waiting a work made by a test stands past the cut."""
        return [row['id'] for row in self.desk()._waiting(limit=100000)['rows']]

    def _job(self, patient='Qc Patient Zz', **order_vals):
        order = self.env['sale.order'].create(dict({
            'partner_id': self.clinic.id, 'patient': patient,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 1,
                                   'teeth': '14, 13, 46'})],
        }, **order_vals))
        job = self.env['mrp.production'].create({
            'product_id': self.product.id, 'bom_id': self.bom.id, 'product_qty': 1,
            'sale_line_id': order.order_line[:1].id,
        })
        job.action_confirm()
        if not job.sale_id:
            job.sale_id = order
        return order, job

    def _step(self, job, bench):
        return job.workorder_ids.filtered(lambda s: s.workcenter_id == bench)

    def _to_final_check(self, job):
        """Scan the work through every bench before the Final Check."""
        for bench in (self.bench_a, self.bench_b):
            step = self._step(job, bench)
            step.bench_user_id = self.tech
            step.action_station_accept()
            step.action_station_handover()
        self.assertEqual(self._step(job, self.bench_check).state, 'ready')

    def _card(self, job, user=None):
        return self.desk(user).open_jobs([job.id])['jobs'][0]

    # ------------------------------------------------------------------ who may
    def test_only_the_group_opens_the_screen(self):
        _order, job = self._job()
        for call in (lambda d: d.boot(), lambda d: d.find(job.name), lambda d: d.check([job.id]),
                     lambda d: d.reject(job.id, self.reason.id), lambda d: d.undo(job.id),
                     lambda d: d.open_jobs([job.id]), lambda d: d.lists()):
            with self.assertRaises(AccessError):
                call(self.desk(self.stranger))
        self.assertFalse(job.quality_state, "a refused call wrote nothing")
        self.assertTrue(self.desk().boot()['reasons'])

    def test_the_checker_needs_no_manufacturing_access(self):
        _order, job = self._job()
        with self.assertRaises(AccessError):
            self.env['mrp.production'].with_user(self.checker).browse(job.id).read(['name'])
        card = self._card(job)
        self.assertEqual(card['name'], job.name)
        self.assertFalse(card['can_open'], "no link to a form the person cannot open")
        self.assertTrue(self._card(job, self.env.ref('base.user_admin'))['can_open'])
        self.desk().check([job.id])
        self.assertEqual(job.quality_state, 'passed')
        # and their own list of checks opens
        mine = self.env['lab.quality.check'].with_user(self.checker).search(
            [('production_id', '=', job.id)])
        self.assertEqual(mine.user_id, self.checker)

    def test_the_app_is_shown_to_the_group_only(self):
        menu = self.env.ref('lab_quality_check.menu_quality_root')
        self.assertEqual(menu.group_ids, self.env.ref('lab_quality_check.group_quality_check'))
        Menu = self.env['ir.ui.menu']
        self.assertIn(menu.id, Menu.with_user(self.checker)._visible_menu_ids())
        self.assertNotIn(menu.id, Menu.with_user(self.stranger)._visible_menu_ids())
        self.assertNotIn(menu.id, Menu.with_user(self.tech)._visible_menu_ids())
        config = self.env.ref('lab_quality_check.menu_quality_config')
        self.assertNotIn(config.id, Menu.with_user(self.checker)._visible_menu_ids())

    # ------------------------------------------------------------------ finding
    def test_found_by_any_number_the_work_carries(self):
        order, job = self._job()
        desk = self.desk()
        for typed in (job.name, job.name.lower(), '  %s ' % job.name, order.name,
                      order.name.lower()):
            found = desk.find(typed)
            self.assertEqual([card['id'] for card in found['jobs']], [job.id], typed)
            self.assertFalse(found['choices'])
        self.assertEqual(desk.find('')['jobs'], [])
        for nothing in ('%', '_', 'no such work zz 99'):
            found = desk.find(nothing)
            self.assertFalse(found['jobs'], nothing)
            self.assertFalse(found['choices'], nothing)

    def test_found_by_the_patient_or_the_clinic(self):
        _order, job = self._job(patient='Qc Findable Zz')
        desk = self.desk()
        for typed in ('findable zz', 'QC Test Clinic'):
            found = desk.find(typed)
            self.assertFalse(found['jobs'], "words give a list to pick from")
            self.assertIn(job.id, [row['id'] for row in found['choices']], typed)
        self.assertEqual(set(desk.find('findable zz')['choices'][0]), ROW_KEYS)
        self.assertFalse(desk.find('zz')['choices'], "two letters are not a search")

    def test_an_order_with_two_works_shows_both(self):
        order, first = self._job()
        second = self.env['mrp.production'].create({
            'product_id': self.product.id, 'bom_id': self.bom.id, 'product_qty': 1,
            'sale_line_id': order.order_line[:1].id})
        second.action_confirm()
        if not second.sale_id:
            second.sale_id = order
        found = self.desk().find(order.name)
        self.assertEqual({card['id'] for card in found['jobs']}, {first.id, second.id})
        done = self.desk().check([first.id, second.id])
        self.assertEqual(sorted(done['done']), sorted([first.name, second.name]))
        self.assertEqual((first.quality_state, second.quality_state), ('passed', 'passed'))

    def test_a_cancelled_work_is_shown_only_when_nothing_else_carries_the_number(self):
        order, job = self._job()
        job.action_cancel()
        found = self.desk().find(order.name)
        self.assertEqual([card['id'] for card in found['jobs']], [job.id])
        card = found['jobs'][0]
        self.assertFalse(card['can_check'])
        self.assertTrue([flag for flag in card['flags'] if flag['tone'] == 'danger'])
        result = self.desk().check([job.id])
        self.assertFalse(result['done'])
        self.assertTrue(result['problems'])
        self.assertFalse(job.quality_state)

    # ------------------------------------------------------------------ the card
    def test_the_card_is_a_fixed_list_of_plain_values(self):
        order, job = self._job(instruction='Keep the contact light', priority='urgent')
        card = self._card(job)
        self.assertEqual(set(card), CARD_KEYS)
        self.assertEqual((card['order'], card['clinic'], card['patient'], card['product']),
                         (order.name, 'QC Test Clinic Zz', 'Qc Patient Zz', 'QC Test Crown'))
        self.assertEqual(card['teeth']['upper_right'], '4 3')
        self.assertEqual(card['teeth']['lower_right'], '6')
        self.assertEqual(card['rush'], 'urgent')
        self.assertIn('Keep the contact light', [note['text'] for note in card['notes']])
        # the benches that made it, without the check and the packing
        self.assertEqual([step['name'] for step in card['steps']],
                         ['QC Test Shaping', 'QC Test Glazing'])
        self.assertEqual(set(card['quality']), {'state', 'by', 'at', 'why', 'back_to', 'can_undo'})
        self.assertFalse(card['quality']['state'])

    # ------------------------------------------------------------------ checked
    def test_checked_is_written_down(self):
        _order, job = self._job()
        before = self.desk().lists()['today']
        result = self.desk().check([job.id])
        self.assertEqual(result['done'], [job.name])
        self.assertFalse(result['problems'])
        self.assertEqual((job.quality_state, job.quality_user_id), ('passed', self.checker))
        self.assertTrue(job.quality_date)
        check = job.quality_check_ids
        self.assertEqual(len(check), 1)
        self.assertEqual((check.result, check.user_id, check.state), ('passed', self.checker, 'done'))
        self.assertEqual(job.quality_check_id, check)
        card = result['jobs'][0]
        self.assertEqual((card['quality']['state'], card['quality']['by']), ('passed', 'QC Checker'))
        self.assertTrue(card['quality']['can_undo'])
        today = result['today']
        self.assertEqual(today['mine']['passed'], before['mine']['passed'] + 1)
        self.assertEqual(today['all']['passed'], before['all']['passed'] + 1)
        self.assertEqual(today['rows'][0]['job'], job.name)
        self.assertIn('QC Checker', job.message_ids[0].body, "the job's own history says it")
        # the same work a second time: said, not recorded twice
        again = self.desk(self.second).check([job.id])
        self.assertFalse(again['done'])
        self.assertIn('QC Checker', again['problems'][0])
        self.assertEqual(len(job.quality_check_ids), 1)

    def test_a_work_at_final_check_has_that_step_finished_in_the_checkers_name(self):
        _order, job = self._job()
        self._to_final_check(job)
        final = self._step(job, self.bench_check)
        self.assertIn(job.id, self._waiting_ids(),
                      "finished at the last bench: it is waiting for the check")
        card = self._card(job)
        self.assertTrue(card['at_final'])
        self.assertFalse(card['open_steps'])
        self.assertEqual([step['people'] for step in card['steps']], ['QC Technician'] * 2)
        self.desk().check([job.id])
        self.assertEqual(final.state, 'done')
        self.assertEqual((final.bench_user_id, final.accepted_by_id, final.handed_over_by_id),
                         (self.checker, self.checker, self.checker))
        self.assertEqual(job.quality_check_id.step_ids, final)
        self.assertEqual(self._step(job, self.bench_pack).state, 'ready', "on to packing")
        self.assertEqual(job._lab_sheet()['checked']['technician'], 'QC Checker')
        self.assertNotIn(job.id, self._waiting_ids())

    def test_a_work_no_bench_scanned_is_still_checked(self):
        """The work is on the table: an earlier bench that never scanned it out
        is said, and is no reason to refuse."""
        _order, job = self._job()
        final = self._step(job, self.bench_check)
        card = self._card(job)
        self.assertEqual(card['open_steps'], ['QC Test Shaping', 'QC Test Glazing'])
        self.assertFalse(card['at_final'])
        self.assertNotIn(job.id, self._waiting_ids())
        self.desk().check([job.id])
        self.assertEqual(job.quality_state, 'passed')
        self.assertNotEqual(final.state, 'done', "a step the work never reached is left alone")
        self.assertFalse(final.bench_user_id)
        self.assertFalse(job.quality_check_id.step_ids)
        sheet = job._lab_sheet()['checked']
        self.assertEqual(sheet['technician'], 'QC Checker', "the sheet names who checked it")
        self.assertTrue(sheet['date'])

    def test_the_switch_leaves_the_step_alone(self):
        self.env['ir.config_parameter'].sudo().set_str(
            'lab_quality_check.finish_final_check_step', '0')
        _order, job = self._job()
        self._to_final_check(job)
        self.desk().check([job.id])
        self.assertEqual(job.quality_state, 'passed')
        self.assertEqual(self._step(job, self.bench_check).state, 'ready')

    # ------------------------------------------------------------------ sent back
    def test_sent_back_says_why_and_where_and_is_checked_again(self):
        _order, job = self._job()
        self._to_final_check(job)
        glazing = self._step(job, self.bench_b)
        nothing = self.desk().reject(job.id)
        self.assertTrue(nothing['error'], "a work is not sent back without a word why")
        self.assertFalse(job.quality_state)

        result = self.desk().reject(job.id, self.reason.id, 'margin open at 14', glazing.id)
        self.assertEqual(result['returned'], job.name)
        # the screen takes every list an answer carries, so the name of a list
        # is never used for anything else
        self.assertNotIn('sent_back', result)
        self.assertNotIn('waiting', result)
        self.assertEqual(job.quality_state, 'failed')
        self.assertEqual(job.quality_note, 'QC Test Reason - margin open at 14')
        check = job.quality_check_id
        self.assertEqual((check.reason_id, check.back_workcenter_id, check.back_user_id),
                         (self.reason, self.bench_b, self.tech))
        self.assertFalse(check.step_ids)
        self.assertEqual(self._step(job, self.bench_check).state, 'ready',
                         "a work that failed did not pass the Final Check")
        card = result['jobs'][0]
        self.assertEqual(card['quality']['state'], 'failed')
        self.assertEqual(card['quality']['back_to'], 'QC Test Glazing - QC Technician')
        lists = self.desk().lists()
        self.assertIn(job.id, [row['id'] for row in lists['sent_back']['rows']])
        self.assertNotIn(job.id, [row['id'] for row in lists['waiting']['rows']])
        self.assertIn('margin open at 14', job.message_ids[0].body)

        # it comes back, and is right this time
        self.desk(self.second).check([job.id])
        self.assertEqual((job.quality_state, job.quality_user_id), ('passed', self.second))
        self.assertFalse(job.quality_note)
        history = self._card(job)['history']
        self.assertEqual([past['result'] for past in history], ['passed', 'failed'],
                         "the newest first")
        self.assertEqual(history[1]['why'], 'QC Test Reason - margin open at 14')
        self.assertNotIn(job.id, [row['id'] for row in self.desk().lists()['sent_back']['rows']])

    def test_a_note_alone_is_reason_enough_and_a_foreign_step_is_ignored(self):
        _order, job = self._job()
        _other_order, other = self._job()
        self.desk().reject(job.id, None, 'chipped', self._step(other, self.bench_a).id)
        check = job.quality_check_id
        self.assertEqual((check.result, check.note), ('failed', 'chipped'))
        self.assertFalse(check.back_workcenter_id, "another job's step is not this work's bench")

    # ------------------------------------------------------------------ taken back
    def test_a_check_on_the_wrong_work_is_taken_back(self):
        _order, job = self._job()
        self._to_final_check(job)
        final = self._step(job, self.bench_check)
        self.desk().check([job.id])
        self.assertEqual(final.state, 'done')

        refused = self.desk(self.second).undo(job.id)
        self.assertIn('QC Checker', refused['error'])
        self.assertEqual(job.quality_state, 'passed', "somebody else's check stands")

        result = self.desk().undo(job.id)
        self.assertEqual(result['undone'], job.name)
        self.assertFalse(job.quality_state)
        self.assertFalse(job.quality_user_id)
        self.assertFalse(job.quality_check_id)
        check = job.quality_check_ids
        self.assertEqual((check.state, check.undone_by_id), ('undone', self.checker))
        self.assertNotEqual(final.state, 'done', "the step is on the bench again")
        self.assertFalse(final.accepted_at)
        self.assertFalse(final.bench_user_id)
        self.assertIn(job.id, self._waiting_ids())
        self.assertTrue(self.desk().undo(job.id)['error'], "nothing left to take back")

    def test_taking_back_returns_to_the_check_before(self):
        _order, job = self._job()
        self.desk().reject(job.id, self.reason.id)
        self.desk().check([job.id])
        self.desk().undo(job.id)
        self.assertEqual(job.quality_state, 'failed', "the earlier verdict stands again")
        self.assertEqual(job.quality_note, 'QC Test Reason')
        self.assertEqual(job.quality_check_id.result, 'failed')

    def test_a_manager_takes_back_anybodys_check(self):
        _order, job = self._job()
        self.desk().check([job.id])
        admin = self.env.ref('base.user_admin')
        self.assertTrue(self._card(job, admin)['quality']['can_undo'])
        self.assertFalse(self._card(job, self.second)['quality']['can_undo'])
        self.assertFalse(self.desk(admin).undo(job.id).get('error'))
        self.assertFalse(job.quality_state)
