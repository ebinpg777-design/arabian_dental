# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
{
    "name": "Expense Desk",
    "version": "20.0.1.2.0",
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
* **For many**, for that same person: employees down, categories across, an amount in
  each cell. The head of a column gives the same amount to each, splits a total to the
  paisa, or fills in what each had the last time - for the employees ticked, or a whole
  department. Cells take a paste from Excel, matched by name. Whoever already has that
  category on that day is marked. One bill goes on all of them, one save makes them
  all, and one tap takes the whole save back.
* **To approve**: everyone's submitted expenses, person by person, with the bill
  beside each. Approve or refuse in the row - a refusal asks for its reason - or
  approve a person's whole list at once. Expenses without a bill, possible
  duplicates and expenses over a job position's limit are marked.
* **Reports**: this month, last month, the quarter, the year or any dates; by
  category, employee, department, month, status or who paid; statuses switched on
  and off. Any row opens into its expenses. Excel (summary and every expense) and a
  PDF statement, as it stands on screen.

The **expense form** itself is the same idea: categories as tiles with the employee's
usual ones first, an amount that takes a sum (250+120), the last seven days as a strip,
who paid as two buttons, the bill photographed, dropped or pasted with Ctrl+V and shown
large beside the figures. "Same as before" fills in what that employee claims again and
again; their month is shown with this expense in it. Submit and New goes straight to
the next one. Taxes, vendor, account and approver are behind More details.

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
        "views/expense_form.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ebshel_hr_expense/static/src/bill.js",
            "ebshel_hr_expense/static/src/desk/*",
            "ebshel_hr_expense/static/src/form/*",
        ],
    },
    "images": ["static/description/icon.png"],
    "application": False,
    "installable": True,
}
