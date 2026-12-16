# Part of ebshel_time_off_approval_limit. See LICENSE file for full copyright and licensing details.
{
    "name": "Time Off Approval up to Today",
    "version": "20.0.1.0.0",
    "category": "Human Resources/Time Off",
    "summary": "Officers who enter everybody's time off and approve only what is over or "
    "today's. Time off on a later date waits for the approver in charge.",
    "description": """
Time Off Approval up to Today
=============================
The people who enter time off for the staff are Time Off officers, and Odoo
approves whatever an officer enters, on the spot - next month's leave as much
as yesterday's absence. Many companies want the first without the second: the
office records the absence that has happened, and leave that is still to come
is sanctioned by one person.

Tick **Time Off: approves up to today only** on an officer and:

* time off they enter that ends today or earlier is approved as before;
* time off they enter that runs to a later date is saved **To Approve** and the
  approver in charge is told;
* they cannot approve or validate a request that runs past today - the buttons
  are not offered, and the request says who approves it;
* an approved request they set back and move to a later date waits for the
  approver again;
* their own time off is never approved by themselves.

Officers without the tick, administrators and the employees' approvers work as
they always did.
    """,
    "author": "Ebshel Technologies",
    "maintainer": "Ebshel Technologies",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr_holidays"],
    "data": [
        "security/security.xml",
        "views/hr_leave_views.xml",
    ],
    "images": ["static/description/icon.png"],
    "installable": True,
    "application": False,
}
