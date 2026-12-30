# -*- coding: utf-8 -*-
"""Every product the lab makes is made on its category's route (models/category_boms.py)."""
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCategoryBoms(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Loader = cls.env['lab.masters.loader']
        Category = cls.env['product.category']

        def category(name):
            return Category.search([('name', '=ilike', name)], limit=1) or Category.create({'name': name})
        cls.cat = {name: category(name) for name in (
            'ZIRCONIA', 'METAL CERAMIC', 'ACRYLIC', 'ORTHODONTIC', 'IMPLANT PROSTHEIS', 'CERAMIC')}
        cls.other = Category.create({'name': 'ZZ OFFICE THINGS'})

    def _service(self, name, category, **values):
        """A Service as the lab's products were before the rule: the rule is run by hand below."""
        return self.env['product.template'].with_context(lab_no_category_bom=True).create(dict({
            'name': name, 'type': 'service', 'sale_ok': True, 'list_price': 100,
            'categ_id': (self.cat.get(category) or category).id}, **values))

    def _new(self, name, category, **values):
        """A product the office adds today: nobody runs anything for it."""
        return self.env['product.template'].create(dict({
            'name': name, 'type': 'service', 'sale_ok': True, 'list_price': 100,
            'categ_id': (self.cat.get(category) or category).id}, **values))

    def _route(self, product):
        return product.bom_ids.operation_ids.sorted('sequence').mapped('workcenter_id.name')

    def test_each_product_follows_its_category(self):
        cases = {
            'ZZ PREMIUM CERAMIC': ('METAL CERAMIC', 'Metal/Casting'),
            'ZZ MONOLITH': ('ZIRCONIA', 'Milling'),
            'ZZ BEGGS': ('ORTHODONTIC', 'Wire Bending'),
            'ZZ FLEXIBLE RPD': ('ACRYLIC', 'Flasking'),
            'ZZ RPD REPAIR': ('ACRYLIC', 'Flasking'),        # repairs: the full route
            # a tooth added to a denture already worn comes in alone: a repair too
            'ZZ FLEXI TOOTH ADDING': ('ACRYLIC', 'Flasking'),
            'ZZ MOCK TRAIL': ('METAL CERAMIC', 'Buildup'),
        }
        products = {name: self._service(name, category) for name, (category, _bench) in cases.items()}
        self.Loader.make_category_boms(self.env['product.template'].browse(
            [p.id for p in products.values()]))
        for name, (_category, bench) in cases.items():
            product = products[name]
            self.assertEqual(len(product.bom_ids), 1, name)
            self.assertIn(bench, self._route(product), name)
            self.assertEqual((product.type, product.is_storable), ('consu', False), name)
            self.assertIn(self.env.ref('stock.route_warehouse0_mto'), product.route_ids, name)
            self.assertFalse(product.bom_ids.bom_line_ids, "steps only, no components")

    def test_what_gets_no_job(self):
        products = [self._service(name, category) for name, category in (
            ('ZZ COURIER CHARGES', 'ZIRCONIA'), ('ZZ COURIER CHARGE', 'ACRYLIC'), ('ZZ STAPLER', self.other))]
        result = self.Loader.make_category_boms(self.env['product.template'].concat(*products))
        self.assertFalse(result['made'])
        for product in products:
            self.assertFalse(product.bom_ids, product.name)
            self.assertEqual(product.type, 'service', "%s is left as it was" % product.name)

    def test_the_name_does_not_keep_a_product_out_of_its_category(self):
        """Add-ons, material-cost lines, kits, implant parts, mock-ups and videos went
        through the lab with no job: most of their orders hold nothing else. They are
        made on their category's steps like everything beside them (client, 2026-12-31)."""
        cases = {
            'ZZ RPD ADDITIONAL PER UNIT': ('ACRYLIC', 'Flasking', None),
            'ZZ CLASP ADDING': ('ACRYLIC', 'Flasking', None),
            'ZZ IVOCLAR TEETH SET': ('ACRYLIC', 'Teeth Setting', None),
            'ZZ MESH CHARGE': ('ACRYLIC', 'Flasking', None),
            'ZZ BPS DENTURE (MATERIAL COST)': ('ACRYLIC', 'Flasking', None),
            'ZZ ADDING TOOTH': ('ORTHODONTIC', 'Wire Bending', None),
            'ZZ FACE BOW KIT': ('ORTHODONTIC', 'Wire Bending', None),
            'ZZ ALIGNER VIDEO': ('ORTHODONTIC', 'Acrylization', 'Wire Bending'),      # formed, no wire
            'ZZ CERAMIC (MATERIAL COST)': ('METAL CERAMIC', 'Buildup', None),
            'ZZ CUSTOMISED ABUTMENT': ('IMPLANT PROSTHEIS', 'Milling', 'Metal/Casting'),
            'ZZ COMPOSITE MOCKUP': ('CERAMIC', 'Sintering', 'Metal/Casting'),
            'ZZ WAX MOCK UP 3D MODEL': ('CERAMIC', 'Light Curing', 'Sintering'),      # a model
        }
        products = {name: self._service(name, category) for name, (category, _on, _off) in cases.items()}
        result = self.Loader.make_category_boms(self.env['product.template'].concat(*products.values()))
        self.assertEqual(len(result['made']), len(cases))
        for name, (_category, on, off) in cases.items():
            product = products[name]
            self.assertEqual(len(product.bom_ids), 1, name)
            self.assertEqual((product.type, product.is_storable), ('consu', False), name)
            self.assertIn(on, self._route(product), name)
            if off:
                self.assertNotIn(off, self._route(product), name)

    def test_the_routes_that_are_not_a_whole_sheet(self):
        model = self._service('ZZ PRINTED MODEL', 'ACRYLIC')
        tray = self._service('ZZ CD SPECIAL TRAY PER JAW', 'ACRYLIC')
        bite = self._service('ZZ CD BITE REGISTRATION PER JAW', 'ACRYLIC')
        essix = self._service('ZZ ESSIX HARD SPLINT', 'ORTHODONTIC')
        rme = self._service('ZZ BONDED RME WITH REVERSE PULL HEADGEAR KIT', 'ORTHODONTIC')
        implant = self._service('ZZ SCREW RETAINED IMPLANT', 'IMPLANT PROSTHEIS')
        coping = self._service('ZZ METAL COPING', 'CERAMIC')
        self.Loader.make_category_boms(model | tray | bite | essix | rme | implant | coping)
        # cured, then prepared like any model - at its own department's bench
        self.assertEqual(self._route(model), ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing', 'Light Curing',
                                              'Acrylic/Model Preparation', 'Final Check', 'Packing'])
        # every acrylic product starts on CAD/CAM (client, 2026-12-18)
        self.assertEqual(self._route(tray), ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing', 'Acrylic/Model Preparation', 'Special Tray',
                                             'Final Check', 'Packing'])
        self.assertEqual(self._route(bite), ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing', 'Acrylic/Model Preparation', 'Wax Bite',
                                             'Final Check', 'Packing'])
        self.assertNotIn('Wire Bending', self._route(essix))
        self.assertIn('Wire Bending', self._route(rme), "an RME is made, its kit aside")
        self.assertIn('Milling', self._route(implant), "an implant crown: the zirconia route")
        self.assertIn('Metal/Casting', self._route(coping), "metal: the full metal route")

    def test_a_second_run_leaves_a_product_with_a_bom_alone(self):
        product = self._service('ZZ GINGIVAL CERAMIC', 'METAL CERAMIC')
        self.Loader.make_category_boms(product)
        bom = product.bom_ids
        result = self.Loader.make_category_boms(product)
        self.assertEqual(product.bom_ids, bom)
        self.assertFalse(result['made'])

    def test_an_order_for_it_raises_its_job_on_its_route(self):
        product = self._service('ZZ BEGGS PER JAW', 'ORTHODONTIC')
        self.Loader.make_category_boms(product)
        partner = self.env['res.partner'].create({'name': 'ZZ Category Clinic'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [(0, 0, {'product_id': product.product_variant_id.id,
                                   'product_uom_qty': 1})]})
        order.action_confirm()
        jobs = self.env['mrp.production'].search([('sale_id', '=', order.id)])
        self.assertEqual(len(jobs), 1, "the order raised its job")
        self.assertEqual(jobs.workorder_ids.sorted('sequence').mapped('workcenter_id.name'),
                         ['Scanning', 'Designing', 'Milling', 'Model Creation', 'Printing',
                          'Orthodontic/Model Preparation', 'Wire Bending', 'Acrylization',
                          'Orthodontic/Trimming', 'Final Check', 'Packing'])

    def test_case_cost_shows_only_the_costed_routes(self):
        product = self._service('ZZ PMMA CROWN', 'METAL CERAMIC')
        self.Loader.make_category_boms(product)
        rows = self.env['lab.case.cost'].get_routes()['rows']
        self.assertNotIn(product.bom_ids.id, [row['bom_id'] for row in rows])

    # ---- a new product follows its category by itself (client, 2026-12-22)

    def test_a_new_service_is_made_in_production_when_it_is_saved(self):
        product = self._new('ZZ BUTTERFLY VENEER', 'ZIRCONIA')
        self.assertEqual((product.type, product.is_storable), ('consu', False))
        self.assertEqual(len(product.bom_ids), 1)
        self.assertEqual(product.bom_ids.code, 'ZR-%s' % product.id)
        self.assertIn('Milling', self._route(product))
        self.assertIn(self.env.ref('stock.route_warehouse0_mto'), product.route_ids)
        self.assertIn(self.env.ref('mrp.route_warehouse0_manufacture'), product.route_ids)
        self.assertTrue(product.message_ids.filtered(lambda m: 'Made in production' in (m.body or '')),
                        "the product says what was done to it")

    def test_new_goods_with_nothing_behind_them_are_made_too(self):
        product = self._new('ZZ EXPANSION WITH BALL END CLASP', 'ORTHODONTIC', type='consu', is_storable=False)
        self.assertEqual(len(product.bom_ids), 1)
        self.assertIn('Wire Bending', self._route(product))

    def test_its_first_order_raises_its_job(self):
        product = self._new('ZZ LOWER ABP', 'ORTHODONTIC')
        partner = self.env['res.partner'].create({'name': 'ZZ New Product Clinic'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [(0, 0, {'product_id': product.product_variant_id.id, 'product_uom_qty': 1})]})
        order.action_confirm()
        jobs = self.env['mrp.production'].search([('sale_id', '=', order.id)])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs.bom_id, product.bom_ids)

    def test_what_the_rule_leaves_is_left_when_saved(self):
        for name, category in (('ZZ COURIER CHARGES', 'ZIRCONIA'), ('ZZ STAPLER', self.other)):
            product = self._new(name, category)
            self.assertFalse(product.bom_ids, name)
            self.assertEqual(product.type, 'service', name)
            self.assertFalse(product.route_ids, name)

    def test_a_new_add_on_or_material_line_is_made_when_it_is_saved(self):
        for name, category, bench in (('ZZ BPS (MATERIAL COST)', 'ACRYLIC', 'Flasking'),
                                      ('ZZ CLASP ADDING', 'ACRYLIC', 'Flasking'),
                                      ('ZZ FACE BOW KIT', 'ORTHODONTIC', 'Wire Bending')):
            product = self._new(name, category)
            self.assertEqual(product.type, 'consu', name)
            self.assertEqual(len(product.bom_ids), 1, name)
            self.assertIn(bench, self._route(product), name)

    def test_an_order_with_an_extra_unit_line_raises_a_job_for_each_line(self):
        first = self._new('ZZ HIGH IMPACT RPD SINGLE UNIT', 'ACRYLIC')
        more = self._new('ZZ HIGH IMPACT RPD ADDITIONAL PER UNIT', 'ACRYLIC')
        partner = self.env['res.partner'].create({'name': 'ZZ Extra Unit Clinic'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [(0, 0, {'product_id': first.product_variant_id.id, 'product_uom_qty': 1}),
                           (0, 0, {'product_id': more.product_variant_id.id, 'product_uom_qty': 3})]})
        order.action_confirm()
        jobs = self.env['mrp.production'].search([('sale_id', '=', order.id)])
        self.assertEqual(sorted(jobs.mapped('product_qty')), [1, 3])
        self.assertEqual(jobs.mapped('product_id'), first.product_variant_id | more.product_variant_id)

    def test_goods_ticked_tracked_by_default_are_made_when_nobody_can_buy_them(self):
        """New Goods arrive with "Track Inventory" ticked here. One that cannot be
        purchased is not a material: it is something the lab makes."""
        product = self._new('ZZ FIXED TONGUE GUARD', 'ORTHODONTIC', type='consu', is_storable=True,
                            purchase_ok=False)
        self.assertEqual(len(product.bom_ids), 1)
        self.assertFalse(product.is_storable)
        self.assertIn('Wire Bending', self._route(product))

    def test_a_tracked_product_with_a_past_is_left_when_its_category_changes(self):
        product = self._new('ZZ TRACKED THING', self.other, type='consu', is_storable=True, purchase_ok=False)
        product.categ_id = self.cat['ORTHODONTIC']
        self.assertFalse(product.bom_ids)
        self.assertTrue(product.is_storable)

    def test_a_material_is_never_made(self):
        """Stock-tracked goods the lab buys, in a production category: what the benches use up."""
        teeth = self._new('ZZ IVOCLAR TEETH A3', 'ACRYLIC', type='consu', is_storable=True, purchase_ok=True)
        self.assertFalse(teeth.bom_ids)
        self.assertTrue(teeth.is_storable)
        # and it does not become something the lab makes when somebody stops tracking it
        teeth.is_storable = False
        self.assertFalse(teeth.bom_ids)
        bought = self._new('ZZ WELDING WIRE', 'METAL CERAMIC', type='consu', is_storable=False, sale_ok=False)
        self.assertFalse(bought.bom_ids, "not on sale: not something the lab makes for a doctor")

    def test_a_product_moved_into_a_production_category_follows_it(self):
        product = self._new('ZZ MARYLAND PMMA', self.other)
        self.assertFalse(product.bom_ids)
        product.categ_id = self.cat['METAL CERAMIC']
        self.assertEqual(product.type, 'consu')
        self.assertEqual(len(product.bom_ids), 1)
        self.assertIn('Metal/Casting', self._route(product))
        # one bill of materials is enough: another move leaves it alone
        bom = product.bom_ids
        product.categ_id = self.cat['ZIRCONIA']
        self.assertEqual(product.bom_ids, bom)

    def test_set_back_by_hand_it_stays(self):
        product = self._new('ZZ SMILE DESIGN', 'ZIRCONIA')
        self.assertEqual(product.type, 'consu')
        product.write({'type': 'service', 'name': 'ZZ SMILE DESIGN FEE'})
        self.assertEqual(product.type, 'service')

    def test_a_copy_of_a_made_product_is_made(self):
        product = self._new('ZZ HAWLEY', 'ORTHODONTIC')
        twin = product.copy()
        self.assertEqual(len(twin.bom_ids), 1)
        self.assertNotEqual(twin.bom_ids, product.bom_ids)
        self.assertEqual(self._route(twin), self._route(product))

    def test_an_office_user_can_add_the_product(self):
        """Whoever adds the product: no rights on bills of materials are asked of them."""
        user = self.env['res.users'].create({
            'name': 'ZZ Office', 'login': 'zz_office_products',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('product.group_product_manager').id])]})
        product = self.env['product.template'].with_user(user).create({
            'name': 'ZZ DISTAL SHOE', 'type': 'service', 'sale_ok': True,
            'categ_id': self.cat['ORTHODONTIC'].id})
        self.assertEqual(len(product.sudo().bom_ids), 1)
        self.assertEqual(product.type, 'consu')

    def test_a_missing_bench_does_not_stop_the_product_being_saved(self):
        self.env.ref('lab_masters.wc_wire_bending').active = False
        product = self._new('ZZ SPACE MAINTAINER', 'ORTHODONTIC')
        self.assertTrue(product.exists())
        self.assertFalse(product.bom_ids)
        self.assertEqual(product.type, 'service', "saved as it was typed")

