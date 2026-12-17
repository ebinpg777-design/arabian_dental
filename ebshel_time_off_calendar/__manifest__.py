# Part of ebshel_time_off_calendar. See LICENSE file for full copyright and licensing details.
{
    "name": "Time Off Calendar Plus",
    "version": "20.0.1.2.0",
    "category": "Human Resources/Time Off",
    "summary": "Public holidays named and coloured on the Time Off calendar, how many "
    "are off each day, who is off today, requests waiting and the holidays coming up.",
    "description": """
Time Off Calendar Plus
======================
The Time Off calendars (My Time Off, Overview, Department) with what a person
planning the week looks for:

* Public holidays coloured on the calendar with their name in the day (month
  view), in the column heading (week and day views) and in the year view.
* How many people are off on each day of the month, with their names on hover.
* Beside the calendar: who is off today, the requests waiting for your
  approval (one click to the list), and the public holidays coming up with the
  days left.
* Weekly days off and holidays shaded from the company's working hours for a
  viewer who has no employee record (an administrator) - Odoo greyed every day
  for them, so nothing stood out.
* Darker, easier to read leave labels - past leaves too, which Odoo washes out.
* Overview comes before My Time in the menu, so the app opens on the team's
  calendar (Odoo's own order is put back on uninstall).
* "View Overlaps" on a request works without the Gantt view of Odoo Enterprise:
  the colleagues off in the same days open as a list.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr_holidays"],
    "data": ["data/menu.xml"],
    "assets": {
        "web.assets_backend": [
            "ebshel_time_off_calendar/static/src/time_off_calendar.js",
            "ebshel_time_off_calendar/static/src/leave_overlaps.js",
            "ebshel_time_off_calendar/static/src/side_panel.xml",
            "ebshel_time_off_calendar/static/src/time_off_calendar.scss",
        ],
    },
    "images": ["static/description/icon.png"],
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "application": False,
}
