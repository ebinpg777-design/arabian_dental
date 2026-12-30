# -*- coding: utf-8 -*-
"""Work priced by the number of aligner trays.

Clear aligners are sold as one line of quantity 1, and what the doctor pays is
the number of trays - so many for the upper jaw, so many for the lower - times
a price per tray. Until now the counts lived in a note under the line
("U-14/L-12") and the unit price was worked back by hand: trays times the rate,
then the tax taken out, typed to the paisa. This puts the two counts on the
line, the rate on the product, and lets the line price itself.

The quantity stays 1: one case is one job, one delivery, one invoice line. Only
the unit price follows the trays.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare, float_round, formatLang


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    tray_priced = fields.Boolean(
        'Priced per Tray',
        help="Aligners: the order line asks how many upper and lower trays are "
             "made, and its price is the number of trays times the price per tray.")
    tray_price = fields.Float(
        'Price per Tray', digits='Product Price',
        help="What one tray is sold for. An order line can agree another rate.")
    tray_price_included = fields.Boolean(
        'Tray Price Includes Tax', default=True,
        help="On: the price per tray is what the doctor pays, tax included, and the "
             "line's unit price is worked back from it. Off: tax is added on top.")

    @api.constrains('tray_price')
    def _check_tray_price(self):
        for product in self:
            if product.tray_price < 0:
                raise ValidationError(_("The price per tray cannot be negative."))


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # Shows the Trays column of the lines only on an order that has such work.
    has_tray_lines = fields.Boolean(compute='_compute_has_tray_lines')

    @api.depends('order_line.product_id')
    def _compute_has_tray_lines(self):
        for order in self:
            order.has_tray_lines = any(order.order_line.mapped('product_id.tray_priced'))


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    tray_priced = fields.Boolean(related='product_id.tray_priced')
    tray_price_included = fields.Boolean(related='product_id.tray_price_included')
    tray_upper = fields.Integer('Upper Trays')
    tray_lower = fields.Integer('Lower Trays')
    tray_count = fields.Integer(
        'Trays', compute='_compute_tray_count', store=True)
    # The rate of THIS line: the product's own when the line is made, and kept
    # from then on, so a price list change next year does not rewrite what an
    # old order says. Six decimals, so a total agreed with the doctor (20,000
    # for 24 trays) can be written as the rate it is.
    tray_price = fields.Float(
        'Price per Tray', digits=(16, 6), compute='_compute_tray_price',
        store=True, readonly=False, precompute=True)
    tray_amount = fields.Monetary(
        'Trays Amount', compute='_compute_tray_figures',
        help="The number of trays times the price per tray.")
    tray_gap = fields.Monetary(
        'Off the Tray Price', compute='_compute_tray_figures',
        help="What the line bills, less the trays times the price per tray.")
    tray_off = fields.Boolean(
        compute='_compute_tray_figures',
        help="The unit price was typed by hand and is not the trays times the rate.")
    tray_unit_price = fields.Float(
        'Unit Price by Trays', digits='Product Price', compute='_compute_tray_figures',
        help="The unit price at which the line bills the trays times the rate.")

    @api.depends('tray_upper', 'tray_lower')
    def _compute_tray_count(self):
        for line in self:
            line.tray_count = (line.tray_upper or 0) + (line.tray_lower or 0)

    @api.depends('product_id')
    def _compute_tray_price(self):
        for line in self:
            product = line.product_id
            line.tray_price = product.tray_price if product.tray_priced else 0.0

    @api.constrains('tray_upper', 'tray_lower', 'tray_price')
    def _check_trays(self):
        for line in self:
            if line.tray_upper < 0 or line.tray_lower < 0:
                raise ValidationError(_("The number of trays cannot be negative."))
            if line.tray_price < 0:
                raise ValidationError(_("The price per tray cannot be negative."))

    # ------------------------------------------------------------ the arithmetic
    def _tray_currency(self):
        self.ensure_one()
        return (self.currency_id or self.company_id.currency_id
                or self.env.company.currency_id)

    def _tray_rate(self):
        """The price of one tray on this line: its own rate, or - on a line made
        before the product was priced per tray - the product's."""
        self.ensure_one()
        product = self.product_id
        if not product.tray_priced:
            return 0.0
        return self.tray_price or product.tray_price

    def _tray_target(self):
        """What the trays come to: the amount the line is meant to bill."""
        self.ensure_one()
        return self._tray_currency().round(self.tray_count * self._tray_rate())

    def _tray_drives_price(self):
        self.ensure_one()
        return bool(not self.display_type and self.product_id.tray_priced
                    and self.tray_count > 0 and self._tray_rate() > 0)

    def _tray_line_total(self, price_unit):
        """What this line bills with tax at `price_unit`, before any discount -
        worked out the way the line's own total is."""
        self.ensure_one()
        AccountTax = self.env['account.tax']
        company = self.company_id or self.env.company
        base_line = self._prepare_base_line_for_taxes_computation(
            price_unit=price_unit, discount=0.0)
        AccountTax._add_tax_details_in_base_line(base_line, company)
        AccountTax._round_base_lines_tax_details([base_line], company)
        return base_line['tax_details']['total_included_currency']

    def _tray_price_unit(self):
        """The unit price at which this line bills trays x rate.

        With a rate that includes tax the price cannot simply be divided out:
        each tax is rounded on the line, so a price a paisa either side of
        total / 1.05 can land the bill a paisa off. The few prices around that
        point are tried with the line's own tax computation and the one that
        bills the exact amount is taken - the nearest, where no price does.
        """
        self.ensure_one()
        currency = self._tray_currency()
        target = self._tray_target()
        quantity = self.product_uom_qty or 1.0
        digits = self.env['decimal.precision'].precision_get('Product Price')
        plain = target / quantity
        if not self.tray_price_included or not self.tax_ids:
            return float_round(plain, precision_digits=digits)
        billed = self._tray_line_total(plain)
        if not billed:
            return float_round(plain, precision_digits=digits)
        guess = plain * target / billed
        best = None
        # whole paise first, so the price reads like a price; finer only if the
        # quantity is not 1 and no whole-paisa price bills the amount
        fine = 10 ** -digits
        grids = [(currency.rounding, 6)]
        if float_compare(fine, currency.rounding, precision_digits=digits + 2) < 0:
            grids.append((fine, 30))
        for step, reach in grids:
            start = float_round(guess, precision_rounding=step)
            for k in sorted(range(-reach, reach + 1), key=abs):
                price = float_round(start + k * step, precision_digits=digits)
                if price < 0:
                    continue
                gap = currency.round(self._tray_line_total(price) - target)
                if not gap:
                    return price
                # the nearest; of two equally near, the one that does not bill
                # more than the trays come to
                rank = (abs(gap), gap > 0)
                if best is None or rank < best[0]:
                    best = (rank, price)
        return best[1] if best else float_round(guess, precision_digits=digits)

    @api.depends('tray_upper', 'tray_lower', 'tray_price', 'price_unit',
                 'product_uom_qty', 'tax_ids', 'product_id')
    def _compute_tray_figures(self):
        digits = self.env['decimal.precision'].precision_get('Product Price')
        for line in self:
            line.tray_amount = line.tray_gap = line.tray_unit_price = 0.0
            line.tray_off = False
            if not line._tray_drives_price():
                continue
            target = line._tray_target()
            price = line._tray_price_unit()
            line.tray_amount = target
            line.tray_unit_price = price
            # A line billed at nothing is free work (a rework, a trial), not a
            # slip of the hand.
            if not line.price_unit or not float_compare(
                    line.price_unit, price, precision_digits=digits):
                continue
            line.tray_off = True
            if line.tray_price_included and line.tax_ids:
                line.tray_gap = line._tray_line_total(line.price_unit) - target
            else:
                line.tray_gap = line.price_unit * (line.product_uom_qty or 1.0) - target

    # ------------------------------------------------------------ the price
    @api.depends('tray_upper', 'tray_lower', 'tray_price')
    def _compute_price_unit(self):
        """A line with trays is priced by its trays; every other line as before.

        Not on the taxes: a tax changed on the line for another reason must not
        quietly reprice it. A line that has been invoiced keeps its price, as
        any line does. Taking the trays off gives the line back to the product's
        own price.
        """
        by_trays = self.filtered(lambda line: line._tray_drives_price())
        super(SaleOrderLine, self - by_trays)._compute_price_unit()
        for line in by_trays:
            if not line.order_id or line.qty_invoiced > 0:
                continue
            line = line.with_context(sale_write_from_compute=True)
            price = line._tray_price_unit()
            values = {'price_unit': price, 'technical_price_unit': price}
            if not line.tray_price:
                # a line older than the product's tray price: it keeps the rate
                # it was priced at from here on
                values['tray_price'] = line._tray_rate()
            line.update(values)

    def action_tray_reprice(self):
        """Put a hand-typed price back to trays x rate."""
        for line in self.filtered(lambda l: l._tray_drives_price() and not l.qty_invoiced):
            price = line._tray_price_unit()
            line.with_context(sale_write_from_compute=True).write(
                {'price_unit': price, 'technical_price_unit': price})
        return True

    @api.model
    def tray_price_hint(self, product_id, partner_id=False, line_id=False):
        """The rates worth offering on the tray pad: the product's own, and what
        this customer was last charged per tray. Offered, never applied."""
        product = self.env['product.product'].browse(product_id).exists()
        hint = {
            'standard': product.tray_price if product.tray_priced else 0.0,
            'included': bool(product.tray_price_included),
            'last': False,
        }
        if product and partner_id:
            domain = [
                ('product_id', '=', product.id),
                ('order_partner_id', '=', partner_id),
                ('state', '=', 'sale'),
                ('tray_price', '>', 0),
                ('tray_count', '>', 0),
            ]
            if line_id:
                domain.append(('id', '!=', line_id))
            last = self.search(domain, order='id desc', limit=1)
            if last:
                hint['last'] = {
                    'rate': last.tray_price,
                    'order': last.order_id.name,
                    'trays': last.tray_count,
                }
        return hint

    def _tray_text(self):
        """"Upper 14 + Lower 12 = 26 trays", for a message or a print."""
        self.ensure_one()
        return tray_text(self.env, self.tray_upper, self.tray_lower)

    def _prepare_invoice_line(self, **optional_values):
        res = super()._prepare_invoice_line(**optional_values)
        if self.product_id.tray_priced and self.tray_count:
            res.update({
                'tray_upper': self.tray_upper,
                'tray_lower': self.tray_lower,
                'tray_price': self._tray_rate(),
            })
        return res


