# -*- coding: utf-8 -*-
"""The statement, computed once and rendered many ways.

Everything - the PDF, the Excel workbook, the e-mail, the monthly job and the portal -
asks this model for the same data structure, so a figure on the PDF is by construction
the figure in the spreadsheet and on the portal.

Data comes from posted ``account.move.line`` on receivable / payable accounts - the same
lines behind Odoo's Partner Ledger - so the statement always agrees with the books.
"""
import io
from collections import defaultdict
from datetime import date, timedelta

from odoo import _, api, fields, models
from odoo.tools import date_utils
from odoo.tools.misc import format_amount, format_date

STATEMENT_TYPES = [
    ('receivable', 'Receivable (customer)'),
    ('payable', 'Payable (vendor)'),
    ('both', 'Receivable and Payable'),
]
ACCOUNT_TYPES = {
    'receivable': ('asset_receivable',),
    'payable': ('liability_payable',),
    'both': ('asset_receivable', 'liability_payable'),
}
PERIOD_PRESETS = [
    ('this_month', 'This month'),
    ('last_month', 'Last month'),
    ('this_quarter', 'This quarter'),
    ('fiscal_year', 'Financial year to date'),
    ('last_12', 'Last 12 months'),
    ('custom', 'Custom'),
]
# the documents whose lines an item-wise statement lists
ITEM_DOCUMENTS = ('out_invoice', 'out_refund', 'in_invoice', 'in_refund', 'out_receipt', 'in_receipt')
AGEING_BUCKETS = [
    ('not_due', 'Not due', None, 0),
    ('d1_30', '1-30 days', 1, 30),
    ('d31_60', '31-60 days', 31, 60),
    ('d61_90', '61-90 days', 61, 90),
    ('d90p', '90+ days', 91, None),
]


