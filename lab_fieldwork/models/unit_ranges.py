# -*- coding: utf-8 -*-
"""One price for a range of units.

A partial denture in some materials is not priced by the unit: one product is the
denture of a single tooth, another of two, another of three to five, of six to
eight, and the complete denture. The price is the denture's, whatever the number
of teeth inside the range. On the phone the quantity followed the teeth tapped, so
a denture of five teeth went to the office as five dentures - five times its
price - and somebody had to notice. (client, 2026-12-14: "Some of the products
have single price for multiple units. When executives add teeth it automatically
counts qty, it causes total price issue.")

Now the lab says which products are sold that way and the units each covers
(Unit Ranges), and a case line of such a product:

- is one denture per jaw, never one per tooth: the quantity is not asked;
- is the product of its family whose range holds the teeth tapped, so the
  executive picks any of them and taps the teeth;
- with teeth in both jaws is two dentures: one line per jaw, each by its own teeth.
"""
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

FDI = re.compile(r'\b[1-8][1-8]\b')
UPPER = '1256'      # FDI quadrants of the upper jaw (5, 6: the milk teeth)


def jaw_teeth(teeth):
    """(upper, lower) FDI teeth written in `teeth`, in the order they were written."""
    found = FDI.findall(teeth or '')
    return [t for t in found if t[0] in UPPER], [t for t in found if t[0] not in UPPER]


class LabUnitRange(models.Model):
    _name = 'lab.unit.range'
    _description = 'Unit Range (one price for several units)'
    _order = 'name, id'

    name = fields.Char(required=True, help="The work these products are the sizes of, "
                                           "e.g. the material of a partial denture.")
    active = fields.Boolean(default=True)
    line_ids = fields.One2many('lab.unit.range.line', 'range_id', string='Products')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)


