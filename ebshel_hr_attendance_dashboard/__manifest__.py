# Part of ebshel_hr_attendance_dashboard. See LICENSE file for full copyright and licensing details.
{
    "name": "Attendance Dashboard",
    "version": "20.0.1.1.0",
    "category": "Human Resources/Attendances",
    "summary": "One page for management: who is in today, a day-by-day attendance map by "
    "department, late arrivals, absences without leave and forgotten check-outs.",
    "description": """
Attendance Dashboard
====================
A page in the Attendances menu for the people given the *Attendance Dashboard* role.

* **Today**: checked in, not in yet, on leave, for the company and each department.
* **Attendance map**: a row for each department and person, a column for each day.
  Present, late, leave, absent, holiday and day off are told apart by letter and colour.
* **Arrivals**: at what time people really come in, against their working hours.
* **Needs attention**: absent without leave, often late, forgot to check out.
* A tap on a figure narrows the map to those people; a tap on a person shows their
  days against their working hours.

People with flexible hours are never late: `_flexible_hours()` names them and the
hours a day must reach (an extension point; nobody by default). A finished day
below that is marked, with its hours. A day without a check-out is not judged.

Attendance that Odoo wrote by itself (ebshel_hr_auto_attendance, or absence
detection) is shown apart from what people recorded. It says nothing about
arrival, so it never counts as on time or late.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr_attendance", "hr_holidays"],
    "data": [
        "security/attendance_dashboard_groups.xml",
        "views/attendance_dashboard_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ebshel_hr_attendance_dashboard/static/src/js/attendance_dashboard.js",
            "ebshel_hr_attendance_dashboard/static/src/xml/attendance_dashboard.xml",
            "ebshel_hr_attendance_dashboard/static/src/scss/attendance_dashboard.scss",
        ],
    },
    "images": ["static/description/icon.png"],
    "installable": True,
    "application": False,
}
