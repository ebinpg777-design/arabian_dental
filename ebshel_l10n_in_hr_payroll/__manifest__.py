# Part of ebshel_l10n_in_hr_payroll. See LICENSE file for full copyright and licensing details.
{
    "name": "Payroll - India",
    "version": "20.0.1.3.0",
    "category": "Human Resources/Payroll",
    "summary": "Indian payroll on Payroll for Community: PF, ESI, professional tax, "
    "welfare fund and TDS; the Kerala WPS wage register, the EPF ECR file and the "
    "ESIC contribution sheet.",
    "description": """
Payroll - India
===============
Indian statutory payroll for the *Payroll* module (ebshel_hr_payroll).

* **A ready structure**: Basic, DA, HRA, City Compensatory and Special Allowance;
  employee PF on Basic + DA earned (up to the wage ceiling, or the whole wage),
  ESI while earnings are within the ceiling, professional tax in the months you
  choose (from the state's slab, or the amount the local body assessed), welfare
  fund, and income tax - projected from the month under the new or the old regime,
  or a fixed monthly TDS. Employer PF (pension and provident fund), EDLI and
  admin charges, employer ESI and welfare fund.
* **Every rate is a dated parameter** and every table a dated slab: when the law
  changes, add the new value from the day it applies; old payslips keep theirs.
* **Employee data**: UAN, PF member ID, ESI IP number, PAN, father / husband name,
  regime, and who is in PF, ESI and the welfare fund.
* **Files**: the Kerala Wage Protection System wage register (the 44 columns of the
  Labour Commissionerate's sheet, as .xls like the upload sheet or as .xlsx; one
  register a month over every pay run, the structures it lists ticked; the legal name
  and the register's own designation), the EPF electronic challan-cum-return (ECR)
  and the ESIC monthly contribution sheet.
* UAN, ESI number and PAN on the printed payslip.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["ebshel_hr_payroll"],
    "data": [
        "data/payroll_in_data.xml",
        "views/views.xml",
    ],
    "images": ["static/description/icon.png"],
    "installable": True,
    "auto_install": False,
}
