# -*- coding: utf-8 -*-
"""A bill of materials for every product the lab makes, by its category.

Only the fifteen costed products had a bill of materials, so only they raised a
job: everything else the lab sells was a service, and an order for a Beggs
appliance or a PMMA crown never reached the floor. This gives every product of a
production category the steps its category is made on, and makes it a good that
is manufactured to order. (client, 2026-11-24)

The lab's answers that decide a product:

* Add-ons to an appliance on the same order - "ADDITIONAL PER UNIT", "CLASP
  ADDING", a set of teeth - get no job of their own: they are part of the
  appliance's job.
* Adding a tooth to a denture the patient already wears is a repair, sent in on
  its own: nearly every such order has no other job to ride on, and it went
  through the lab unseen. It walks the route of its category like any repair.
  (client, 2026-12-30; the office had made the product Goods by hand, which
  gives it no steps.) "ADDING TOOTH" on an orthodontic plate stays an add-on:
  it comes with its appliance.
* Repairs and relines walk the full route of their category.
* A printed or 3D model is a CAD/CAM job (scanning to light curing), whatever
  category the product sits in.
* In Implant Prosthesis and Ceramic, crowns go by material - metal on the full
  metal route, the rest (implant crowns, e.max, veneers) on the zirconia route;
  abutments, implant screws and composite mock-ups get no job. A mock trial is
  work of its own and follows its category (client, 2026-12-30).
* Charges, material-cost lines, videos and bought kits are not made here.

Operations only: the minutes are those of the costed product of the same route,
and no components are listed - a bill of materials with components is a costed
one (the Case Cost screen shows only those).

A product added later follows the same rule the moment it is saved (client,
2026-12-22): the office adds a new product as a Service, or as Goods with nothing
behind it, and its orders raised no job until somebody ran the list action for
it. See `ProductTemplate._lab_follow_category`.
"""
import logging
import re

from odoo import _, api, models
from odoo.exceptions import UserError

from .floor_layout import DIGITAL, ROUTES

_logger = logging.getLogger(__name__)

# The production categories and the route each one is made on. Matched on the
# category's own name, case and spaces ignored. 'by_material' is decided per product.
CATEGORY_ROUTE = {
    'ZIRCONIA': 'zirconia',
    'METAL CERAMIC': 'metal_ceramic',
    'FULL METAL CROWNS': 'full_metal',
    'ACRYLIC': 'acrylic',
    'ORTHODONTIC': 'orthodontic',
    'IMPLANT PROSTHEIS': 'by_material',
    'IMPLANT PROSTHESIS': 'by_material',
    'CERAMIC': 'by_material',
}

# Routes that are not a whole sheet. A printed model is a CAD/CAM job - no metal, no
# ceramic - and then a model like any other: it goes to model preparation once it is
# cured (client, 2026-11-26), the model bench of the product's own department
# (`_floor_model_bench_of`). A special tray and a bite registration are each ONE
# row of the acrylic sheet, sent and returned on their own before the denture.
EXTRA_ROUTES = {
    'model': ['scanning', 'designing', 'milling', 'model_creation', 'printing', 'light_curing', 'model_preparation',
              'scooping', 'blocking', 'final_check', 'packing'],
    # every acrylic product starts on CAD/CAM (client, 2026-12-18; floor_layout.DIGITAL)
    'special_tray': DIGITAL + ['acrylic_model_preparation', 'special_tray', 'final_check', 'packing'],
    'bite_registration': DIGITAL + ['acrylic_model_preparation', 'wax_bite', 'final_check', 'packing'],
}

# The costed product whose minutes a route borrows.
ROUTE_TIMES = {
    'zirconia': 'bom_zirconia_basic',
    'metal_ceramic': 'bom_metal_ceramic',
    'full_metal': 'bom_full_metal',
    'acrylic': 'bom_rpd',
    'orthodontic': 'bom_hawleys',
    'splint': 'bom_essix',
    'model': 'bom_metal_ceramic',
    'special_tray': 'bom_rpd',
    'bite_registration': 'bom_rpd',
}

ROUTE_CODE = {'zirconia': 'ZR', 'metal_ceramic': 'MC', 'full_metal': 'FM', 'acrylic': 'AC',
              'orthodontic': 'OR', 'splint': 'SP', 'model': 'MD', 'special_tray': 'ST',
              'bite_registration': 'BR'}

