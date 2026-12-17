# -*- coding: utf-8 -*-
"""Data for the slab-progress widget on the sheet form.

The sheet already shows the final number; what it does not show at a glance is WHY —
which slab was hit, how close the executive is to the next one, and what crossing it
would be worth. That is the "calculation widget" the client asked for: not a second
calculator, a window into the one the sheet already ran.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.tools.misc import format_date, formatLang


class LabIncentiveSheet(models.Model):
    _inherit = 'lab.incentive.sheet'

    slab_widget_data = fields.Json(compute='_compute_slab_widget_data')

    @api.depends('rule_id', 'total_base', 'total_sales', 'slab_amount', 'new_clinic_count',
                 'new_clinic_amount', 'incentive_amount', 'line_ids.incentive_basis',
                 'slab_ids.value', 'slab_ids.amount', 'slab_ids.incentive', 'state',
                 'rework_amount', 'rework_note', 'rework_count', 'rework_reference',
                 'deduct_rework', 'base_before_rework', 'collected_gross',
                 'collected_tax_amount', 'basis', 'tax_included')
    @api.depends_context('uid')
    def _compute_slab_widget_data(self):
        manager = self._is_incentive_manager()
        accounts = manager or self.env.user.has_group('account.group_account_manager')
        for sheet in self:
            # The slabs are read elevated: an executive may read the rule but not
            # the slab model (manager-only ACL). On Odoo 20 an unreadable one2many
            # reads back EMPTY, so the executive's own sheet said "No incentive
            # rule is active" while showing the amount that rule produced.
            rule = sheet.rule_id.sudo()
            own = sheet.sudo().slab_ids.sorted('amount_from')
            if not rule or not (own or rule.slab_ids):
                sheet.slab_widget_data = {'slabs': [], 'base': 0.0, 'currency': ''}
                continue
            # elevated like the rule: how a currency is written is no secret, and an
            # executive without the accounting groups may not read res.currency
            money = sheet.currency_id.sudo().format
            base = sheet.total_base
            mode = sheet.slab_mode or rule.slab_mode
            # what the sheet itself applied - or, for a sheet computed before sheets
            # carried their slabs, the rule read again
            if own:
                plan = [dict(slab._as_row(), id=slab.id, rule_value=slab.rule_value,
                             amount=slab.amount, incentive=slab.incentive,
                             applied=slab.applied) for slab in own]
            else:
                plan = self.env['lab.incentive.rule']._slab_rows(
                    mode, [dict(slab._as_row(), id=False, rule_value=slab.value)
                           for slab in rule.slab_ids.sorted('amount_from')], base)
            open_sheet = sheet.state in ('draft', 'computed') and bool(sheet.id)
            mine = sheet.executive_id == self.env.user and not self.env.su
            rows = []
            for row in plan:
                top = row['amount_to'] or None
                reached = base >= row['amount_from'] and base > 0
                current = reached and (top is None or base <= top)
                if base <= row['amount_from']:
                    fill = 0.0
                elif top is None or base >= top:
                    fill = 100.0
                else:
                    fill = (base - row['amount_from']) * 100.0 / (top - row['amount_from'])
                percent = row['incentive_type'] == 'percent'
                rows.append({
                    'id': row['id'], 'from': row['amount_from'], 'to': top,
                    'band': sheet._band_text(row, money),
                    'label': sheet._rate_text(row, row['value']),
                    'rule_label': sheet._rate_text(row, row['rule_value']),
                    'type': row['incentive_type'], 'percent': percent,
                    'value': row['value'], 'rule_value': row['rule_value'],
                    'edited': abs(row['value'] - row['rule_value']) > 1e-9,
                    'reached': reached, 'current': current, 'fill': round(fill, 1),
                    'applied': row['applied'],
                    'amount': row['amount'] if row['applied'] else 0.0,
                    'amount_text': money(row['amount']) if row['applied'] else '',
                    'incentive_text': money(row['incentive']) if row['applied'] else '',
                })
            next_slab = next((r for r in rows if not r['reached']), None)
            collected = sheet.basis == 'collected'
            sheet.slab_widget_data = {
                'sheet_id': sheet.id or False,
                'state': sheet.state,
                'can': {
                    'rework': bool(accounts and open_sheet and not mine and sheet.deduct_rework),
                    'rates': bool(manager and open_sheet and not mine and own),
                },
                'slabs': rows,
                'base': base,
                'amount': sheet.incentive_amount,
                'currency_symbol': sheet.currency_id.sudo().symbol or '',
                'next_gap': (next_slab['from'] - base) if next_slab else None,
                'mode': mode,
                # The working, line by line (client, 2026-10-08: a telescopic figure
                # with only its slabs beside it "makes confusion")
                'steps': sheet._calculation_steps(rows, base, money),
                'mode_note': sheet._calculation_note(mode),
                'base_text': money(base),
                'base_note': sheet._base_note(money),
                'slab_text': money(sheet.slab_amount or 0.0),
                'rates_edited': any(r['edited'] for r in rows),
                # the way from the month's money to the base the slabs are applied to
                'chain': sheet._calculation_chain(money, collected),
                'rework': {
                    'deduct': sheet.deduct_rework,
                    'amount': sheet.rework_amount or 0.0,
                    'text': money(sheet.rework_amount or 0.0),
                    'note': sheet.rework_note or '',
                    'count': sheet.rework_count,
                    'reference': sheet.rework_reference or 0.0,
                    'reference_text': money(sheet.rework_reference or 0.0),
                },
                'clinics': {
                    'count': sheet.new_clinic_count,
                    'each': money(rule.new_clinic_bonus or 0.0),
                    'total': money(sheet.new_clinic_amount or 0.0),
                } if (sheet.new_clinic_count or rule.new_clinic_bonus) else None,
                'total_text': money(sheet.incentive_amount or 0.0),
            }

    def _band_text(self, row, money):
        """A slab's band in words. Whole amounts are written without their paise: a
        band is a threshold, and four of them head the columns of the desk."""
        currency = (self.currency_id or self.env.company.currency_id).sudo()

        def short(value):
            if abs(value - round(value)) < 0.005:
                # (elevated, like the currency: an executive may not read res.lang)
                return formatLang(currency.env, value, currency_obj=currency,
                                  rounding_unit='units')
            return money(value)
        if row['amount_to']:
            return '%s – %s' % (short(row['amount_from']), short(row['amount_to']))
        return _('%s and above', short(row['amount_from']))

    def _rate_text(self, row, value):
        if row['incentive_type'] == 'percent':
            return '%s%%' % ('%g' % value)
        return '%s fixed' % self.currency_id.sudo().format(value)

    def _calculation_chain(self, money, collected):
        """The boxes between the month's money and the base: what came in, the GST in
        it, what was counted, the reworks taken off, the base."""
        self.ensure_one()
        chain = []
        # (a sheet computed before the receipts carried their GST has no Received
        # figure to show: it starts at what was collected)
        if collected and not (self.collected_gross or not self.total_sales):
            chain.append({'key': 'counted', 'label': _('Collected'),
                          'text': money(self.total_sales), 'sub': _('before GST')})
        elif collected:
            chain.append({'key': 'received', 'label': _('Received'),
                          'text': money(self.collected_gross),
                          'sub': _('cash, bank and cheques cleared')})
            chain.append({'key': 'gst', 'label': _('GST in it'),
                          'text': money(self.collected_tax_amount),
                          'sign': '' if self.tax_included else '−',
                          'sub': _('counted') if self.tax_included else _('taken out')})
            chain.append({'key': 'counted', 'label': _('Collected'),
                          'text': money(self.total_sales), 'sign': '=',
                          'sub': _('with GST') if self.tax_included else _('before GST')})
        else:
            chain.append({'key': 'counted', 'label': _('Billed'),
                          'text': money(self.total_sales),
                          'sub': _('paid invoices, less credit notes') if self.basis == 'paid'
                          else _('less credit notes')})
        if abs(self.base_before_rework - self.total_sales) > 0.005:
            chain.append({'key': 'own', 'label': _('On own base'),
                          'text': money(self.base_before_rework), 'sign': '→',
                          'sub': _('incentive price or margin')})
        if self.deduct_rework:
            chain.append({'key': 'rework', 'label': _('Reworks'),
                          'text': money(self.rework_amount or 0.0), 'sign': '−',
                          'sub': self.rework_note or ''})
        chain.append({'key': 'base', 'label': _('Base'), 'text': money(self.total_base),
                      'sign': '=', 'sub': _('what the slabs pay on')})
        return chain

    def _base_note(self, money):
        """Why the base is not the amount billed, when it is not: the lines whose
        product is counted on its incentive price or the lab's margin on it.
        (Ortho, 2026-10-08)"""
        own = self.line_ids.filtered(lambda l: (l.incentive_basis or 'sale') != 'sale')
        if not own:
            return ''
        labels = {'price': _('incentive price'), 'margin_pct': _('margin %'),
                  'margin_amount': _('margin per unit')}
        counts = {}
        for line in own:
            counts[line.incentive_basis] = counts.get(line.incentive_basis, 0) + 1
        parts = ', '.join('%s %s' % (n, labels.get(basis, basis))
                          for basis, n in counts.items())
        if self.basis == 'collected':
            return _("Collected %(collected)s before tax. The base is %(base)s because "
                     "%(count)s line(s) count on their own base, not the amount collected "
                     "(%(parts)s).", collected=money(self.total_sales),
                     base=money(self.total_base), count=len(own), parts=parts)
        return _("Billed %(billed)s. The base is %(base)s because %(count)s line(s) "
                 "count on their own base, not the amount billed (%(parts)s).",
                 billed=money(self.total_sales), base=money(self.total_base),
                 count=len(own), parts=parts)

    def _calculation_note(self, mode):
        if mode == 'telescopic':
            return _("Telescopic: each band of the base is paid at its own rate, and the "
                     "results are added up.")
        return _("Flat: the slab the base reached is applied to the whole base.")

    def _calculation_steps(self, rows, base, money):
        """The rows of "How this was calculated": what each slab did to the base."""
        steps = []
        for row in rows:
            if not row['applied']:
                working = _('not reached') if base < row['from'] else _('not applied')
            elif row['percent']:
                working = '%s × %s' % (row['amount_text'], row['label'])
            else:
                working = row['label']
            steps.append({
                'band': row['band'], 'rate': row['label'], 'working': working,
                'amount': row['amount_text'], 'result': row['incentive_text'],
                'applied': row['applied'],
                # paid at a rate set on the sheet: the rule's own, to say so
                'rule_rate': row['rule_label'] if row['edited'] else '',
            })
        return steps


class LabIncentiveSheetCollectionWidget(models.Model):
    """Data for the receipts widget: the month's money at a glance, and every cheque's
    journey - received, deposited, cleared or bounced - against the month, so nobody has
    to work out from dates why a cheque did or did not count."""
    _inherit = 'lab.incentive.sheet'

    collection_widget_data = fields.Json(compute='_compute_collection_widget_data')

    @api.depends('basis', 'period', 'collection_ids', 'total_sales',
                 'collected_cash_bank', 'collected_cheques', 'cheques_waiting_amount',
                 'cheques_bounced_amount', 'taken_back_amount')
    def _compute_collection_widget_data(self):
        for sheet in self:
            if sheet.basis != 'collected' or not sheet.period:
                sheet.collection_widget_data = {}
                continue
            sheet.collection_widget_data = sheet._collection_widget_payload()

    def _collection_widget_payload(self):
        self.ensure_one()
        money = self.currency_id.sudo().format
        first = self.period.replace(day=1)
        last = first + relativedelta(months=1, days=-1)
        span = (last - first).days + 1
        rows = self.sudo().collection_ids

        def at(day):
            """Where `day` falls on the month's bar, 0-100, clamped at its ends."""
            if not day:
                return None
            return max(0.0, min(100.0, ((day - first).days + 0.5) * 100.0 / span))

        def label(day):
            return format_date(self.env, day, date_format='d MMM') if day else ''

        cheques = {}
        for row in rows.filtered('cheque_id'):
            entry = cheques.setdefault(row.cheque_id.id, {
                'id': row.cheque_id.id, 'number': row.cheque_number,
                'clinic': row.partner_id.name or '', 'bank': row.cheque_bank or '',
                'status': row.status, 'note': row.note or '',
                'invoices': [], 'amount': 0.0, 'counted': 0.0,
                'events': [],
            })
            entry['amount'] += row.amount
            entry['counted'] += row.counted_amount
            entry['invoices'].append(row.invoice_ref)
            if not entry['events']:
                for kind, day in (('received', row.receipt_date), ('deposited', row.deposit_date),
                                  ('cleared', row.clear_date), ('bounced', row.bounce_date)):
                    if not day:
                        continue
                    entry['events'].append({
                        'kind': kind, 'pos': at(day), 'label': label(day),
                        'before': day < first, 'after': day > last,
                    })
        journeys = []
        for entry in sorted(cheques.values(), key=lambda e: (
                {'counted': 0, 'taken_back': 1, 'pending': 2, 'later': 3}.get(e['status'], 4),
                e['events'][0]['pos'] if e['events'] else 0)):
            entry['amount_text'] = money(entry['amount'])
            entry['counted_text'] = money(entry['counted']) if entry['counted'] else ''
            entry['invoices'] = ', '.join(sorted(set(entry['invoices'])))
            entry['status_label'] = dict(self.env['lab.incentive.collection']._fields[
                'status']._description_selection(self.env)).get(entry['status'], '')
            journeys.append(entry)

        cash = rows.filtered(lambda r: r.status == 'counted' and r.mode != 'cheque')
        return {
            'month': format_date(self.env, first, date_format='MMMM y'),
            'month_start': label(first), 'month_end': label(last),
            'tiles': [
                {'key': 'total', 'label': _('Counted this month'),
                 'value': money(self.total_sales),
                 'sub': _('before tax, what the slabs pay on'), 'tone': 'main'},
                {'key': 'cash', 'label': _('Cash & bank'),
                 'value': money(self.collected_cash_bank),
                 'sub': _('%s receipt(s)', len(cash.payment_id)), 'tone': 'ok'},
                {'key': 'cleared', 'label': _('Cheques cleared'),
                 'value': money(self.collected_cheques),
                 'sub': _('%(count)s cheque(s), %(earlier)s received earlier',
                          count=self.cheques_cleared_count,
                          earlier=money(self.collected_earlier)), 'tone': 'ok'},
                {'key': 'waiting', 'label': _('Not cleared - not counted'),
                 'value': money(self.cheques_waiting_amount),
                 'sub': _('%s cheque(s), each counts in the month it clears',
                          self.cheques_waiting_count), 'tone': 'wait'},
                {'key': 'bounced', 'label': _('Bounced'),
                 'value': money(self.cheques_bounced_amount),
                 'sub': (_('%s taken back from an earlier month', money(self.taken_back_amount))
                         if self.taken_back_amount else
                         _('%s cheque(s)', self.cheques_bounced_count)), 'tone': 'bad'},
            ],
            'cheques': journeys,
        }
