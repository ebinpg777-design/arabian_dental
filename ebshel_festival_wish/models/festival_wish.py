# Part of ebshel_festival_wish. See LICENSE file for full copyright and licensing details.
import re
from datetime import timezone
from zoneinfo import ZoneInfo

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class FestivalWish(models.Model):
    _name = 'ebshel.festival.wish'
    _description = 'Festival Wish'
    _order = 'date, id'

    name = fields.Char('Festival', required=True, translate=True)
    date = fields.Date('Date', required=True)
    date_end = fields.Date('Until', help="Only for a festival of several days.")
    yearly = fields.Boolean('Every Year', help="The same date every year, like Christmas. "
                            "Leave it off for a festival whose date moves, and change the date each year.")
    wish = fields.Char('Wish', required=True, translate=True,
                       help="The words up to the first ! are the headline. {year} becomes the year.")
    quiet = fields.Boolean('Quiet Day', help="A day of mourning or prayer: a calm card, with no confetti.")
    company_id = fields.Many2one('res.company', 'Company', help="Empty: every company.")
    active = fields.Boolean(default=True)

    @api.constrains('date', 'date_end', 'yearly')
    def _check_dates(self):
        for day in self:
            if day.date_end and (day.date_end < day.date or (day.date_end - day.date).days > 30):
                raise ValidationError(_("%s: the last day must be within a month after the first.", day.name))

    def _is_on(self, today):
        self.ensure_one()
        end = self.date_end or self.date
        if not self.yearly:
            return self.date <= today <= end
        if today < self.date:
            return False
        first, last, now = (d.strftime('%m%d') for d in (self.date, end, today))
        # one that runs over the turn of the year: 31 December to 1 January
        return first <= now <= last if first <= last else now >= first or now <= last

    def _split(self, year):
        """(headline, message). A wish without a headline of its own gets the
        festival's name."""
        wish = self.wish.strip().replace('{year}', str(year))
        # a quiet day has no exclamation mark: its first sentence is the headline
        match = re.match(r'(.{3,45}?%s)(?:\s+(.*))?$' % ('[.!]' if self.quiet else '!'), wish, re.S)
        if match:
            return match[1].rstrip('.'), (match[2] or '').strip()
        return self.name, wish

    @api.model
    def get_todays_wishes(self):
        """Today's cards for the current user. Read as superuser: the list belongs to
        the employee officers, the card of the day to everyone."""
        user, company = self.env.user, self.env.company
        tz = ZoneInfo(company.tz or user.tz or 'UTC')
        today = fields.Datetime.now().replace(tzinfo=timezone.utc).astimezone(tz).date()
        days = self.sudo().search([('company_id', 'in', [False, company.id])]).filtered(lambda d: d._is_on(today))
        if not days:
            return []
        employee = user.sudo().with_company(company).employee_id
        # the public employee: the only one an ordinary user may read
        photo = employee and (f'/web/image/hr.employee.public/{employee.id}/avatar_128'
                              f'?unique={int(employee.write_date.timestamp())}')
        # the first name, past any initials
        called = next((w for w in user.name.split() if len(w.strip('.')) > 2), user.name)
        cards = []
        for day in days:
            headline, message = day._split(today.year)
            cards.append({
                'id': day.id,
                'headline': headline,
                'message': message,
                'quiet': day.quiet,
                'to': called.title() if called.isupper() else called,
                'sender': company.name,
                'photo': photo or False,
            })
        return cards