NOT_MADE = [
    (re.compile(r'COURIER|CHARGE'), 'a charge'),
    (re.compile(r'MATERIAL'), 'a material line'),
    (re.compile(r'VIDEO'), 'not made in the lab'),
    # a kit on its own is bought; an RME sold WITH a headgear kit is still made here
    (re.compile(r'^(?!.*\bR ?M ?E\b).*\bKITS?\b'), 'a bought kit'),
    (re.compile(r'ABUTMENT|ABUDMENT|IMPLANT SCREW'), 'a bought implant part'),
    (re.compile(r'MOCK ?UP|MOCKUP'), 'a mock-up'),
]
ADD_ON = re.compile(r'ADDITIONAL|ADDING|TEETH SET')
# ... except the repair that comes in alone, by the name the lab gives it
OWN_WORK = re.compile(r'TOOTH ADDING')
MODEL = re.compile(r'PRINTED MODEL|\b3 ?D +MODEL')
SPLINT = re.compile(r'ESSIX|SPLINT|ALIGN|ALIGHN|ORAL SCREEN|BLEACHING TRAY')
SPECIAL_TRAY = re.compile(r'SPECIAL TRAY')
BITE_REGISTRATION = re.compile(r'BITE REGISTRATION|BITE BLOCK|BITE RIM')


def _key(name):
    return ' '.join((name or '').upper().split())


