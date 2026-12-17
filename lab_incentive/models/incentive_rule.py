# -*- coding: utf-8 -*-
"""The slab table: what percentage an executive earns at what level of monthly sales
(R19). Kept as data, not code, so a lab that changes its scheme does not need a
module upgrade.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

INCENTIVE_SHEET_BASES = [
    ('invoiced', 'Billed'),
    ('paid', 'Billed and paid'),
    ('collected', 'Collected (a cheque when it clears)'),
]
# a rule may count on its own basis, or follow what month-end chose
RULE_BASES = [('default', 'As chosen at month-end')] + INCENTIVE_SHEET_BASES


class LabIncentiveRule(models.Model):
    _name = 'lab.incentive.rule'
    _description = 'Incentive Rule'
    _order = 'date_from desc, id desc'

    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', default=lambda s: s.env.company,
                                 required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    active = fields.Boolean(default=True)
    date_from = fields.Date(required=True, default=fields.Date.context_today)
    date_to = fields.Date()
    slab_mode = fields.Selection(
        [('flat', 'Flat — the slab reached applies to the whole base'),
         ('telescopic', 'Telescopic — each slab applies to its own band')],
        default='flat', required=True,
        help="Flat: ₹80,000 of sales at a 5% slab (₹50k+) earns 5% on the full "
             "₹80,000. Telescopic: it earns the lower slab's rate on the first band "
             "and 5% only on the amount past ₹50,000.")
    slab_ids = fields.One2many('lab.incentive.rule.slab', 'rule_id', string='Slabs')

    # Whose rule this is. Executives do not all earn on the same terms: one named
    # here is paid by this rule, everyone not named on any rule by the one that
    # names nobody. (client, 2026-12-17)
    executive_ids = fields.Many2many(
        'res.users', 'lab_incentive_rule_user_rel', 'rule_id', 'user_id',
        string='Executives', domain=[('share', '=', False)],
        help="Who this rule pays. Leave empty for the general rule: everyone who has "
             "no rule of their own.")
    # What the rule counts, said on the rule and not in the code. (client, 2026-12-17)
    basis = fields.Selection(
        RULE_BASES, string='Count On', default='default', required=True,
        help="As chosen at month-end: what Generate Incentive Sheets is set to. Or this "
             "rule's own: Billed, Billed and paid, or Collected - the money received, a "
             "cheque in the month it clears; discounts, credit notes and write-offs are "
             "never money.")
    collected_tax = fields.Selection(
        [('excluded', 'Taken out'), ('included', 'Counted')],
        string='GST in the Money Received', default='excluded', required=True,
        help="On the Collected basis. Taken out: the incentive is paid on the money "
             "received less the GST in it. Counted: on the full amount received.")
    deduct_rework = fields.Boolean(
        'Deduct Reworks', default=True,
        help="The month's rework amount, entered on the sheet by accounts, is taken off "
             "the total before the slabs are applied.")
    # Opening a door is the other half of the job.
    #
    # The slabs reward what an executive SELLS, which rewards the round they inherited
    # as much as the work they did on it. A clinic that was not on the lab's books last
    # month is unambiguously theirs, and paying for it is how the lab asks for more of
    # them. Zero by default, so nothing changes for a lab that does not want it.
    # (client, 2026-08-27)
    new_clinic_bonus = fields.Monetary(
        string='Per New Clinic', currency_field='currency_id',
        help="Paid for each clinic the executive opened on their own route during the "
             "month, on top of whatever the sales slabs give. A clinic counts once, in "
             "the month it was registered.")

    # Most bought-in items at a given lab keep roughly the same share, and typing a
    # number on every one of them is not a plan. The product's own margin wins; this
    # answers "and everything else?". It sits on the rule, not on the company,
    # because a margin that changes next year should change with the scheme.
    # (Ortho, 2026-10-08)
    default_margin_pct = fields.Float(
        'Default Margin %',
        help="Used for a product set to 'Margin %' that carries no margin of its "
             "own. Set the ones that differ on the product itself.")

    @api.constrains('default_margin_pct')
    def _check_default_margin_pct(self):
        for rule in self:
            if not 0 <= rule.default_margin_pct <= 100:
                raise ValidationError(_(
                    "The default margin is a percentage of the sale value, so it "
                    "must be between 0 and 100 (%s).", rule.name))

    @api.constrains('executive_ids', 'date_from', 'date_to', 'active', 'company_id')
    def _check_one_rule_per_executive(self):
        """Two rules naming the same executive for the same days would leave the
        month to whichever was typed last."""
        for rule in self.filtered(lambda r: r.active and r.executive_ids):
            others = self.search([
                ('id', '!=', rule.id), ('company_id', '=', rule.company_id.id),
                ('active', '=', True), ('executive_ids', 'in', rule.executive_ids.ids)])
            for other in others:
                if rule.date_to and other.date_from > rule.date_to:
                    continue
                if other.date_to and rule.date_from > other.date_to:
                    continue
                names = ', '.join((rule.executive_ids & other.executive_ids).mapped('name'))
                raise ValidationError(_(
                    "%(names)s: already on the rule %(other)s for the same period. An "
                    "executive is paid by one rule at a time.", names=names, other=other.name))

    @api.model
    def _active_rule(self, company, on_date, executive=None):
        """The rule that pays `executive` on `on_date`: the one naming them, else the
        general rule (the one naming nobody). Without an executive, the general rule."""
        rules = self.search([
            ('company_id', '=', company.id), ('active', '=', True),
            ('date_from', '<=', on_date),
            '|', ('date_to', '=', False), ('date_to', '>=', on_date),
        ], order='date_from desc, id desc')
        if executive:
            own = rules.filtered(lambda r: executive in r.executive_ids)[:1]
            if own:
                return own
        return rules.filtered(lambda r: not r.executive_ids)[:1]

    def compute_incentive(self, base):
        """The rupee amount a given base earns under this rule's slabs."""
        return sum(step['result'] for step in self.explain(base) if step['applied'])

    @api.model
    def _slab_rows(self, mode, slabs, base):
        """What each slab does to `base` - the one calculation behind the rule, the
        sheet, the preview and every widget.

        `slabs`: dicts with amount_from, amount_to, incentive_type, value, in order.
        Returns a copy of each with `amount` (the part of the base it is applied to),
        `incentive` (what it gives) and `applied`.

        Flat: the one slab the base reached, on the whole base. Telescopic: each band
        on its own share. A band typed as "200,001 - 300,000" after "0 - 200,000"
        starts where the one before it ended: the rupee between them belongs to no
        band, and the amounts in the slabs would not add up to the base.
        """
        base = max(base or 0.0, 0.0)
        rows = [dict(slab, amount=0.0, incentive=0.0, applied=False) for slab in slabs]
        if not rows:
            return rows

        def give(row, amount):
            if row['incentive_type'] == 'fixed':
                return row['value']
            return amount * row['value'] / 100.0

        if mode == 'flat':
            if not base:
                return rows
            hit = [r for r in rows if r['amount_from'] <= base
                   and (not r['amount_to'] or base <= r['amount_to'])]
            chosen = hit[-1] if hit else ([r for r in rows if r['amount_from'] <= base] or [None])[-1]
            if chosen is not None:
                chosen.update(amount=base, incentive=give(chosen, base), applied=True)
            return rows
        previous_top = None
        for row in rows:
            floor = row['amount_from']
            if previous_top is not None and 0 < floor - previous_top <= 1:
                floor = previous_top
            top = row['amount_to'] or base
            band = max(min(base, top) - floor, 0.0)
            if band > 0:
                row.update(amount=band, incentive=give(row, band), applied=True)
            previous_top = row['amount_to'] or None
        return rows

    def explain(self, base):
        """Every step the slabs take on `base`, in slab order - the amount and the
        sheet's "How this was calculated" are both read from it, so they cannot
        disagree.

        Each step: the slab (`slab`), the part of the base it is applied to
        (`amount`), what it gives (`result`), and whether it counts (`applied`).
        Flat: the one slab the base reached, on the whole base. Telescopic: each band
        on its own share - the first band at its rate, the next at the next rate on
        what lies past the first, and so on; a band the base never reached is listed
        with nothing in it, so the reader sees how far away it is.
        """
        self.ensure_one()
        slabs = self.slab_ids.sorted('amount_from')
        rows = self._slab_rows(self.slab_mode, [slab._as_row() for slab in slabs], base)
        return [{'slab': slab, 'amount': row['amount'], 'result': row['incentive'],
                 'applied': row['applied']} for slab, row in zip(slabs, rows)]


