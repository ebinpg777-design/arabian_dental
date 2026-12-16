# -*- coding: utf-8 -*-
"""What the collection percentage is measured against, and the book it opens with.

Written as DELTAS wherever the figure is company-wide: these run against the
lab's own ledger, so "the opening is 500" is never true, but "the opening rose
by 500 when a 500 invoice was dated before the cutoff" always is.
"""
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.lab_collections.models.collection_performance import TREND_MONTHS


@tagged('post_install', '-at_install')
class TestCollectionBasis(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        # The lab's own setting is whatever the accounts desk last chose (on
        # the live database it is the opening receivable); these tests read
        # each basis by name, so they start from the install default and put
        # nothing back - the transaction does.
        cls.company.lab_collection_basis = 'sales'
        cls.perf = cls.env['lab.collection.performance'].sudo()
        cls.receivable = cls.env['account.account'].search([
            ('account_type', '=', 'asset_receivable'),
            ('company_ids', 'in', cls.company.id)], limit=1)
        # what a receipt debits: bank or cash. (Against an income account it would
        # be a discount, which is not money received - 2026-12-16.)
        cls.income = cls.env['account.account'].search([
            ('account_type', '=', 'asset_cash'),
            ('company_ids', 'in', cls.company.id)], limit=1)
        cls.misc = cls.env['account.journal'].search([
            ('type', '=', 'general'), ('company_id', '=', cls.company.id)], limit=1)
        cls.clinic = cls.env['res.partner'].create({'name': 'Basis Clinic'})
        cls.product = cls.env['product.product'].create(
            {'name': 'Basis Crown', 'lst_price': 1000.0})
        # January invoiced, February received: a window whose opening day is
        # 31 January, whatever today is.
        cls.options = {'sales_from': '2026-01-01', 'sales_to': '2026-01-31',
                       'pay_from': '2026-02-01', 'pay_to': '2026-02-28'}

    def _invoice(self, amount, day):
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.clinic.id,
            'invoice_date': day, 'date': day, 'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'product_id': self.product.id, 'quantity': 1, 'price_unit': amount,
                'tax_ids': [(6, 0, [])]})],
        })
        invoice.action_post()
        return invoice

    def _journal_receipt(self, amount, day):
        """A receipt the way this ledger records one: a plain journal entry."""
        move = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.misc.id, 'date': day,
            'line_ids': [
                (0, 0, {'account_id': self.income.id, 'debit': amount}),
                (0, 0, {'account_id': self.receivable.id, 'credit': amount,
                        'partner_id': self.clinic.id}),
            ]})
        move.action_post()
        return move

    def _open_for_clinic(self, cutoff):
        return round(sum(d['open'] for d in self.perf._open_debits(
            self.company, partner_ids=[self.clinic.id], cutoff=cutoff)), 2)

    # --------------------------------------------------------- the countback closes
    def test_the_position_as_of_a_day_ignores_what_came_after(self):
        """A statement date, not today's debt aged backwards."""
        self._invoice(700.0, '2026-01-10')
        self._journal_receipt(700.0, '2026-01-25')
        self.assertEqual(self._open_for_clinic(date(2026, 1, 5)), 0.0,
                         "nothing was owed before the invoice")
        self.assertAlmostEqual(self._open_for_clinic(date(2026, 1, 20)), 700.0, 2,
                               "the invoice was open before the receipt")
        self.assertEqual(self._open_for_clinic(date(2026, 1, 31)), 0.0,
                         "and paid after it")
        self.assertEqual(self._open_for_clinic(None), 0.0,
                         "today's countback agrees with the last reading")

    def test_the_age_is_measured_from_the_cutoff(self):
        self._invoice(300.0, '2026-01-10')
        [debit] = self.perf._open_debits(
            self.company, partner_ids=[self.clinic.id], cutoff=date(2026, 1, 20))
        self.assertEqual(debit['days'], 10)

    # ------------------------------------------------------------- the basis
    def test_the_company_defaults_to_last_periods_invoicing(self):
        """The lab's own framing, unchanged for anyone who never touches the setting."""
        self.assertEqual(self.company.lab_collection_basis, 'sales')
        self._invoice(120.0, '2026-01-12')
        data = self.perf.dashboard_data(self.options)
        self.assertEqual(data['basis'], 'sales')
        self.assertEqual(data['basis_default'], 'sales')
        totals = data['totals']
        self.assertEqual(totals['base'], totals['sales'])
        self.assertGreater(totals['sales'], 0.0)
        self.assertAlmostEqual(
            totals['percent'], round(totals['collected'] / totals['sales'] * 100, 1), 1)
        self.assertEqual(totals['pending'], round(totals['sales'] - totals['collected'], 2))

    def test_the_company_can_read_against_the_opening_receivable(self):
        self._invoice(500.0, '2026-01-15')
        self.company.lab_collection_basis = 'opening'
        data = self.perf.dashboard_data(self.options)
        self.assertEqual(data['basis'], 'opening')
        self.assertEqual(data['basis_default'], 'opening')
        self.assertEqual(data['opening_date'], '31/01/2026')
        totals = data['totals']
        self.assertEqual(totals['base'], totals['opening'])
        self.assertGreater(totals['opening'], 0.0)
        self.assertAlmostEqual(
            totals['percent'], round(totals['collected'] / totals['opening'] * 100, 1), 1)
        self.assertEqual(totals['pending'], round(totals['opening'] - totals['collected'], 2))

    def test_the_screen_can_flip_the_reading_without_touching_the_company(self):
        data = self.perf.dashboard_data(dict(self.options, basis='opening'))
        self.assertEqual(data['basis'], 'opening')
        self.assertEqual(data['basis_default'], 'sales')
        self.assertEqual(self.company.lab_collection_basis, 'sales')
        # A stale bookmark falls back; it does not take the screen down.
        self.assertEqual(self.perf.dashboard_data(dict(self.options, basis='nonsense'))['basis'],
                         'sales')

    def test_a_row_is_read_against_the_same_figure_as_the_headline(self):
        self._invoice(320.0, '2026-01-12')
        for row in self.perf._report_rows('team_id', self.options, _basis='opening'):
            self.assertEqual(row['base'], row['opening'])
            self.assertEqual(row['pending'], round(row['opening'] - row['collected'], 2))
        for row in self.perf._report_rows('team_id', self.options, _basis='sales'):
            self.assertEqual(row['base'], row['sales'])
            self.assertEqual(row['pending'], round(row['sales'] - row['collected'], 2))

    # ------------------------------------------------------- the opening figure
    def test_the_opening_figure_is_the_book_the_day_before_receipts_begin(self):
        before = self.perf.dashboard_data(self.options)['totals']
        self._invoice(500.0, '2026-01-15')                  # owed on 31 January
        after_invoice = self.perf.dashboard_data(self.options)['totals']
        self.assertAlmostEqual(after_invoice['opening'] - before['opening'], 500.0, 2)
        self.assertAlmostEqual(after_invoice['sales'] - before['sales'], 500.0, 2)
        self._journal_receipt(500.0, '2026-02-10')           # paid inside the receipts period
        after_receipt = self.perf.dashboard_data(self.options)['totals']
        self.assertAlmostEqual(after_receipt['opening'], after_invoice['opening'], 2,
                               "money received in February does not change what "
                               "was owed on 31 January")
        self.assertAlmostEqual(after_receipt['collected'] - after_invoice['collected'],
                               500.0, 2)
        self._invoice(200.0, '2026-02-05')                  # dated inside the receipts period
        after_february = self.perf.dashboard_data(self.options)['totals']
        self.assertAlmostEqual(after_february['opening'], after_receipt['opening'], 2,
                               "an invoice dated after the cutoff is not in the opening book")

    def test_the_rows_foot_to_the_headline(self):
        self._invoice(250.0, '2026-01-12')
        data = self.perf.dashboard_data(self.options)
        self.assertAlmostEqual(sum(r['opening'] for r in data['by_route']),
                               data['totals']['opening'], 2)
        self.assertAlmostEqual(sum(r['opening'] for r in data['by_user']),
                               data['totals']['opening'], 2)

    # ------------------------------------------------------------- movement
    def test_the_movement_ties_to_the_closing_book(self):
        before = self.perf.movement_data(self.options)
        self.assertAlmostEqual(
            before['opening'] + before['billed'] - before['received'] - before['adjustments']
            - before['advance_used'] + before['other'], before['closing'], 2)
        self.assertAlmostEqual(before['closing'], round(sum(
            d['open'] for d in self.perf._open_debits(
                self.company, cutoff=date(2026, 2, 28))), 2), 2)
        self.assertEqual(before['opening_date'], '31/01/2026')
        self.assertEqual(before['closing_date'], '28/02/2026')
        self.assertFalse(before['closing_is_today'])
        # An invoice inside the period raises what was billed and what is open
        # at the end by the same amount, and nothing else.
        self._invoice(400.0, '2026-02-10')
        after = self.perf.movement_data(self.options)
        self.assertAlmostEqual(after['billed'] - before['billed'], 400.0, 2)
        self.assertAlmostEqual(after['closing'] - before['closing'], 400.0, 2)
        self.assertAlmostEqual(after['opening'], before['opening'], 2)
        self.assertAlmostEqual(after['other'], before['other'], 2)

    def _credit_note(self, amount, day):
        note = self.env['account.move'].create({
            'move_type': 'out_refund', 'partner_id': self.clinic.id,
            'invoice_date': day, 'date': day, 'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'product_id': self.product.id, 'quantity': 1, 'price_unit': amount,
                'tax_ids': [(6, 0, [])]})],
        })
        note.action_post()
        return note

    def test_credit_notes_are_said_with_their_amount(self):
        """(client, 2026-12-16: "Add credit note amount also in this widget") Invoiced
        stays net of them; what they took off is its own figure, on the card and in
        the movement."""
        before = self.perf.dashboard_data(self.options, with_trend=False)
        self._invoice(1000.0, '2026-01-10')
        self._credit_note(150.0, '2026-01-12')
        self._invoice(700.0, '2026-02-05')
        self._credit_note(200.0, '2026-02-06')
        after = self.perf.dashboard_data(self.options, with_trend=False)
        t0, t1 = before['totals'], after['totals']
        self.assertAlmostEqual(t1['sales'] - t0['sales'], 850.0, 2, msg="net, as before")
        self.assertAlmostEqual(t1['credit_note_amount'] - t0['credit_note_amount'], 150.0, 2)
        self.assertAlmostEqual(t1['gross_sales'] - t0['gross_sales'], 1000.0, 2)
        self.assertEqual(t1['credit_notes'] - t0['credit_notes'], 1)
        m0, m1 = before['movement'], after['movement']
        self.assertAlmostEqual(m1['invoiced'] - m0['invoiced'], 700.0, 2)
        self.assertAlmostEqual(m1['credit_notes'] - m0['credit_notes'], 200.0, 2)
        self.assertEqual(m1['credit_note_count'] - m0['credit_note_count'], 1)
        self.assertAlmostEqual(m1['billed'], m1['invoiced'] - m1['credit_notes'], 2)
        self.assertAlmostEqual(m1['other'], m0['other'], 2)
        notes = self.perf.action_drill('credit_notes', 'team_id', None, self.options)
        moves = self.env['account.move'].browse(notes['domain'][0][2])
        self.assertTrue(moves and set(moves.mapped('move_type')) == {'out_refund'})

    def test_an_invoice_met_by_an_advance_has_a_name(self):
        """A clinic pays ahead in January and is invoiced in February: the invoice is
        billed, nothing more is owed, and the strip says why instead of "other"."""
        ahead = self.env['res.partner'].create({'name': 'Basis Paid Ahead'})
        move = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.misc.id, 'date': '2026-01-20',
            'line_ids': [
                (0, 0, {'account_id': self.income.id, 'debit': 500.0}),
                (0, 0, {'account_id': self.receivable.id, 'credit': 500.0, 'partner_id': ahead.id}),
            ]})
        move.action_post()
        before = self.perf.movement_data(self.options)
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': ahead.id, 'invoice_date': '2026-02-03',
            'date': '2026-02-03', 'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {'product_id': self.product.id, 'quantity': 1,
                                         'price_unit': 300.0, 'tax_ids': [(6, 0, [])]})]})
        invoice.action_post()
        after = self.perf.movement_data(self.options)
        self.assertAlmostEqual(after['billed'] - before['billed'], 300.0, 2)
        self.assertAlmostEqual(after['closing'], before['closing'], 2, msg="nothing more is owed")
        self.assertAlmostEqual(after['advance_used'] - before['advance_used'], 300.0, 2)
        self.assertAlmostEqual(after['advances_closing'], before['advances_closing'] - 300.0, 2)
        self.assertAlmostEqual(after['other'], before['other'], 2, msg="and nothing is left unexplained")

    def test_the_age_bar_adds_up_to_a_hundred(self):
        debits = [{'days': 5, 'open': 486.0}, {'days': 40, 'open': 206.0},
                  {'days': 70, 'open': 111.0}, {'days': 120, 'open': 197.0}]
        shares = [b['share'] for b in self.perf._ageing_from(debits)['buckets']]
        self.assertEqual(sum(shares), 100, shares)

    def test_a_period_still_running_closes_today(self):
        today = fields.Date.context_today(self.env.user)
        month_start = today.replace(day=1)
        options = {
            'sales_from': fields.Date.to_string(month_start - relativedelta(months=1)),
            'sales_to': fields.Date.to_string(month_start - relativedelta(days=1)),
            'pay_from': fields.Date.to_string(month_start),
            'pay_to': fields.Date.to_string(
                month_start + relativedelta(months=1) - relativedelta(days=1)),
        }
        movement = self.perf.movement_data(options)
        self.assertTrue(movement['closing_is_today'])
        self.assertEqual(movement['closing_date'], today.strftime('%d/%m/%Y'))

    # ------------------------------------------------------------ the paper
    def test_the_pdf_reads_the_same_basis_as_the_screen(self):
        self._invoice(150.0, '2026-01-12')
        self.company.lab_collection_basis = 'opening'
        values = self.env['report.lab_collections.report_collection'].sudo() \
            ._get_report_values([], {'options': self.options, 'tab': 'route'})
        self.assertEqual(values['basis'], 'opening')
        totals = values['totals']
        self.assertEqual(totals['base'], totals['opening'])
        self.assertGreater(totals['opening'], 0.0)
        self.assertAlmostEqual(
            totals['percent'], round(totals['collected'] / totals['opening'] * 100, 1), 1)
        self.assertIn('31/01/2026', values['basis_note'])
        self.assertEqual(values['opening_date'], '31/01/2026')

    # ------------------------------------------------------------ the setting
    def test_the_setting_reaches_the_company(self):
        settings = self.env['res.config.settings'].create(
            {'lab_collection_basis': 'opening'})
        settings.execute()
        self.assertEqual(self.company.lab_collection_basis, 'opening')

    # ------------------------------------------------------------ the trend
    def test_the_trend_carries_the_lab_as_a_whole(self):
        trend = self.perf.trend_data(self.options)
        self.assertIn('total', trend)
        self.assertEqual(len(trend['total']), TREND_MONTHS)
        for point in trend['total']:
            self.assertGreaterEqual(point['percent'], 0.0)

    # ------------------------------------------------------------ one pass
    def _countbacks_during(self, fn):
        """The cutoff of every FIFO countback `fn` runs (None = the book today)."""
        Model = self.env.registry['lab.collection.performance']
        original = Model._open_debits
        calls = []

        def counting(model, *args, **kwargs):
            calls.append(kwargs.get('cutoff'))
            return original(model, *args, **kwargs)

        self.patch(Model, '_open_debits', counting)
        fn()
        return calls

    def _running_period(self):
        today = fields.Date.context_today(self.env.user)
        month_start = today.replace(day=1)
        return {
            'sales_from': fields.Date.to_string(month_start - relativedelta(months=1)),
            'sales_to': fields.Date.to_string(month_start - relativedelta(days=1)),
            'pay_from': fields.Date.to_string(month_start),
            'pay_to': fields.Date.to_string(
                month_start + relativedelta(months=1) - relativedelta(days=1)),
        }

    def test_a_screen_load_runs_the_countback_twice(self):
        """Today and the opening day - the movement strip is cut from the same
        two, not run again. A period already closed needs its closing book as
        well, and nothing more."""
        today = fields.Date.context_today(self.env.user)
        running = self._countbacks_during(
            lambda: self.perf.dashboard_data(self._running_period(), with_extras=True))
        self.assertEqual(sorted(running, key=str),
                         sorted([None, today.replace(day=1) - relativedelta(days=1)], key=str))
        closed = self._countbacks_during(
            lambda: self.perf.dashboard_data(self.options, with_extras=True))
        self.assertEqual(sorted(closed, key=str),
                         sorted([None, date(2026, 1, 31), date(2026, 2, 28)], key=str))

    def test_the_paper_runs_the_countback_twice_whichever_tab(self):
        Render = self.env['report.lab_collections.report_collection'].sudo()
        for tab in ('route', 'user'):
            calls = self._countbacks_during(lambda: Render._get_report_values(
                [], {'options': self._running_period(), 'tab': tab}))
            self.assertEqual(len(calls), 2, (tab, calls))

    def test_the_strip_on_screen_is_the_strip_on_its_own(self):
        self._invoice(90.0, '2026-02-12')
        data = self.perf.dashboard_data(self.options)
        self.assertEqual(data['movement'], self.perf.movement_data(self.options))

    def test_open_at_end_of_a_running_period_is_the_open_receivable_card(self):
        data = self.perf.dashboard_data(self._running_period())
        self.assertTrue(data['movement']['closing_is_today'])
        self.assertAlmostEqual(data['movement']['closing'], data['totals']['open'], 2)

    # ------------------------------------------------------- the windows
    def test_the_invoicing_window_is_the_period_before_the_receipts(self):
        """Not "last month from today": a screen moved to August reads July."""
        dates = self.perf._dates({'pay_from': '2026-08-01', 'pay_to': '2026-08-31'})
        self.assertEqual((dates['sales_from'], dates['sales_to']),
                         (date(2026, 7, 1), date(2026, 7, 31)))
        dates = self.perf._dates({'pay_from': '2026-08-11', 'pay_to': '2026-08-20'})
        self.assertEqual((dates['sales_from'], dates['sales_to']),
                         (date(2026, 8, 1), date(2026, 8, 10)))
        # A pinned window is kept.
        dates = self.perf._dates(dict(self.options, sales_from='2026-01-10'))
        self.assertEqual(dates['sales_from'], date(2026, 1, 10))

    def test_on_the_opening_basis_the_invoicing_is_this_periods(self):
        before = self.perf.dashboard_data(dict(self.options, basis='opening'))
        self._invoice(300.0, '2026-02-10')                  # inside the receipts period
        after = self.perf.dashboard_data(dict(self.options, basis='opening'))
        self.assertEqual(after['dates']['sales_from'], '2026-02-01')
        self.assertEqual(after['dates']['sales_to'], '2026-02-28')
        self.assertAlmostEqual(after['totals']['sales'] - before['totals']['sales'], 300.0, 2)
        # On the invoicing basis the same bill is not in January's window.
        plain_before = self.perf.dashboard_data(self.options)
        self.assertEqual(plain_before['dates']['sales_from'], '2026-01-01')
        self._invoice(300.0, '2026-02-11')
        plain_after = self.perf.dashboard_data(self.options)
        self.assertAlmostEqual(plain_after['totals']['sales'], plain_before['totals']['sales'], 2)

    # ---------------------------------------------------- the opening book
    def _book(self, **extra):
        return self.perf.dashboard_data(dict(self.options, basis='opening', **extra))

    def test_the_opening_book_is_cleared_or_carried_and_nothing_else(self):
        before = self._book()
        book = before['opening_book']
        self.assertAlmostEqual(book['cleared'] + book['carried'], book['opening'], 2)
        self.assertAlmostEqual(sum(b['opening'] for b in book['bands']), book['opening'], 2)
        self.assertAlmostEqual(sum(b['cleared'] for b in book['bands']), book['cleared'], 2)
        self.assertEqual(before['totals']['carried'], book['carried'])
        self.assertAlmostEqual(sum(r['carried'] for r in before['by_route']), book['carried'], 2)
        self.assertAlmostEqual(sum(r['carried'] for r in before['by_user']), book['carried'], 2)
        # 500 owed on the opening day, 200 of it received in the period.
        self._invoice(500.0, '2026-01-15')
        self._journal_receipt(200.0, '2026-02-10')
        after = self._book()['opening_book']
        self.assertAlmostEqual(after['opening'] - book['opening'], 500.0, 2)
        self.assertAlmostEqual(after['cleared'] - book['cleared'], 200.0, 2)
        self.assertAlmostEqual(after['carried'] - book['carried'], 300.0, 2)
        current = next(b for b in after['bands'] if b['key'] == 'current')
        was = next(b for b in book['bands'] if b['key'] == 'current')
        self.assertAlmostEqual(current['cleared'] - was['cleared'], 200.0, 2,
                               "a 16-day-old debt on the opening day is in the current band")

    def test_paying_this_periods_bills_does_not_clear_last_periods(self):
        """The headline counts every rupee received against the opening book;
        the cleared figure counts only what actually reached it."""
        before = self._book()
        book = before['opening_book']
        self._invoice(100.0, '2026-01-15')                  # owed on the opening day
        self._invoice(900.0, '2026-02-05')                  # this period's bill
        self._journal_receipt(1000.0, '2026-02-10')          # pays both
        after = self._book()
        self.assertAlmostEqual(after['totals']['collected'] - before['totals']['collected'],
                               1000.0, 2, "the headline counts every rupee")
        self.assertAlmostEqual(after['opening_book']['cleared'] - book['cleared'], 100.0, 2)
        self.assertAlmostEqual(after['opening_book']['carried'], book['carried'], 2)

    def test_the_clinics_that_paid_nothing_and_the_list_behind_them(self):
        before = self._book()['opening_book']
        self._invoice(400.0, '2026-01-15')
        after = self._book()['opening_book']
        self.assertEqual(after['silent_count'] - before['silent_count'], 1)
        self.assertAlmostEqual(after['silent_amount'] - before['silent_amount'], 400.0, 2)
        action = self.perf.action_drill('silent', 'team_id', None,
                                        dict(self.options, basis='opening'))
        self.assertEqual(action['res_model'], 'res.partner')
        self.assertIn(self.clinic.id, action['domain'][0][2])
        self._journal_receipt(1.0, '2026-02-10')             # one rupee is not nothing
        self.assertEqual(self._book()['opening_book']['silent_count'], before['silent_count'])
        action = self.perf.action_drill('silent', 'team_id', None,
                                        dict(self.options, basis='opening'))
        self.assertNotIn(self.clinic.id, action['domain'][0][2])

    def test_the_effectiveness_index_reads_from_the_parts_it_shows(self):
        # Something collectable in the window whatever the ledger holds: the
        # index is undefined (None) on a book with no movement in Jan-Feb 2026,
        # which is every fresh database. (20.0 port)
        self._invoice(500.0, '2026-01-15')
        self._journal_receipt(200.0, '2026-02-10')
        data = self._book()
        book = data['opening_book']
        movement = data['movement']
        self.assertIsNotNone(book['cei'])
        collectable = book['opening'] + movement['billed'] - book['closing_current']
        self.assertAlmostEqual(
            book['cei'],
            round((book['opening'] + movement['billed'] - book['closing']) / collectable * 100, 1), 1)
        self.assertAlmostEqual(book['closing'], movement['closing'], 2)

    def test_the_opening_book_costs_no_extra_countback(self):
        running = self._countbacks_during(
            lambda: self.perf.dashboard_data(dict(self._running_period(), basis='opening'),
                                             with_extras=True))
        self.assertEqual(len(running), 2, running)
        closed = self._countbacks_during(lambda: self._book(with_extras=True))
        self.assertEqual(len(closed), 3, closed)
        self.assertEqual(sorted(str(c) for c in closed),
                         sorted(['None', '2026-01-31', '2026-02-28']))

    def test_the_paper_carries_the_opening_book_on_that_basis(self):
        self._invoice(120.0, '2026-01-12')
        values = self.env['report.lab_collections.report_collection'].sudo() \
            ._get_report_values([], {'options': dict(self.options, basis='opening'),
                                     'tab': 'route'})
        self.assertGreater(values['book']['opening'], 0.0)
        self.assertEqual(values['totals']['carried'], values['book']['carried'])
        self.assertAlmostEqual(sum(r['carried'] for r in values['rows']),
                               values['book']['carried'], 2)
        self.assertEqual(values['dates']['sales_from'], values['dates']['pay_from'])

    # ------------------------------------------------------ discounts, not money
    def test_a_discount_is_shown_beside_the_money_not_in_it(self):
        """client, 2026-12-16: "The received contains the discount and writeoff values.
        Please show it separately. do not consider for the percentage of collection".
        """
        expense = self.env['account.account'].search([
            ('account_type', '=', 'expense'), ('company_ids', 'in', self.company.id)], limit=1)
        self._invoice(1000.0, '2026-01-12')
        before = self.perf.dashboard_data(self.options)['totals']
        moved = self.perf.movement_data(self.options)
        self._journal_receipt(600.0, '2026-02-05')
        discount = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.misc.id, 'date': '2026-02-06',
            'line_ids': [
                (0, 0, {'account_id': expense.id, 'debit': 100.0}),
                (0, 0, {'account_id': self.receivable.id, 'credit': 100.0, 'partner_id': self.clinic.id}),
            ]})
        discount.action_post()
        after = self.perf.dashboard_data(self.options)['totals']
        self.assertAlmostEqual(after['collected'] - before['collected'], 600.0, 2, "the money only")
        self.assertAlmostEqual(after['adjustments'] - before['adjustments'], 100.0, 2, "the discount on its own")
        self.assertEqual(after['adjustment_count'] - before['adjustment_count'], 1)
        self.assertAlmostEqual(after['percent'], round(after['collected'] / after['base'] * 100, 1), 1,
                               "the percentage counts the money alone")
        again = self.perf.movement_data(self.options)
        self.assertAlmostEqual(again['received'] - moved['received'], 600.0, 2)
        self.assertAlmostEqual(again['adjustments'] - moved['adjustments'], 100.0, 2)
        self.assertAlmostEqual(again['other'], moved['other'], 2, "the line still adds up")
        drill = self.perf.action_drill('adjustments', group='team_id', key=None, options=self.options)
        self.assertEqual(drill['name'], 'Discounts & write-offs')
        lines = self.env['account.move.line'].browse(drill['domain'][0][2])
        self.assertIn(discount, lines.move_id, "the discount is listed")
        self.assertFalse(lines.move_id.filtered(lambda m: m.journal_id.type in ('bank', 'cash')),
                         "and no money is")
        receipts = self.perf.action_drill('receipts', group='team_id', key=None, options=self.options)
        self.assertNotIn(discount, self.env['account.move.line'].browse(receipts['domain'][0][2]).move_id)
