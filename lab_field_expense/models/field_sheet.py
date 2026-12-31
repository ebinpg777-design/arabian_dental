# -*- coding: utf-8 -*-
"""The collection and expense sheet of an executive: the paper one, a line a day.

(client, 2026-12-31, with a photo of the paper: "executives can see the reports like
this. They can decide which KM can be taken from GPS or From travel")

Nothing is stored here. Money comes from the finished visits and the collections
without a visit, as on My Day; kilometres and what they pay from the Travel claim;
food and the rest from the expenses.
"""
import calendar
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_date

MONEY = ('cash', 'cheque', 'transfer', 'collected', 'km_expense', 'food', 'other', 'expense')
FIGURES = MONEY + ('km',)
MAX_DAYS = 62


class LabFieldSheet(models.AbstractModel):
    _name = 'lab.field.sheet'
    _description = 'Collection and Expense Sheet'

    # ------------------------------------------------------------------ whose, when
    @api.model
    def _is_manager(self):
        return self.env.user.has_group('lab_fieldwork.group_fieldwork_manager')

    @api.model
    def _person(self, user_id=None):
        """Whose sheet: one's own, and for a field work manager any field person's."""
        user = self.env['res.users'].sudo().browse(int(user_id or self.env.uid)).exists()
        if user and user.id != self.env.uid and not self._is_manager():
            raise AccessError(_("You can open only your own report."))
        if not user or (user.id == self.env.uid and not self._is_manager() and not self.env.user.has_group(
                'lab_fieldwork.group_fieldwork_executive')):
            raise AccessError(_("This report is for the field executives."))
        return user

    @api.model
    def _half(self, day):
        """The half month a day is in: the paper is handed in twice a month."""
        if day.day <= 15:
            return day.replace(day=1), day.replace(day=15)
        return day.replace(day=16), day.replace(day=calendar.monthrange(day.year, day.month)[1])

    @api.model
    def _span(self, date_from=None, date_to=None):
        today = fields.Date.context_today(self)
        first, last = fields.Date.to_date(date_from), fields.Date.to_date(date_to)
        if not first or not last:
            first, last = self._half(today)
        if last < first:
            raise UserError(_("The last day is before the first."))
        if (last - first).days >= MAX_DAYS:
            raise UserError(_("Two months at a time, at the most."))
        return first, last

    @api.model
    def _periods(self):
        """The last halves, newest first, and the months they make."""
        today = fields.Date.context_today(self)
        halves, day = [], today
        for _i in range(4):
            first, last = self._half(day)
            halves.append((first, last))
            day = first - timedelta(days=1)
        month = today.replace(day=1)
        before = (month - timedelta(days=1)).replace(day=1)
        whole = [(m, m.replace(day=calendar.monthrange(m.year, m.month)[1])) for m in (month, before)]
        return [{
            'from': fields.Date.to_string(a), 'to': fields.Date.to_string(b),
            'label': '%s - %s %s' % (a.day, b.day, format_date(self.env, a, date_format='MMM')),
        } for a, b in halves] + [{
            'from': fields.Date.to_string(a), 'to': fields.Date.to_string(b),
            'label': format_date(self.env, a, date_format='MMMM'),
        } for a, b in whole]

    # ------------------------------------------------------------------ the figures
    @api.model
    def _rows(self, user, first, last):
        """One line for each day up to today, the empty ones too, as on the paper."""
        last = min(last, fields.Date.context_today(self))
        rows, day = {}, first
        while day <= last:
            rows[day] = dict.fromkeys(FIGURES, 0.0) | {
                'date': day, 'trip_id': False, 'source': '', 'travel_km': 0.0, 'gps_km': 0.0,
                'rate': 0.0, 'locked': True, 'trip_state': '', 'waiting': False}
            day += timedelta(days=1)
        if not rows:
            return []
        span = [('user_id', '=', user.id), ('date', '>=', first), ('date', '<=', last)]
        for visit in self.env['lab.visit'].sudo().search(span + [('state', '=', 'done'), ('collected', '>', 0)]):
            row = rows[visit.date]
            row['cash'] += visit.collected_cash
            row['cheque'] += visit.collected_cheque
            row['transfer'] += visit.collected_online
        column = {'cash': 'cash', 'cheque': 'cheque', 'online': 'transfer'}
        for taken in self.env['lab.cash.collection'].sudo().search(span):
            rows[taken.date][column[taken.pay_mode]] += taken.amount
        for trip in self.env['lab.trip'].sudo().search(
                span + [('state', '!=', 'cancel'), ('company_id', '=', self.env.company.id)]):
            rows[trip.date].update(
                trip_id=trip.id, source=trip.km_source, travel_km=trip.distance, gps_km=trip.gps_km,
                km=trip.claim_km, km_expense=trip.amount, rate=trip.rate, trip_state=trip.state,
                locked=trip.state == 'approved')
        meal = self.env.ref('hr_expense.expense_product_meal', raise_if_not_found=False)
        for expense in self.env['hr.expense'].sudo().search([
                ('employee_id', 'in', user.employee_ids.ids), ('company_id', '=', self.env.company.id),
                ('date', '>=', first), ('date', '<=', last), ('state', '!=', 'refused')]):
            row = rows[expense.date]
            row['food' if meal and expense.product_id == meal else 'other'] += expense.total_amount
            row['waiting'] = row['waiting'] or expense.state in ('draft', 'submitted')
        for row in rows.values():
            row['collected'] = row['cash'] + row['cheque'] + row['transfer']
            row['expense'] = row['km_expense'] + row['food'] + row['other']
        return list(rows.values())

    @api.model
    def _totals(self, rows):
        return {name: sum(row[name] for row in rows) for name in FIGURES}

    @api.model
    def sheet(self, date_from=None, date_to=None, user_id=None):
        user = self._person(user_id)
        first, last = self._span(date_from, date_to)
        rows = self._rows(user, first, last)
        manager = self._is_manager()
        states = dict(self.env['lab.trip']._fields['state']._description_selection(self.env))
        return {
            'from': fields.Date.to_string(first), 'to': fields.Date.to_string(last),
            'person': {'id': user.id, 'name': user.name},
            'people': [{'id': p.id, 'name': p.name} for p in self.env['res.users'].sudo().search(
                [('fw_is_field_person', '=', True)], order='name')] if manager else [],
            'periods': self._periods(),
            'symbol': self.env.company.currency_id.symbol,
            'totals': self._totals(rows),
            'rows': [dict(
                row, date=fields.Date.to_string(row['date']),
                label=format_date(self.env, row['date'], date_format='EEE d MMM'),
                sunday=row['date'].weekday() == 6, trip_said=states.get(row['trip_state'], ''),
            ) for row in rows],
        }

    @api.model
    def choose_km(self, trip_ids, source, date_from=None, date_to=None, user_id=None):
        """The days' kilometres from the Travel or from the GPS -> the sheet.

        Written as the person asking: their own days, or a manager's right."""
        if source not in ('travel', 'gps'):
            raise UserError(_("Choose Travel or GPS."))
        user = self._person(user_id)
        trips = self.env['lab.trip'].search([
            ('id', 'in', [int(i) for i in trip_ids or []]), ('user_id', '=', user.id),
            ('state', 'not in', ('approved', 'cancel')), ('km_source', '!=', source)])
        if source == 'gps':
            trips = trips.filtered('gps_km')   # a day the phone did not record has nothing to pay
        if trips:
            trips.write({'km_source': source})
        return self.sheet(date_from, date_to, user_id) | {'changed': len(trips)}

    # ------------------------------------------------------------------ on paper
    @api.model
    def print_sheet(self, date_from=None, date_to=None, user_id=None):
        user = self._person(user_id)
        first, last = self._span(date_from, date_to)
        return self.env.ref('lab_field_expense.report_field_sheet').report_action(None, data={
            'date_from': fields.Date.to_string(first), 'date_to': fields.Date.to_string(last),
            'user_id': user.id})


