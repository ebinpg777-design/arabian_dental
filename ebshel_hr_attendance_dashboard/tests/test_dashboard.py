# Part of ebshel_hr_attendance_dashboard. See LICENSE file for full copyright and licensing details.
from datetime import datetime, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

IST = ZoneInfo("Asia/Kolkata")
AUTO = {"in_mode": "technical", "out_mode": "technical"}


@tagged("post_install", "-at_install")
class TestAttendanceDashboard(TransactionCase):
    """Monday 7 to Friday 11 September 2026, read on the Friday at 11:00."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "Attendance Dashboard Co"})
        cls.company.partner_id.tz = "Asia/Kolkata"
        cls.env.user.company_ids |= cls.company
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.calendar = cls.env["resource.calendar"].create({
            "name": "9 to 6", "company_id": cls.company.id,
            "attendance_ids": [Command.clear()] + [
                Command.create({"dayofweek": str(d), "hour_from": 9, "hour_to": 18}) for d in range(6)],
        })
        cls.bench = cls.env["hr.department"].create({"name": "Bench", "company_id": cls.company.id})
        cls.asha, cls.binu, cls.chitra = cls.env["hr.employee"].create([{
            "name": name, "company_id": cls.company.id, "tz": "Asia/Kolkata",
            "resource_calendar_id": cls.calendar.id, "department_id": department,
        } for name, department in (("Asha", cls.bench.id), ("Binu", cls.bench.id), ("Chitra", False))])
        if "auto_attendance" in cls.asha._fields:
            (cls.asha | cls.binu | cls.chitra).auto_attendance = False
        cls.boss = new_test_user(
            cls.env, "attendance_boss", company_id=cls.company.id, company_ids=[Command.set(cls.company.ids)],
            groups="base.group_user,ebshel_hr_attendance_dashboard.group_attendance_dashboard")

    def _at(self, day, clock):
        hour, minute = clock.split(":")
        return datetime(2026, 9, day, int(hour), int(minute), tzinfo=IST).astimezone(
            timezone.utc).replace(tzinfo=None)

    def _came(self, employee, day, came, left=None, **vals):
        return self.env["hr.attendance"].create({
            "employee_id": employee.id, "check_in": self._at(day, came),
            "check_out": left and self._at(day, left), **vals})

    def _read(self, start=7, end=11, user=None, now=(11, "11:00"), **kwargs):
        Dashboard = self.env["attendance.dashboard"].with_user(user or self.boss)
        moment = self._at(*now).replace(tzinfo=timezone.utc)
        with patch.object(type(Dashboard), "_now", lambda _self: moment):
            return Dashboard.get_dashboard("2026-09-%02d" % start, "2026-09-%02d" % end, **kwargs)

    def _person(self, data, employee):
        return next(p for p in data["people"] if p["id"] == employee.id)

    def _codes(self, data, employee):
        return "".join(c[0] or "." for c in self._person(data, employee)["cells"])

    def test_the_letters_of_a_week(self):
        self._came(self.asha, 7, "08:55", "18:05")
        self._came(self.asha, 8, "09:40", "18:00")
        self._came(self.asha, 10, "09:05", "18:00")
        self._came(self.asha, 11, "08:50")
        data = self._read()
        self.assertEqual(self._codes(data, self.asha), "PPAPP")
        asha = self._person(data, self.asha)
        self.assertEqual((asha["present"], asha["absent"], asha["late"], asha["late_minutes"]), (4, 1, 1, 40))
        self.assertEqual(asha["rate"], 80)
        self.assertEqual(asha["due"], [540, 1080])
        self.assertEqual(asha["cells"][0][1:3], ["08:55", "18:05"])
        self.assertEqual(data["now"]["in"], [self.asha.id])

    def test_the_grace_is_the_readers_choice(self):
        self._came(self.asha, 7, "09:12", "18:00")
        self.assertEqual(self._person(self._read(grace=10), self.asha)["late"], 1)
        self.assertEqual(self._person(self._read(grace=15), self.asha)["late"], 0)

    def test_nobody_is_absent_before_their_attendance_was_kept(self):
        self._came(self.asha, 9, "09:00", "18:00")
        data = self._read()
        self.assertEqual(self._codes(data, self.asha), "..PAN")
        self.assertEqual(self._codes(data, self.binu), ".....")
        self.assertTrue(self._person(data, self.binu)["never"])
        self.assertIsNone(self._person(data, self.binu)["rate"])

    def test_days_off_and_holidays(self):
        self._came(self.asha, 7, "09:00", "18:00")
        self.env["resource.calendar.leaves"].create({
            "name": "Onam", "company_id": self.company.id, "calendar_id": False, "resource_id": False,
            "date_from": self._at(8, "00:00"), "date_to": self._at(8, "23:59")})
        data = self._read(6, 8, now=(9, "11:00"))    # Sunday to Tuesday
        self.assertEqual(self._codes(data, self.asha), "WPH")
        self.assertEqual([d["closed"] for d in data["days"]], [True, False, True])
        self.assertEqual(self._person(data, self.asha)["rate"], 100)

    def test_approved_leave(self):
        self._came(self.asha, 7, "09:00", "18:00")
        kind = self.env["hr.work.entry.type"].create({
            "name": "Dashboard Leave", "code": "ADLV", "count_as": "absence", "requires_allocation": False,
            "leave_validation_type": "no_validation"})
        leave = self.env["hr.leave"].create({
            "employee_id": self.asha.id, "work_entry_type_id": kind.id,
            "request_date_from": "2026-09-08", "request_date_to": "2026-09-09"})
        if leave.state != "validate":
            leave.sudo()._action_validate()
        data = self._read()
        self.assertEqual(self._codes(data, self.asha), "PLLAN")
        self.assertEqual(self._person(data, self.asha)["cells"][1][5], ["Dashboard Leave"])
        self.assertEqual(self._person(data, self.asha)["leave"], 2)

    def test_automatic_entries_are_never_on_time_or_late(self):
        self._came(self.asha, 7, "11:00", "18:00", **AUTO)
        self._came(self.binu, 7, "11:00", "18:00")
        data = self._read(7, 7, now=(8, "11:00"))
        self.assertEqual((self._person(data, self.asha)["present"], self._person(data, self.asha)["auto"]), (1, 1))
        self.assertEqual(self._person(data, self.asha)["late"], 0)
        self.assertEqual(self._person(data, self.binu)["late"], 1)
        self.assertEqual(data["arrivals"]["count"], 1)
        self.assertEqual(data["total"]["auto"], 1)

    def test_somebody_written_automatically_is_not_missing_today(self):
        if "auto_attendance" not in self.asha._fields:
            self.skipTest("ebshel_hr_auto_attendance is not installed")
        self.asha.auto_attendance = True
        self._came(self.asha, 7, "09:00", "18:00", **AUTO)
        self._came(self.binu, 7, "09:00", "18:00")
        data = self._read()
        self.assertEqual(self._codes(data, self.asha)[-1], ".")
        self.assertEqual(self._codes(data, self.binu)[-1], "N")
        self.assertEqual(data["groups"][0]["rates"][-1], 0)
        now = data["now"]
        self.assertIn(self.asha.id, now["auto"])
        self.assertIn(self.binu.id, now["out"])
        self.assertNotIn(self.asha.id, now["out"])

    def test_forgotten_check_out(self):
        entry = self._came(self.asha, 10, "09:00")
        data = self._read()
        self.assertEqual(self._person(data, self.asha)["forgot"], 1)
        entry.write({"check_out": self._at(10, "21:10"), "out_mode": "auto_check_out"})
        self.assertEqual(self._person(self._read(), self.asha)["forgot"], 1, "closed by the system")
        entry.write({"out_mode": "manual"})
        self.assertEqual(self._person(self._read(), self.asha)["forgot"], 0)

    def test_two_comings_are_one_day(self):
        self._came(self.asha, 7, "09:00", "12:00")
        self._came(self.asha, 7, "14:00", "18:00")
        cell = self._person(self._read(), self.asha)["cells"][0]
        self.assertEqual(cell[:3], ["P", "09:00", "18:00"])
        self.assertEqual(cell[4], 0)

    def test_departments_and_the_time_before(self):
        self._came(self.asha, 7, "09:00", "18:00")
        self._came(self.binu, 7, "09:00", "18:00")
        self._came(self.asha, 8, "09:00", "18:00")
        self._came(self.chitra, 8, "09:00", "18:00")
        data = self._read(8, 8, now=(9, "11:00"))
        self.assertEqual([g["name"] for g in data["groups"]], ["Bench", "No department"])
        self.assertEqual(data["groups"][0]["rate"], 50)
        self.assertEqual(data["groups"][0]["rates"], [50])
        self.assertEqual(data["before"]["rate"], 100)
        self.assertEqual(len(self._read(8, 8, department_id=self.bench.id)["people"]), 2)

    def test_arrivals_are_counted_by_the_quarter(self):
        for day, clock in ((7, "08:46"), (8, "08:59"), (9, "09:20")):
            self._came(self.asha, day, clock, "18:00")
        arrivals = self._read()["arrivals"]
        self.assertEqual(arrivals["slots"], [
            {"time": "08:45", "ontime": 2, "late": 0}, {"time": "09:00", "ontime": 0, "late": 0},
            {"time": "09:15", "ontime": 0, "late": 1}])
        self.assertEqual(arrivals["median"], "08:59")

    def test_only_with_the_role(self):
        clerk = new_test_user(self.env, "attendance_clerk", groups="base.group_user,hr_attendance.group_hr_attendance_manager",
                              company_id=self.company.id, company_ids=[Command.set(self.company.ids)])
        with self.assertRaises(AccessError):
            self._read(user=clerk)
        menu = self.env.ref("ebshel_hr_attendance_dashboard.menu_attendance_dashboard")
        self.assertIn(menu.id, self.env["ir.ui.menu"].with_user(self.boss)._visible_menu_ids())
        self.assertNotIn(menu.id, self.env["ir.ui.menu"].with_user(clerk)._visible_menu_ids())

    def test_the_stretch_has_a_limit(self):
        Dashboard = self.env["attendance.dashboard"].with_user(self.boss)
        with self.assertRaises(UserError):
            Dashboard.get_dashboard("2026-01-01", "2026-09-01")
        with self.assertRaises(UserError):
            Dashboard.get_dashboard("2026-09-02", "2026-09-01")

    def test_flexible_hours_are_never_late_only_short(self):
        self._came(self.asha, 7, "11:30", "19:30")                    # late by the clock, 8 hours
        self._came(self.asha, 8, "07:00", "11:00")                    # two rounds, 7 h 59
        self._came(self.asha, 8, "15:00", "18:59")
        self._came(self.asha, 9, "10:00", "21:10", out_mode="auto_check_out")   # nobody knows
        self._came(self.asha, 11, "10:45")                            # today, not over
        self._came(self.binu, 7, "11:30", "15:30")
        Dashboard = type(self.env["attendance.dashboard"])
        with patch.object(Dashboard, "_flexible_hours", lambda _s, _e: {self.asha.id: 8}):
            data = self._read()
        asha, binu = self._person(data, self.asha), self._person(data, self.binu)
        self.assertEqual([("short" in c[5], c[4]) for c in asha["cells"]],
                         [(False, 0), (True, 0), (False, 0), (False, 0), (False, 0)])
        self.assertEqual((asha["late"], asha["short"], asha["forgot"], asha["absent"]), (0, 1, 1, 1))
        self.assertEqual((binu["late"], binu["short"]), (1, 0), "the others as before")
        self.assertEqual((data["total"]["short"], data["total"]["flexible"]), (1, 8))
        self.assertFalse(data["now"]["late"])
        self.assertEqual(data["arrivals"]["count"], 1, "their arrival says nothing")

    def test_a_flexible_day_off_or_part_leave_is_not_short(self):
        self._came(self.asha, 6, "10:00", "12:00")     # a Sunday
        Dashboard = type(self.env["attendance.dashboard"])
        with patch.object(Dashboard, "_flexible_hours", lambda _s, _e: {self.asha.id: 8}):
            self.assertEqual(self._person(self._read(6, 7), self.asha)["short"], 0)
