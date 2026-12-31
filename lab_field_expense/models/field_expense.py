# -*- coding: utf-8 -*-
"""The expense sheet of My Day.

Read and written as the executive, through hr.expense and the Expense Desk's own
checks: what they may not do in the Expenses app, the sheet does not do for them.
"""
from datetime import timedelta

from psycopg2.errors import UniqueViolation

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_date

# How far back "usual" looks, and how far back the list goes.
USUAL_DAYS = 60
LIST_DAYS = 31
# An expense older than this is for the office to enter.
BACK_DAYS = 31


class LabFieldExpense(models.AbstractModel):
    _name = 'lab.field.expense'
    _description = 'Field Expense Sheet'

    # ------------------------------------------------------------------ reading
    @api.model
    def sheet(self):
        """All the sheet shows, in one reading: it is kept on the phone, so that the
        next opening does not wait for the signal."""
        Expense = self.env['hr.expense']
        employee = self.env.user.employee_id
        today = fields.Date.context_today(self)
        currency = self.env.company.currency_id
        data = {
            'employee': bool(employee),
            'today': fields.Date.to_string(today),
            'earliest': fields.Date.to_string(today - timedelta(days=BACK_DAYS)),
            'currency': {'symbol': currency.symbol, 'digits': currency.decimal_places},
            'categories': [], 'usual': [], 'days': [], 'places': {},
            'figures': {'month': 0.0, 'draft': 0.0, 'office': 0.0, 'approved': 0.0},
        }
        if not employee:
            return data
        since = min(today - timedelta(days=USUAL_DAYS), today.replace(day=1))
        mine = Expense.search([('employee_id', '=', employee.id), ('date', '>=', since)],
                              order='date desc, id desc', limit=600)
        categories = self._categories()
        data['categories'] = self._with_amounts(categories, mine)
        data['usual'] = self._usual(categories, mine)
        data['places'] = self._places(today)
        month = mine.filtered(lambda e: e.date >= today.replace(day=1) and e.state != 'refused')
        data['figures'].update(
            month=sum(month.mapped('total_amount')),
            draft=sum(mine.filtered(lambda e: e.state == 'draft').mapped('total_amount')),
            office=sum(mine.filtered(lambda e: e.state == 'submitted').mapped('total_amount')),
            approved=sum(mine.filtered(lambda e: e.state in ('approved', 'posted', 'in_payment')
                                       and e.payment_mode == 'own_account').mapped('total_amount')))
        days = {}
        first = today - timedelta(days=LIST_DAYS)
        for expense in mine:
            # an unsent or refused one stays in sight however old it is
            if expense.date < first and expense.state not in ('draft', 'refused'):
                continue
            day = days.setdefault(expense.date, {
                'date': fields.Date.to_string(expense.date),
                'label': format_date(self.env, expense.date, date_format='EEE d MMM'),
                'total': 0.0, 'rows': []})
            day['rows'].append(self._row(expense))
            if expense.state != 'refused':
                day['total'] += expense.total_amount
        data['days'] = list(days.values())
        return data

    @api.model
    def _categories(self):
        products = self.env['product.product'].search([
            ('can_be_expensed', '=', True), ('fw_expense', '=', True),
            ('company_id', 'in', (False, self.env.company.id))])
        # a category with a cost is claimed by quantity (so many km): the Desk's business
        return products.filtered(lambda p: not p.standard_price).sorted(
            lambda p: (p.fw_expense_sequence, p.id))

    @api.model
    def _label(self, product):
        return product.fw_expense_label or product.name or ''

    @api.model
    def _other(self):
        return self.env.ref('hr_expense.product_product_no_cost', raise_if_not_found=False)

    @api.model
    def _with_amounts(self, categories, mine):
        """The buttons, each with the amounts this person last gave under it."""
        other = self._other()
        rows = []
        for product in categories:
            amounts = []
            for expense in mine:
                if expense.product_id == product and expense.total_amount not in amounts:
                    amounts.append(expense.total_amount)
                    if len(amounts) == 4:
                        break
            rows.append({
                'id': product.id, 'name': self._label(product),
                'icon': product.product_tmpl_id._expense_desk_icon(),
                'amounts': amounts,
                # "Other" says nothing by itself
                'say': bool(other) and product == other,
            })
        return rows

    @api.model
    def _usual(self, categories, mine):
        """The same thing for the same money, on two days or more: offered whole."""
        seen = {}
        for expense in mine:
            if expense.product_id in categories and expense.state != 'refused':
                key = (expense.product_id, expense.total_amount)
                seen.setdefault(key, set()).add(expense.date)
        often = sorted((key for key, days in seen.items() if len(days) > 1),
                       key=lambda key: (-len(seen[key]), key[1]))[:4]
        other = self._other()
        return [{'product_id': product.id, 'name': self._label(product), 'amount': amount,
                 'icon': product.product_tmpl_id._expense_desk_icon()}
                for product, amount in often if product != other]

    @api.model
    def _places(self, today):
        """{day: clinics}: where this person was, the clinic they are at now first."""
        places = {}
        if not self.env['lab.visit'].has_access('read'):
            return places
        visits = self.env['lab.visit'].search([
            ('user_id', '=', self.env.uid), ('date', '>=', today - timedelta(days=7)),
            ('date', '<=', today), ('state', 'in', ('open', 'done'))])
        for visit in visits.sorted(lambda v: (v.state == 'open', v.check_in or v.create_date), reverse=True):
            names = places.setdefault(fields.Date.to_string(visit.date), [])
            name = visit.partner_id.name
            if name and name not in names:
                names.append(name)
        return places

    @api.model
    def _row(self, expense):
        main = expense.message_main_attachment_id
        states = {
            'draft': ('draft', _("Goes tonight") if expense.fw_token else _("Not sent yet")),
            'submitted': ('office', _("With the office")),
            'refused': ('refused', _("Refused")),
            'paid': ('paid', _("Paid")),
        }
        tone, said = states.get(expense.state, ('approved', _("Approved")))
        return {
            'id': expense.id, 'token': expense.fw_token or '',
            'product_id': expense.product_id.id,
            'category': self._label(expense.product_id),
            'icon': expense.product_id.product_tmpl_id._expense_desk_icon(),
            'amount': expense.total_amount, 'date': fields.Date.to_string(expense.date),
            'note': expense.name if expense.name != expense.product_id.name
            and expense.name != self._label(expense.product_id) else '',
            'place': expense.fw_place or '',
            'state': tone, 'said': said, 'reason': expense.fw_refused_reason or '',
            'bill': main.id or False,
            'bill_image': (main.mimetype or '').startswith('image/'),
        }

    # ------------------------------------------------------------------ entering
    @api.model
    def _mine(self, expense_id):
        expense = self.env['hr.expense'].search([
            ('id', '=', int(expense_id)), ('employee_id', '=', self.env.user.employee_id.id)])
        if not expense:
            raise UserError(_("That expense is no longer there."))
        return expense

    @api.model
    def save(self, values):
        """One expense, new or changed -> the sheet. Sent again with the same token, it
        is the same expense."""
        Expense = self.env['hr.expense']
        employee = self.env.user.employee_id
        if not employee:
            raise UserError(_("Ask HR to link your user to an employee record: then your expenses can be entered."))
        token = str(values.get('token') or '')[:64]
        if not token:
            raise UserError(_("Enter the expense again."))
        if not values.get('id') and Expense.search_count(
                [('fw_token', '=', token), ('employee_id', '=', employee.id)], limit=1):
            return self.sheet()
        day = Expense._desk_day(values.get('date'))
        if day < fields.Date.context_today(self) - timedelta(days=BACK_DAYS):
            raise UserError(_("That is more than %s days ago: ask the office to enter it.", BACK_DAYS))
        product = self.env['product.product'].browse(int(values.get('product_id') or 0)).exists()
        note = str(values.get('note') or '').strip()[:200]
        if product and product == self._other() and not note:
            raise UserError(_("Say what it was."))
        place = str(values.get('place') or '').strip()[:120]
        vals = Expense._desk_vals({
            'product_id': product.id, 'amount': values.get('amount'),
            'name': note or (self._label(product) if product else ''),
        }, employee, day)
        vals.update(fw_place=place or False, description=_("At %s", place) if place else False)
        if values.get('id'):
            expense = self._mine(values['id'])
            if expense.state != 'draft':
                raise UserError(_("The office already has this expense: take it back to change it."))
            vals.pop('employee_id')
            expense.write(vals)
        else:
            try:
                with self.env.cr.savepoint():
                    expense = Expense.create(dict(vals, fw_token=token))
            except UniqueViolation:
                # the first sending of it was still on its way in, and is in now
                return self.sheet()
        if values.get('id') and values.get('receipt'):
            expense.attachment_ids.unlink()   # another photo instead of the first
        expense._desk_attach(values.get('receipt'))
        return self.sheet()

    @api.model
    def remove(self, expense_id):
        expense = self._mine(expense_id)
        if expense.state != 'draft':
            raise UserError(_("The office already has this expense: take it back first."))
        expense.unlink()
        return self.sheet()

    @api.model
    def take_back(self, expense_id):
        """Back from the office's list, to change: until somebody has decided on it."""
        expense = self._mine(expense_id)
        if expense.state != 'submitted':
            raise UserError(_("The office has already decided on this expense."))
        expense.action_reset()
        return self.sheet()

    @api.model
    def send(self):
        """Not waiting for the night."""
        drafts = self.env['hr.expense'].search([
            ('employee_id', '=', self.env.user.employee_id.id), ('state', '=', 'draft')])
        if drafts:
            drafts.action_submit()
        return self.sheet()
