# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
{
    "name": "Payroll",
    "version": "20.0.1.9.0",
    "category": "Human Resources/Payroll",
    "summary": "Payroll for Odoo Community: salary structures and formulas, pay runs with "
    "a pay sheet, payslips from time off and attendance, salary advances and loans "
    "recovered in one go or by instalments, bank and WPS salary files, accounting.",
    "description": """
Payroll for Odoo Community
==========================
Pay your employees from Odoo Community: no Enterprise module needed.

* **Salary structures** made of components: an amount set on each employee, a fixed
  amount, a percentage or a formula. Parameters and slab tables keep the figures the
  law changes (ceilings, rates, tax bands) with the date each one takes effect.
* **The employee's salary** sits on the Payroll tab of the employee, with a live
  preview of a full month: earnings, deductions, net pay and cost to the company.
  A salary revision is a new version of the employee; old payslips keep old amounts.
* **Pay runs**: one button makes the payslips of everyone for the month. Paid days
  come from the schedule, the approved time off, the public holidays and (for
  employees paid from attendance) the attendance. A limit on the paid leave of a
  month turns every day over it into loss of pay. Type the loss of pay days on the
  pay sheet when you know better.
* **Other earnings and deductions**: bonus, incentive, arrears, fine... on one
  payslip, on many at once, or pasted from a spreadsheet.
* **Salary advances and loans**: asked by the employee or entered by payroll,
  approved, paid out, then recovered from the salary - in one go or by instalments,
  with or without interest. Postpone a month, pay back early, or reschedule.
* **Files**: salary register (Excel), bank transfer list (CSV) and the Wage
  Protection System salary file (SIF).
* **Payslips** printed or e-mailed; employees read their own.
* **Accounting** (optional): one entry per pay run, the payment, advances and loans.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr_holidays", "hr_attendance", "account"],
    "data": [
        "security/payroll_security.xml",
        "security/ir.access.csv",
        "data/payroll_data.xml",
        "report/payslip_report.xml",
        "data/mail_template_data.xml",
        "views/wizard_views.xml",
        "views/payslip_views.xml",
        "views/payslip_run_views.xml",
        "views/loan_views.xml",
        "views/structure_views.xml",
        "views/hr_employee_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ebshel_hr_payroll/static/src/**/*",
        ],
    },
    "images": ["static/description/icon.png"],
    "application": True,
    "installable": True,
}
