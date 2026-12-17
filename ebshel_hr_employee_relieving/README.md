# Employee Relieving

Relieving date on the employee profile, and one button that records why someone left and archives them.

- **Relieving Date** on the profile, as an optional list column, a filter and a group by. A date alone archives nobody.
- **Relieve** asks for the date, the reason and a remark, and shows the login that will be closed.
  - A date of today or earlier archives the employee at once.
  - A later date archives them the day after it, through Odoo's daily job.
- It works with or without a contract, and for a date before the employee was entered in Odoo: the first version of their record is then dated back, to the joining date when that is known.
- The departure is Odoo's own record: the login is closed (unless another active employee uses it), later time off is cancelled, and they stop being anyone's manager or approver.
- **Undo Relieving** brings the employee back. A closed login stays closed until a user administrator opens it.

Reasons are kept under Employees > Configuration > Departure Reasons. HR officers only. Tests: `--test-tags /ebshel_hr_employee_relieving`.
