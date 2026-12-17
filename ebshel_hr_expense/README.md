# Expense Desk

One screen for the Expenses app of Odoo 20, built for a phone as much as for a desk. It adds to `hr_expense`; nothing of it is replaced.

## What it does

- **My expenses**
  - The expense categories are buttons, the ones you claim most first. Tap one, type the amount, photograph the bill, then **Save and submit** or **Save for later**.
  - A category with a cost (mileage) asks for the quantity and shows what it comes to.
  - Today, Yesterday or any earlier day; paid by you or by the company.
  - A photo is made small in the browser before it is sent, so a bill goes through on mobile data. A PDF is accepted too.
  - Under it: what is still to submit (with **Submit all**), what waits for approval and what is to be paid back to you, then the month day by day with the bill beside each expense. A submitted expense says who it waits for.
- **For another employee**: a user with **Expense Desk / Enter for every employee** picks the employee at the top and enters, submits and follows that person's expenses. They approve none.
- **To approve** (shown to whoever approves someone)
  - Everyone's submitted expenses, person by person, the bill one tap away.
  - Approve or refuse in the row. A refusal asks for its reason, which the employee reads.
  - **Approve all** for a person's whole list.
  - Marked: no bill, a possible duplicate (same employee, day, category and amount), over the limit of the job position.
- **Reports**
  - This month, last month, the quarter, the year, last year, or any dates.
  - By category, employee, department, month, status or who paid. Statuses are switched on and off.
  - A row opens into its expenses; **List** opens them in Odoo's own list.
  - **Excel** (a summary sheet and every expense) and a **PDF** statement, as it stands on screen.
  - An employee reports on their own expenses; an approver on those they may see.

## Rules

Every expense is created, submitted, approved and refused through Odoo's own methods, as the user who pressed the button. What a user may not do in the Expenses app, the desk refuses too.

One rule is tightened. Odoo approves an expense by itself when its employee has no approver set. Here such an expense waits for someone who approves everyone's expenses (**All Approver** or **Administrator**), so nobody approves their own claim for want of a manager. It skips the wait only when the person submitting could have approved it anyway.

## Set up

1. Install. **Expense Desk** is the first menu of the Expenses app.
2. Link each user to an employee, and set who approves: the employee's **Expense** approver, or their manager.
3. Give **Expenses / All Approver** to whoever approves what has no approver of its own.
4. Optional: on an expense category, choose the **Picture on the Expense Desk**. Without one it is picked from the name (meals, fuel, courier, hotel, phone…).

## Technical

- Depends on `hr_expense` only.
- Client action `ebshel_hr_expense.desk`; the server side is `hr.expense.desk_data`, `desk_add`, `desk_act`, `desk_report` and the report helpers beside them.
- A bill is a JPEG, PNG, WebP, GIF or PDF of at most 8 MB.
- Tests: `--test-tags /ebshel_hr_expense`.
