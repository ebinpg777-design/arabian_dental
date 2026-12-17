# Part of ebshel_hr_employee_relieving. See LICENSE file for full copyright and licensing details.
{
    "name": "Employee Relieving",
    "version": "20.0.1.0.0",
    "category": "Human Resources/Employees",
    "summary": "Relieving date on the employee profile, and one button that records the "
    "reason and archives the employee.",
    "description": """
Employee Relieving
==================
* A **Relieving Date** on the employee profile, in the list, the filters and group by.
* A **Relieve** button: the date, the reason, a remark - and the employee is archived.
  A date still to come archives them the day after it.
* It works for every employee, with a contract or without, and for a date before the
  employee was entered in Odoo.

The departure is Odoo's own record, so what Odoo does for someone who leaves is done:
their login is closed, their later time off is cancelled and they stop being anyone's
manager. **Undo Relieving** brings the employee back.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr"],
    "data": [
        "security/ir.access.csv",
        "wizard/hr_employee_relieve_views.xml",
        "views/hr_employee_views.xml",
    ],
    "installable": True,
    "application": False,
}