class LabIncentiveRuleSlab(models.Model):
    _name = 'lab.incentive.rule.slab'
    _description = 'Incentive Slab'
    _order = 'amount_from'

    rule_id = fields.Many2one('lab.incentive.rule', required=True,
                              ondelete='cascade')
    amount_from = fields.Monetary(required=True, currency_field='currency_id')
    amount_to = fields.Monetary(
        currency_field='currency_id',
        help="Leave blank for no upper limit.")
    incentive_type = fields.Selection(
        [('percent', 'Percentage'), ('fixed', 'Fixed Amount')],
        default='percent', required=True)
    value = fields.Float(required=True)
    currency_id = fields.Many2one(related='rule_id.currency_id')

    @api.constrains('amount_from', 'amount_to')
    def _check_range(self):
        for slab in self:
            if slab.amount_to and slab.amount_to <= slab.amount_from:
                raise ValidationError(_(
                    "A slab's upper bound must be above its lower bound (%s).",
                    slab.rule_id.name))

    def _apply(self, amount):
        self.ensure_one()
        if self.incentive_type == 'fixed':
            return self.value
        return amount * self.value / 100.0

    def _as_row(self):
        self.ensure_one()
        return {'amount_from': self.amount_from, 'amount_to': self.amount_to,
                'incentive_type': self.incentive_type, 'value': self.value}
