# Time Off Calendar Plus (`ebshel_time_off_calendar`)

Odoo 20 module, depends on `hr_holidays`. It makes the Time Off calendars
(My Time Off, All Time Off / Overview, Department) easier to read. Nothing
is stored and no data is changed.

## In the calendar

* **Public holidays stand out.** The day is tinted, its number is red and
  the holiday's name is written in the cell (month view), in the column
  heading (week and day views) and as a dot with a tooltip (year view).
  Two holidays on one day show both names.
* **"N off" on each day** of the month view: how many people are off,
  their names in the tooltip. Five or more turns the chip amber.
* Leave text is darker - on past leaves too, which Odoo washes out - and
  today's cell is lightly marked.
* **A viewer without an employee record** (an administrator, an
  accountant) used to see every day shaded as a non-working day. They now
  see the company's working week.

## In the menu

* **Overview comes before My Time**, so the app opens on the team's
  calendar. Uninstalling the module puts Odoo's own order back.

## In the side panel

At the top of the panel, above the small calendar:

* **Waiting for your approval** - the number of requests waiting for the
  person, using the same rules as Odoo's "Waiting For Me" filter. One click
  opens them. Not shown to people who approve nothing.
* **Off today** - who is off and until when, with requests still waiting
  marked. Officers also see the kind of leave. Eight names are shown, the
  rest behind "Show N more". Each person sees only the colleagues the
  calendar shows them.
* **Public holidays ahead** - the next four, with how many days away;
  those within a week are highlighted. A click opens that month.

## On a request

* **"View Overlaps" works on Odoo Community.** The box that says how many
  team members are off in the same days opened a Gantt chart, a view only
  Odoo Enterprise has, and ended in "View types not defined gantt". Without
  Gantt the same requests open as a list. With Gantt installed nothing
  changes.

## Technical

* Public holidays are `resource.calendar.leaves` without a resource, for
  the company (or no company) and the company's or the employee's
  schedule. Dates are worked out in the company's time zone, so a holiday
  stored as 18:30 UTC to 18:30 UTC is one day in India.
* `hr.leave.get_calendar_holidays(date_start, date_end)` and
  `hr.leave.get_calendar_today()` serve the browser. The "Off today" list
  reads `hr.leave.report.calendar`, the model behind the Overview
  calendar, as the user.
* The browser side patches `TimeOffCalendarModel`, the common and year
  renderers and `TimeOffCalendarSidePanel`.
* `LeaveStatsComponent.action_department_leaves` is patched
  (`static/src/leave_overlaps.js`); it falls back to Odoo's own action when
  the `gantt` view is registered.