class LabUnitRangeLine(models.Model):
    _name = 'lab.unit.range.line'
    _description = 'Unit Range Product'
    _order = 'range_id, units_from, sequence, id'

    range_id = fields.Many2one('lab.unit.range', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one(
        'product.product', string='Product', required=True, ondelete='cascade', index=True,
        domain="[('sale_ok', '=', True)]")
    units_from = fields.Integer('From (units)', default=1, required=True)
    units_to = fields.Integer(
        'To (units)', default=1,
        help="The most units this product's price covers. 0: any number from 'From' up.")
    list_price = fields.Float(related='product_id.list_price', string='Sales Price')
    active = fields.Boolean(related='range_id.active', store=True)

    _product_uniq = models.Constraint(
        'unique(product_id)',
        'This product is already in a unit range: a product has one range.')

    @api.constrains('units_from', 'units_to')
    def _check_units(self):
        for line in self:
            if line.units_from < 1 or (line.units_to and line.units_to < line.units_from):
                raise ValidationError(_(
                    "%(product)s: the units run from 1 or more up to a larger number "
                    "(or 0 for no upper end).", product=line.product_id.display_name))

    @api.depends('product_id', 'units_from', 'units_to')
    def _compute_display_name(self):
        for line in self:
            line.display_name = '%s (%s)' % (line.product_id.display_name or '', line._label())

    def _covers(self, count):
        self.ensure_one()
        return self.units_from <= count and (not self.units_to or count <= self.units_to)

    def _label(self):
        """How the range reads on a card: '3–5 units', '1 unit', '9+ units'."""
        self.ensure_one()
        if not self.units_to:
            return _("%s+ units", self.units_from)
        if self.units_to == self.units_from:
            return _("1 unit") if self.units_from == 1 else _("%s units", self.units_from)
        return _("%(low)s–%(high)s units", low=self.units_from, high=self.units_to)

    @api.model
    def _of(self, product):
        """The range line of `product`, if the lab sells it by a range."""
        if not product:
            return self.browse()
        return self.sudo().search([('product_id', '=', product.id)], limit=1)

    def _for_count(self, count):
        """The product of this line's family that `count` units are sold as: this
        one while it covers them, else the first of its family that does - and this
        one still when none does (the office sees the teeth and decides)."""
        self.ensure_one()
        if not count or self._covers(count):
            return self.product_id
        for sibling in self.range_id.line_ids:
            if sibling._covers(count):
                return sibling.product_id
        return self.product_id


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    lab_unit_range_info = fields.Char(
        'Sold by a Range', compute='_compute_lab_unit_range_info',
        help="This product is one price for a range of units (Field Work > "
             "Configuration > Unit Ranges): on a case its teeth are not counted as quantity.")

    def _compute_lab_unit_range_info(self):
        Range = self.env['lab.unit.range.line']
        for template in self:
            found = Range._of(template.product_variant_id)
            template.lab_unit_range_info = '%s · %s' % (found._label(), found.range_id.name) if found else False


class LabCaseLine(models.Model):
    _inherit = 'lab.case.line'

    # What the card says in place of the quantity: empty for work sold by the unit.
    unit_range_label = fields.Char(compute='_compute_unit_range_label')

    @api.depends('product_id')
    def _compute_unit_range_label(self):
        Range = self.env['lab.unit.range.line']
        for line in self:
            found = Range._of(line.product_id)
            line.unit_range_label = found._label() if found else False

    # ----------------------------------------------------------- as it is entered
    @api.onchange('teeth', 'product_id', 'ul')
    def _onchange_unit_range(self):
        """On the phone, at once: the teeth tapped choose the product of the family,
        and the quantity is the dentures, not the teeth."""
        for line in self:
            found = self.env['lab.unit.range.line']._of(line.product_id)
            if not found:
                continue
            upper, lower = jaw_teeth(line.teeth)
            if upper and lower:
                continue        # two dentures: split as the case is saved
            line.product_id = found._for_count(len(upper or lower))
            line.quantity = 1 if (upper or lower) or line.ul != 'ul' else 2

    # ------------------------------------------------------------- as it is saved
    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get('lab_unit_range_fit'):
            lines._lab_fit_unit_range()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if {'teeth', 'product_id', 'ul', 'quantity'} & set(vals) \
                and not self.env.context.get('lab_unit_range_fit'):
            self._lab_fit_unit_range()
        return result

    def _lab_fit_unit_range(self):
        """Whatever way the line was written - the phone, the quick entry, the
        office - a product sold by a range leaves here as one denture per jaw of
        the product its teeth say."""
        Range = self.env['lab.unit.range.line']
        Line = self.with_context(lab_unit_range_fit=True)
        for line in self.exists():
            found = Range._of(line.product_id)
            if not found:
                continue
            upper, lower = jaw_teeth(line.teeth)
            if upper and lower:
                # the lower denture is its own line; what is not a tooth number
                # (a remark typed with the teeth) stays on the first
                rest = [t for t in re.split(r'[\s,;/]+', line.teeth or '') if t and t not in lower]
                other = found._for_count(len(lower))
                Line.create({
                    'case_id': line.case_id.id, 'sequence': line.sequence,
                    'product_id': other.id, 'quantity': 1, 'ul': 'lower',
                    'colour_id': line.colour_id.id or False, 'teeth': ', '.join(lower),
                    'cast': line.cast or False, 'is_urgent': line.is_urgent,
                })
                said = _("%(product)s for both jaws: the upper (%(up)s teeth) and the "
                         "lower (%(low)s teeth) are a denture each.",
                         product=line.product_id.display_name, up=len(upper), low=len(lower))
                vals = {'teeth': ', '.join(rest), 'ul': 'upper', 'quantity': 1}
                count = len(upper)
            else:
                count = len(upper or lower)
                vals = {'quantity': 1 if count or line.ul != 'ul' else 2}
                said = False
            product = found._for_count(count)
            if product != line.product_id:
                vals['product_id'] = product.id
                said = said or _(
                    "%(count)s teeth: %(old)s entered, sold as %(new)s.",
                    count=count, old=line.product_id.display_name, new=product.display_name)
            if line.quantity != vals['quantity'] and not said:
                said = _("%(product)s is one price for the denture: %(qty)s entered, "
                         "counted as %(now)s.", product=line.product_id.display_name,
                         qty='%g' % line.quantity, now=vals['quantity'])
            changed = {name: value for name, value in vals.items()
                       if (line[name].id if name == 'product_id' else line[name] or False) != (value or False)}
            if changed:
                line.with_context(lab_unit_range_fit=True).write(changed)
            if said and (changed or (upper and lower)):
                line.case_id.message_post(body=said)
