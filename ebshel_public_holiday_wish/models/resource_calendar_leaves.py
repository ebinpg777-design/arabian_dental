# Part of ebshel_public_holiday_wish. See LICENSE file for full copyright and licensing details.
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import _, api, fields, models
from odoo.fields import Domain

from .wish_ideas import split_wish, wish_idea


class ResourceCalendarLeaves(models.Model):
    _inherit = 'resource.calendar.leaves'

    wish = fields.Char(
        'Wishes', translate=True,
        help="Shown to everyone on the day of this public holiday. Leave it empty to show nothing. "
             "The words up to the first ! are the headline.")
    wish_quiet = fields.Boolean(
        'Quiet Day', help="A day of mourning or prayer: the wish is shown on a calm card, with no confetti.")

    def action_suggest_wishes(self):
        """Write a ready-made wish on the selected public holidays, or with nothing
        selected on every one still to come. A wish somebody wrote is never replaced."""
        holidays = self or self.search([
            ('resource_id', '=', False), ('company_id', 'in', [False, *self.env.companies.ids]),
            ('date_to', '>=', fields.Datetime.now())])
        filled = 0
        for holiday in holidays.filtered(lambda h: not h.resource_id and not (h.wish or '').strip()):
            tz = ZoneInfo(holiday.company_id.tz or self.env.company.tz or 'UTC')
            year = holiday.date_from.replace(tzinfo=timezone.utc).astimezone(tz).year
            idea = wish_idea(holiday.name, year)
            if idea:
                holiday.write({'wish': idea[0], 'wish_quiet': idea[1]})
                filled += 1
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success' if filled else 'info',
                'message': _("%s wishes written. Change any of them as you like.", filled) if filled
                           else _("No holiday here needs a wish, or we have none ready for it."),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    @api.model
    def get_todays_wishes(self):
        """The wishes of today's public holidays for the current user, each with the
        user's own photo from their employee profile.

        Read as superuser, because an ordinary user may not read every public
        holiday; only the name and the wish leave this method.
        """
        company = self.env.company
        tz = ZoneInfo(company.tz or self.env.user.tz or 'UTC')
        today = fields.Datetime.now().replace(tzinfo=timezone.utc).astimezone(tz).date()

        def utc(day):
            return datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)

        employee = self.env.user.sudo().with_company(company).employee_id
        calendar = employee.resource_calendar_id
        holidays = self.sudo().search(Domain([
            ('resource_id', '=', False),
            ('wish', '!=', False),
            ('company_id', 'in', [False, company.id]),
            ('calendar_id', 'in', [False, calendar.id]),
            ('date_from', '<', utc(today + timedelta(days=1))),
            ('date_to', '>', utc(today)),
        ]), order='date_from, id')
        # the public employee: the only one an ordinary user may read
        photo = employee and (f'/web/image/hr.employee.public/{employee.id}/avatar_128'
                              f'?unique={int(employee.write_date.timestamp())}')
        first_name = next((w for w in self.env.user.name.split() if len(w.strip('.')) > 2), self.env.user.name)
        cards = [(h, *split_wish(h.wish.strip(), h.wish_quiet, h.name))
                 for h in holidays if h.wish and h.wish.strip()]
        return [{
            'id': holiday.id,
            'name': holiday.name or '',
            'wish': holiday.wish.strip(),
            'headline': headline,
            'message': message,
            'quiet': holiday.wish_quiet,
            'to': first_name.title() if first_name.isupper() else first_name,
            'sender': company.name,
            'photo': photo or False,
        } for holiday, headline, message in cards]
