# Part of ebshel_public_holiday_wish. See LICENSE file for full copyright and licensing details.
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.fields import Domain


class ResourceCalendarLeaves(models.Model):
    _inherit = 'resource.calendar.leaves'

    wish = fields.Char(
        'Wishes', translate=True,
        help="Shown to everyone on the day of this public holiday. Leave it empty to show nothing.")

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
        return [{
            'id': holiday.id,
            'name': holiday.name or '',
            'wish': holiday.wish.strip(),
            'sender': company.name,
            'photo': photo or False,
        } for holiday in holidays if holiday.wish and holiday.wish.strip()]
