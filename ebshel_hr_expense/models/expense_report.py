# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
"""Expense reports from the desk: a period, a way of grouping, the answer.

"Who claimed what this quarter" used to be a pivot to build each time. Here it is a
row of buttons: this month, last month, the quarter, the year; by category, person,
department, month, status or who paid. Any row opens into its expenses, and the
whole thing goes to Excel or a PDF as it stands on screen.

Everything is read as the user: someone who sees only their own expenses in Odoo
gets a report of their own expenses.
"""
import io
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_date

try:
    import xlsxwriter
except ImportError:  # pragma: no cover - Odoo itself needs it for its own exports
    xlsxwriter = None

REPORT_GROUPS = {
    'category': 'product_id',
    'employee': 'employee_id',
    'department': 'department_id',
    'month': 'date:month',
    'state': 'state',
    'paid_by': 'payment_mode',
}
REPORT_STATES = ('draft', 'submitted', 'approved', 'posted', 'in_payment', 'paid', 'refused')
LINES_LIMIT = 200
MAX_SPAN_DAYS = 366 * 5


class HrExpense(models.Model):
    _inherit = 'hr.expense'

    # ------------------------------------------------------------------ the question
    @api.model
    def _report_periods(self):
        """The periods one click away."""
        today = fields.Date.context_today(self)
        month = today.replace(day=1)
        quarter = month.replace(month=3 * ((month.month - 1) // 3) + 1)
        year_from, year_to = today.replace(month=1, day=1), today.replace(month=12, day=31)
        if 'account.move' in self.env:
            # the company's own year: April to March where the books say so
            dates = self.env.company.compute_fiscalyear_dates(today)
            year_from, year_to = dates['date_from'], dates['date_to']
        day = fields.Date.to_string
        return [
            {'key': 'month', 'label': _("This month"), 'from': day(month),
             'to': day(month + relativedelta(months=1, days=-1))},
            {'key': 'last_month', 'label': _("Last month"),
             'from': day(month - relativedelta(months=1)), 'to': day(month - timedelta(days=1))},
            {'key': 'quarter', 'label': _("This quarter"), 'from': day(quarter),
             'to': day(quarter + relativedelta(months=3, days=-1))},
            {'key': 'year', 'label': _("This year"), 'from': day(year_from), 'to': day(year_to)},
            {'key': 'last_year', 'label': _("Last year"),
             'from': day(year_from - relativedelta(years=1)),
             'to': day(year_from - timedelta(days=1))},
        ]

    @api.model
    def _report_query(self, options):
        """(date_from, date_to, group key, states, domain) of a report asked by the desk."""
        options = options or {}
        periods = self._report_periods()
        date_from = fields.Date.to_date(options.get('date_from') or periods[0]['from'])
        date_to = fields.Date.to_date(options.get('date_to') or periods[0]['to'])
        if date_to < date_from:
            date_from, date_to = date_to, date_from
        if (date_to - date_from).days > MAX_SPAN_DAYS:
            raise UserError(_("Choose a period of five years or less."))
        group = options.get('group') if options.get('group') in REPORT_GROUPS else 'category'
        states = [s for s in (options.get('states') or []) if s in REPORT_STATES]
        domain = [('date', '>=', date_from), ('date', '<=', date_to),
                  ('company_id', '=', self.env.company.id)]
        if options.get('scope') == 'mine':
            domain.append(('employee_id', 'in', self.env.user.employee_ids.ids))
        if options.get('employee_id'):
            domain.append(('employee_id', '=', int(options['employee_id'])))
        if options.get('product_id'):
            domain.append(('product_id', '=', int(options['product_id'])))
        return date_from, date_to, group, states, domain

    @api.model
    def _report_key_domain(self, group, key):
        """The expenses behind one row of the report."""
        field = REPORT_GROUPS[group]
        if group == 'month':
            first = fields.Date.to_date(key)
            return [('date', '>=', first), ('date', '<', first + relativedelta(months=1))]
        if group in ('state', 'paid_by'):
            return [(field, '=', key or False)]
        return [(field, '=', int(key) if key else False)]

    @api.model
    def _report_rows(self, group, domain):
        field = REPORT_GROUPS[group]
        selection = {}
        if group in ('state', 'paid_by'):
            selection = dict(self._fields[field.split(':')[0]]._description_selection(self.env))
        if group == 'paid_by':
            selection = {'own_account': _("Paid by the employee"),
                         'company_account': _("Paid by the company")}
        rows = []
        for value, count, amount in self._read_group(
                domain, [field], ['__count', 'total_amount:sum']):
            if group == 'month':
                key = fields.Date.to_string(value) if value else ''
                label = format_date(self.env, value, date_format='MMMM y') if value else _("No date")
                icon = ''
            elif group in ('state', 'paid_by'):
                key, label, icon = value or '', selection.get(value, value or _("Not set")), ''
            else:
                key = value.id if value else 0
                label = value.display_name if value else _("Not set")
                icon = ''
                if group == 'category':
                    label = value.name if value else _("Not set")
                    icon = value.product_tmpl_id._expense_desk_icon() if value else 'fa-file-text-o'
            rows.append({'key': key, 'label': label, 'icon': icon, 'count': count,
                         'amount': amount or 0.0})
        if group == 'month':
            rows.sort(key=lambda row: row['key'])
        elif group == 'state':
            rows.sort(key=lambda row: REPORT_STATES.index(row['key'])
                      if row['key'] in REPORT_STATES else 99)
        else:
            rows.sort(key=lambda row: (-row['amount'], row['label']))
        total = sum(row['amount'] for row in rows)
        top = max([abs(row['amount']) for row in rows] or [0.0])
        for row in rows:
            row['share'] = round(row['amount'] * 100.0 / total, 1) if total else 0.0
            row['bar'] = round(abs(row['amount']) * 100.0 / top, 1) if top else 0.0
        return rows

    # ------------------------------------------------------------------ the answer
    @api.model
    def desk_report(self, options=None):
        date_from, date_to, group, states, domain = self._report_query(options)
        labels = dict(self._fields['state']._description_selection(self.env))
        # the chips: what there is in each status over the period, whichever are on
        by_state = {state: {'count': 0, 'amount': 0.0} for state in REPORT_STATES}
        for state, count, amount in self._read_group(domain, ['state'],
                                                     ['__count', 'total_amount:sum']):
            if state in by_state:
                by_state[state] = {'count': count, 'amount': amount or 0.0}
        if states:
            domain = domain + [('state', 'in', states)]
        rows = self._report_rows(group, domain)
        total = sum(row['amount'] for row in rows)
        count = sum(row['count'] for row in rows)
        people = self._read_group(domain, [], ['employee_id:count_distinct'])[0][0]
        return {
            'date_from': fields.Date.to_string(date_from),
            'date_to': fields.Date.to_string(date_to),
            'period_label': self._report_period_label(date_from, date_to),
            'periods': self._report_periods(),
            'group': group,
            'groups': [
                {'key': 'category', 'label': _("Category")},
                {'key': 'employee', 'label': _("Employee")},
                {'key': 'department', 'label': _("Department")},
                {'key': 'month', 'label': _("Month")},
                {'key': 'state', 'label': _("Status")},
                {'key': 'paid_by', 'label': _("Paid by")},
            ],
            'states': [{'key': state, 'label': labels.get(state, state),
                        'on': not states or state in states, **by_state[state]}
                       for state in REPORT_STATES],
            'rows': rows, 'total': total, 'count': count, 'people': people,
            'average': total / count if count else 0.0,
            'currency': self._desk_currency(),
        }

    @api.model
    def _report_period_label(self, date_from, date_to):
        if date_from.day == 1 and date_to == date_from + relativedelta(months=1, days=-1):
            return format_date(self.env, date_from, date_format='MMMM y')
        return '%s – %s' % (format_date(self.env, date_from, date_format='d MMM y'),
                            format_date(self.env, date_to, date_format='d MMM y'))

    @api.model
    def desk_report_lines(self, options, key):
        """The expenses behind one row."""
        _date_from, _date_to, group, states, domain = self._report_query(options)
        if states:
            domain = domain + [('state', 'in', states)]
        domain = domain + self._report_key_domain(group, key)
        labels = dict(self._fields['state']._description_selection(self.env))
        expenses = self.search(domain, order='date desc, id desc', limit=LINES_LIMIT)
        return {'rows': [expense._desk_row(labels) for expense in expenses],
                'more': max(self.search_count(domain) - len(expenses), 0)}

    @api.model
    def desk_report_open(self, options, key=None):
        """The same expenses in Odoo's own list: to filter further, group, export."""
        date_from, date_to, group, states, domain = self._report_query(options)
        if states:
            domain = domain + [('state', 'in', states)]
        if key is not None:
            domain = domain + self._report_key_domain(group, key)
        return {
            'type': 'ir.actions.act_window', 'res_model': 'hr.expense',
            'name': _("Expenses — %s", self._report_period_label(date_from, date_to)),
            'view_mode': 'list,form,pivot,graph',
            'views': [(False, 'list'), (False, 'form'), (False, 'pivot'), (False, 'graph')],
            'domain': domain, 'context': {'create': False},
        }

    @api.model
    def desk_report_print(self, options):
        date_from, date_to, group, states, domain = self._report_query(options)
        if states:
            domain = domain + [('state', 'in', states)]
        expenses = self.search(domain, order='employee_id, date, id')
        if not expenses:
            raise UserError(_("There is no expense in this period to print."))
        return self.env.ref('ebshel_hr_expense.action_report_expense_statement').with_context(
            expense_statement={'period': self._report_period_label(date_from, date_to),
                               'group': group}).report_action(expenses)

    def _statement_summary(self, group=None):
        """The totals at the head of the printed statement: by category, or by what
        the desk was grouped on."""
        group = group if group in REPORT_GROUPS else 'category'
        return self._report_rows(group, [('id', 'in', self.ids)])

    # ------------------------------------------------------------------ Excel
    @api.model
    def desk_report_xlsx(self, options):
        """(file name, bytes) of the report as a workbook: the summary as on screen,
        and every expense behind it on a second sheet."""
        date_from, date_to, group, states, domain = self._report_query(options)
        if states:
            domain = domain + [('state', 'in', states)]
        rows = self._report_rows(group, domain)
        expenses = self.search(domain, order='date, employee_id, id')
        labels = dict(self._fields['state']._description_selection(self.env))
        group_label = {'category': _("Category"), 'employee': _("Employee"),
                       'department': _("Department"), 'month': _("Month"),
                       'state': _("Status"), 'paid_by': _("Paid by")}[group]
        period = self._report_period_label(date_from, date_to)
        company = self.env.company

        if xlsxwriter is None:
            raise UserError(_("The xlsxwriter library is not installed on the server."))
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        title = book.add_format({'bold': True, 'font_size': 14})
        muted = book.add_format({'font_color': '#6b7785'})
        head = book.add_format({'bold': True, 'bg_color': '#1f2933', 'font_color': '#ffffff',
                                'border': 1})
        text = book.add_format({'border': 1})
        money = book.add_format({'border': 1, 'num_format': '#,##0.00'})
        number = book.add_format({'border': 1, 'num_format': '0'})
        percent = book.add_format({'border': 1, 'num_format': '0.0"%"'})
        day = book.add_format({'border': 1, 'num_format': 'dd-mmm-yyyy'})
        total_text = book.add_format({'bold': True, 'border': 1, 'bg_color': '#f4f6f8'})
        total_money = book.add_format({'bold': True, 'border': 1, 'bg_color': '#f4f6f8',
                                       'num_format': '#,##0.00'})
        total_number = book.add_format({'bold': True, 'border': 1, 'bg_color': '#f4f6f8',
                                        'num_format': '0'})

        sheet = book.add_worksheet(_("Summary")[:31])
        sheet.write(0, 0, _("Expenses — %s", company.name), title)
        sheet.write(1, 0, period, muted)
        if states:
            sheet.write(2, 0, _("Status: %s", ', '.join(labels.get(s, s) for s in states)), muted)
        line = 4
        for column, label in enumerate((group_label, _("Expenses"), _("Amount"), _("Share"))):
            sheet.write(line, column, label, head)
        for row in rows:
            line += 1
            sheet.write(line, 0, row['label'], text)
            sheet.write_number(line, 1, row['count'], number)
            sheet.write_number(line, 2, row['amount'], money)
            sheet.write_number(line, 3, row['share'], percent)
        line += 1
        sheet.write(line, 0, _("Total"), total_text)
        sheet.write_number(line, 1, sum(row['count'] for row in rows), total_number)
        sheet.write_number(line, 2, sum(row['amount'] for row in rows), total_money)
        sheet.write(line, 3, '', total_text)
        sheet.set_column(0, 0, 38)
        sheet.set_column(1, 1, 11)
        sheet.set_column(2, 2, 16)
        sheet.set_column(3, 3, 9)

        lines = book.add_worksheet(_("Expenses")[:31])
        columns = (_("Date"), _("Employee"), _("Department"), _("Category"), _("Description"),
                   _("Paid by"), _("Status"), _("Quantity"), _("Amount"), _("Bill"))
        for column, label in enumerate(columns):
            lines.write(0, column, label, head)
        line = 0
        for expense in expenses:
            line += 1
            if expense.date:
                lines.write_datetime(line, 0, fields.Datetime.to_datetime(expense.date), day)
            else:
                lines.write(line, 0, '', text)
            lines.write(line, 1, expense.employee_id.name or '', text)
            lines.write(line, 2, expense.department_id.name or '', text)
            lines.write(line, 3, expense.product_id.name or '', text)
            lines.write(line, 4, expense.name or '', text)
            lines.write(line, 5, _("Company") if expense.payment_mode == 'company_account'
                        else _("Employee"), text)
            lines.write(line, 6, labels.get(expense.state, ''), text)
            lines.write_number(line, 7, expense.quantity or 0.0, money)
            lines.write_number(line, 8, expense.total_amount or 0.0, money)
            lines.write(line, 9, _("Yes") if expense.nb_attachment else _("No"), text)
        line += 1
        lines.write(line, 0, _("Total"), total_text)
        for column in range(1, 8):
            lines.write(line, column, '', total_text)
        lines.write_number(line, 8, sum(expenses.mapped('total_amount')), total_money)
        lines.write(line, 9, '', total_text)
        lines.freeze_panes(1, 0)
        lines.autofilter(0, 0, max(line - 1, 0), len(columns) - 1)
        for column, width in enumerate((13, 26, 20, 24, 40, 11, 13, 10, 14, 6)):
            lines.set_column(column, column, width)
        book.close()
        name = _("Expenses %s.xlsx", period.replace('–', '-').replace('/', '-'))
        return name, output.getvalue()
