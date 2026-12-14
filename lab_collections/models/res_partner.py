# -*- coding: utf-8 -*-
"""Remind a customer of what has been open too long, on WhatsApp.

From the customer's own row of the Overdue list (Management > Overdue, grouped
by customer): one button, and the lab's send dialog opens with a courteous
reminder already written - the amount and the number of bills open for more
than OVERDUE_DAYS, counted the way the list itself counts them. Read it, change
a word if needed, send. (client, 2026-12-14: "Provide a whatsapp button to
send customer remind the overdue payments. Humble and professional message")

The wording is a WhatsApp template ("Overdue Balance Reminder") the lab can
edit; archiving it stops the button, as with every other lab message.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang

from .collection_performance import OVERDUE_DAYS


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # Read by the reminder's template as {{overdue_open_amount}} and so on.
    # Not stored and on no view: each read counts the customer's open items
    # afresh, so the message says what the list says at that moment.
    overdue_open_amount = fields.Char(
        'Overdue Amount', compute='_compute_overdue_open',
        help="What this customer owes on items open for longer than the "
             "overdue period, as money with its currency.")
    overdue_open_count = fields.Integer(
        'Overdue Bills', compute='_compute_overdue_open',
        help="How many of this customer's open items are older than the "
             "overdue period.")
    overdue_open_bills = fields.Char(
        'Overdue Bills (words)', compute='_compute_overdue_open',
        help="The same count as it is said: \"1 bill\", \"12 bills\".")
    overdue_after_days = fields.Integer(
        'Overdue After (days)', compute='_compute_overdue_open',
        help="The age, in days, past which an open item counts as overdue.")

    def _overdue_open_items(self):
        """These customers' open items older than the overdue period: the rows
        the Overdue list shows for them, counted the same way."""
        Item = self.env['lab.collection.open.item']
        if not self.ids:
            return Item
        items = self.env['lab.collection.performance']._populate_open_items(
            self.env.company, self.ids)
        return items.filtered(lambda item: item.days > OVERDUE_DAYS)

    def _compute_overdue_open(self):
        currency = self.env.company.currency_id
        items = self.filtered('id')._overdue_open_items()
        for partner in self:
            mine = items.filtered(lambda item: item.partner_id == partner)
            partner.overdue_open_amount = formatLang(
                self.env, sum(mine.mapped('open_amount')), currency_obj=currency)
            partner.overdue_open_count = len(mine)
            partner.overdue_open_bills = (
                _("1 bill") if len(mine) == 1 else _("%s bills", len(mine)))
            partner.overdue_after_days = OVERDUE_DAYS

    def action_whatsapp_overdue_reminder(self):
        """The reminder, ready in the send dialog. Nothing leaves until the
        person pressing the button has read it and sends it."""
        self.ensure_one()
        if not self.overdue_open_count:
            raise UserError(_(
                "Nothing of %(customer)s has been open for more than %(days)s days, "
                "so there is nothing to remind them of.",
                customer=self.display_name, days=OVERDUE_DAYS))
        if not self.env['epg.whatsapp.template']._find('res.partner', 'overdue'):
            raise UserError(_(
                "The WhatsApp message \"Overdue Balance Reminder\" is archived or "
                "missing. Restore it under WhatsApp > Templates to send reminders."))
        if not self.whatsapp_number:
            # Ask for the number here, and go on to the reminder once it is
            # saved: the button was pressed to send one, not to edit a contact.
            action = self.action_whatsapp_add_number()
            action['context'] = dict(action.get('context') or {},
                                     then_overdue_reminder=True)
            return action
        return self._whatsapp_quick_event('overdue')


class LabWhatsappNumber(models.TransientModel):
    _inherit = 'lab.whatsapp.number'

    def action_save(self):
        action = super().action_save()
        if self.env.context.get('then_overdue_reminder'):
            reminder = self.partner_id.action_whatsapp_overdue_reminder()
            if reminder.get('tag') == 'epg_whatsapp_send':
                # This window goes as the send dialog opens over it.
                reminder['params'] = dict(reminder['params'], close=True)
            return reminder
        return action


class EpgWhatsappTemplate(models.Model):
    _inherit = 'epg.whatsapp.template'

    event = fields.Selection(
        selection_add=[('overdue', 'Overdue Balance Reminder')],
        ondelete={'overdue': 'cascade'})
