# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
"""The Expense Desk: an expense entered in three taps, approved in one.

Odoo's own screens ask an employee to open a form, find a product in a drop-down and
upload a file, and ask an approver to open each expense in turn. The desk is one
screen for both: the categories as buttons, an amount, a photo of the bill; the
month's expenses under it by day; and for whoever approves, everyone's submitted
expenses with the bill beside each and Approve in the row.

Nothing here goes around Odoo's rules. Every expense is created, submitted,
approved and refused through the standard methods, as the user who pressed the
button: what a user may not do in the Expenses app, the desk refuses too.
"""
import base64
import binascii
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_date

# A bill photographed on a phone is made small in the browser first; anything still
# larger than this is not a bill.
RECEIPT_MAX_BYTES = 8 * 1024 * 1024
RECEIPT_TYPES = ('image/jpeg', 'image/png', 'image/webp', 'image/gif', 'application/pdf')
MINE_LIMIT = 300
APPROVE_LIMIT = 300

OPEN_STATES = ('draft', 'submitted', 'approved', 'posted', 'in_payment')


class HrExpense(models.Model):
    _inherit = 'hr.expense'

    # ------------------------------------------------------------------ rules
    def _can_be_autovalidated(self):
        """Odoo approves an expense by itself when its employee has no approver set.
        That lets anyone without a manager approve their own claim, and stops an
        employee with no accounting rights from submitting at all: the approval
        writes a journal entry they may not write. Here an expense skips the wait
        only when whoever submits it could have approved it anyway; the others wait
        for someone who approves everyone's expenses."""
        return super()._can_be_autovalidated() and self.can_approve

    @api.model
    def _desk_prepares(self):
        """Whether this user enters expenses for the others."""
        user = self.env.user
        return (user.has_group('ebshel_hr_expense.group_expense_preparer')
                or user.has_group('hr_expense.group_hr_expense_user'))

    @api.model
    def _desk_person(self, employee_id=None):
        """Whose expenses the desk is about: the user's own, or the employee they
        enter for."""
        own = self.env.user.employee_id
        if not employee_id or int(employee_id) == own.id:
            return own
        if not self._desk_prepares():
            raise AccessError(_("You enter your own expenses only."))
        person = self.env['hr.employee'].sudo().search([
            ('id', '=', int(employee_id)), ('company_id', 'in', (False, self.env.company.id))])
        if not person:
            raise UserError(_("That employee is no longer there."))
        return person.sudo(False)

    def _prepared_for_others(self):
        """Those this user may submit and take back for their employee, without being
        one who approves."""
        if self.env.su or not self.env.user.has_group('ebshel_hr_expense.group_expense_preparer'):
            return self.browse()
        own = self.env.user.employee_ids
        return self.filtered(lambda e: e.employee_id and e.employee_id not in own and not e.can_approve)

    def action_submit(self):
        prepared = self._prepared_for_others().filtered(lambda e: e.state == 'draft')
        others = self - prepared
        res = super(HrExpense, others).action_submit() if others else None
        for expense in prepared:
            if not expense.manager_id:
                expense.sudo().manager_id = expense._get_default_responsible_for_approval()
        if prepared:
            prepared.approval_state = 'submitted'
            prepared.sudo().update_activities_and_mails()
        return res

    def _compute_is_editable(self):
        super()._compute_is_editable()
        for expense in self._prepared_for_others():
            if expense.state == 'draft':
                expense.is_editable = True

    def _compute_can_reset(self):
        super()._compute_can_reset()
        for expense in self._prepared_for_others():
            if expense.state in ('submitted', 'refused'):
                expense.can_reset = True

    def _desk_waits_for(self):
        """Who a submitted expense waits for, in words the employee reads."""
        self.ensure_one()
        if self.state != 'submitted':
            return ''
        expense = self.sudo()
        manager = expense.manager_id or expense._get_default_responsible_for_approval()
        # Odoo names the employee's manager even when that manager has no right to
        # approve expenses: then it is not them the expense waits for
        if manager and (manager == expense.employee_id.expense_manager_id
                        or manager.has_group('hr_expense.group_hr_expense_team_approver')):
            return manager.name
        return _("the expenses approver")

    # ------------------------------------------------------------------ pieces
    @api.model
    def _desk_number(self, value, what):
        """A figure typed in a browser as a number: float() also takes 'nan' and
        'inf', and neither is an amount."""
        try:
            number = float(value or 0.0)
        except (TypeError, ValueError):
            raise UserError(_("%(what)s: %(value)s is not a number.", what=what, value=value))
        if number != number or number in (float('inf'), float('-inf')):
            raise UserError(_("%(what)s: %(value)s is not a number.", what=what, value=value))
        return number

    @api.model
    def _desk_currency(self):
        currency = self.env.company.currency_id.sudo()
        return {'symbol': currency.symbol or '', 'position': currency.position,
                'digits': currency.decimal_places}

    @api.model
    def _desk_categories(self, employee=None):
        """What can be claimed, as buttons: the expense categories of the company."""
        products = self.env['product.product'].search([
            ('can_be_expensed', '=', True),
            ('company_id', 'in', (False, self.env.company.id)),
        ], order='name')
        # the ones this person claims most come first: that is the button they want
        used = {}
        employee = employee or self.env.user.employee_id
        if employee and products:
            since = fields.Date.context_today(self) - relativedelta(months=6)
            for product, count in self._read_group(
                    [('employee_id', '=', employee.id), ('date', '>=', since),
                     ('product_id', 'in', products.ids)], ['product_id'], ['__count']):
                used[product.id] = count
        rows = []
        for product in products.sorted(lambda p: (-used.get(p.id, 0), (p.name or '').lower())):
            cost = product.standard_price or 0.0
            rows.append({
                'id': product.id, 'name': product.name,
                'icon': product.product_tmpl_id._expense_desk_icon(),
                # a category with a cost is claimed by quantity: so many km at so much
                'has_cost': bool(cost), 'price': cost,
                'uom': product.uom_id.name if cost else '',
            })
        return rows

    def _desk_row(self, states, can_approve=None):
        self.ensure_one()
        main = self.message_main_attachment_id
        mimetype = main.mimetype or ''
        return {
            'id': self.id,
            'name': self.name or self.product_id.name or '',
            'date': fields.Date.to_string(self.date) if self.date else '',
            'date_label': format_date(self.env, self.date, date_format='EEE d MMM') if self.date else '',
            'category': self.product_id.name or '',
            'icon': self.product_id.product_tmpl_id._expense_desk_icon() if self.product_id else 'fa-file-text-o',
            'amount': self.total_amount,
            'quantity': self.quantity if self.product_has_cost else 0.0,
            'uom': self.product_uom_id.name if self.product_has_cost else '',
            'state': self.state, 'state_label': states.get(self.state, ''),
            'company_paid': self.payment_mode == 'company_account',
            'receipt': main.id or False,
            'receipt_image': mimetype.startswith('image/'),
            'receipts': self.nb_attachment,
            'employee': self.employee_id.name or '',
            'employee_id': self.employee_id.id,
            'note': self.description or '',
            'waits_for': self._desk_waits_for(),
            'duplicate': bool(self.duplicate_expense_ids) if can_approve else False,
            'over_limit': bool(self.is_expense_exceeding_job_position_limit),
        }

    # ------------------------------------------------------------------ the desk
    @api.model
    def desk_data(self, period=None, employee_id=None):
        """What the desk shows: my month by day, what waits for me to approve."""
        today = fields.Date.context_today(self)
        first = (fields.Date.to_date(period) if period else today).replace(day=1)
        after = first + relativedelta(months=1)
        employee = self._desk_person(employee_id)
        states = dict(self._fields['state']._description_selection(self.env))

        mine = self.browse()
        if employee:
            mine = self.search([('employee_id', '=', employee.id), ('date', '>=', first),
                                ('date', '<', after)], order='date desc, id desc',
                               limit=MINE_LIMIT)
        days, by_day = [], {}
        for expense in mine:
            if expense.date not in by_day:
                by_day[expense.date] = {
                    'date': fields.Date.to_string(expense.date),
                    'day': format_date(self.env, expense.date, date_format='d'),
                    'label': format_date(self.env, expense.date, date_format='EEEE'),
                    'today': expense.date == today, 'total': 0.0, 'rows': []}
                days.append(by_day[expense.date])
            day = by_day[expense.date]
            day['rows'].append(expense._desk_row(states))
            if expense.state != 'refused':
                day['total'] += expense.total_amount

        def tally(records):
            return {'count': len(records), 'amount': sum(records.mapped('total_amount'))}

        month = mine.filtered(lambda e: e.state != 'refused')
        categories = {}
        for expense in month:
            entry = categories.setdefault(expense.product_id.id, {
                'id': expense.product_id.id, 'name': expense.product_id.name or '',
                'icon': expense.product_id.product_tmpl_id._expense_desk_icon()
                if expense.product_id else 'fa-file-text-o', 'amount': 0.0, 'count': 0})
            entry['amount'] += expense.total_amount
            entry['count'] += 1
        month_total = sum(month.mapped('total_amount'))
        split = sorted(categories.values(), key=lambda c: -c['amount'])
        for entry in split:
            entry['share'] = round(entry['amount'] * 100.0 / month_total, 1) if month_total else 0.0

        # what is open now, whatever month it is dated in
        waiting = {'draft': {'count': 0, 'amount': 0.0}, 'submitted': {'count': 0, 'amount': 0.0},
                   'reimburse': {'count': 0, 'amount': 0.0}}
        if employee:
            for state, mode, count, amount in self._read_group(
                    [('employee_id', '=', employee.id), ('state', 'in', OPEN_STATES)],
                    ['state', 'payment_mode'], ['__count', 'total_amount:sum']):
                if state in ('draft', 'submitted'):
                    key = state
                elif mode == 'own_account':
                    key = 'reimburse'       # approved and not yet paid back
                else:
                    continue
                waiting[key]['count'] += count
                waiting[key]['amount'] += amount or 0.0

        return {
            'employee': {'id': employee.id, 'name': employee.sudo().name} if employee else False,
            'own': bool(employee) and employee == self.env.user.employee_id,
            'people': self._desk_people(),
            'period': fields.Date.to_string(first),
            'month': format_date(self.env, first, date_format='MMMM y'),
            'previous': fields.Date.to_string(first - relativedelta(months=1)),
            'next': fields.Date.to_string(after),
            'running': first == today.replace(day=1),
            'today': fields.Date.to_string(today),
            'yesterday': fields.Date.to_string(today - timedelta(days=1)),
            'currency': self._desk_currency(),
            'categories': self._desk_categories(employee),
            'mine': {
                'total': month_total, 'count': len(month),
                'refused': tally(mine.filtered(lambda e: e.state == 'refused')),
                'days': days, 'split': split, 'waiting': waiting,
                'more': len(mine) >= MINE_LIMIT,
            },
            'approve': self._desk_to_approve(states),
        }

    @api.model
    def _desk_people(self):
        """Whom this user may enter expenses for. False: only themselves."""
        if not self._desk_prepares():
            return False
        people = self.env['hr.employee'].sudo().search(
            [('company_id', 'in', (False, self.env.company.id))], order='name')
        return [{'id': p.id, 'name': p.name, 'department': p.department_id.name or ''} for p in people]

    @api.model
    def _desk_to_approve(self, states):
        """Everyone's submitted expenses this user may approve, by person. False for
        someone who approves nobody's: the tab is not shown at all."""
        user = self.env.user
        approver = user.has_group('hr_expense.group_hr_expense_team_approver')
        if not approver and not self.env['hr.employee'].sudo().search_count(
                [('expense_manager_id', '=', user.id)], limit=1):
            return False
        waiting = self.search([('state', '=', 'submitted')], order='employee_id, date, id',
                              limit=APPROVE_LIMIT).filtered('can_approve')
        people, index = [], {}
        for expense in waiting:
            if expense.employee_id.id not in index:
                index[expense.employee_id.id] = {
                    'employee_id': expense.employee_id.id,
                    'name': expense.employee_id.name or '',
                    'department': expense.employee_id.department_id.name or '',
                    'amount': 0.0, 'rows': []}
                people.append(index[expense.employee_id.id])
            person = index[expense.employee_id.id]
            person['rows'].append(expense._desk_row(states, can_approve=True))
            person['amount'] += expense.total_amount
        return {'count': len(waiting), 'amount': sum(waiting.mapped('total_amount')),
                'people': people}

    # ------------------------------------------------------------------ entering
    @api.model
    def _desk_day(self, value):
        day = fields.Date.to_date(value) or fields.Date.context_today(self)
        if day > fields.Date.context_today(self):
            raise UserError(_("An expense cannot be dated in the future."))
        return day

    @api.model
    def _desk_vals(self, values, employee, day):
        """What one entry of the desk says, checked, as values to create."""
        product = self.env['product.product'].browse(int(values.get('product_id') or 0)).exists()
        if not product or not product.can_be_expensed:
            raise UserError(_("Choose what the expense is for."))
        vals = {
            'employee_id': employee.id, 'product_id': product.id, 'date': day,
            'name': (values.get('name') or '').strip() or product.name,
            'payment_mode': 'company_account' if values.get('company_paid') else 'own_account',
        }
        if product.standard_price:
            quantity = self._desk_number(values.get('quantity'), _("Quantity"))
            if quantity <= 0:
                raise UserError(_("Enter the quantity: how many %s.", product.uom_id.name))
            vals['quantity'] = quantity
        else:
            amount = self._desk_number(values.get('amount'), _("Amount"))
            if amount <= 0:
                raise UserError(_("Enter the amount of the expense."))
            vals['total_amount_currency'] = amount
        if values.get('note'):
            vals['description'] = values['note']
        return vals

    @api.model
    def desk_add(self, values, period=None):
        """One expense from the desk: a category, an amount (or a quantity, for a
        category with a cost), a day, a word on what it was for, a photo of the bill."""
        employee = self._desk_person(values.get('employee_id'))
        if not employee:
            raise UserError(_("No employee is linked to your user: ask HR to link one, "
                              "then your expenses can be entered."))
        day = self._desk_day(values.get('date'))
        expense = self.create(self._desk_vals(values, employee, day))
        expense._desk_attach(values.get('receipt'))
        if values.get('submit'):
            expense.action_submit()
        data = self.desk_data(period or day, values.get('employee_id'))
        data['added'] = expense.id
        return data

    @api.model
    def _desk_bill(self, receipt):
        """The bill, as sent by the browser: {'name', 'data' (base64), 'mimetype'}."""
        if not receipt or not receipt.get('data'):
            return None
        mimetype = receipt.get('mimetype') or ''
        if mimetype not in RECEIPT_TYPES:
            raise UserError(_("A bill is a photo or a PDF."))
        try:
            raw = base64.b64decode(receipt['data'], validate=True)
        except (binascii.Error, ValueError):
            raise UserError(_("The bill could not be read: attach it again."))
        if len(raw) > RECEIPT_MAX_BYTES:
            raise UserError(_("The bill is larger than 8 MB: attach a smaller photo."))
        return {'name': (receipt.get('name') or _('Bill'))[:120], 'raw': raw, 'mimetype': mimetype}

    def _desk_attach(self, receipt):
        """One bill, on every expense it is for."""
        bill = self._desk_bill(receipt)
        if not bill:
            return
        for expense in self:
            attachment = self.env['ir.attachment'].create(
                dict(bill, res_model='hr.expense', res_id=expense.id))
            expense.attach_document(attachment_ids=attachment.ids)

    def desk_attach(self, receipt, period=None, employee_id=None):
        """A bill added afterwards to an expense."""
        self.ensure_one()
        self._desk_attach(receipt)
        return self.env['hr.expense'].desk_data(period or self.date, employee_id)

    # ------------------------------------------------------------------ acting
    def desk_act(self, action, reason=None, period=None, employee_id=None):
        """Submit, approve, refuse, take back or delete - through Odoo's own methods,
        so its own rules decide who may."""
        if not self:
            return self.desk_data(period, employee_id)
        if action == 'submit':
            self.action_submit()
        elif action == 'approve':
            self._check_can_approve()
            self._do_approve()
        elif action == 'refuse':
            reason = (reason or '').strip()
            if not reason:
                raise UserError(_("Say why: the employee reads the reason."))
            self._check_can_refuse()
            self._do_refuse(reason)
        elif action == 'reset':
            self.action_reset()
        elif action == 'delete':
            if any(expense.state != 'draft' for expense in self):
                raise UserError(_("Only an expense not yet submitted can be deleted."))
            self.unlink()
        else:
            raise UserError(_("Unknown action."))
        return self.env['hr.expense'].desk_data(period, employee_id)

    @api.model
    def desk_submit_all(self, period=None, employee_id=None):
        """Every expense of that person not yet submitted, in one go."""
        employee = self._desk_person(employee_id)
        drafts = self.search([('employee_id', '=', employee.id), ('state', '=', 'draft')]) \
            if employee else self.browse()
        if drafts:
            drafts.action_submit()
        return self.desk_data(period, employee_id)
