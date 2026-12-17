# Payroll

Payroll for Odoo 20 Community. No Enterprise module is needed.

## What it does

- **Salary structures** are made of components. Each component is one of:
  - an amount set on each employee
  - a fixed amount
  - a percentage
  - a formula
  - a rate that formulas use, such as a day rate

  Formulas are plain expressions like `(rules.BASIC + rules.DA) * 0.12`. They read the employee's amounts, the components above them, the days of the month, dated **parameters** and **slab tables**, and nothing else.
- **The employee's salary** is on the Payroll tab of the employee. Beside it is a live preview of a full month: earnings, deductions, net pay and cost to the company. A salary revision is a new version of the employee, and old payslips keep their old amounts.
- **The Payroll desk** shows a month in three steps: prepare the payslips, check and confirm, pay and send. Beside it are the advances and loans waiting for approval, and the months before.
- **Pay runs** make the payslips of everyone with a salary structure in one click.
  - Paid days come from the working schedule, approved time off (paid or unpaid), public holidays and, for employees paid from attendance, the attendance.
  - The pay sheet lists one row per employee. You type loss of pay days in the row and the payslip is computed again at once. The leave taken is counted from Time Off, or typed in the row beside it when leave is kept on paper; typed days stay when the payslip is computed again.
  - A row opens to show its lines, and the net pay shows the change from the previous payslip.
- **Loss of pay** works in one of two ways, chosen per structure: each earning is reduced, or the earnings print whole and one Loss of Pay line takes the unpaid days off.
- **Other earnings and deductions** (bonus, incentive, arrears, overtime, fine…) can be entered:
  - on one payslip,
  - on many payslips at once,
  - or from a list pasted from a spreadsheet.
- **Salary advances and loans** can be asked by the employee or entered by payroll. Each one is approved, paid out, then recovered from the salary.
  - Recovery is in one go or in monthly instalments, with no interest, flat interest or interest on the reducing balance.
  - You can postpone a month, record money paid back directly, or spread what is left over new instalments.
  - A limit (% of the wage) and "one advance at a time" are available.
- **Files**: a salary register (Excel), a bank transfer list (CSV) and the Wage Protection System salary information file (SIF), which has one EDR line per employee and an SCR line.
- **Payslips** can be printed or e-mailed. Employees read their own payslips once they are confirmed.
- **Accounting** (optional):
  - confirming a pay run writes one journal entry,
  - paying it writes the payment,
  - advances and loans are posted when paid out and when paid back,
  - reopening a run reverses its entries.

## Rights

Only a Payroll administrator can give someone the Officer or Administrator right below. The Settings right alone cannot.

- **Own Payslips**: an employee's own confirmed payslips and their own requests.
- **Officer**: pay runs, payslips, advances and loans.
- **Administrator**: structures, components, parameters and settings.
