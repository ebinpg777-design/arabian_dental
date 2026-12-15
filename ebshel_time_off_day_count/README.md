# Time Off Day Count per Request (`ebshel_time_off_day_count`)

Odoo 20 module, depends on `hr_holidays`.

A time off type set to **Count Days as: Calendar Days** charges every day
between the first and the last day of a request - the weekly day off and the
public holidays in between too. This module lets the approver make an
exception on one request, and lets a type that already has requests be
switched to calendar days.

## On a request

Under the number of days, on a request of a calendar-days type:

    Not counted:  [ ] Weekly days off   [ ] Public holidays

* **Weekly days off** - the days the employee does not work anyway are left
  out of this request.
* **Public holidays** - the public holidays inside the request are left out.
  Shown when the type counts public holidays ("Public Holiday Included").
* The days are counted again as soon as a box is ticked, and the employee's
  balance follows. It also works on a request that is already approved.
* **Who decides:** a Time Off officer, or the employee's own time off
  approver. The employee sees what was left out and cannot change it; nobody
  decides on their own request unless they are an officer.
* Each change is written in the request's history.

Nothing shows on a request of a working-days type: those never count the
weekly day off.

## A request takes the whole working day

For a calendar-days type Odoo centres a day of average length on noon: with
nine hours a day a request runs from 07:30 to 16:30. An employee who works
09:00 to 18:00 was then on leave until 16:30 only - the last hour and a half
of every leave stayed working time, so attendance expected it (and an
automatic attendance recorded it) on a day of leave, and a one-day request
showed 7.5 hours.

With this module a request takes the employee's own hours on a day they
work (a day off inside or at the edge of a request keeps Odoo's average
day). Days are counted as before; hours are now the schedule's.

## Switching a type to calendar days

Odoo refuses to change *Count Days as* once a request of the type exists,
because the days of the old requests would change with it. With this module:

* **Working days -> calendar days is allowed.** The requests that already
  exist keep the count they were made with: they are marked *Weekly days off
  not counted*, which on a calendar-days type is exactly the working-days
  count. Balances do not move. New requests are counted in calendar days.
* Calendar days -> working days is still refused when requests exist.

## Technical

* `hr.leave.skip_weekly_offs`, `hr.leave.skip_public_holidays` (tracked).
* `hr.leave._get_durations` is extended: a request with a decision is counted
  the way Odoo counts the type that matches it - a working-days type for
  "weekly days off", a calendar-days type without public holidays for
  "public holidays" alone. The tests compare each case with Odoo's own
  figure for that type, by the day and by the half day.
* `hr.employee._get_hours_for_date` gives the schedule's hours of a working
  day while `hr.leave._compute_date_from_to` runs (context
  `leave_takes_the_working_day`).
* India: a type under the *Sandwich Leave* rule of `l10n_in_hr_holidays` is
  counted by that rule; the switches are for calendar-days types.