class LabMastersLoader(models.AbstractModel):
    _inherit = 'lab.masters.loader'

    @api.model
    def _category_route_of(self, product):
        """(route key or False, why) for one product template."""
        name = _key(product.name)
        category = _key(product.categ_id.name)
        base = CATEGORY_ROUTE.get(category)
        if not base:
            return False, _('not a production category')
        for pattern, why in NOT_MADE:
            if pattern.search(name):
                return False, why
        if ADD_ON.search(name) and not OWN_WORK.search(name):
            return False, _('an add-on to an appliance on the same order')
        if MODEL.search(name):
            return 'model', _('a printed model')
        if base == 'by_material':
            return ('full_metal' if 'METAL' in name else 'zirconia'), _('by material')
        if base == 'orthodontic' and SPLINT.search(name):
            return 'splint', _('formed, no wire')
        if base == 'acrylic' and SPECIAL_TRAY.search(name):
            return 'special_tray', _('one row of the acrylic sheet')
        if base == 'acrylic' and BITE_REGISTRATION.search(name):
            return 'bite_registration', _('one row of the acrylic sheet')
        return base, _('its category')

    @api.model
    def _category_candidates(self):
        """Products of the production categories that are made, not kept in stock.

        Services (as everything sold was) and goods that are not stock-tracked.
        A stock-tracked product in these categories is a material - acrylic
        teeth, monomer - and is left alone.
        """
        Template = self.env['product.template'].sudo()
        return Template.search([('sale_ok', '=', True)]).filtered(self._is_category_candidate)

    @api.model
    def _is_category_candidate(self, product, new=False):
        """Whether the category rule looks at this product at all. `new`: it is being created."""
        if not (product.sale_ok and _key(product.categ_id.name) in CATEGORY_ROUTE) or product.bom_ids:
            return False
        if product.type == 'service' or (product.type == 'consu' and not product.is_storable):
            return True
        # "Track Inventory" is ticked for new Goods by default here, so a product the
        # office adds as Goods arrives tracked like a material. One that cannot be
        # purchased is not a material: nothing of it could ever be in stock. Only at
        # creation - a tracked product with a history is left to whoever keeps it.
        return bool(new and product.type == 'consu' and not product.purchase_ok)

    @api.model
    def _route_operations(self, route):
        """[(bench, minutes)] for a route, minutes borrowed from its costed product."""
        from .floor_layout import BENCHES
        keys = EXTRA_ROUTES.get(route) or ROUTES[route]
        xmlid_of = {key: xmlid for key, xmlid, *_rest in BENCHES}
        source = self.env.ref('lab_masters.%s' % ROUTE_TIMES[route], raise_if_not_found=False)
        minutes = {}
        if source:
            for op in source.operation_ids:
                minutes.setdefault(op.workcenter_id.id, op.time_cycle_manual)
        steps = []
        for key in keys:
            bench = self.env.ref('lab_masters.%s' % xmlid_of[key], raise_if_not_found=False)
            if not bench or not bench.active:
                raise UserError(_("The work centre for %s is missing or archived.", key))
            # a printed model's preparation has never been timed: no minutes, as on
            # the models already in the list - not the crown's model preparation
            timed = not (route == 'model' and key in ('model_preparation', 'scooping', 'blocking'))
            steps.append((bench, minutes.get(bench.id, 0.0) if timed else 0.0))
        return steps

    @api.model
    def make_category_boms(self, products=None, apply=True):
        """Give each product its category's bill of materials and make it a good.

        Returns {'made': [(product, route)], 'skipped': [(product, why)]}. With
        apply=False nothing is written: the same answer, for a review first.
        """
        products = products if products is not None else self._category_candidates()
        manufacture = self.env.ref('mrp.route_warehouse0_manufacture', raise_if_not_found=False)
        mto = self.env.ref('stock.route_warehouse0_mto', raise_if_not_found=False)
        routes = ((manufacture or self.env['stock.route']) | (mto or self.env['stock.route'])) \
            .filtered('product_selectable')
        operations = {}
        made, skipped = [], []
        for product in products.sudo():
            if product.bom_ids:
                skipped.append((product, _('has a bill of materials already')))
                continue
            route, why = self._category_route_of(product)
            if not route:
                skipped.append((product, why))
                continue
            made.append((product, route))
            if not apply:
                continue
            if route not in operations:
                operations[route] = self._route_operations(route)
            steps = operations[route]
            if route == 'model':
                # its own department's model bench, where it has one
                general = self.env.ref('lab_masters.wc_model_preparation')
                benches = self._floor_benches()
                own = self._floor_model_bench_of(product, benches)
                # Scooping and Blocking are Wax Up's: a model prepared at the
                # orthodontic or acrylic bench has its one step there
                wax_only = benches['scooping'] | benches['blocking']
                steps = [(own if bench == general else bench, minutes)
                         for bench, minutes in steps
                         if own == general or bench not in wax_only]
            if product.type != 'consu' or product.is_storable or \
                    set(routes.ids) - set(product.route_ids.ids):
                product.write({
                    'type': 'consu',
                    'is_storable': False,
                    'route_ids': [(4, r.id) for r in routes],
                })
            self.env['mrp.bom'].sudo().create({
                'product_tmpl_id': product.id,
                'product_qty': 1,
                'type': 'normal',
                'code': '%s-%s' % (ROUTE_CODE[route], product.id),
                'operation_ids': [(0, 0, {
                    'name': bench.name, 'workcenter_id': bench.id,
                    'sequence': index * 10, 'time_mode': 'manual',
                    'time_cycle_manual': minutes,
                }) for index, (bench, minutes) in enumerate(steps, start=1)],
            })
        if apply:
            _logger.info("lab_masters: %s products now made on their category's route, %s left "
                         "as they are", len(made), len(skipped))
        return {'made': made, 'skipped': skipped}

    @api.model
    def action_make_category_boms(self, product_ids):
        """The product list's action: the same rule, for the products selected."""
        products = self.env['product.template'].browse(product_ids)
        result = self.make_category_boms(products)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _("Bills of materials"),
                'message': _("%(made)s made on their category's route, %(left)s left as they are.",
                             made=len(result['made']), left=len(result['skipped'])),
                'type': 'success' if result['made'] else 'warning',
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class ProductTemplate(models.Model):
    """A new product follows its category from the moment it is saved."""
    _inherit = 'product.template'

    @api.model_create_multi
    def create(self, vals_list):
        products = super().create(vals_list)
        products._lab_follow_category(new=True)
        return products

    def write(self, vals):
        result = super().write(vals)
        if 'categ_id' in vals:
            self._lab_follow_category()
        return result

    def _lab_follow_category(self, new=False):
        """Make in production the products among `self` that the category rule makes.

        The rule's own candidates (`_is_category_candidate`): on sale, in a
        production category, a Service or Goods that are not stock-tracked (a tracked
        product there is a material - unless it is `new` and cannot be purchased), no
        bill of materials yet, and not a charge, a material line, a kit or an add-on
        by its name.

        Only when a product is created or moved to another category - a product
        somebody then sets back by hand stays as they set it, and unticking "Track
        Inventory" on a material never turns it into something the lab makes.
        Records a data file loads are left to the file. Returns the products made.
        """
        made = self.browse()
        context = self.env.context
        if context.get('lab_no_category_bom') or context.get('install_mode'):
            return made
        Loader = self.env['lab.masters.loader'].sudo()
        todo = self.sudo().filtered(
            lambda p: p.active and Loader._is_category_candidate(p, new=new) and Loader._category_route_of(p)[0])
        if not todo:
            return made
        try:
            with self.env.cr.savepoint():
                result = Loader.make_category_boms(todo)
        except UserError as error:
            # a bench of the route is missing: the product is saved as it was typed,
            # and the list action says why when somebody runs it
            _logger.warning("lab_masters: %s not made on the category's route: %s",
                            todo.mapped('display_name'), error)
            return made
        for product, _route in result['made']:
            bom = product.bom_ids[:1]
            product.message_post(
                body=_("Made in production: this product is in %(category)s, so it was saved as Goods "
                       "with the %(count)s steps of that category (bill of materials %(code)s). An order "
                       "for it now raises its job.",
                       category=product.categ_id.name, count=len(bom.operation_ids), code=bom.code or ''),
                subtype_xmlid='mail.mt_note')
            made |= product
        return made.with_env(self.env)