class ReportFieldSheet(models.AbstractModel):
    _name = 'report.lab_field_expense.field_sheet'
    _description = 'Collection and Expense Sheet (print)'

    @api.model
    def _get_report_values(self, docids, data=None):
        Sheet = self.env['lab.field.sheet']
        data = data or {}
        # asked again here: the address of a print can be typed by anybody
        user = Sheet._person(data.get('user_id'))
        first, last = Sheet._span(data.get('date_from'), data.get('date_to'))
        rows = Sheet._rows(user, first, last)
        # a half month to a table, as on the paper
        parts = {}
        for row in rows:
            parts.setdefault(Sheet._half(row['date']), []).append(row)
        return {
            'doc_ids': [user.id], 'doc_model': 'res.users', 'docs': user,
            'company': self.env.company, 'person': user, 'first': first, 'last': last,
            'parts': [{'rows': part, 'totals': Sheet._totals(part)} for part in parts.values()],
            'totals': Sheet._totals(rows),
            'day': lambda d: format_date(self.env, d, date_format='dd/MM/yy'),
            'weekday': lambda d: format_date(self.env, d, date_format='EEE'),
            'money': lambda v: self._figure(v, 2), 'km': lambda v: self._figure(v, 1),
        }

    @api.model
    def _figure(self, value, digits):
        """1,23,456.50; no decimals when there are none, nothing for nothing."""
        if abs(value) < 0.005:
            return ''
        whole, _dot, cents = ('%.*f' % (digits, abs(value))).partition('.')
        head, tail = whole[:-3], whole[-3:]
        while len(head) > 2:
            head, tail = head[:-2], head[-2:] + ',' + tail
        text = (head + ',' if head else '') + tail
        return ('-' if value < 0 else '') + text + ('.' + cents if cents.strip('0') else '')
