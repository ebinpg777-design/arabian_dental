# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
"""Expenses of many employees in one go, and what the expense form knows by itself.

The sheet is employees down, categories across, an amount in each cell: the petrol of
all the drivers, the food of a whole department, one hotel bill shared by six. It is
for whoever enters expenses for the others; everything it saves is an ordinary
expense, entered as that user."""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_date

SHEET_LIMIT = 300        # cells in one save: a slip of the paste, not a real sheet
HABIT_DAYS = 120


class HrExpense(models.Model):
    _inherit = 'hr.expense'

    @api.model
    def _sheet_check(self):
        if not self._desk_prepares():
            raise AccessError(_("You enter your own expenses only."))

    @api.model
    def desk_many_info(self, day, product_ids):
        """Per employee and category: what is already entered for that day, and what it
        was the last time."""
        self._sheet_check()
        product_ids = [int(p) for p in product_ids or []]
        if not product_ids:
            return {'same': {}, 'last': {}}
        day = fields.Date.to_date(day) or fields.Date.context_today(self)
        domain = [('product_id', 'in', product_ids), ('employee_id', '!=', False),
                  ('state', '!=', 'refused'), ('company_id', '=', self.env.company.id)]
        same = {
            '%s-%s' % (employee.id, product.id): amount
            for employee, product, amount in self._read_group(
                domain + [('date', '=', day)], ['employee_id', 'product_id'], ['total_amount:sum'])}
        latest = [top for *_key, top in self._read_group(
            domain + [('date', '<', day)], ['employee_id', 'product_id'], ['id:max'])]
        last = {}
        for expense in self.browse(latest):
            last['%s-%s' % (expense.employee_id.id, expense.product_id.id)] = {
                'value': expense.quantity if expense.product_has_cost else expense.total_amount,
                'label': format_date(self.env, expense.date, date_format='d MMM')}
        return {'same': same, 'last': last}

    @api.model
    def desk_add_many(self, values, period=None):
        """The sheet: {'date', 'company_paid', 'receipt', 'submit', 'lines': [{'employee_id',
        'product_id', 'amount' or 'quantity', 'name'}]}. All of it is saved, or none."""
        self._sheet_check()
        lines = values.get('lines') or []
        if not lines:
            raise UserError(_("Type an amount for at least one employee."))
        if len(lines) > SHEET_LIMIT:
            raise UserError(_("That is %(count)s expenses: save at most %(limit)s at a time.",
                              count=len(lines), limit=SHEET_LIMIT))
        day = self._desk_day(values.get('date'))
        people = {p.id: p for p in self.env['hr.employee'].sudo().search([
            ('id', 'in', [int(line.get('employee_id') or 0) for line in lines]),
            ('company_id', 'in', (False, self.env.company.id))])}
        rows = []
        for line in lines:
            person = people.get(int(line.get('employee_id') or 0))
            if not person:
                raise UserError(_("One of those employees is no longer there: open the sheet again."))
            try:
                rows.append(self._desk_vals(
                    dict(line, company_paid=values.get('company_paid'), note=values.get('note')),
                    person, day))
            except UserError as error:
                raise UserError('%s: %s' % (person.name, error.args[0])) from None
        expenses = self.create(rows)
        expenses._desk_attach(values.get('receipt'))
        if values.get('submit'):
            expenses.action_submit()
        data = self.desk_data(period or day)
        data['many'] = {
            'ids': expenses.ids, 'count': len(expenses), 'people': len(people),
            'amount': sum(expenses.mapped('total_amount')),
            'sent': len(expenses) if values.get('submit') else 0}
        return data

    @api.model
    def desk_submit_many(self, ids):
        """A part of a large sheet, submitted: where the user may approve as well, each
        expense makes its accounting entry there and then, so the browser sends them in
        groups and shows how far it is."""
        self._sheet_check()
        drafts = self.browse([int(i) for i in ids or []]).exists().filtered(lambda e: e.state == 'draft')
        if drafts:
            drafts.action_submit()
        return len(drafts)

    @api.model
    def desk_undo_many(self, ids, period=None, refresh=True):
        """Takes back a sheet just saved: only what this user entered themselves, and
        nothing already posted in the accounts."""
        self._sheet_check()
        expenses = self.browse([int(i) for i in ids or []]).exists()
        if expenses.filtered(lambda e: e.create_uid != self.env.user):
            raise UserError(_("Only what you entered yourself can be taken back."))
        if expenses.sudo().account_move_id.filtered(lambda m: m.state != 'draft'):
            raise UserError(_("Some of these are already posted in the accounts: reverse them there."))
        sent = expenses.filtered(lambda e: e.state != 'draft')
        if sent:
            sent.action_reset()
        expenses.unlink()
        return self.desk_data(period) if refresh else True

    # ------------------------------------------------------------------ the form
    @api.model
    def form_categories(self, employee_id=None):
        """The categories as buttons, the ones this employee claims most first."""
        return self._desk_categories(self.env['hr.employee'].browse(int(employee_id or 0)))

    @api.model
    def form_habits(self, employee_id=None, day=None, expense_id=None):
        """Beside the form: what this employee claims again and again, and their month."""
        day = fields.Date.to_date(day) or fields.Date.context_today(self)
        first = day.replace(day=1)
        result = {'again': [], 'month': False, 'currency': self._desk_currency(), 'waits_for': ''}
        expense = self.browse(int(expense_id or 0)).exists()
        if expense:
            result['waits_for'] = expense._desk_waits_for()
        if not employee_id:
            return result
        mine = [('employee_id', '=', int(employee_id)), ('state', '!=', 'refused')]
        groups = {}
        for past in self.search(
                mine + [('date', '>=', day - relativedelta(days=HABIT_DAYS)), ('product_id', '!=', False),
                        ('id', '!=', expense.id), ('total_amount', '>', 0)],
                order='date desc, id desc', limit=80):
            key = (past.product_id.id, (past.name or '').strip().lower())
            if key in groups:
                groups[key]['times'] += 1
                continue
            groups[key] = {
                'key': past.id, 'times': 1, 'product_id': past.product_id.id,
                'product': past.product_id.display_name, 'name': past.name or past.product_id.name,
                'icon': past.product_id.product_tmpl_id._expense_desk_icon(),
                'has_cost': past.product_has_cost, 'quantity': past.quantity,
                'uom': past.product_uom_id.name if past.product_has_cost else '',
                'amount': past.total_amount_currency, 'payment_mode': past.payment_mode}
        result['again'] = sorted(groups.values(), key=lambda g: -g['times'])[:5]
        [[total, count]] = self._read_group(
            mine + [('date', '>=', first), ('date', '<', first + relativedelta(months=1)),
                    ('id', '!=', expense.id)], [], ['total_amount:sum', '__count'])
        result['month'] = {'label': format_date(self.env, first, date_format='MMMM'),
                           'total': total or 0.0, 'count': count}
        return result

    def form_attach(self, receipt):
        """A bill dropped, pasted or photographed on the form."""
        self.ensure_one()
        self._desk_attach(receipt)
        return True

    def form_bills(self):
        self.ensure_one()
        self.check_access('read')
        return [{'id': a.id, 'name': a.name, 'mimetype': a.mimetype or ''}
                for a in self.attachment_ids.sorted('id', reverse=True)]

    def form_remove_bill(self, attachment_id):
        self.ensure_one()
        if not self.is_editable or self.state not in ('draft', 'submitted'):
            raise UserError(_("The bill of an approved expense stays on it."))
        self.attachment_ids.filtered(lambda a: a.id == int(attachment_id)).unlink()
        return True

    def action_submit_and_new(self):
        """Submits this one and opens the next, for the same person on the same day."""
        self.ensure_one()
        self.action_submit()
        return {
            'type': 'ir.actions.act_window', 'name': _('New Expense'), 'res_model': 'hr.expense',
            'views': [[False, 'form']], 'target': 'current',
            'context': {'default_employee_id': self.employee_id.id,
                        'default_date': fields.Date.to_string(self.date),
                        'default_payment_mode': self.payment_mode},
        }