def tray_text(env, upper, lower):
    """The counts in words, in the language of `env`."""
    upper, lower = upper or 0, lower or 0
    total = upper + lower
    if not total:
        return ''
    if upper and lower:
        return env._("Upper %(upper)s + Lower %(lower)s = %(total)s trays",
                     upper=upper, lower=lower, total=total)
    if total == 1:
        return env._("Upper 1 tray") if upper else env._("Lower 1 tray")
    return env._("Upper %s trays", upper) if upper else env._("Lower %s trays", lower)


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    tray_upper = fields.Integer('Upper Trays')
    tray_lower = fields.Integer('Lower Trays')
    tray_price = fields.Float('Price per Tray', digits=(16, 6))

    def _tray_print(self):
        """What the invoice says under the description of tray work: the counts,
        and the rate only where the line really bills trays x rate."""
        self.ensure_one()
        text = tray_text(self.env, self.tray_upper, self.tray_lower)
        if not text:
            return ''
        trays = (self.tray_upper or 0) + (self.tray_lower or 0)
        currency = self.currency_id
        if self.tray_price and currency:
            amount = currency.round(trays * self.tray_price)
            included = self.product_id.tray_price_included
            billed = self.price_total if included else self.price_subtotal
            if not self.discount and currency.compare_amounts(billed, amount) == 0:
                rate = currency.round(self.tray_price)
                if currency.compare_amounts(rate * trays, amount) == 0:
                    text += self.env._(
                        " × %(rate)s per tray%(tax)s",
                        rate=formatLang(self.env, rate, currency_obj=currency),
                        tax=self.env._(" incl. tax") if included else '')
        return text
