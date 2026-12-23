# -*- coding: utf-8 -*-
"""The floor as the lab's production sheets lay it out (models/floor_layout.py)."""
from odoo.tests import TransactionCase, tagged

from ..models.floor_layout import BENCHES, BOM_ROUTE, ROUTES, bench_name


@tagged('post_install', '-at_install')
class TestFloorLayout(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Loader = cls.env['lab.masters.loader']
        cls.names = {
            key: bench_name(row, cls.env.ref('lab_masters.%s' % dept), shared)
            for key, _xmlid, row, _code, dept, _rate, shared in BENCHES}

    def test_a_row_several_departments_have_is_a_bench_in_each(self):
        """Named Department/Row, as the lab asked; a row only one department has
        keeps its plain name."""
        # the three merged into Flasking go once nothing waits at them (the online step
        # after the upgrade); a database with jobs at them still has them for a while
        self.Loader._floor_merged_benches().write({'active': False})
        names = self.env['mrp.workcenter'].search([]).mapped('name')
        for name in ('Cutting', 'Scooping', 'Blocking', 'Metal/Sintering', 'Metal/Casting',
                     'Metal/Printing', 'Sintering', 'Orthodontic/Model Preparation',
                     'Acrylic/Model Preparation', 'Metal/Trimming', 'Ceramic/Trimming',
                     'Orthodontic/Trimming', 'Acrylic/Trimming', 'Metal/Polishing',
                     'Acrylic/Polishing', 'Acrylic/Tooth Repaire', 'Acrylic/Repaire', 'Packing',
                     'Scanning', 'Finishing', 'Checking', 'Model Creation'):
            self.assertIn(name, names)
        for name in ('De Waxing', 'Acrylic/Packing', 'Curing'):
            self.assertNotIn(name, names, "part of Flasking since 2026-12-01")
        self.assertEqual(len(names), len(set(names)), "no two benches share a name")
        self.assertEqual(len(names), 39)

    def test_the_benches_are_the_rows_of_the_sheets(self):
        for key, xmlid, _row, code, _dept, _rate, _shared in BENCHES:
            name = self.names[key]
            bench = self.env.ref('lab_masters.%s' % xmlid)
            self.assertTrue(bench.active, "%s is not on the floor" % name)
            self.assertEqual((bench.name, bench.code), (name, code))
            self.assertTrue(bench.department_id, "%s belongs to no department" % name)
            self.assertTrue(bench.analytic_distribution, "%s cannot post its time" % name)
        old = self.env.ref('lab_masters.wc_wash_firing')
        self.assertFalse(old.active, "a bench that is on no sheet is put away")

    def test_trail_carving_and_wax_up_follow_teeth_setting(self):
        """In every bill of materials with Teeth Setting, and only once however
        often it runs. (client, 2026-11-25)"""
        Loader = self.env['lab.masters.loader']
        teeth = self.env.ref('lab_masters.wc_teeth_setting')
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': self.env['product.template'].create({'name': 'ZZ Denture'}).id,
            'operation_ids': [(0, 0, {'name': 'Teeth Setting', 'workcenter_id': teeth.id, 'sequence': 10}),
                              (0, 0, {'name': 'Flasking', 'sequence': 20,
                                      'workcenter_id': self.env.ref('lab_masters.wc_flasking').id})]})
        Loader._floor_add_after_teeth_setting()
        Loader._floor_add_after_teeth_setting()
        steps = bom.operation_ids.sorted(lambda o: (o.sequence, o.id))
        self.assertEqual(steps.mapped('workcenter_id.name'),
                         ['Teeth Setting', 'Trail Carving', 'Wax Up', 'Flasking'])
        self.assertFalse(sum(steps[1:3].mapped('time_cycle_manual')), "no minutes, no cost")

    # ------------------------------------------ Opaque and Buildup, two benches
    def _ceramic_bom(self, minutes=20.0):
        opaque = self.env.ref('lab_masters.wc_opaque_buildup')
        return self.env['mrp.bom'].create({
            'product_tmpl_id': self.env['product.template'].create({'name': 'ZZ Crown'}).id,
            'operation_ids': [
                (0, 0, {'name': 'Opaque & Buildup', 'workcenter_id': opaque.id, 'sequence': 10,
                        'time_mode': 'manual', 'time_cycle_manual': minutes}),
                (0, 0, {'name': 'Ceramic/Trimming', 'sequence': 20, 'time_mode': 'manual',
                        'workcenter_id': self.env.ref('lab_masters.wc_trimming_carving').id})]})

    def test_opaque_and_buildup_are_two_benches(self):
        opaque = self.env.ref('lab_masters.wc_opaque_buildup')
        buildup = self.env.ref('lab_masters.wc_ceramic_buildup')
        self.assertEqual((opaque.name, buildup.name), ('Opaque', 'Buildup'))
        self.assertEqual(buildup.costs_hour, opaque.costs_hour, "the same rate, so no cost moves")
        self.assertEqual(buildup.department_id, opaque.department_id)

    def test_the_one_step_becomes_two_and_only_once(self):
        """(client, 2026-11-26: "Split opaque and buildup to two work centres and
        split operations also")"""
        bom = self._ceramic_bom()
        before = self.Loader._floor_labour(bom)
        self.Loader._floor_split_opaque_buildup()
        self.assertFalse(self.Loader._floor_split_opaque_buildup(), "a second run finds nothing")
        steps = bom.operation_ids.sorted(lambda o: (o.sequence, o.id))
        self.assertEqual(steps.mapped('name'), ['Opaque', 'Buildup', 'Ceramic/Trimming'])
        self.assertEqual(steps.mapped('workcenter_id.name'), ['Opaque', 'Buildup', 'Ceramic/Trimming'])
        self.assertEqual(sum(steps[:2].mapped('time_cycle_manual')), 20.0, "the minutes are divided, not added to")
        self.assertAlmostEqual(self.Loader._floor_labour(bom), before, places=2)

    def test_the_costed_crown_divides_as_its_old_stages_say(self):
        """The model check to Opaque, the two build-ups to Buildup."""
        steps = self.env.ref('lab_masters.bom_metal_ceramic').operation_ids
        minutes = {s.workcenter_id.name: s.time_cycle_manual for s in steps}
        self.assertEqual((minutes['Opaque'], minutes['Buildup']), (10.0, 13.0))

    def test_a_job_on_the_floor_gets_its_buildup_step(self):
        bom = self._ceramic_bom()
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        self.Loader._floor_split_opaque_buildup()
        left = self.Loader.split_open_opaque_steps(productions=job)
        self.assertFalse(left)
        self.assertFalse(self.Loader.split_open_opaque_steps(productions=job), "and only once")
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('name'), ['Opaque', 'Buildup', 'Ceramic/Trimming'])
        self.assertEqual(steps.mapped('workcenter_id.name'), ['Opaque', 'Buildup', 'Ceramic/Trimming'])
        self.assertEqual(sum(steps[:2].mapped('duration_expected')), 20.0)
        # the chain: Buildup waits for Opaque, Trimming waits for Buildup
        self.assertEqual(steps[1].blocked_by_workorder_ids, steps[0])
        self.assertEqual(steps[2].blocked_by_workorder_ids, steps[1])
        self.assertEqual(steps.mapped('state'), ['ready', 'blocked', 'blocked'])
        self.assertFalse(job.is_outdated_bom, "it has every step of its bill of materials again")

    def test_a_job_not_yet_confirmed_gets_it_too(self):
        """Most of the jobs waiting were still drafts: the step is added the same
        way, and confirming the job afterwards chains it like any other."""
        bom = self._ceramic_bom()
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        self.assertEqual(job.state, 'draft')
        self.assertEqual(job.workorder_ids.mapped('name'), ['Opaque & Buildup', 'Ceramic/Trimming'])
        self.Loader._floor_split_opaque_buildup()
        self.assertFalse(self.Loader.split_open_opaque_steps(productions=job))
        job.action_confirm()
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), ['Opaque', 'Buildup', 'Ceramic/Trimming'])
        self.assertEqual(steps[1].blocked_by_workorder_ids, steps[0])
        self.assertEqual(steps[2].blocked_by_workorder_ids, steps[1])

    # ------------------------------------- a printed model is prepared like any
    def _model_bom(self, category=None):
        ref = lambda x: self.env.ref('lab_masters.%s' % x).id       # noqa: E731
        # its steps are written out below: the category rule is not asked (lab_no_category_bom)
        product = self.env['product.template'].with_context(lab_no_category_bom=True).create(dict(
            {'name': 'ZZ PRINTED MODEL'}, **({'categ_id': category.id} if category else {})))
        return self.env['mrp.bom'].create({
            'product_tmpl_id': product.id,
            'operation_ids': [(0, 0, {'name': name, 'workcenter_id': ref(xmlid), 'sequence': seq,
                                      'time_mode': 'manual'})
                              for seq, (name, xmlid) in enumerate([
                                  ('Scanning', 'wc_scanning'), ('Designing', 'wc_designing'),
                                  ('Printing', 'wc_resin_printing'), ('Light Curing', 'wc_light_curing'),
                                  ('Final Check', 'wc_quality_control'), ('Packing', 'wc_packing')], start=1)]})

    def test_a_printed_model_goes_to_model_preparation(self):
        """(client, 2026-11-26: "Model preparation workorder should be added to the
        MOs with SO is 3d printing")"""
        bom = self._model_bom()
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        self.Loader._floor_add_model_preparation()
        self.assertNotIn(bom, self.Loader._floor_printed_model_boms(self.Loader._floor_benches()),
                         "it has the step now: a second run leaves it alone")
        steps = bom.operation_ids.sorted(lambda o: (o.sequence, o.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), [
            'Scanning', 'Designing', 'Printing', 'Light Curing', 'Cutting',
            'Final Check', 'Packing'])
        self.assertFalse(steps[4].time_cycle_manual, "no minutes, no cost")
        # the job already on the floor
        self.assertEqual(self.Loader.add_open_model_preparation(productions=job), 1)
        self.assertFalse(self.Loader.add_open_model_preparation(productions=job))
        made = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(made.mapped('workcenter_id.name'), steps.mapped('workcenter_id.name'))
        self.assertEqual(made[5].blocked_by_workorder_ids, made[4], "Final Check waits for it")

    def test_every_route_is_its_sheets_rows_in_order(self):
        for xmlid, route in BOM_ROUTE.items():
            bom = self.env.ref('lab_masters.%s' % xmlid)
            steps = bom.operation_ids.sorted(lambda o: (o.sequence, o.id))
            self.assertEqual(steps.mapped('workcenter_id.name'),
                             [self.names[key] for key in ROUTES[route]], bom.code)
            self.assertEqual(steps.mapped('name'), steps.mapped('workcenter_id.name'),
                             "a step is named for its bench")
            self.assertFalse(steps.filtered(lambda o: not o.workcenter_id.active), bom.code)

    def test_no_products_labour_cost_moved(self):
        """Merged benches carry hands-on minutes, so the Case Cost screen says
        what it said before."""
        cost = lambda ops: sum(  # noqa: E731
            op.time_cycle_manual / 60.0 * op.workcenter_id.costs_hour for op in ops)
        checked = 0
        for bom in self.env['mrp.bom'].search([]):
            every = bom.with_context(active_test=False).operation_ids
            # a step merged into Flasking is archived with its minutes moved, so it
            # counts for nothing either side (and a route made since the first layout
            # has no other archived steps to compare)
            old = every.filtered(lambda op: not op.active and op.time_cycle_manual)
            if not old:
                continue
            checked += 1
            self.assertAlmostEqual(cost(old), cost(every - old), places=2, msg=bom.code)
        self.assertTrue(checked, "no route kept its old operations to compare with")

    def test_a_second_run_changes_nothing(self):
        """And leaves alone what the lab has re-timed since."""
        step = self.env.ref('lab_masters.bom_metal_ceramic').operation_ids[0]
        step.time_cycle_manual = 99
        self.Loader._floor_merged_benches().write({'active': False})   # as the online step leaves them
        result = self.Loader.apply_floor_layout()
        self.assertEqual((result['routes'], result['archived']), (0, 0))
        self.assertEqual(step.time_cycle_manual, 99)

    def test_a_bench_somebody_still_uses_is_not_put_away(self):
        Bench = self.env['mrp.workcenter']
        department = self.env.ref('lab_masters.dept_metal')
        used = Bench.create({'name': 'ZZ Own Bench', 'department_id': department.id})
        loose = Bench.create({'name': 'ZZ Loose Bench', 'department_id': department.id})
        bom = self.env.ref('lab_masters.bom_hawleys')
        self.env['mrp.routing.workcenter'].create({
            'bom_id': bom.id, 'name': 'ZZ Own Bench', 'workcenter_id': used.id, 'sequence': 35})
        self.Loader.apply_floor_layout()
        self.assertTrue(used.active, "a route still walks it")
        self.assertFalse(loose.active)

    def test_a_job_is_filed_under_the_department_it_starts_in(self):
        """Each sheet has its own model preparation, so a retainer starts in
        Orthodontic and a denture in Acrylic."""
        expected = {'bom_hawleys': 'dept_ortho', 'bom_rpd': 'dept_acrylic',
                    'bom_zirconia_basic': 'dept_wax_up'}
        for bom_xmlid, department in expected.items():
            bom = self.env.ref('lab_masters.%s' % bom_xmlid)
            order = self.env['mrp.production'].create({
                'product_id': bom.product_tmpl_id.product_variant_id.id,
                'bom_id': bom.id, 'product_qty': 1})
            order.action_confirm()
            self.assertEqual(order.department_id, self.env.ref('lab_masters.%s' % department),
                             bom.code)

    def test_an_open_order_follows_its_route_onto_the_new_steps(self):
        bom = self.env.ref('lab_masters.bom_hawleys')
        order = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        order.action_confirm()
        self.assertNotIn(order.id, self.Loader._floor_stale_order_ids())

        # the route changes under it, as the migration changes every route
        retired = bom.operation_ids.filtered(lambda o: o.name == 'Wire Bending')
        retired.action_archive()
        self.env['mrp.routing.workcenter'].create({
            'bom_id': bom.id, 'name': 'Casting', 'sequence': 25, 'time_mode': 'manual',
            'workcenter_id': self.env.ref('lab_masters.wc_casting').id})
        self.assertIn(order.id, self.Loader._floor_stale_order_ids())

        # Newest first, one order: this one. Without the limit the test would move
        # every open order of whatever database it runs on.
        self.assertEqual(self.Loader._floor_stale_order_ids(limit=1), [order.id])
        self.Loader.reroute_open_orders(limit=1)
        self.assertNotIn(order.id, self.Loader._floor_stale_order_ids())
        steps = order.workorder_ids.filtered(lambda w: w.state != 'cancel').sorted(
            lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('name'),
                         ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing',
                          'Orthodontic/Model Preparation', 'Casting', 'Acrylization',
                          'Orthodontic/Trimming', 'Final Check', 'Packing'])
        self.assertEqual(steps[0].state, 'ready', "the case is at its first step")
        self.assertEqual(set(steps[1:].mapped('state')), {'blocked'})
        self.assertFalse(order.is_outdated_bom)

    # ----------------------- Wax Up's model preparation as Cutting, Scooping, Blocking
    def _wax_bom(self, minutes=8.0):
        ref = lambda x: self.env.ref('lab_masters.%s' % x)      # noqa: E731
        return self.env['mrp.bom'].create({
            'product_tmpl_id': self.env['product.template'].create({'name': 'ZZ Wax Crown'}).id,
            'operation_ids': [
                (0, 0, {'name': 'Wax Up/Model Preparation', 'workcenter_id': ref('wc_model_preparation').id,
                        'sequence': 10, 'time_mode': 'manual', 'time_cycle_manual': minutes}),
                (0, 0, {'name': 'Spruing', 'workcenter_id': ref('wc_spruing').id, 'sequence': 20,
                        'time_mode': 'manual', 'time_cycle_manual': 1.0}),
                (0, 0, {'name': 'Investing', 'workcenter_id': ref('wc_investing').id, 'sequence': 30}),
                (0, 0, {'name': 'Metal/Casting', 'workcenter_id': ref('wc_casting').id, 'sequence': 40}),
                (0, 0, {'name': 'Metal/Trimming', 'workcenter_id': ref('wc_metal_trimming').id, 'sequence': 50}),
            ]})

    def test_model_preparation_is_three_benches(self):
        """(client, 2026-11-27: "In Waxup split Wax Up/Model Preparation to Cutting,
        Scooping, Blocking")"""
        cutting = self.env.ref('lab_masters.wc_model_preparation')
        scooping = self.env.ref('lab_masters.wc_wax_scooping')
        blocking = self.env.ref('lab_masters.wc_wax_blocking')
        self.assertEqual((cutting.name, scooping.name, blocking.name), ('Cutting', 'Scooping', 'Blocking'))
        self.assertEqual(set((scooping | blocking).mapped('costs_hour')), {cutting.costs_hour})
        self.assertEqual((scooping | blocking).department_id, cutting.department_id)

    def test_the_metal_benches_around_the_casting(self):
        """(client, 2026-11-27: "Add two workcentres before and after Metal/Casting")"""
        casting = self.env.ref('lab_masters.wc_casting')
        sintering = self.env.ref('lab_masters.wc_metal_sintering')
        printing = self.env.ref('lab_masters.wc_metal_printing')
        self.assertEqual((sintering.name, casting.name, printing.name),
                         ('Metal/Sintering', 'Metal/Casting', 'Metal/Printing'))
        self.assertEqual((sintering | printing).department_id, casting.department_id)
        self.assertNotEqual(sintering, self.env.ref('lab_masters.wc_sintering'), "CAD/CAM keeps its own")

    def test_the_routes_split_and_grow_only_once(self):
        bom = self._wax_bom(8.0)
        before = self.Loader._floor_labour(bom)
        self.Loader._floor_split_model_preparation()
        self.Loader._floor_add_metal_steps()
        self.assertFalse(self.Loader._floor_split_model_preparation(), "a second run finds nothing")
        self.assertFalse(self.Loader._floor_add_metal_steps(), "a second run finds nothing")
        steps = bom.operation_ids.sorted(lambda o: (o.sequence, o.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), [
            'Cutting', 'Scooping', 'Blocking', 'Spruing', 'Investing',
            'Metal/Sintering', 'Metal/Casting', 'Metal/Printing', 'Metal/Trimming'])
        self.assertEqual(steps[:3].mapped('time_cycle_manual'), [6.0, 1.0, 1.0],
                         "divided as the costed crown's old stages say (8 = 6 + 1 + 1)")
        self.assertFalse(sum(steps.filtered(lambda o: o.workcenter_id.name in (
            'Metal/Sintering', 'Metal/Printing')).mapped('time_cycle_manual')), "no minutes, no cost")
        self.assertAlmostEqual(self.Loader._floor_labour(bom), before, places=2)

    def test_the_costed_crown_has_the_new_steps(self):
        steps = self.env.ref('lab_masters.bom_metal_ceramic').operation_ids
        minutes = {s.workcenter_id.name: s.time_cycle_manual for s in steps}
        self.assertEqual((minutes['Cutting'], minutes['Scooping'], minutes['Blocking']), (6.0, 1.0, 1.0))
        self.assertIn('Metal/Sintering', minutes)
        self.assertIn('Metal/Printing', minutes)

    def test_a_job_on_the_floor_gets_the_new_steps(self):
        bom = self._wax_bom(8.0)
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        self.Loader._floor_split_model_preparation()
        self.Loader._floor_add_metal_steps()
        self.assertFalse(self.Loader.split_open_model_preparation(productions=job))
        self.assertFalse(self.Loader.add_open_metal_steps(productions=job))
        self.assertFalse(self.Loader.split_open_model_preparation(productions=job), "and only once")
        self.assertFalse(self.Loader.add_open_metal_steps(productions=job), "and only once")
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), [
            'Cutting', 'Scooping', 'Blocking', 'Spruing', 'Investing',
            'Metal/Sintering', 'Metal/Casting', 'Metal/Printing', 'Metal/Trimming'])
        self.assertEqual(steps.mapped('name')[:3], ['Cutting', 'Scooping', 'Blocking'])
        self.assertAlmostEqual(sum(steps[:3].mapped('duration_expected')), 8.0, places=2)
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier,
                             "%s waits for %s" % (later.name, earlier.name))
        self.assertEqual(steps[0].state, 'ready')
        self.assertEqual(set(steps[1:].mapped('state')), {'blocked'})
        self.assertFalse(job.is_outdated_bom, "it has every step of its bill of materials again")

    def test_a_job_waiting_at_the_casting_goes_to_sintering_first(self):
        bom = self._wax_bom(8.0)
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        for step in job.workorder_ids.sorted(lambda w: (w.sequence, w.id)):
            if step.workcenter_id == self.env.ref('lab_masters.wc_casting'):
                break
            step.write({'state': 'done'})
        cast = job.workorder_ids.filtered(lambda w: w.workcenter_id == self.env.ref('lab_masters.wc_casting'))
        job.workorder_ids.invalidate_recordset(['state'])
        self.Loader._floor_add_metal_steps()
        self.assertFalse(self.Loader.add_open_metal_steps(productions=job))
        sintering = job.workorder_ids.filtered(lambda w: w.workcenter_id.name == 'Metal/Sintering')
        self.assertEqual(sintering.state, 'ready', "the previous steps are done")
        self.assertEqual(cast.blocked_by_workorder_ids, sintering)
        self.assertEqual(cast.state, 'blocked', "the casting now waits for the sintering")

    def test_a_started_step_is_left_as_it_is(self):
        bom = self._wax_bom(8.0)
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        first = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))[0]
        first.write({'state': 'progress'})
        self.Loader._floor_split_model_preparation()
        self.Loader.split_open_model_preparation(productions=job)
        self.assertNotIn('Scooping', job.workorder_ids.mapped('workcenter_id.name'),
                         "a model preparation begun as one is finished as one")

    # ------------------------------------------------- Checking after Investing
    def _invested_job(self, bom):
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        return job

    def test_checking_follows_investing(self):
        """(client, 2026-12-16: "Add new 'Checking' work centre and operations for
        this dept. add to all BoMs and MOs (which are not done). add the same
        technicians and lead")"""
        investing = self.env.ref('lab_masters.wc_investing')
        checking = self.env.ref('lab_masters.wc_wax_checking')
        self.assertEqual((checking.name, checking.code), ('Checking', 'WX-06'))
        self.assertEqual(checking.department_id, investing.department_id, "a Wax Up bench")
        self.assertEqual(checking.users, investing.users, "the same technicians")
        self.assertEqual(checking.head_user_ids, investing.head_user_ids, "and the same leads")
        bom = self._wax_bom(8.0)
        before = self.Loader._floor_labour(bom)
        self.Loader._floor_split_model_preparation()
        self.Loader._floor_add_metal_steps()
        self.assertTrue(self.Loader._floor_add_wax_checking())
        self.assertFalse(self.Loader._floor_add_wax_checking(), "a second run finds nothing")
        steps = bom.operation_ids.sorted(lambda o: (o.sequence, o.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), [
            'Cutting', 'Scooping', 'Blocking', 'Spruing', 'Investing', 'Checking',
            'Metal/Sintering', 'Metal/Casting', 'Metal/Printing', 'Metal/Trimming'])
        self.assertFalse(steps.filtered(lambda o: o.workcenter_id == checking).time_cycle_manual,
                         "no minutes, no cost")
        self.assertAlmostEqual(self.Loader._floor_labour(bom), before, places=2)

    def test_the_costed_crown_is_checked_after_investing(self):
        names = self.env.ref('lab_masters.bom_metal_ceramic').operation_ids.sorted(
            lambda o: (o.sequence, o.id)).mapped('workcenter_id.name')
        self.assertEqual(names[names.index('Investing') + 1], 'Checking')

    def test_a_job_not_past_investing_gets_checking(self):
        bom = self._wax_bom(8.0)
        self.Loader._floor_split_model_preparation()
        self.Loader._floor_add_metal_steps()
        job = self._invested_job(bom)
        self.Loader._floor_add_wax_checking()
        self.assertTrue(job.is_outdated_bom)
        self.assertFalse(self.Loader.add_open_wax_checking(productions=job))
        self.assertFalse(self.Loader.add_open_wax_checking(productions=job), "and only once")
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        names = steps.mapped('workcenter_id.name')
        self.assertEqual(names[names.index('Investing') + 1], 'Checking')
        self.assertEqual(names.count('Checking'), 1)
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier,
                             "%s waits for %s" % (later.name, earlier.name))
        self.assertFalse(job.is_outdated_bom, "it has every step of its bill of materials again")

    def test_a_job_waiting_after_investing_goes_to_checking_first(self):
        bom = self._wax_bom(8.0)
        self.Loader._floor_split_model_preparation()
        self.Loader._floor_add_metal_steps()
        job = self._invested_job(bom)
        investing = self.env.ref('lab_masters.wc_investing')
        for step in job.workorder_ids.sorted(lambda w: (w.sequence, w.id)):
            if step.workcenter_id == investing:
                break
            step.write({'state': 'done'})
        job.workorder_ids.invalidate_recordset(['state'])
        invest = job.workorder_ids.filtered(lambda w: w.workcenter_id == investing)
        self.assertEqual(invest.state, 'ready')
        self.Loader._floor_add_wax_checking()
        self.Loader.add_open_wax_checking(productions=job)
        check = job.workorder_ids.filtered(lambda w: w.workcenter_id.name == 'Checking')
        after = job.workorder_ids.filtered(lambda w: w.workcenter_id.name == 'Metal/Sintering')
        self.assertEqual(check.blocked_by_workorder_ids, invest)
        self.assertEqual(check.state, 'blocked', "Investing is not finished yet")
        self.assertEqual(after.blocked_by_workorder_ids, check, "Metal waits for the check")

    def test_a_job_past_investing_is_left_as_it_is(self):
        bom = self._wax_bom(8.0)
        self.Loader._floor_split_model_preparation()
        self.Loader._floor_add_metal_steps()
        job = self._invested_job(bom)
        investing = self.env.ref('lab_masters.wc_investing')
        for step in job.workorder_ids.sorted(lambda w: (w.sequence, w.id)):
            step.write({'state': 'done'})
            if step.workcenter_id == investing:
                break
        self.Loader._floor_add_wax_checking()
        self.Loader.add_open_wax_checking(productions=job)
        self.assertNotIn('Checking', job.workorder_ids.mapped('workcenter_id.name'),
                         "it has gone on to Metal")

    # ----------------------------- Flasking, De Waxing, Packing and Curing as one stage
    def _denture_bom(self):
        ref = lambda x: self.env.ref('lab_masters.%s' % x)      # noqa: E731
        return self.env['mrp.bom'].create({
            'product_tmpl_id': self.env['product.template'].create({'name': 'ZZ Flask Denture'}).id,
            'operation_ids': [(0, 0, {'name': name, 'workcenter_id': ref(xmlid).id, 'sequence': seq * 10,
                                      'time_mode': 'manual', 'time_cycle_manual': minutes})
                              for seq, (name, xmlid, minutes) in enumerate([
                                  ('Wax Up', 'wc_acrylic_wax_up', 5.0),
                                  ('Flasking', 'wc_flasking', 20.0),
                                  ('De Waxing', 'wc_acr_dewaxing', 10.0),
                                  ('Acrylic/Packing', 'wc_packing_material', 3.0),
                                  ('Curing', 'wc_curing', 45.0),
                                  ('Acrylic/Trimming', 'wc_acr_trimming', 8.0)], start=1)]})

    def test_flasking_is_one_stage_and_only_once(self):
        """(client, 2026-12-01: "merge these 4 work centre to a single stage Flasking")"""
        bom = self._denture_bom()
        before = self.Loader._floor_labour(bom)
        self.assertTrue(self.Loader._floor_merge_flasking())
        self.assertFalse(self.Loader._floor_merge_flasking(), "a second run finds nothing")
        steps = bom.operation_ids.sorted(lambda o: (o.sequence, o.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), ['Wax Up', 'Flasking', 'Acrylic/Trimming'])
        self.assertEqual(steps[1].time_cycle_manual, 33.0,
                         "the hands-on minutes of De Waxing and Packing; not the curing machine's")
        self.assertAlmostEqual(self.Loader._floor_labour(bom), before, places=2)
        gone = bom.with_context(active_test=False).operation_ids - steps
        self.assertEqual(len(gone), 3)
        self.assertFalse(sum(gone.mapped('time_cycle_manual')), "moved, not copied")

    def test_flaskings_people_are_all_four_benches_people(self):
        flasking = self.env.ref('lab_masters.wc_flasking')
        dewaxing = self.env.ref('lab_masters.wc_acr_dewaxing')
        someone = self.env['res.users'].create({'name': 'ZZ Dewaxer', 'login': 'zz_dewaxer'})
        dewaxing.users = [(4, someone.id)]
        self.Loader._floor_merge_flasking()
        self.assertIn(someone, flasking.users)

    def _denture_job(self, bom):
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        return job

    def test_a_job_on_the_floor_goes_from_flasking_to_trimming(self):
        bom = self._denture_bom()
        job = self._denture_job(bom)
        self.Loader._floor_merge_flasking()
        self.assertFalse(self.Loader.merge_open_flasking(productions=job))
        self.assertFalse(self.Loader.merge_open_flasking(productions=job), "and only once")
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), ['Wax Up', 'Flasking', 'Acrylic/Trimming'])
        self.assertEqual(steps[1].duration_expected, 33.0)
        self.assertEqual(steps[2].blocked_by_workorder_ids, steps[1], "Trimming waits for Flasking")
        self.assertEqual(steps.mapped('state'), ['ready', 'blocked', 'blocked'])
        self.assertFalse(job.is_outdated_bom, "it has every step of its bill of materials again")

    def test_a_job_past_flasking_still_waits_at_flasking(self):
        """Flasking done, De Waxing next: the stage is not finished, so the job
        waits at Flasking again, not at Trimming."""
        bom = self._denture_bom()
        job = self._denture_job(bom)
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        steps[:2].write({'state': 'done'})
        job.workorder_ids.invalidate_recordset(['state'])
        self.Loader._floor_merge_flasking()
        self.assertFalse(self.Loader.merge_open_flasking(productions=job))
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual([w.workcenter_id.name for w in steps],
                         ['Wax Up', 'Flasking', 'Flasking', 'Acrylic/Trimming'])
        self.assertEqual(steps[2].state, 'ready')
        self.assertEqual(steps[2].duration_expected, 13.0, "De Waxing and Packing")
        self.assertEqual(steps[3].state, 'blocked')

    def test_a_two_arch_job_merges_each_arch(self):
        bom = self._denture_bom()
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id,
            'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        # the second chain, as an Upper & Lower case has it (lab_workcenter_scan)
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        steps.write({'arch': 'upper'})
        for step in steps:
            step.copy({'production_id': job.id, 'arch': 'lower', 'sequence': step.sequence + 100})
        self.Loader._floor_merge_flasking()
        self.assertFalse(self.Loader.merge_open_flasking(productions=job))
        for arch in ('upper', 'lower'):
            chain = job.workorder_ids.filtered(lambda w: w.arch == arch).sorted(lambda w: (w.sequence, w.id))
            self.assertEqual([w.workcenter_id.name for w in chain],
                             ['Wax Up', 'Flasking', 'Acrylic/Trimming'], arch)
            self.assertEqual(chain[1].duration_expected, 33.0, arch)

    def test_the_three_benches_go_once_nothing_waits_at_them(self):
        merged = self.Loader._floor_merged_benches()
        self.assertEqual(len(merged), 3)
        job = self._denture_job(self._denture_bom())
        merged.write({'active': True})
        self.Loader._floor_merge_flasking()
        self.assertTrue(merged.filtered('active'), "a job still waits there")
        self.Loader.merge_open_flasking(productions=job)
        # other jobs of the database may still wait there; this job's do not
        self.assertFalse(job.workorder_ids.filtered(lambda w: w.workcenter_id in merged))

    # ------------------------------ Model Creation, and acrylic + ortho on CAD/CAM
    def _digital_bom(self, category_name, steps):
        ref = lambda x: self.env.ref('lab_masters.%s' % x)      # noqa: E731
        category = self.env['product.category'].search([('name', '=ilike', category_name)], limit=1) \
            or self.env['product.category'].create({'name': category_name})
        # its steps are written out below: the category rule is not asked (lab_no_category_bom)
        product = self.env['product.template'].with_context(lab_no_category_bom=True).create({
            'name': 'ZZ %s piece' % category_name, 'categ_id': category.id})
        return self.env['mrp.bom'].create({
            'product_tmpl_id': product.id,
            'operation_ids': [(0, 0, {'name': ref(xmlid).name, 'workcenter_id': ref(xmlid).id,
                                      'sequence': seq * 10, 'time_mode': 'manual',
                                      'time_cycle_manual': minutes})
                              for seq, (xmlid, minutes) in enumerate(steps, start=1)]})

    def _denture(self):
        return self._digital_bom('ACRYLIC', [('wc_acr_model_prep', 6.0), ('wc_teeth_setting', 20.0),
                                             ('wc_flasking', 30.0), ('wc_quality_control', 2.0)])

    def _names(self, records):
        return records.sorted(lambda r: (r.sequence, r.id)).mapped('workcenter_id.name')

    def test_model_creation_is_printings_twin(self):
        """(client, 2026-12-18: "Add a new workcentre Model creation (machines print
        needed in this stage) before Printing ... similar to printing stage")"""
        printing = self.env.ref('lab_masters.wc_resin_printing')
        creation = self.env.ref('lab_masters.wc_model_creation')
        self.assertEqual((creation.name, creation.code), ('Model Creation', 'CC-07'))
        self.assertEqual(creation.department_id, printing.department_id, "a CAD/CAM bench")
        self.assertEqual(creation.users, printing.users, "the same technicians")
        self.assertEqual(creation.head_user_ids, printing.head_user_ids, "and the same leads")
        self.assertEqual(creation.costs_hour, printing.costs_hour)

    def test_model_creation_comes_before_printing(self):
        bom = self.env.ref('lab_masters.bom_metal_ceramic')
        names = self._names(bom.operation_ids)
        self.assertEqual(names[names.index('Printing') - 1], 'Model Creation')
        self.assertEqual(names.count('Model Creation'), 1)
        without = self.env['mrp.bom'].search([('operation_ids.workcenter_id.name', '=', 'Printing')]).filtered(
            lambda b: 'Model Creation' not in b.operation_ids.mapped('workcenter_id.name'))
        self.assertFalse(without, "every bill of materials that prints makes the model first")

    def test_acrylic_and_ortho_start_on_cadcam(self):
        """(client, 2026-12-18: "Scan, Design, model creation, Print work centre are
        needed in all products of acrylic, ortho")"""
        start = ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing']
        for xmlid in ('bom_rpd', 'bom_bps', 'bom_hawleys', 'bom_twin_block', 'bom_banded_rme', 'bom_essix'):
            self.assertEqual(self._names(self.env.ref('lab_masters.%s' % xmlid).operation_ids)[:5], start, xmlid)
        denture = self._denture()
        retainer = self._digital_bom('ORTHODONTIC', [('wc_ortho_model_prep', 5.0), ('wc_wire_bending', 9.0)])
        crown = self._wax_bom(8.0)
        before = {bom: self.Loader._floor_labour(bom) for bom in denture | retainer | crown}
        self.assertTrue(self.Loader._floor_add_model_creation())
        self.assertFalse(self.Loader._floor_add_model_creation(), "a second run finds nothing")
        self.assertEqual(self._names(denture.operation_ids), start + [
            'Acrylic/Model Preparation', 'Teeth Setting', 'Flasking', 'Final Check'])
        self.assertEqual(self._names(retainer.operation_ids), start + [
            'Orthodontic/Model Preparation', 'Wire Bending'])
        self.assertNotIn('Scanning', crown.operation_ids.mapped('workcenter_id.name'),
                         "a crown keeps its own route")
        for bom, labour in before.items():
            self.assertAlmostEqual(self.Loader._floor_labour(bom), labour, places=2,
                                   msg="no minutes, no cost")
        for bom in denture | retainer:
            self.assertEqual(bom.operation_ids.mapped('name'), bom.operation_ids.mapped('workcenter_id.name'))
            self.assertGreater(min(bom.operation_ids.mapped('sequence')), 0,
                               "a step numbered 0 would come last on the job")

    def test_a_denture_is_still_acrylics_job(self):
        job = self.env['mrp.production'].create({
            'product_id': self.env.ref('lab_masters.bom_rpd').product_tmpl_id.product_variant_id.id,
            'bom_id': self.env.ref('lab_masters.bom_rpd').id, 'product_qty': 1})
        job.action_confirm()
        self.assertEqual(self._names(job.workorder_ids)[0], 'Scanning')
        self.assertEqual(job.department_id, self.env.ref('lab_masters.dept_acrylic'))

    def _confirmed(self, bom):
        job = self.env['mrp.production'].create({
            'product_id': bom.product_tmpl_id.product_variant_id.id, 'bom_id': bom.id, 'product_qty': 1})
        job.action_confirm()
        return job

    def test_an_untouched_denture_on_the_floor_goes_to_cadcam_first(self):
        bom = self._denture()
        job = self._confirmed(bom)
        self.Loader._floor_add_model_creation()
        self.assertFalse(self.Loader.add_open_model_creation(productions=job))
        self.assertFalse(self.Loader.add_open_model_creation(productions=job), "and only once")
        job.invalidate_recordset()
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), self._names(bom.operation_ids))
        self.assertEqual(steps[0].state, 'ready', "it is scanned first")
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier,
                             "%s waits for %s" % (later.name, earlier.name))
            self.assertEqual(later.state, 'blocked', later.name)
        self.assertEqual(steps.operation_id, bom.operation_ids, "each step is its operation's")
        self.assertFalse(job.is_outdated_bom)

    def test_a_denture_being_worked_is_left_as_it_is(self):
        job = self._confirmed(self._denture())
        job.workorder_ids.sorted(lambda w: (w.sequence, w.id))[0].write({'state': 'done'})
        self.Loader._floor_add_model_creation()
        self.Loader.add_open_model_creation(productions=job)
        self.assertNotIn('Scanning', job.workorder_ids.mapped('workcenter_id.name'))

    def test_a_crown_waiting_at_printing_makes_its_model_first(self):
        ref = lambda x: self.env.ref('lab_masters.%s' % x)      # noqa: E731
        bom = self._digital_bom('METAL CERAMIC', [('wc_scanning', 5.0), ('wc_designing', 10.0),
                                                  ('wc_resin_printing', 3.0), ('wc_light_curing', 2.0)])
        job = self._confirmed(bom)
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        steps[:2].write({'state': 'done'})
        job.workorder_ids.invalidate_recordset(['state'])
        printing = steps.filtered(lambda w: w.workcenter_id == ref('wc_resin_printing'))
        self.assertEqual(printing.state, 'ready')
        self.Loader._floor_add_model_creation()
        self.assertFalse(self.Loader.add_open_model_creation(productions=job))
        job.invalidate_recordset()
        creation = job.workorder_ids.filtered(lambda w: w.workcenter_id == ref('wc_model_creation'))
        self.assertEqual(creation.state, 'ready', "Designing is finished")
        self.assertEqual(printing.blocked_by_workorder_ids, creation, "Printing waits for the model")
        self.assertEqual(printing.state, 'blocked')
        self.assertEqual(self._names(job.workorder_ids),
                         ['Scanning', 'Designing', 'Model Creation', 'Printing', 'Light Curing'])

    def test_a_print_already_on_a_printer_is_left_as_it_is(self):
        bom = self._digital_bom('METAL CERAMIC', [('wc_designing', 10.0), ('wc_resin_printing', 3.0)])
        job = self._confirmed(bom)
        job.workorder_ids.filtered(lambda w: w.workcenter_id.name == 'Printing').write({'state': 'progress'})
        self.Loader._floor_add_model_creation()
        self.Loader.add_open_model_creation(productions=job)
        self.assertNotIn('Model Creation', job.workorder_ids.mapped('workcenter_id.name'))

    # ------------------------------------------------ Milling after Designing
    def test_milling_comes_right_after_designing(self):
        """(client, 2026-12-19: "Add operation Milling after designing in all MOs
        and BoMs has designing operation")"""
        without = self.env['mrp.bom'].search([('operation_ids.workcenter_id.name', '=', 'Designing')]).filtered(
            lambda b: 'Milling' not in b.operation_ids.mapped('workcenter_id.name'))
        self.assertFalse(without, "every bill of materials that designs can mill")
        for xmlid in ('bom_metal_ceramic', 'bom_rpd', 'bom_hawleys', 'bom_zirconia_basic'):
            names = self._names(self.env.ref('lab_masters.%s' % xmlid).operation_ids)
            self.assertEqual(names[names.index('Designing') + 1], 'Milling', xmlid)
            self.assertEqual(names.count('Milling'), 1, xmlid)

    def test_adding_milling_to_a_designed_product(self):
        bom = self._digital_bom('METAL CERAMIC', [('wc_designing', 10.0), ('wc_model_creation', 0.0),
                                                  ('wc_resin_printing', 3.0)])
        before = self.Loader._floor_labour(bom)
        self.assertTrue(self.Loader._floor_add_milling())
        self.assertFalse(self.Loader._floor_add_milling(), "a second run finds nothing")
        self.assertEqual(self._names(bom.operation_ids), ['Designing', 'Milling', 'Model Creation', 'Printing'])
        self.assertAlmostEqual(self.Loader._floor_labour(bom), before, places=2, msg="no minutes, no cost")

    def test_a_job_still_to_be_designed_gets_milling(self):
        bom = self._digital_bom('METAL CERAMIC', [('wc_scanning', 5.0), ('wc_designing', 10.0),
                                                  ('wc_model_creation', 0.0), ('wc_resin_printing', 3.0)])
        job = self._confirmed(bom)
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        steps[:1].write({'state': 'done'})
        job.workorder_ids.invalidate_recordset(['state'])
        self.Loader._floor_add_milling()
        self.assertFalse(self.Loader.add_open_milling(productions=job))
        self.assertFalse(self.Loader.add_open_milling(productions=job), "and only once")
        job.invalidate_recordset()
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'),
                         ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing'])
        designing, milling, creation = steps[1], steps[2], steps[3]
        self.assertEqual(designing.state, 'ready')
        self.assertEqual(milling.blocked_by_workorder_ids, designing)
        self.assertEqual(creation.blocked_by_workorder_ids, milling)
        self.assertEqual((milling.state, creation.state), ('blocked', 'blocked'))
        self.assertFalse(job.is_outdated_bom)

    def test_a_job_already_designed_is_left_as_it_is(self):
        bom = self._digital_bom('METAL CERAMIC', [('wc_designing', 10.0), ('wc_resin_printing', 3.0)])
        job = self._confirmed(bom)
        job.workorder_ids.filtered(lambda w: w.workcenter_id.name == 'Designing').write({'state': 'done'})
        self.Loader._floor_add_milling()
        self.assertFalse(self.Loader.add_open_milling(productions=job))
        self.assertNotIn('Milling', job.workorder_ids.mapped('workcenter_id.name'))

    # ------------------------------------- all three optional steps after Designing
    ZIRCONIA_STEPS = [('wc_model_preparation', 6.0), ('wc_scanning', 5.0), ('wc_designing', 10.0),
                      ('wc_milling', 4.0), ('wc_sintering', 7.0)]

    def _step_at(self, job, name):
        job.invalidate_recordset()
        return job.workorder_ids.filtered(lambda w: w.workcenter_id.name == name)

    def _finish(self, steps):
        steps.write({'state': 'done'})
        steps.production_id.workorder_ids.invalidate_recordset(['state'])

    def test_every_designed_product_can_take_all_three_optional_steps(self):
        """(client, 2026-12-23: "Add these 3 optional operations in all BoMs and and
        MOs has the operation Designing")"""
        after = ['Milling', 'Model Creation', 'Printing']
        for bom in self.env['mrp.bom'].search([('operation_ids.workcenter_id.name', '=', 'Designing')]):
            names = bom.operation_ids.mapped('workcenter_id.name')
            self.assertFalse([name for name in after if name not in names], bom.display_name)
        for xmlid in ('bom_zirconia_basic', 'bom_zirconia_premium', 'bom_metal_ceramic', 'bom_rpd', 'bom_hawleys'):
            names = self._names(self.env.ref('lab_masters.%s' % xmlid).operation_ids)
            at = names.index('Designing')
            self.assertEqual(names[at + 1:at + 4], after, xmlid)
            for name in after:
                self.assertEqual(names.count(name), 1, xmlid)
        names = self._names(self.env.ref('lab_masters.bom_zirconia_basic').operation_ids)
        self.assertEqual(names[names.index('Printing') + 1], 'Sintering', "then the furnace, as before")

    def test_adding_the_optional_steps_to_a_designed_product(self):
        crown = self._digital_bom('ZIRCONIA', self.ZIRCONIA_STEPS)
        coping = self._digital_bom('METAL CERAMIC', [('wc_designing', 10.0), ('wc_resin_printing', 3.0),
                                                     ('wc_light_curing', 2.0)])
        wax = self._wax_bom(8.0)
        before = {bom: self.Loader._floor_labour(bom) for bom in crown | coping | wax}
        self.assertEqual(self.Loader._floor_add_optional_steps(), 2)
        self.assertFalse(self.Loader._floor_add_optional_steps(), "a second run finds nothing")
        self.assertEqual(self._names(crown.operation_ids),
                         ['Cutting', 'Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing', 'Sintering'])
        self.assertEqual(self._names(coping.operation_ids),
                         ['Designing', 'Milling', 'Model Creation', 'Printing', 'Light Curing'])
        self.assertNotIn('Milling', wax.operation_ids.mapped('workcenter_id.name'),
                         "a product that is not designed keeps its own route")
        for bom, labour in before.items():
            self.assertAlmostEqual(self.Loader._floor_labour(bom), labour, places=2, msg="no minutes, no cost")
        for bom in crown | coping:
            self.assertEqual(bom.operation_ids.mapped('name'), bom.operation_ids.mapped('workcenter_id.name'))
            self.assertEqual(len(set(bom.operation_ids.mapped('sequence'))), len(bom.operation_ids),
                             "no two steps share a number")

    def test_a_job_still_to_be_designed_gets_the_optional_steps(self):
        bom = self._digital_bom('ZIRCONIA', self.ZIRCONIA_STEPS)
        job = self._confirmed(bom)
        self.Loader._floor_add_optional_steps()
        self.assertFalse(self.Loader.add_open_optional_steps(productions=job))
        self.assertFalse(self.Loader.add_open_optional_steps(productions=job), "and only once")
        job.invalidate_recordset()
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'), self._names(bom.operation_ids))
        self.assertEqual(steps[0].state, 'ready')
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier,
                             "%s waits for %s" % (later.name, earlier.name))
            self.assertEqual(later.state, 'blocked', later.name)
        self.assertEqual(steps.operation_id, bom.operation_ids, "each step is its operation's")
        self.assertEqual(len(set(steps.mapped('sequence'))), len(steps), "no two steps share a number")
        self.assertFalse(job.is_outdated_bom)

    def test_a_designed_job_waiting_at_milling_gets_the_other_two(self):
        """A case that came as a scan is designed first, before its model is cut:
        it stands at Milling, and Milling's hand-on is where the two are chosen."""
        job = self._confirmed(self._digital_bom('ZIRCONIA', self.ZIRCONIA_STEPS))
        self._finish(self._step_at(job, 'Designing'))
        self.assertEqual(self._step_at(job, 'Milling').state, 'ready')
        self.Loader._floor_add_optional_steps()
        self.assertFalse(self.Loader.add_open_optional_steps(productions=job))
        job.invalidate_recordset()
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'),
                         ['Cutting', 'Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing', 'Sintering'])
        milling, creation, printing, sintering = steps[3:]
        self.assertEqual(creation.blocked_by_workorder_ids, milling)
        self.assertEqual(printing.blocked_by_workorder_ids, creation)
        self.assertEqual(sintering.blocked_by_workorder_ids, printing)
        self.assertEqual((steps[0].state, milling.state, creation.state, printing.state, sintering.state),
                         ('ready', 'ready', 'blocked', 'blocked', 'blocked'))
        self.assertFalse(job.is_outdated_bom)

    def test_a_job_past_the_choice_is_left_as_it_is(self):
        bom = self._digital_bom('ZIRCONIA', self.ZIRCONIA_STEPS)
        milled, moved_on, coping_bom = self._confirmed(bom), self._confirmed(bom), self._digital_bom(
            'METAL CERAMIC', [('wc_designing', 10.0), ('wc_model_creation', 0.0), ('wc_resin_printing', 3.0)])
        designed = self._confirmed(coping_bom)
        # milled already: Milling's hand-on, where the two are chosen, is behind it
        self._finish(self._step_at(milled, 'Designing') | self._step_at(milled, 'Milling'))
        # Milling never scanned, but the furnace has it
        self._finish(self._step_at(moved_on, 'Designing'))
        self._step_at(moved_on, 'Sintering').write({'state': 'progress'})
        # designed before Milling was a step: Designing's hand-on is behind it
        self._finish(self._step_at(designed, 'Designing'))
        self.Loader._floor_add_optional_steps()
        self.assertFalse(self.Loader.add_open_optional_steps(productions=milled | moved_on | designed))
        for job in milled | moved_on:
            self.assertEqual(self._names(job.workorder_ids),
                             ['Cutting', 'Scanning', 'Designing', 'Milling', 'Sintering'], job.name)
        self.assertEqual(self._names(designed.workorder_ids), ['Designing', 'Model Creation', 'Printing'])

    def test_a_step_taken_off_a_job_is_not_added_again(self):
        """A step closed as not needed stays on the job, cancelled: it was decided."""
        bom = self._digital_bom('METAL CERAMIC', [('wc_scanning', 5.0), ('wc_designing', 10.0), ('wc_milling', 0.0),
                                                  ('wc_sintering', 7.0)])
        job = self._confirmed(bom)
        self._finish(self._step_at(job, 'Designing'))
        self._step_at(job, 'Milling').write({'state': 'cancel'})
        self.Loader._floor_add_optional_steps()
        self.assertFalse(self.Loader.add_open_optional_steps(productions=job))
        self.assertEqual(self._names(job.workorder_ids), ['Scanning', 'Designing', 'Milling', 'Sintering'])

    def test_a_job_not_yet_designed_gets_whichever_it_lacks(self):
        bom = self._digital_bom('METAL CERAMIC', [('wc_scanning', 5.0), ('wc_designing', 10.0),
                                                  ('wc_model_creation', 0.0), ('wc_light_curing', 2.0)])
        job = self._confirmed(bom)
        self.Loader._floor_add_optional_steps()
        self.assertFalse(self.Loader.add_open_optional_steps(productions=job))
        job.invalidate_recordset()
        steps = job.workorder_ids.sorted(lambda w: (w.sequence, w.id))
        self.assertEqual(steps.mapped('workcenter_id.name'),
                         ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing', 'Light Curing'])
        for later, earlier in zip(steps[1:], steps[:-1]):
            self.assertEqual(later.blocked_by_workorder_ids, earlier)
        self.assertFalse(job.is_outdated_bom)