class PartnerStatement(models.AbstractModel):
    _name = 'epg.partner.statement'
    _description = 'Partner Statement Engine'

    # ------------------------------------------------------------------ periods
    @api.model
    def period_dates(self, preset, company=None, today=None):
        """(date_from, date_to) for a preset. `custom` returns (None, None)."""
        today = today or fields.Date.context_today(self)
        company = company or self.env.company
        if preset == 'this_month':
            return date_utils.start_of(today, 'month'), date_utils.end_of(today, 'month')
        if preset == 'last_month':
            last = date_utils.start_of(today, 'month') - timedelta(days=1)
            return date_utils.start_of(last, 'month'), last
        if preset == 'this_quarter':
            return date_utils.start_of(today, 'quarter'), date_utils.end_of(today, 'quarter')
        if preset == 'fiscal_year':
            start, end = date_utils.get_fiscal_year(
                today, day=int(company.fiscalyear_last_day), month=int(company.fiscalyear_last_month))
            return start, today
        if preset == 'last_12':
            return today - timedelta(days=365), today
        return None, None

    # ------------------------------------------------------------------ core
    @api.model
    def _statement_accounts(self, options):
        """The accounts a statement is built from, as ids.

        Named explicitly rather than filtered through `account_id.account_type`:
        that path makes the planner join account_account and then probe
        account_move once per line - the same shape that cost the collections
        countback 5,70,000 buffer reads before it was measured out (2026-08-21).
        """
        return self.env['account.account'].sudo().search([
            ('account_type', 'in', ACCOUNT_TYPES[options['statement_type']]),
            ('company_ids', 'in', options['company'].id),
        ]).ids

    @api.model
    def _line_domain(self, partner, options, accounts=None):
        company = options['company']
        domain = [
            ('partner_id', 'in', partner.ids),
            ('parent_state', '=', 'posted'),
            ('account_id', 'in',
             accounts if accounts is not None else self._statement_accounts(options)),
            ('company_id', '=', company.id),
            # Filtered on the date the statement SHOWS, not the accounting date:
            # a migrated opening item carries its original document date and must
            # fall in the period it reads as. (client, 2026-08-27)
            ('statement_date', '<=', options['date_to']),
        ]
        if options.get('open_items_only'):
            domain += [('reconciled', '=', False)]
        domain += self._entered_domain(options)
        return domain

    @api.model
    def _entered_domain(self, options):
        """When the ENTRY WAS TYPED, as opposed to what it is dated.

        Two different questions live on this ledger. `statement_date` is the
        date the document claims; `create_date` on the move is the moment
        somebody (or a migration) actually put it into Odoo. They are years
        apart on migrated paper, and only the second one can answer "what has
        been entered since Friday" or "leave the import out of this".

        On the MOVE, not the line: an entry is created as a whole, the client
        asked for the journal entry's own stamp, and a line inherits its move's
        create_date anyway unless somebody edited the entry later - in which
        case the entry's stamp is still the honest one. (client, 2026-09-02)
        """
        domain = []
        if options.get('created_from'):
            domain.append(('move_id.create_date', '>=', options['created_from']))
        if options.get('created_to'):
            domain.append(('move_id.create_date', '<=', options['created_to']))
        return domain

    @api.model
    def _line_kind(self, line):
        move = line.move_id
        if move.move_type in ('out_invoice', 'in_invoice', 'out_receipt', 'in_receipt'):
            return _('Invoice')
        if move.move_type in ('out_refund', 'in_refund'):
            return _('Credit Note')
        if line.payment_id or ('origin_payment_id' in move._fields and move.origin_payment_id):
            return _('Payment')
        if 'statement_line_id' in move._fields and move.statement_line_id:
            return _('Bank')
        # receipts posted straight in a cash / bank journal (e.g. migrated ones) are payments too
        if line.journal_id.type in ('cash', 'bank'):
            return _('Payment')
        return _('Journal Entry')

    @api.model
    def aged_on(self):
        """The day the ageing is counted to: today, whatever period is printed.

        What is open on a statement is what is unpaid NOW - the residual of each
        item as it stands - so how late it is has one honest answer, the number of
        days to today. Counting to the end of the period instead gave two answers
        for the same unpaid invoices on the same morning: the statement of the
        month just ended said "nothing overdue" and the one of the month just begun,
        whose last day was four weeks away, said all of it was 1-30 days late.
        (client, 2027-01-01: "Ageing should be based on the current date")
        """
        return fields.Date.context_today(self)

    @api.model
    def compute(self, partners, options):
        """Build the statement for `partners`.

        options: statement_type, date_from, date_to, company (record), open_items_only,
                 show_ageing, itemwise (optional: each invoice's items under its row).
        Returns {partner_id: {'partner', 'blocks': [block], 'ageing': [...], 'has_data'}}
        where block = {'currency', 'opening', 'lines', 'closing', 'total_debit',
                       'total_credit', 'ageing'}.
        """
        company = options['company']
        date_from, date_to = options['date_from'], options['date_to']
        aged_on = self.aged_on()
        sign = -1 if options['statement_type'] == 'payable' else 1
        Line = self.env['account.move.line']
        has_patient = 'patient_name' in Line._fields
        # sale_custom's doing, and optional: the statement must still render on
        # a database without the dental layer installed.
        has_items = 'product_names' in self.env['account.move']._fields
        result = {}
        # Deliberately ONE SEARCH PER CLINIC, not one for the whole batch. Batching
        # was tried and measured 7.7x SLOWER on the real month-end set (251 clinics,
        # 97,737 receivable lines: 426 ms per-partner vs 3,281 ms batched). A single
        # `partner_id IN (251 ids)` with `ORDER BY date, id` sorts the whole set,
        # while each per-partner search is a small indexed read. Do not "optimise"
        # this into one query. (measured 2026-08-21)
        accounts = self._statement_accounts(options)
        for partner in partners:
            lines = Line.search(
                self._line_domain(partner, options, accounts),
                order='statement_date, date, id')
            buckets = {}
            for line in lines:
                if line.currency_id and line.currency_id != company.currency_id:
                    currency = line.currency_id
                    debit = line.amount_currency if line.amount_currency > 0 else 0.0
                    credit = -line.amount_currency if line.amount_currency < 0 else 0.0
                    residual = line.amount_residual_currency
                else:
                    currency = company.currency_id
                    debit, credit = line.debit, line.credit
                    residual = line.amount_residual
                bucket = buckets.setdefault(currency.id, {
                    'currency': currency, 'opening': 0.0, 'lines': [],
                    'total_debit': 0.0, 'total_credit': 0.0, 'credits_open': 0.0,
                    'open_count': 0, 'overdue_amount': 0.0,
                    'ageing': {key: 0.0 for key, *_ in AGEING_BUCKETS}})
                delta = sign * (debit - credit)
                # ageing on what is still open, by due date, counted to TODAY (see
                # `aged_on`) and not to the end of the period.
                # Open *credits* (unallocated payments / credit notes) are kept apart so the
                # buckets only ever show what is owed; they net off in the total.
                if not line.reconciled and residual:
                    signed = sign * residual
                    if signed < 0:
                        bucket['credits_open'] += -signed
                    else:
                        due = line.date_maturity or line.date
                        overdue = (aged_on - due).days
                        key = 'not_due'
                        for k, _label, lo, hi in AGEING_BUCKETS:
                            if lo is None:
                                continue
                            if overdue >= lo and (hi is None or overdue <= hi):
                                key = k
                        bucket['ageing'][key] += signed
                        bucket['open_count'] += 1
                        if overdue > 0:
                            bucket['overdue_amount'] += signed
                # Compared on the same date the filter and the sort use, or a line
                # could be listed in the period AND counted into the opening balance.
                shown_date = line.statement_date or line.date
                if shown_date < date_from and not options.get('open_items_only'):
                    bucket['opening'] += delta
                    continue
                if shown_date < date_from and options.get('open_items_only'):
                    pass  # open items ignore the period start: anything unpaid is listed
                move = line.move_id
                due = line.date_maturity or line.date
                origin = move.invoice_origin if 'invoice_origin' in move._fields else ''
                # WHAT THE INVOICE WAS FOR, first.
                #
                # A clinic reconciling a statement recognises the appliance and the
                # patient; the sales order number this column used to show is the one
                # reference they never keep. Falls back to the old label wherever there
                # are no items to name — opening balances, payments, journal entries.
                # (client, 2026-08-27)
                # THE NUMBER THE CLINIC KNOWS, in the Document column.
                #
                # Every item migrated from Odoo 10 sits on one journal entry per
                # clinic - MISC/26-27/04/4601 - and the number the clinic recognises,
                # their old invoice, is on the line itself. Printing the batch entry
                # made forty rows of a statement read as one document, and pushed the
                # real number into Description. The migrated lines are exactly the
                # ones carrying original_date. (client, 2026-09-18)
                old_number = (line.name or '') if (
                    line.original_date and line.name and line.name != move.name) else ''
                items = move.product_names if has_items else ''
                label = items or ''
                if not label:
                    own = line.name or ''
                    # Anything but the number now printed beside it, and never the
                    # document number over again.
                    label = own if own not in ('', move.name, old_number) else ''
                if not label and not old_number:
                    # receivable/payable lines often carry no label of their own: say
                    # something useful instead of repeating the document number
                    label = move.invoice_payment_ref if 'invoice_payment_ref' in move._fields and move.invoice_payment_ref else ''
                    # never repeat the Type column: leave it blank rather than say "Invoice"
                    label = label or origin or move.ref or ''
                bucket['lines'].append({
                    'date': line.date,
                    # item-wise: which rows are documents with items to list
                    'move_type': move.move_type,
                    # what the statement SHOWS. An opening-balance line is dated the
                    # migration date, which tells the reader nothing; original_date
                    # carries the date the document had in Odoo 10. The accounting
                    # date stays in 'date' - only the presentation changes.
                    'doc_date': line.statement_date or line.date,
                    # What the reader looks for: their own document number. The
                    # journal entry it was booked on stays in 'entry'.
                    'move': old_number or move.name,
                    'entry': move.name,
                    # for the on-screen statement: a row opens its document
                    'move_id': move.id,
                    'old_number': old_number,
                    'ref': line.ref or move.ref or origin or '',
                    'journal': line.journal_id.code,
                    'kind': self._line_kind(line),
                    'name': label,
                    'patient': line.patient_name if has_patient else '',
                    'due': due,
                    'days_overdue': max((aged_on - due).days, 0) if residual and not line.reconciled else 0,
                    'debit': debit,
                    'credit': credit,
                    'delta': delta,
                    'residual': sign * residual if not line.reconciled else 0.0,
                    'paid': line.reconciled or not residual,
                })
                bucket['total_debit'] += debit
                bucket['total_credit'] += credit
            if options.get('itemwise') or options.get('patientwise'):
                self._attach_items(buckets.values())
            if options.get('patientwise'):
                self._group_by_patient(buckets.values(), options.get('patient'))
            blocks = []
            for bucket in buckets.values():
                running = bucket['opening']
                for row in bucket['lines']:
                    running += row['delta']
                    row['balance'] = running
                bucket['closing'] = running
                bucket['ageing_rows'] = [
                    (label, bucket['ageing'][key], key != 'not_due') for key, label, *_ in AGEING_BUCKETS]
                bucket['ageing_gross'] = sum(bucket['ageing'].values())
                bucket['ageing_total'] = bucket['ageing_gross'] - bucket['credits_open']
                blocks.append(bucket)
            result[partner.id] = {
                'partner': partner,
                'address': self._address_lines(partner),
                'blocks': blocks,
                'has_data': any(b['lines'] or b['opening'] for b in blocks),
                'identifiers': self._partner_identifiers(partner),
            }
        return result

    @api.model
    def _attach_items(self, buckets):
        """Item-wise: what each invoice billed, listed under its row.

        The lab's Odoo 17 "Itemwise Account Statement Report", folded into this
        statement as an option (client, 2026-10-21): product, patient, quantity,
        rate (the unit price as invoiced) and amount (the line total with tax, so a
        document's items add up to its row). One search per statement for every
        document on it. An invoice split over two due dates has two rows; its
        items are listed once, under the first.
        """
        Line = self.env['account.move.line']
        rows = [row for bucket in buckets for row in bucket['lines']]
        move_ids = list({row['move_id'] for row in rows if row['move_type'] in ITEM_DOCUMENTS})
        has_patient = 'patient' in Line._fields
        items = defaultdict(list)
        if move_ids:
            for line in Line.search([('move_id', 'in', move_ids), ('display_type', '=', 'product')],
                                    order='move_id, sequence, id'):
                name = (line.product_id.name or (line.name or '').split('\n')[0]).strip()
                # A line with no product is an item only if it says what it is and
                # costs something: the lab's books carry "/" lines, worth nothing or
                # standing in for a whole migrated invoice, that name nothing.
                if not line.product_id and (name in ('', '/') or not line.price_total):
                    continue
                items[line.move_id.id].append({
                    'name': name,
                    'patient': ((line.patient or '').strip() if has_patient else ''),
                    'quantity': line.quantity,
                    'price_unit': line.price_unit,
                    'discount': line.discount,
                    'amount': line.price_total,
                })
        listed = set()
        for bucket in buckets:
            total_qty = 0.0
            for row in bucket['lines']:
                row['items'] = [] if row['move_id'] in listed else items.get(row['move_id'], [])
                listed.add(row['move_id'])
                if row['items']:
                    # the items ARE the description now, patients included
                    row['name'], row['patient'] = '', ''
                    sign = -1 if row['move_type'] in ('out_refund', 'in_refund') else 1
                    total_qty += sign * sum(item['quantity'] for item in row['items'])
            bucket['total_qty'] = total_qty
            bucket['item_patients'] = any(
                item['patient'] for row in bucket['lines'] for item in row['items'])

    @api.model
    def _group_by_patient(self, buckets, patient=None):
        """Patient-wise: the period's works gathered under their patient.

        Designed new (client, 2026-10-21) - the Odoo 17 server had no patient-wise
        statement. Every item of the statement's documents goes under the patient
        named on its invoice line (spelt in any case or spacing), credit notes as
        negative works; patients in alphabetical order, items without a patient
        last. Payments cannot be split by patient: the rows with no items (payments,
        credits, journal entries) stay a list of their own, `other_rows`.
        `patient` narrows the statement to the patients whose name contains it.
        """
        needle = ' '.join((patient or '').lower().split())
        nobody = _("Without patient name")
        for bucket in buckets:
            patients = {}
            for row in bucket['lines']:
                sign = -1 if row['move_type'] in ('out_refund', 'in_refund') else 1
                for item in row.get('items') or []:
                    name = ' '.join((item['patient'] or '').split())
                    key = name.lower()
                    if needle and needle not in key:
                        continue
                    group = patients.setdefault(key, {
                        'name': name or nobody, 'nameless': not name, 'lines': [],
                        'total': 0.0, 'qty': 0.0, 'documents': set()})
                    group['lines'].append({
                        'date': row['doc_date'], 'move': row['move'], 'move_id': row['move_id'],
                        'kind': row['kind'], 'name': item['name'],
                        'quantity': sign * item['quantity'], 'price_unit': item['price_unit'],
                        'amount': sign * item['amount'],
                    })
                    group['total'] += sign * item['amount']
                    group['qty'] += sign * item['quantity']
                    group['documents'].add(row['move_id'])
            ordered = sorted(patients.values(), key=lambda g: (g['nameless'], g['name'].lower()))
            for group in ordered:
                group['documents'] = len(group['documents'])
            bucket['patients'] = ordered
            bucket['patients_total'] = sum(group['total'] for group in ordered)
            bucket['patients_qty'] = sum(group['qty'] for group in ordered)
            bucket['other_rows'] = [row for row in bucket['lines'] if not row.get('items')]

    @api.model
    def _address_lines(self, partner):
        """Address without repeating the partner's own name (QWeb's contact widget needs
        a dotted t-field path, which `o` - the partner itself - cannot provide)."""
        # No country: every clinic is in the lab's own, and the line only made the
        # header taller. (client, 2026-09-30)
        parts = [
            partner.street, partner.street2,
            ' '.join(x for x in (partner.city, partner.state_id.name, partner.zip) if x),
        ]
        return [p.strip() for p in parts if p and p.strip()]

    @api.model
    def _partner_identifiers(self, partner):
        """Statutory numbers to print under the address, when the fields exist."""
        rows = []
        # the route, so a page pulled out of a route-wise run says which route it is from
        route = partner.team_id if 'team_id' in partner._fields else False
        route = route or (partner.commercial_partner_id.team_id
                          if 'team_id' in partner.commercial_partner_id._fields else False)
        if route:
            rows.append((_('Sales Route'), route.name))
        for field, label in (('vat', _('Tax ID')), ('gst_number', 'GSTIN'), ('pan_number', 'PAN'),
                             ('dci_number', 'DCI No')):
            if field not in partner._fields:
                continue
            value = partner[field] or (partner.parent_id[field] if partner.parent_id else False)
            if value:
                rows.append((label, value))
        return rows

    # ------------------------------------------------------------------ wording
    @api.model
    def labels(self, statement_type):
        """What the money columns are called on a document a CUSTOMER reads.

        "Debit" and "Credit" are bookkeeping words: on a receivable statement the debits
        are what we charged and the credits are what they paid, so that is what the
        columns say. A payable statement (sent to a vendor) reads the other way round.
        """
        if statement_type == 'payable':
            return {'debit': _('Paid'), 'credit': _('Billed'),
                    'debit_total': _('Payments made'), 'credit_total': _('Bills received'),
                    'due': _('Amount payable'), 'open': _('Outstanding')}
        if statement_type == 'both':
            # this column also carries what WE paid a partner who is a vendor too,
            # so "Invoiced" alone would be wrong
            return {'debit': _('Invoiced / paid'), 'credit': _('Payments'),
                    'debit_total': _('Invoiced / paid'), 'credit_total': _('Payments'),
                    'due': _('Balance due'), 'open': _('Outstanding')}
        # "Invoiced", not "Charges": what the clinic was billed, in the word on the
        # invoices it holds. (client, 2026-09-30)
        return {'debit': _('Invoiced'), 'credit': _('Payments & Credits'),
                'debit_total': _('Invoiced in period'), 'credit_total': _('Payments received'),
                'due': _('Amount due'), 'open': _('Outstanding')}

    # ------------------------------------------------------------------ helpers for renderers
    @api.model
    def normalize_options(self, data):
        """Options dict from wizard / URL / cron data (dates as strings or dates)."""
        company = self.env['res.company'].browse(data.get('company_id')) if data.get('company_id') else self.env.company
        date_from = fields.Date.to_date(data.get('date_from')) if data.get('date_from') else None
        date_to = fields.Date.to_date(data.get('date_to')) if data.get('date_to') else None
        preset = data.get('period') or 'custom'
        if preset != 'custom' or not (date_from and date_to):
            pf, pt = self.period_dates(preset if preset != 'custom' else 'this_month', company)
            date_from, date_to = date_from or pf, date_to or pt
        return {
            'statement_type': data.get('statement_type') or 'receivable',
            'date_from': date_from,
            'date_to': date_to,
            'company': company,
            'open_items_only': bool(data.get('open_items_only')),
            'show_ageing': data.get('show_ageing', True),
            'itemwise': bool(data.get('itemwise')),
            'patientwise': bool(data.get('patientwise')),
            'patient': (data.get('patient') or '').strip() if data.get('patientwise') else '',
            'ask_confirmation': bool(data.get('ask_confirmation')),
            # Optional, and None when absent: a falsy value must mean "no
            # bound", never "the epoch".
            'created_from': fields.Datetime.to_datetime(data['created_from'])
                            if data.get('created_from') else None,
            'created_to': fields.Datetime.to_datetime(data['created_to'])
                          if data.get('created_to') else None,
        }

    @api.model
    def layout_template(self):
        """The page frame. The statement draws its own letterhead, so the frame only has
        to give the footer bar - the suite's own layout, whose page-top band the
        template switches off. Odoo's standard frame printed the company address (with
        the country) in a 52 mm band, over the letterhead below it. (client, 2026-09-30)"""
        xmlid = self.env['ir.config_parameter'].sudo().get_str('epg_partner_statement.layout')
        if xmlid and self.env.ref(xmlid, raise_if_not_found=False):
            return xmlid
        for candidate in ('sale_custom.external_layout_lab', 'sale_custom.external_layout_ortho'):
            if self.env.ref(candidate, raise_if_not_found=False):
                return candidate
        return 'web.external_layout'

    @api.model
    def entered_data(self, options):
        """The entered-between bounds as report `data`, or nothing at all.

        Every path that hands options to a report goes through this, so a new
        caller cannot quietly drop the filter and print a document that
        disagrees with the screen it came from.
        """
        out = {}
        if options.get('created_from'):
            out['created_from'] = fields.Datetime.to_string(options['created_from'])
        if options.get('created_to'):
            out['created_to'] = fields.Datetime.to_string(options['created_to'])
        return out

    @api.model
    def report_for(self, options):
        """The PDF the statement prints as. Item-wise has three more columns, and
        a landscape page of its own to hold them."""
        return self.env.ref('epg_partner_statement.action_report_partner_statement_itemwise'
                            if options.get('itemwise')
                            else 'epg_partner_statement.action_report_partner_statement')

    @api.model
    def report_data(self, partners, options):
        """The report `data` for these partners: the wizard, the screen and the
        e-mail all print from this, so none of them can drop an option."""
        return dict({
            'ids': partners.ids,
            'statement_type': options['statement_type'],
            'date_from': str(options['date_from']),
            'date_to': str(options['date_to']),
            'company_id': options['company'].id,
            'open_items_only': options['open_items_only'],
            'show_ageing': options['show_ageing'],
        }, **self.entered_data(options), **self.layout_data(options))

    @api.model
    def layout_data(self, options):
        """Item-wise / patient-wise as report `data`, or nothing for the standard
        statement - so its print URL stays what it always was."""
        out = {}
        if options.get('itemwise'):
            out['itemwise'] = True
        if options.get('patientwise'):
            out['patientwise'] = True
            if options.get('patient'):
                out['patient'] = options['patient']
        if options.get('ask_confirmation'):
            out['ask_confirmation'] = True
        return out

    @api.model
    def confirmation_message(self):
        """The request printed above the place to sign.

        The office's own wording when it has written one (Settings), else this. It
        asks; it does not say what silence will be taken to mean - that is a term of
        business, and a statement is not where one is introduced. Short, and put
        with "kindly" (client, 2026-12-31: "Short ... very humble with using the word
        kindly"): the form under it says the rest. The words are the client's own
        (2027-01-01), what to do about a difference on a line of its own.
        """
        own = (self.env['ir.config_parameter'].sudo().get_str(
            'epg_partner_statement.confirmation_message') or '').strip()
        return own or _(
            "Dear Sir / Madam,\n"
            "\tWe request you to kindly verify this statement "
            "with your records and confirm the balance by signing below.\nIf you find "
            "any discrepancy, please let us know. Thank you.")

    @api.model
    def print_action(self, partners, options):
        return self.report_for(options).report_action(
            partners, data=self.report_data(partners, options), config=False)

    @api.model
    def xlsx_name(self, partners, options):
        if len(partners) == 1:
            name = _('Statement %(name)s %(start)s to %(end)s.xlsx', name=partners.name,
                     start=options['date_from'], end=options['date_to'])
        else:
            name = _('Statements %(start)s to %(end)s.xlsx',
                     start=options['date_from'], end=options['date_to'])
        if options.get('patientwise'):
            return _('Patient-wise %s', name)
        return (_('Item-wise %s', name) if options.get('itemwise') else name)

    @api.model
    def render_pdf(self, partners, options):
        report = self.report_for(options)
        data = self.report_data(partners, options)
        pdf, _ext = report.sudo()._render_qweb_pdf(report.report_name, partners.ids, data=data)
        return pdf

    @api.model
    def render_xlsx(self, partners, options):
        import xlsxwriter  # bundled with Odoo's requirements
        statements = self.compute(partners, options)
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {'in_memory': True})
        bold = wb.add_format({'bold': True})
        head = wb.add_format({'bold': True, 'bg_color': '#DDDDDD', 'border': 1})
        money = wb.add_format({'num_format': '#,##0.00'})
        money_b = wb.add_format({'num_format': '#,##0.00', 'bold': True})
        datef = wb.add_format({'num_format': 'yyyy-mm-dd'})
        item_f = wb.add_format({'indent': 1, 'font_color': '#555555'})
        item_money = wb.add_format({'num_format': '#,##0.00', 'font_color': '#555555'})
        band = wb.add_format({'bold': True, 'bg_color': '#E8F1F5'})
        band_money = wb.add_format({'num_format': '#,##0.00', 'bold': True, 'bg_color': '#E8F1F5'})
        # Item-wise inserts the patient after the description and the item figures
        # before the money columns; the standard layout is unchanged.
        itemwise = options.get('itemwise')
        patients = itemwise and 'patient' in self.env['account.move.line']._fields
        cols = (['date', 'doc', 'ref', 'jrnl', 'desc'] + (['patient'] if patients else []) + ['due']
                + (['qty', 'rate', 'amount'] if itemwise else []) + ['debit', 'credit', 'balance', 'open'])
        C = {key: index for index, key in enumerate(cols)}
        widths = {'date': 11, 'doc': 16, 'ref': 16, 'jrnl': 8, 'desc': 36, 'patient': 20, 'due': 11,
                  'qty': 7, 'rate': 11, 'amount': 13, 'debit': 13, 'credit': 13, 'balance': 13, 'open': 13}
        used = set()
        for partner in partners:
            st = statements[partner.id]
            title = ''.join(ch for ch in (partner.name or 'Statement')[:28] if ch not in '[]:*?/\\')
            name, n = title, 1
            while name.lower() in used:
                n += 1; name = f"{title[:25]} {n}"
            used.add(name.lower())
            ws = wb.add_worksheet(name)
            for key, index in C.items():
                ws.set_column(index, index, widths[key])
            if options.get('patientwise'):
                # patient, date, document, item, qty, rate, amount
                for index, width in enumerate((26, 11, 18, 40, 7, 13, 14)):
                    ws.set_column(index, index, width)
            ws.write(0, 0, partner.display_name, bold)
            ws.write(1, 0, (_('Patient-wise ') if options.get('patientwise') else _('Item-wise ') if itemwise else '')
                     + _('Statement %(type)s  %(start)s - %(end)s',
                             type=dict(STATEMENT_TYPES)[options['statement_type']],
                             start=format_date(self.env, options['date_from']), end=format_date(self.env, options['date_to'])))
            r = 3
            for block in st['blocks']:
                cur = block['currency'].name
                ws.write(r, 0, _('Currency: %s', cur), bold); r += 1
                lbl = self.labels(options['statement_type'])
                if options.get('patientwise'):
                    r = self._xlsx_patients(ws, r, block, options, lbl, {
                        'bold': bold, 'head': head, 'money': money, 'money_b': money_b, 'date': datef,
                        'band': band, 'band_money': band_money})
                    continue
                headers = {'date': _('Date'), 'doc': _('Document'), 'ref': _('Reference'), 'jrnl': _('Jrnl'),
                           'desc': _('Description'), 'patient': _('Patient'), 'due': _('Due'),
                           'qty': _('Qty'), 'rate': _('Rate'), 'amount': _('Amount'),
                           'debit': lbl['debit'], 'credit': lbl['credit'], 'balance': _('Balance'),
                           'open': lbl['open']}
                for key, c in C.items():
                    ws.write(r, c, headers[key], head)
                r += 1
                desc, bal = C['desc'], C['balance']
                if not options['open_items_only']:
                    ws.write(r, desc, _('Opening balance'), bold); ws.write(r, bal, block['opening'], money_b); r += 1
                for l in block['lines']:
                    ws.write_datetime(r, C['date'], fields.Datetime.to_datetime(l['doc_date']), datef)
                    ws.write(r, C['doc'], l['move']); ws.write(r, C['ref'], l['ref']); ws.write(r, C['jrnl'], l['journal'])
                    if patients:
                        ws.write(r, desc, l['name']); ws.write(r, C['patient'], l['patient'])
                    else:
                        ws.write(r, desc, l['name'] + (f" ({l['patient']})" if l['patient'] else ''))
                    ws.write_datetime(r, C['due'], fields.Datetime.to_datetime(l['due']), datef)
                    ws.write(r, C['debit'], l['debit'], money); ws.write(r, C['credit'], l['credit'], money)
                    ws.write(r, bal, l['balance'], money); ws.write(r, C['open'], l['residual'], money)
                    r += 1
                    for item in (l.get('items') or []) if itemwise else []:
                        ws.write(r, desc, item['name'], item_f)
                        if patients:
                            ws.write(r, C['patient'], item['patient'], item_f)
                        ws.write(r, C['qty'], item['quantity'], item_f)
                        ws.write(r, C['rate'], item['price_unit'], item_money)
                        ws.write(r, C['amount'], item['amount'], item_money)
                        r += 1
                ws.write(r, desc, lbl['due'], bold)
                if itemwise:
                    ws.write(r, C['qty'], block.get('total_qty', 0.0), bold)
                ws.write(r, bal, block['closing'], money_b); r += 2
                if options.get('show_ageing'):
                    ws.write(r, desc, _('Ageing (open items by due date, as of %s)',
                                        format_date(self.env, self.aged_on())), bold); r += 1
                    for label, amount, _late in block['ageing_rows']:
                        ws.write(r, desc, label); ws.write(r, bal, amount, money); r += 1
                    if block['credits_open']:
                        ws.write(r, desc, _('Less: unallocated payments / credits')); ws.write(r, bal, -block['credits_open'], money); r += 1
                    ws.write(r, desc, _('Total open'), bold); ws.write(r, bal, block['ageing_total'], money_b); r += 2
            if not st['blocks']:
                ws.write(r, 0, _('No entries for this period.'))
        wb.close()
        return buf.getvalue()

    @api.model
    def _xlsx_patients(self, ws, r, block, options, lbl, f):
        """One block of a patient-wise sheet: the period in figures, every patient
        with their works, then the payments and other entries. Returns the next row."""
        if not options.get('patient'):
            for label, value in ((_('Opening balance'), block['opening']), (lbl['debit_total'], block['total_debit']),
                                 (lbl['credit_total'], block['total_credit']), (lbl['due'], block['closing'])):
                ws.write(r, 0, label, f['bold']); ws.write(r, 6, value, f['money_b']); r += 1
            r += 1
        for c, title in enumerate([_('Patient'), _('Date'), _('Document'), _('Item'), _('Qty'), _('Rate'), _('Amount')]):
            ws.write(r, c, title, f['head'])
        r += 1
        for patient in block.get('patients') or []:
            ws.write(r, 0, patient['name'], f['band'])
            ws.write(r, 1, _('%s document(s)', patient['documents']), f['band'])
            for c in (2, 3, 5):
                ws.write(r, c, '', f['band'])
            ws.write(r, 4, patient['qty'], f['band']); ws.write(r, 6, patient['total'], f['band_money']); r += 1
            for line in patient['lines']:
                ws.write(r, 0, patient['name'])
                ws.write_datetime(r, 1, fields.Datetime.to_datetime(line['date']), f['date'])
                ws.write(r, 2, line['move']); ws.write(r, 3, line['name']); ws.write(r, 4, line['quantity'])
                ws.write(r, 5, line['price_unit'], f['money']); ws.write(r, 6, line['amount'], f['money'])
                r += 1
        ws.write(r, 0, _('All patients'), f['bold']); ws.write(r, 4, block.get('patients_qty', 0.0), f['bold'])
        ws.write(r, 6, block.get('patients_total', 0.0), f['money_b']); r += 2
        if not options.get('patient') and block.get('other_rows'):
            ws.write(r, 0, _('Payments, credits and other entries'), f['bold']); r += 1
            for c, title in enumerate([_('Date'), _('Document'), _('Type'), _('Description'), '', lbl['debit'], lbl['credit']]):
                ws.write(r, c, title, f['head'])
            r += 1
            for row in block['other_rows']:
                ws.write_datetime(r, 0, fields.Datetime.to_datetime(row['doc_date']), f['date'])
                ws.write(r, 1, row['move']); ws.write(r, 2, row['kind']); ws.write(r, 3, row['name'] or row['ref'])
                ws.write(r, 5, row['debit'], f['money']); ws.write(r, 6, row['credit'], f['money'])
                r += 1
            r += 1
        return r

    # ------------------------------------------------------------------ e-mail
    @api.model
    def send_by_email(self, partners, options, template=None):
        """E-mail each partner its statement (PDF attached); log in the chatter.

        Returns the partners actually mailed (those with an e-mail address).
        """
        ask = bool(options.get('ask_confirmation'))
        if not template and ask:
            # a letter of its own: the request is the point of the e-mail, not a
            # line under "please find attached"
            template = self.env.ref('epg_partner_statement.mail_template_statement_confirmation',
                                    raise_if_not_found=False)
        template = template or self.env.ref('epg_partner_statement.mail_template_statement')
        sent = self.env['res.partner']
        for partner in partners:
            if not partner.email:
                continue
            pdf = self.render_pdf(partner, options)
            fname = _('Statement %(name)s %(start)s to %(end)s.pdf', name=(partner.name or '').replace('/', '-'),
                      start=options['date_from'], end=options['date_to'])
            attachment = self.env['ir.attachment'].create({
                'name': fname, 'type': 'binary', 'raw': pdf,
                'res_model': 'res.partner', 'res_id': partner.id, 'mimetype': 'application/pdf',
            })
            ctx = {
                'statement_from': format_date(self.env, options['date_from']),
                'statement_to': format_date(self.env, options['date_to']),
                'statement_type': dict(STATEMENT_TYPES)[options['statement_type']],
            }
            template.with_context(**ctx).send_mail(
                partner.id, force_send=False,
                email_values={'attachment_ids': [attachment.id]},
                email_layout_xmlid='mail.mail_notification_light')
            partner.message_post(
                body=(_("Statement of account %(start)s to %(end)s, with a request to confirm "
                        "the balance, e-mailed to %(email)s.",
                        start=ctx['statement_from'], end=ctx['statement_to'], email=partner.email)
                      if ask else
                      _("Statement of account %(start)s to %(end)s e-mailed to %(email)s.",
                        start=ctx['statement_from'], end=ctx['statement_to'], email=partner.email)),
                attachment_ids=[attachment.id], message_type='comment', subtype_xmlid='mail.mt_note')
            partner.sudo().write({'statement_last_sent': fields.Date.context_today(self)})
            sent |= partner
        return sent

    # ------------------------------------------------------------------ cron
    @api.model
    def _cron_auto_send(self):
        """Monthly: e-mail last month's statement to every partner that opted in."""
        params = self.env['ir.config_parameter'].sudo()
        day = int(params.get_str('epg_partner_statement.auto_send_day', '1') or 1)
        today = fields.Date.context_today(self)
        if today.day != day:
            return 0
        partners = self.env['res.partner'].search([
            ('statement_auto_send', '=', True), ('email', '!=', False),
            '|', ('statement_last_sent', '=', False), ('statement_last_sent', '<', date_utils.start_of(today, 'month'))])
        total = 0
        for company in self.env['res.company'].search([]):
            date_from, date_to = self.period_dates('last_month', company, today)
            for partner in partners:
                options = {
                    'statement_type': partner.statement_send_type or 'receivable',
                    'date_from': date_from, 'date_to': date_to, 'company': company,
                    'open_items_only': False, 'show_ageing': True,
                }
                st = self.with_company(company).compute(partner, options)[partner.id]
                if not st['has_data']:
                    continue
                total += len(self.with_company(company).send_by_email(partner, options))
        return total
