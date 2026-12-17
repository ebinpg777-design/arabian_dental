# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
{
    "name": "Expense Desk",
    "version": "20.0.1.1.0",
    "category": "Human Resources/Expenses",
    "summary": "Expenses in three taps: categories as buttons, the amount, a photo of "
    "the bill. Approvals in the row with the bill beside each expense. Reports by "
    "category, employee, department, month or status, to Excel and PDF.",
    "description": """
Expense Desk
============
One screen for Odoo's Expenses app, built for a phone as much as for a desk.

* **My expenses**: tap a category, type the amount, photograph the bill, save - or
  save and submit in the same tap. A category with a cost (mileage) asks for the
  quantity and shows what it comes to. The month is listed under it day by day,
  with what is still to submit, what waits for approval and what is to be paid back.
  Photos are made small in the browser before they are sent, so a bill goes through
  on mobile data.
  Whoever has the right **Enter for every employee** picks an employee first and
  enters, submits and follows that person's expenses - without approving any.
* **To approve**: everyone's submitted expenses, person by person, with the bill
  beside each. Approve or refuse in the row - a refusal asks for its reason - or
  approve a person's whole list at once. Expenses without a bill, possible
  duplicates and expenses over a job position's limit are marked.
* **Reports**: this month, last month, the quarter, the year or any dates; by
  category, employee, department, month, status or who paid; statuses switched on
  and off. Any row opens into its expenses. Excel (summary and every expense) and a
  PDF statement, as it stands on screen.

Every expense goes through Odoo's own methods and access rules: the desk shows and
does what the user may see and do in the Expenses app, nothing more.

One rule is tightened. Odoo approves an expense by itself when its employee has no
approver set; here it waits for someone who approves everyone's expenses, so nobody
approves their own claim for want of a manager.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr_expense"],
    "data": [
        "security/security.xml",
        "security/ir.access.csv",
        "report/expense_report.xml",
        "views/expense_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ebshel_hr_expense/static/src/desk/*",
        ],
    },
    "images": ["static/description/icon.png"],
    "application": False,
    "installable": True,
}
