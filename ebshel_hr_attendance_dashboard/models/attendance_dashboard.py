# Part of ebshel_hr_attendance_dashboard. See LICENSE file for full copyright and licensing details.
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_date

MAX_DAYS = 62
SLOT = 15      # minutes in one bar of the arrivals chart


class AttendanceDashboard(models.AbstractModel):
    _name = "attendance.dashboard"
    _description = "Attendance Dashboard"

    # ------------------------------------------------------------------ frame
    @api.model
    def _check_dashboard_access(self):
        # everything below is read with sudo: the menu's group is not enough
        if not self.env.user.has_group("ebshel_hr_attendance_dashboard.group_attendance_dashboard"):
            raise AccessError(_("Only people with the Attendance Dashboard role can read this page."))

    @api.model
    def _dashboard_tz(self):
        name = self.env.company.partner_id.tz or self.env.user.tz or "UTC"
        try:
            return ZoneInfo(name)
        except Exception:  # noqa: BLE001  a tz name nobody knows any more
            return timezone.utc

    @api.model
    def _now(self):
        return fields.Datetime.now().replace(tzinfo=timezone.utc)

    @api.model
    def get_dashboard(self, date_from=False, date_to=False, department_id=False, grace=10):
        """The whole page in one call: figures, the map's cells and the lists."""
        self._check_dashboard_access()
        tz = self._dashboard_tz()
        now = self._now().astimezone(tz)
        today = now.date()
        start = fields.Date.to_date(date_from) or today.replace(day=1)
        end = fields.Date.to_date(date_to) or today
        if end < start:
            raise UserError(_("The last day is before the first."))
        if (end - start).days >= MAX_DAYS:
            raise UserError(_("Choose %s days or fewer.", MAX_DAYS))
        grace = max(0, min(int(grace or 0), 240))

        employees = self._dashboard_employees(department_id)
        people, arrivals = self._people(employees, start, end, tz, now, grace)
        # the stretch of the same length just before, for "better or worse than"
        length = (end - start).days + 1
        before, _unused = self._people(
            employees, start - timedelta(days=length), start - timedelta(days=1), tz, now, grace,
            cells=False)
        return {
            "from": fields.Date.to_string(start),
            "to": fields.Date.to_string(end),
            "today": fields.Date.to_string(today),
            "today_label": format_date(self.env, today, date_format="EEEE, d MMMM y"),
            "range_label": self._range_label(start, end),
            "time": now.strftime("%H:%M"),
            "grace": grace,
            # the entries themselves follow the Attendances app's own roles
            "can_open": self.env.user.has_group("hr_attendance.group_hr_attendance_user"),
            "departments": self._department_choices(),
            "days": self._days(people, start, end, today),
            "people": people,
            "total": self._sum(people),
            "before": self._sum(before),
            "groups": self._groups(people),
            "now": self._right_now(employees, tz, now, grace),
            "arrivals": self._arrivals(arrivals),
        }

    def _range_label(self, start, end):
        if start == end:
            return format_date(self.env, start, date_format="d MMMM y")
        first = "d" if (start.year, start.month) == (end.year, end.month) else "d MMM"
        return "%s – %s" % (format_date(self.env, start, date_format=first),
                            format_date(self.env, end, date_format="d MMM y"))

    def _dashboard_employees(self, department_id=False):
        domain = [("company_id", "in", self.env.companies.ids)]
        if department_id:
            domain.append(("department_id", "child_of", int(department_id)))
        return self.env["hr.employee"].sudo().search(domain, order="name")

    def _department_choices(self):
        employees = self._dashboard_employees()
        return [{"id": d.id, "name": d.name} for d in employees.department_id.sorted("name")]

    # ------------------------------------------------------------- what is due
    def _schedules(self, employees, start, end, tz):
        """{employee id: {day: (first minute, hours, is holiday)}} for the days they
        should work. Read once for each schedule and time zone, not for each person."""
        res = {}
        by_calendar = defaultdict(lambda: self.env["hr.employee"])
        for employee in employees:
            zone = employee.resource_id.tz or employee.tz
            by_calendar[(employee.resource_calendar_id, zone, employee.company_id)] |= employee
        for (calendar, zone, company), group in by_calendar.items():
            days = {}
            if calendar:
                local = ZoneInfo(zone) if zone else tz
                lo = datetime.combine(start, time.min, tzinfo=local)
                hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=local)
                calendar = calendar.sudo().with_company(company)
                due = calendar._work_intervals_batch(lo, hi, compute_leaves=False)[False]
                # with nobody named, only what closes the whole company is taken out
                work = calendar._work_intervals_batch(lo, hi, domain=[
                    ("count_as", "=", "absence"), ("resource_id", "=", False),
                    ("company_id", "in", (company.id, False)),
                ])[False]
                open_days = {s.date() for s, _e, _r in work}
                for s, e, _records in due:
                    day = s.date()
                    minute, hours, _holiday = days.get(day, (s.hour * 60 + s.minute, 0.0, False))
                    days[day] = (minute, hours + (e - s).total_seconds() / 3600, day not in open_days)
            for employee in group:
                res[employee.id] = days
        return res

    def _leaves(self, employees, start, end, tz):
        """{employee id: {day: name}} of approved time off."""
        res = defaultdict(dict)
        leaves = self.env["hr.leave"].sudo().search([
            ("employee_id", "in", employees.ids), ("state", "=", "validate"),
            ("request_date_from", "<=", end), ("request_date_to", ">=", start),
        ])
        for leave in leaves:
            kind = leave.work_entry_type_id
            if "count_as" in kind._fields and kind.count_as == "working_time":
                continue    # on duty elsewhere: attendance is not expected to be missing
            day = max(leave.request_date_from, start)
            while day <= min(leave.request_date_to, end):
                res[leave.employee_id.id][day] = kind.name or _("Time off")
                day += timedelta(days=1)
        return res

    def _entries(self, employees, start, end, tz):
        """{employee id: {day: [entries, oldest first]}}. Extra lines that time rules
        make out of an attendance (overtime) are not a second coming."""
        lo = datetime.combine(start, time.min, tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
        hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz).astimezone(
            timezone.utc).replace(tzinfo=None)
        Attendance = self.env["hr.attendance"].sudo()
        names = ["employee_id", "check_in", "check_out", "worked_hours", "in_mode", "out_mode"]
        has_auto = "auto_created" in Attendance._fields
        if has_auto:
            names.append("auto_created")
        res = defaultdict(lambda: defaultdict(list))
        for row in Attendance.search_read(
            [("employee_id", "in", employees.ids), ("check_in", ">=", lo), ("check_in", "<", hi),
             ("source_attendance_id", "=", False)],
            names, order="check_in", load=None,
        ):
            came = row["check_in"].replace(tzinfo=timezone.utc).astimezone(tz)
            left = row["check_out"].replace(tzinfo=timezone.utc).astimezone(tz) if row["check_out"] else None
            # written by the system at both ends: nobody was seen coming in
            auto = bool(has_auto and row["auto_created"]) or (
                row["in_mode"] == "technical" and row["out_mode"] == "technical")
            res[row["employee_id"]][came.date()].append({
                "in": came, "out": left, "hours": row["worked_hours"] or 0.0, "auto": auto,
                "closed_by_system": row["out_mode"] == "auto_check_out",
            })
        return res

    def _first_days(self, employees, tz):
        """The day each person's attendance starts: nobody is absent before it."""
        return {
            employee.id: first.replace(tzinfo=timezone.utc).astimezone(tz).date()
            for employee, first in self.env["hr.attendance"].sudo()._read_group(
                [("employee_id", "in", employees.ids)], ["employee_id"], ["check_in:min"])
        }

    def _written_automatically(self, employees):
        """Those whose day Odoo writes from the working hours once it is over: until
        then nobody knows whether they are here, and "not in yet" would be wrong."""
        if "auto_attendance" not in employees._fields:
            return set()
        return {e.id for e in employees if e.auto_attendance and not e._auto_attendance_excluded()}

    def _flexible_hours(self, employees):
        """{employee id: hours a day must reach} for those who come and go when their
        work needs it. They are never late; only the day's hours count. To extend."""
        return {}

    # -------------------------------------------------------------- the people
    def _cell(self, day, due, leave, entries, first_day, now, grace, flexible=0):
        """One person's day: (code, came, left, hours, minutes late, marks).

        P present, L leave, A absent, H holiday, W day off, N not in yet today,
        '' nothing to say (still to come, or before their attendance was kept).
        """
        today = now.date()
        minute, hours, holiday = due or (None, 0.0, False)
        if entries:
            real = [e for e in entries if not e["auto"]]
            came, last = entries[0], entries[-1]
            marks = []
            late = 0
            if not real:
                marks.append("auto")
            elif not flexible and minute is not None and not holiday and not leave:
                over = real[0]["in"].hour * 60 + real[0]["in"].minute - minute
                late = over if over > grace else 0
            if any(e["closed_by_system"] for e in real) or (last["out"] is None and day < today):
                marks.append("forgot")
            elif last["out"] is None:
                marks.append("in")
            if leave:
                marks.append("part")
            worked = sum(e["hours"] for e in entries)
            if flexible and real:
                # what was worked, whatever break a timetable would take off; to the minute
                worked = sum((e["out"] - e["in"]).total_seconds() // 60 for e in entries if e["out"]) / 60
                if day < today and due and not holiday and not leave and "forgot" not in marks \
                        and round(worked * 60) < flexible * 60:
                    marks.append("short")
            return ["P", came["in"].strftime("%H:%M"), last["out"].strftime("%H:%M") if last["out"] else "",
                    round(worked, 2), late, marks]
        if due is None:
            return ["W", "", "", 0, 0, []]
        if holiday:
            return ["H", "", "", 0, 0, []]
        if leave:
            return ["L", "", "", 0, 0, [leave]]
        if day > today or first_day is None or day < first_day:
            return ["", "", "", 0, 0, []]
        if day == today:
            return ["N", "", "", 0, 0, []]
        return ["A", "", "", 0, 0, []]

    def _people(self, employees, start, end, tz, now, grace, cells=True):
        due = self._schedules(employees, start, end, tz)
        leaves = self._leaves(employees, start, end, tz)
        entries = self._entries(employees, start, end, tz)
        first_days = self._first_days(employees, tz)
        written = self._written_automatically(employees)
        flexible = self._flexible_hours(employees)
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        people, arrivals = [], []
        for employee in employees:
            mine = entries.get(employee.id, {})
            row = [
                self._cell(day, due[employee.id].get(day), leaves[employee.id].get(day),
                           mine.get(day), first_days.get(employee.id), now, grace,
                           flexible.get(employee.id, 0))
                for day in days
            ]
            if employee.id in written:
                row = [["", *c[1:]] if c[0] == "N" else c for c in row]
            present = [c for c in row if c[0] == "P"]
            person = {
                "id": employee.id,
                "name": employee.name,
                "job": employee.job_title or "",
                "department_id": employee.department_id.id or 0,
                "department": employee.department_id.name or _("No department"),
                "present": len(present),
                "auto": sum("auto" in c[5] for c in present),
                "absent": sum(c[0] == "A" for c in row),
                "leave": sum(c[0] == "L" for c in row),
                "late": sum(bool(c[4]) for c in present),
                "late_minutes": sum(c[4] for c in present),
                "forgot": sum("forgot" in c[5] for c in present),
                "flexible": flexible.get(employee.id, 0),
                "short": sum("short" in c[5] for c in present),
                "hours": round(sum(c[3] for c in row), 1),
                "never": employee.id not in first_days,
            }
            person["rate"] = self._rate(person)
            if cells:
                person["cells"] = row
                person["due"] = next(
                    ([v[0], v[0] + round(v[1] * 60)] for v in due[employee.id].values()), None)
                for day, cell in zip(days, row):
                    if cell[0] == "P" and "auto" not in cell[5] and not person["flexible"]:
                        came = next(e["in"] for e in mine[day] if not e["auto"])
                        arrivals.append((came.hour * 60 + came.minute, bool(cell[4])))
            people.append(person)
        return people, arrivals

    @api.model
    def _rate(self, row):
        due = row["present"] + row["absent"] + row["leave"]
        return round(100.0 * row["present"] / due, 1) if due else None

    def _sum(self, people):
        total = {k: sum(p[k] for p in people)
                 for k in ("present", "auto", "absent", "leave", "late", "forgot", "short")}
        total["people"] = len(people)
        total["flexible"] = max((p["flexible"] for p in people), default=0)
        total["rate"] = self._rate(total)
        return total

    def _days(self, people, start, end, today):
        res = []
        for index in range((end - start).days + 1):
            day = start + timedelta(days=index)
            column = [p["cells"][index][0] for p in people]
            count = {
                "present": column.count("P"), "absent": column.count("A"), "leave": column.count("L")}
            closed = sum(column.count(c) for c in "HW")
            res.append({
                "date": fields.Date.to_string(day),
                "day": day.day,
                "name": format_date(self.env, day, date_format="EEEEE"),
                "label": format_date(self.env, day, date_format="EEE, d MMM y"),
                "today": day == today,
                # a day hardly anybody was due: shaded down the whole map
                "closed": bool(column) and closed * 2 > len(column),
                "rate": self._rate(count),
                **count,
            })
        return res

    def _groups(self, people):
        by_department = defaultdict(list)
        for person in people:
            by_department[(person["department"], person["department_id"])].append(person)
        res = []
        for (name, department_id), group in sorted(
            by_department.items(), key=lambda item: (not item[0][1], item[0][0].lower())):
            columns = zip(*(p["cells"] for p in group))
            rates = []
            for column in columns:
                codes = [c[0] for c in column]
                rates.append(self._rate({
                    # today: how many of those expected have come so far
                    "present": codes.count("P"), "absent": codes.count("A") + codes.count("N"),
                    "leave": codes.count("L")}))
            res.append({"id": department_id, "name": name, "rates": rates, **self._sum(group)})
        return res

    # --------------------------------------------------------------- right now
    def _right_now(self, employees, tz, now, grace):
        """Today, whatever stretch the page shows."""
        today = now.date()
        due = self._schedules(employees, today, today, tz)
        leaves = self._leaves(employees, today, today, tz)
        entries = self._entries(employees, today, today, tz)
        first_days = self._first_days(employees, tz)
        written = self._written_automatically(employees)
        flexible = self._flexible_hours(employees)
        res = {k: [] for k in ("in", "left", "late", "out", "leave", "auto", "off")}
        departments = {}
        for employee in employees:
            cell = self._cell(
                today, due[employee.id].get(today), leaves[employee.id].get(today),
                entries.get(employee.id, {}).get(today), first_days.get(employee.id, today), now, grace,
                flexible.get(employee.id, 0))
            code, marks = cell[0], cell[5]
            if code == "P" and "auto" not in marks:
                state = "in" if "in" in marks else "left"
                if cell[4]:
                    res["late"].append(employee.id)
            elif code == "L":
                state = "leave"
            elif code in ("H", "W"):
                state = "off"
            elif employee.id in written or code == "P":
                state = "auto"
            else:
                state = "out"
            res[state].append(employee.id)
            department = employee.department_id
            line = departments.setdefault(department.id or 0, {
                "id": department.id or 0, "name": department.name or _("No department"),
                "in": 0, "left": 0, "out": 0, "leave": 0, "auto": 0, "off": 0, "people": 0})
            line[state] += 1
            line["people"] += 1
        res["departments"] = sorted(departments.values(), key=lambda d: (not d["id"], d["name"].lower()))
        return res

    def _arrivals(self, arrivals):
        """How many came in within each quarter of an hour."""
        if not arrivals:
            return {"slots": [], "count": 0, "median": ""}
        slots = defaultdict(lambda: [0, 0])
        for minute, late in arrivals:
            slots[minute // SLOT][late] += 1
        # one person at midnight must not squeeze everybody else into two bars
        minutes = sorted(m for m, _late in arrivals)
        low = minutes[int(len(minutes) * 0.02)] // SLOT
        high = minutes[min(len(minutes) - 1, int(len(minutes) * 0.98))] // SLOT
        res = []
        for slot in range(low, high + 1):
            on_time, late = slots.get(slot, (0, 0))
            res.append({"time": "%02d:%02d" % divmod(slot * SLOT, 60), "ontime": on_time, "late": late})
        early = sum(sum(v) for k, v in slots.items() if k < low)
        after = sum(sum(v) for k, v in slots.items() if k > high)
        middle = int(median(minutes))
        return {"slots": res, "count": len(arrivals), "early": early, "after": after,
                "median": "%02d:%02d" % divmod(middle, 60)}
