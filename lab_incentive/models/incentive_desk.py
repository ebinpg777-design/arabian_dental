# -*- coding: utf-8 -*-
"""The incentive desk: one month, every executive on one screen.

Month-end used to be a list of sheets opened one by one. What accounts and a manager
actually do with a month is the same two things for each executive - type the rework
amount, look at the slabs and now and then pay one at another rate - so the desk puts
those boxes in a row per executive, under the bands of the rule that pays them, and
the figures move as they are typed. (client, 2026-12-17)

The desk writes nothing of its own: every box goes through the sheet's own methods,
which decide who may type what.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError
from odoo.tools.misc import format_date

from .incentive_sheet import ACCOUNTS_GROUP

LEFT_OUT_ROWS = 60


class LabIncentiveSheet(models.Model):
    _inherit = 'lab.incentive.sheet'

    @api.model
    def _desk_check(self):
        if not (self._is_incentive_manager() or self.env.user.has_group(ACCOUNTS_GROUP)):
            raise AccessError(_("The incentive desk is for accounts and incentive managers."))

    def _desk_row(self):
        self.ensure_one()
        rule = self.rule_id.sudo()
        money = self.currency_id.sudo().format
        collected = self.basis == 'collected'
        slabs = []
        for slab in self.sudo().slab_ids.sorted('amount_from'):
            row = slab._as_row()
            slabs.append({
                'id': slab.id, 'from': slab.amount_from, 'to': slab.amount_to or None,
                'band': self._band_text(row, money), 'type': slab.incentive_type,
                'percent': slab.incentive_type == 'percent',
                'value': slab.value, 'rule_value': slab.rule_value,
                'rule_label': self._rate_text(row, slab.rule_value),
                'edited': slab.edited, 'applied': slab.applied,
                'amount': slab.amount if slab.applied else 0.0,
                'incentive': slab.incentive if slab.applied else 0.0,
            })
        states = dict(self._fields['state']._description_selection(self.env))
        bases = dict(self._fields['basis']._description_selection(self.env))
        return {
            'id': self.id, 'name': self.name,
            'executive': self.executive_id.name, 'executive_id': self.executive_id.id,
            'state': self.state, 'state_label': states.get(self.state, ''),
            'locked': self.state in ('approved', 'paid'),
            'mine': self.executive_id == self.env.user,
            'basis': self.basis or '', 'basis_label': bases.get(self.basis, ''),
            'collected': collected, 'tax_included': self.tax_included,
            'rule_id': rule.id, 'rule': rule.name or '',
            'own_rule': bool(rule.executive_ids),
            'mode': self.slab_mode or rule.slab_mode or '',
            'received': self.collected_gross if collected else self.total_sales,
            'gst': self.collected_tax_amount if collected else 0.0,
            'counted': self.base_before_rework,
            'waiting': self.cheques_waiting_amount if collected else 0.0,
            'waiting_count': self.cheques_waiting_count if collected else 0,
            'deduct_rework': self.deduct_rework,
            'rework': self.rework_amount or 0.0, 'rework_note': self.rework_note or '',
            'rework_count': self.rework_count,
            'rework_reference': self.rework_reference or 0.0,
            'base': self.total_base,
            'slabs': slabs,
            'slab_amount': self.slab_amount or 0.0,
            'clinics': self.new_clinic_count, 'clinic_amount': self.new_clinic_amount or 0.0,
            'incentive': self.incentive_amount or 0.0,
            'rates_edited': self.rates_edited,
        }

    @api.model
    def desk_data(self, period=None):
        """Everything the desk shows for the month holding `period` (today's month
        when empty): the sheets as rows, grouped under the rule that pays them."""
        self._desk_check()
        today = fields.Date.context_today(self)
        first = (fields.Date.to_date(period) if period else today).replace(day=1)
        company = self.env.company
        sheets = self.search([('period', '=', first), ('company_id', '=', company.id)])
        rows = [sheet._desk_row()
                for sheet in sheets.sorted(lambda s: (s.executive_id.name or '').lower())]
        modes = {'flat': _('Flat'), 'telescopic': _('Telescopic')}
        groups, index = [], {}
        for row in rows:
            # one table per rule and set of bands: the columns are that rule's slabs
            key = (row['rule_id'], row['mode'], row['basis'],
                   tuple((slab['from'], slab['to'], slab['type']) for slab in row['slabs']))
            if key not in index:
                index[key] = {
                    'key': 'g%s' % len(index), 'rule': row['rule'], 'rule_id': row['rule_id'],
                    'own_rule': row['own_rule'], 'mode': row['mode'],
                    'mode_label': modes.get(row['mode'], ''),
                    'basis_label': row['basis_label'],
                    'bands': [{'band': slab['band'], 'rule_label': slab['rule_label']}
                              for slab in row['slabs']],
                    'rows': [],
                }
                groups.append(index[key])
            index[key]['rows'].append(row)
        manager = self._is_incentive_manager()
        currency = company.currency_id.sudo()
        # month-end's own choice matters only to a rule that leaves it to month-end
        rules = self.env['lab.incentive.rule'].sudo().search([
            ('company_id', '=', company.id), ('active', '=', True), ('date_from', '<=', first),
            '|', ('date_to', '=', False), ('date_to', '>=', first)])
        bases = dict(self._fields['basis']._description_selection(self.env))
        basis = self._incentive_basis()
        counts = {state: 0 for state in ('draft', 'computed', 'approved', 'paid')}
        for row in rows:
            counts[row['state']] += 1
        return {
            'period': fields.Date.to_string(first),
            'month': format_date(self.env, first, date_format='MMMM y'),
            'previous': fields.Date.to_string(first - relativedelta(months=1)),
            'next': fields.Date.to_string(first + relativedelta(months=1)),
            'running': first == today.replace(day=1),
            'future': first > today.replace(day=1),
            'currency': {'symbol': currency.symbol or '', 'position': currency.position,
                         'digits': currency.decimal_places},
            'can': {'rates': manager, 'approve': manager, 'rework': True},
            'basis': basis,
            'ask_basis': not rules or 'default' in rules.mapped('basis'),
            'bases': [{'key': key, 'label': label} for key, label in bases.items()],
            'groups': groups,
            'counts': counts,
            'sheets': len(rows),
        }

    def desk_update(self, changes):
        """One thing typed or pressed on a row of the desk; the month comes back."""
        self.ensure_one()
        self._desk_check()
        if 'rework' in changes:
            self.set_rework(changes['rework'], changes.get('rework_note'))
        for slab_id, value in (changes.get('rates') or {}).items():
            self.set_slab_rate(int(slab_id), value)
        if changes.get('reset_rates'):
            self.action_reset_rates()
        action = changes.get('action')
        if action == 'compute':
            self.action_compute()
        elif action == 'approve':
            self.action_approve()
        elif action == 'reset':
            self.action_reset_to_draft()
        return self.desk_data(self.period)

    @api.model
    def desk_generate(self, period, basis=None):
        """Month-end from the desk: a sheet for everyone with something in the month,
        computed - what was typed on the sheets already there is kept."""
        self._desk_check()
        first = fields.Date.to_date(period).replace(day=1)
        vals = {'period': first}
        if basis in ('invoiced', 'paid', 'collected'):
            vals['basis'] = basis
        self.env['lab.incentive.generate.wizard'].create(vals).action_generate()
        return self.desk_data(first)

    @api.model
    def desk_approve(self, period):
        """Approve every computed sheet of the month."""
        self._desk_check()
        first = fields.Date.to_date(period).replace(day=1)
        sheets = self.search([
            ('period', '=', first), ('company_id', '=', self.env.company.id),
            ('state', '=', 'computed')])
        sheets.action_approve()
        return self.desk_data(first)

    @api.model
    def desk_print(self, period):
        """The month's statements in one PDF."""
        self._desk_check()
        first = fields.Date.to_date(period).replace(day=1)
        sheets = self.search([('period', '=', first), ('company_id', '=', self.env.company.id),
                              ('state', '!=', 'draft')])
        if not sheets:
            return False
        return self.env.ref('lab_incentive.action_report_incentive_sheet').report_action(sheets)

    # ------------------------------------------------------------------ left out
    @api.model
    def desk_left_out(self, period):
        """The month's receipts that count for nobody, and why: so the gap between
        the lab's collection and the executives' is a list, not a question."""
        self._desk_check()
        first = fields.Date.to_date(period).replace(day=1)
        after = first + relativedelta(months=1)
        company = self.env.company
        money = company.currency_id.sudo().format
        label = lambda day: format_date(self.env, day, date_format='d MMM') if day else ''
        unowned = []
        rows = self._collection_rows(company, first, unowned=unowned)
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        Partner = self.env['res.partner'].sudo()

        def lines(items, who=''):
            return [{
                'receipt': item.get('receipt_ref') or '', 'date': label(item.get('receipt_date')),
                'clinic': Partner.browse(item.get('partner_id')).name or '',
                'invoice': item.get('invoice_ref') or '', 'who': who,
                'amount': money(item.get('amount') or 0.0),
            } for item in items]

        blocks = []
        # an invoice with no order behind it, or an order without a salesperson
        counted = [item for item in unowned if item['status'] == 'counted']
        if counted:
            blocks.append({
                'key': 'unowned', 'label': _("Invoices no executive sold"),
                'why': _("no order behind the invoice, or no salesperson on the order"),
                'count': len(counted), 'amount': money(sum(i['amount'] for i in counted)),
                'rows': lines(counted[:LEFT_OUT_ROWS])})
        # sold by someone who is no longer a user of the lab
        gone, gone_total = [], 0.0
        for user in Users.browse(list(rows)).filtered(lambda u: not u.active or u.share):
            items = [item for item in rows[user.id] if item['status'] == 'counted']
            gone += [(item, user.name) for item in items]
            gone_total += sum(item['amount'] for item in items)
        if gone:
            blocks.append({
                'key': 'gone', 'label': _("Sold by someone no longer active"),
                'why': _("the salesperson of the order is archived"),
                'count': len(gone), 'amount': money(gone_total),
                'rows': [line for item, name in gone[:LEFT_OUT_ROWS]
                         for line in lines([item], name)]})
        # discounts and write-offs booked as receipts
        written = [item for items in rows.values() for item in items
                   if item['status'] == 'adjustment']
        if written:
            blocks.append({
                'key': 'adjustment', 'label': _("Discounts booked as receipts"),
                'why': _("the other side is an income or expense account: not money"),
                'count': len(written), 'amount': money(sum(i['amount'] for i in written)),
                'rows': lines(written[:LEFT_OUT_ROWS])})
        # money received and not matched to any invoice yet
        open_lines = self.env['account.move.line'].sudo().search([
            ('move_id.origin_payment_id.payment_type', '=', 'inbound'),
            ('move_id.origin_payment_id.partner_type', '=', 'customer'),
            ('move_id.state', '=', 'posted'), ('company_id', '=', company.id),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('date', '>=', first), ('date', '<', after),
            ('reconciled', '=', False), ('amount_residual', '<', 0)], order='date, id')
        if open_lines:
            blocks.append({
                'key': 'unmatched', 'label': _("Received, not matched to an invoice"),
                'why': _("counts on the date of the invoice it is matched to"),
                'count': len(open_lines),
                'amount': money(-sum(open_lines.mapped('amount_residual'))),
                'rows': [{
                    'receipt': line.move_id.name or '', 'date': label(line.date),
                    'clinic': line.partner_id.name or '', 'invoice': '', 'who': '',
                    'amount': money(-line.amount_residual),
                } for line in open_lines[:LEFT_OUT_ROWS]]})
        return {'month': format_date(self.env, first, date_format='MMMM y'),
                'blocks': blocks, 'limit': LEFT_OUT_ROWS}
