# Part of ebshel_time_off_day_count. See LICENSE file for full copyright and licensing details.
{
    "name": "Time Off Day Count per Request",
    "version": "20.0.1.0.1",
    "category": "Human Resources/Time Off",
    "summary": "Count time off in calendar days and let the approver leave the weekly "
    "days off or the public holidays out of one request. Switch a time off type to "
    "calendar days even when requests exist.",
    "description": """
Time Off Day Count per Request
==============================
A time off type counted in *calendar days* charges every day between the first
and the last day of a request: the weekly day off and the public holidays in
between too. That is the rule in many companies - and now and then a request
deserves an exception.

* On a request of a calendar-days type the approver (the employee's time off
  approver or a Time Off officer) ticks **Weekly days off** and/or **Public
  holidays** under *Not counted*. The days of that request are counted again at
  once and the balance follows.
* The employee sees what was left out, and cannot change it.
* Every change is written in the request's history.
* A calendar-days request takes the employee's whole working day. Odoo centres
  it on noon (07:30 to 16:30 for nine hours), which left the end of a 09:00 to
  18:00 day as working time on a day of leave.
* A time off type can be switched from working days to calendar days when
  requests already exist. Odoo refuses that, because the days of the old
  requests would change. Here the old requests keep the count they were made
  with (they are marked *Weekly days off not counted*), and only new requests
  are counted in calendar days.
* The Time Off report by employee counts calendar-days requests day by day,
  and the days of each request add up to what it charges. In Odoo the report
  failed as soon as a calendar-days request existed.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr_holidays"],
    "data": ["views/hr_leave_views.xml"],
    "images": ["static/description/icon.png"],
    "installable": True,
    "application": False,
}
