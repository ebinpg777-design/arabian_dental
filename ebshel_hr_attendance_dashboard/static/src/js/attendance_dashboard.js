/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const REFRESH_MS = 120000;
const { DateTime } = luxon;

/** Who each figure stands for: from today's lists, or from the person's own totals. */
const FILTERS = {
    in: { now: true }, left: { now: true }, out: { now: true }, onleave: { now: true, key: "leave" },
    latenow: { now: true, key: "late" }, auto: { now: true },
    absent: { key: "absent" }, late: { key: "late" }, forgot: { key: "forgot" }, short: { key: "short" }, leave: { key: "leave" },
};

export class AttendanceDashboard extends Component {
    static template = "ebshel_hr_attendance_dashboard.Dashboard";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({
            data: null,
            busy: false,
            error: "",
            period: "month",
            from: "",
            to: "",
            department: 0,
            grace: 10,
            term: "",
            filter: "",
            open: {},
            person: 0,
            day: -1,
        });
        this.asked = 0;
        onWillStart(() => this.load());
        onMounted(() => {
            // today moves while the page stands open on somebody's desk
            this.timer = setInterval(() => {
                if (!document.hidden && !this.state.busy) {
                    this.load(true);
                }
            }, REFRESH_MS);
        });
        onWillUnmount(() => clearInterval(this.timer));
        this.periods = [
            ["week", _t("This week")], ["month", _t("This month")],
            ["last", _t("Last month")], ["days30", _t("30 days")], ["own", _t("Dates")],
        ];
        this.graces = [0, 5, 10, 15, 30];
    }

    get legend() {
        const hours = this.state.data.total.flexible;
        return [
            ["P", "p", _t("Present")], ["P", "late", _t("Late")], ["P", "auto", _t("Automatic")], ["P", "p o_ad_c_forgot", _t("No check-out")],
            ["L", "l", _t("Leave")], ["A", "a", _t("Absent")], ["N", "n", _t("Not in yet")],
            ["H", "h", _t("Holiday")], ["", "w", _t("Day off")],
            ...(hours ? [["6.5", "short", _t("Under %s hours (flexible hours)", hours)]] : []),
        ];
    }

    // ------------------------------------------------------------- reading
    range() {
        const now = DateTime.now();
        const iso = (d) => d.toISODate();
        switch (this.state.period) {
            case "week":
                return [iso(now.startOf("week")), iso(now)];
            case "last": {
                const last = now.minus({ months: 1 });
                return [iso(last.startOf("month")), iso(last.endOf("month"))];
            }
            case "days30":
                return [iso(now.minus({ days: 29 })), iso(now)];
            case "own":
                return [this.state.from, this.state.to];
            default:
                return [iso(now.startOf("month")), iso(now)];
        }
    }

    async load(quiet = false) {
        const [from, to] = this.range();
        const ask = ++this.asked;
        this.state.busy = !quiet;
        try {
            const call = quiet ? this.orm.silent : this.orm;
            const data = await call.call("attendance.dashboard", "get_dashboard", [], {
                date_from: from, date_to: to,
                department_id: this.state.department, grace: this.state.grace,
            });
            if (ask !== this.asked) {
                return; // a later choice is already on its way
            }
            this.state.data = data;
            this.state.error = "";
            if (!data.people.some((p) => p.id === this.state.person)) {
                this.state.person = 0;
            }
        } catch (error) {
            if (ask !== this.asked) {
                return;
            }
            const said = error && error.data && error.data.message;
            if (!quiet || !this.state.data) {
                this.state.error = said || _t("The page could not be read. Check the connection and try again.");
            }
        } finally {
            if (ask === this.asked) {
                this.state.busy = false;
            }
        }
    }

    setPeriod(period) {
        if (period === "own" && this.state.data) {
            this.state.from = this.state.data.from;
            this.state.to = this.state.data.to;
        }
        this.state.period = period;
        this.state.day = -1;
        if (period !== "own") {
            this.load();
        }
    }

    setDate(which, ev) {
        this.state[which] = ev.target.value;
        this.state.day = -1;
        if (this.state.from && this.state.to && this.state.from <= this.state.to) {
            this.load();
        }
    }

    setNumber(key, ev) {
        this.state[key] = Number(ev.target.value) || 0;
        this.load();
    }

    // ------------------------------------------------------------- figures
    get tiles() {
        const { now, total, before } = this.state.data;
        const seen = now.in.length + now.left.length;
        return [
            { key: "in", tone: "good", value: now.in.length, label: _t("In now"),
              sub: _t("%s checked in today", seen) },
            { key: "out", tone: "bad", value: now.out.length, label: _t("Not in yet"), sub: _t("today") },
            { key: "latenow", tone: "warn", value: now.late.length, label: _t("Late today"),
              sub: this.state.grace ? _t("over %s min", this.state.grace) : _t("after the start") },
            { key: "onleave", tone: "leave", value: now.leave.length, label: _t("On leave"), sub: _t("today") },
            { key: "absent", tone: "bad", value: total.absent, label: _t("Absent days"),
              sub: this.against(before.absent) },
            { key: "late", tone: "warn", value: total.late, label: _t("Late arrivals"),
              sub: this.against(before.late) },
            { key: "forgot", tone: "warn", value: total.forgot, label: _t("No check-out"),
              sub: this.against(before.forgot) },
            ...(total.flexible ? [{ key: "short", tone: "warn", value: total.short,
                label: _t("Under %s hours", total.flexible), sub: this.against(before.short) }] : []),
        ];
    }

    against(was) {
        return _t("%s before", was);
    }

    get rateChange() {
        const { total, before } = this.state.data;
        if (total.rate === null || before.rate === null) {
            return "";
        }
        const change = Math.round((total.rate - before.rate) * 10) / 10;
        if (!change) {
            return _t("same as the period before");
        }
        return change > 0 ? _t("%s points up", change) : _t("%s points down", -change);
    }

    /** The share of the present days nobody recorded, in words: it decides how far
     *  the other figures can be read. */
    get sourceShare() {
        const { present, auto } = this.state.data.total;
        return present ? Math.round((100 * auto) / present) : 0;
    }

    // ------------------------------------------------------------- the map
    toggleFilter(key) {
        this.state.filter = this.state.filter === key ? "" : key;
    }

    setTerm(ev) {
        this.state.term = ev.target.value;
    }

    get filterLabel() {
        const tile = this.tiles.find((t) => t.key === this.state.filter);
        return tile ? tile.label : this.state.filter === "auto" ? _t("Automatic attendance") : "";
    }

    matches(person) {
        const { filter, data } = this.state;
        const term = this.state.term.trim().toLowerCase();
        if (term && !`${person.name} ${person.job} ${person.department}`.toLowerCase().includes(term)) {
            return false;
        }
        if (!filter) {
            return true;
        }
        const how = FILTERS[filter];
        return how.now ? data.now[how.key || filter].includes(person.id) : person[how.key] > 0;
    }

    get narrowed() {
        return Boolean(this.state.filter || this.state.term.trim());
    }

    /** Departments with the people to show under them. Closed ones show their own
     *  figures only; a filter or a search opens those it finds somebody in. */
    get rows() {
        const { data, open, filter } = this.state;
        const found = new Map();
        for (const person of data.people) {
            if (this.matches(person)) {
                const key = person.department_id;
                found.set(key, [...(found.get(key) || []), person]);
            }
        }
        const how = FILTERS[filter];
        const sort = how && !how.now
            ? (a, b) => b[how.key] - a[how.key]
            : (a, b) => a.name.localeCompare(b.name);
        return data.groups
            .filter((g) => found.has(g.id))
            .map((g) => ({
                ...g,
                shown: found.get(g.id).length,
                isOpen: this.narrowed || Boolean(open[g.id]) || data.groups.length === 1,
                members: found.get(g.id).sort(sort),
            }));
    }

    toggleGroup(id) {
        this.state.open[id] = !this.state.open[id];
    }

    get allOpen() {
        return this.state.data.groups.every((g) => this.state.open[g.id]);
    }

    toggleAll() {
        const open = !this.allOpen;
        for (const group of this.state.data.groups) {
            this.state.open[group.id] = open;
        }
    }

    cellClass(cell) {
        const kind = cell[0] === "P"
            ? cell[4] ? "late" : cell[5].includes("short") ? "short" : cell[5].includes("auto") ? "auto" : "p"
            : (cell[0] || "none").toLowerCase();
        return `o_ad_c o_ad_c_${kind}${cell[5].includes("forgot") ? " o_ad_c_forgot" : ""}`;
    }

    /** A short day says its hours, cut and not rounded: 7.96 is not 8. */
    cellLetter(cell) {
        if (cell[5].includes("short")) {
            return (Math.floor(cell[3] * 10) / 10).toFixed(1);
        }
        return cell[0] === "W" ? "" : cell[0];
    }

    cellText(cell, index) {
        const day = this.state.data.days[index].label;
        const hours = (n) => _t("%s h", Math.round(n * 10) / 10);
        const parts = [day];
        switch (cell[0]) {
            case "P":
                parts.push(cell[5].includes("auto")
                    ? _t("written automatically from the working hours")
                    : `${cell[1]} – ${cell[2] || (cell[5].includes("in") ? _t("still in") : _t("no check-out"))}`);
                if (cell[3]) {
                    parts.push(hours(cell[3]));
                }
                if (cell[4]) {
                    parts.push(_t("%s min late", cell[4]));
                }
                if (cell[5].includes("short")) {
                    parts.push(_t("under %s hours", this.state.data.total.flexible));
                }
                if (cell[2] && cell[5].includes("forgot")) {
                    parts.push(_t("closed by the system"));
                }
                if (cell[5].includes("part")) {
                    parts.push(_t("part of the day on leave"));
                }
                break;
            case "L":
                parts.push(cell[5][0]);
                break;
            case "A":
                parts.push(_t("no attendance and no approved leave"));
                break;
            case "N":
                parts.push(_t("not in yet"));
                break;
            case "H":
                parts.push(_t("public holiday"));
                break;
            case "W":
                parts.push(_t("day off"));
                break;
        }
        return parts.join(" · ");
    }

    /** Four steps are enough to see a weak day; a smooth scale only looks exact. */
    rateClass(rate) {
        if (rate === null) {
            return "o_ad_r o_ad_r_none";
        }
        return "o_ad_r " + (rate >= 95 ? "o_ad_r_4" : rate >= 85 ? "o_ad_r_3" : rate >= 70 ? "o_ad_r_2" : "o_ad_r_1");
    }

    whole(rate) {
        return rate === null ? "" : Math.round(rate);
    }

    // -------------------------------------------------------------- the side
    get people() {
        return this.state.data.people;
    }

    get attention() {
        const top = (key, more) => this.people
            .filter((p) => p[key] > 0)
            .sort((a, b) => b[key] - a[key] || (more ? b[more] - a[more] : 0))
            .slice(0, 5);
        return [
            { key: "absent", title: _t("Absent without leave"), unit: _t("days"), rows: top("absent") },
            { key: "late", title: _t("Often late"), unit: _t("times"), rows: top("late", "late_minutes") },
            { key: "forgot", title: _t("Forgot to check out"), unit: _t("times"), rows: top("forgot") },
            { key: "short", title: _t("Under %s hours", this.state.data.total.flexible), unit: _t("days"), rows: top("short") },
        ].filter((list) => list.rows.length);
    }

    get never() {
        return this.people.filter((p) => p.never);
    }

    get peak() {
        return Math.max(1, ...this.state.data.arrivals.slots.map((s) => s.ontime + s.late));
    }

    share(part, whole) {
        return whole ? `${(100 * part) / whole}%` : "0";
    }

    segments(department) {
        return [
            ["in", _t("in now")], ["left", _t("gone home")], ["out", _t("not in yet")],
            ["leave", _t("on leave")], ["auto", _t("automatic")], ["off", _t("day off")],
        ].filter(([key]) => department[key]).map(([key, label]) => ({
            key, title: `${department[key]} ${label}`, width: this.share(department[key], department.people),
        }));
    }

    departmentTitle(department) {
        return this.segments(department).map((s) => s.title).join(", ");
    }

    /** Open the department in the map, where its people are. */
    showDepartment(id) {
        this.state.filter = "";
        this.state.term = "";
        for (const group of this.state.data.groups) {
            this.state.open[group.id] = group.id === id;
        }
    }

    // ------------------------------------------------------------ one person
    choose(id, day = -1) {
        this.state.person = this.state.person === id && this.state.day === day ? 0 : id;
        this.state.day = day;
        // the panel is beside the map on a desk, but above it on a phone
        setTimeout(() => document.querySelector(".o_ad_one")?.scrollIntoView({
            block: window.innerWidth < 1200 ? "start" : "nearest" }), 80);
    }

    closePerson() {
        this.state.person = 0;
        this.state.day = -1;
    }

    get person() {
        return this.people.find((p) => p.id === this.state.person);
    }

    /** Each day as a bar from coming in to leaving, on one scale for all of them,
     *  wide enough for the working hours and for whatever falls outside them. */
    get ribbon() {
        const person = this.person;
        const minutes = (text) => Number(text.slice(0, 2)) * 60 + Number(text.slice(3));
        const [start, end] = person.due || [540, 1080];
        let low = start;
        let high = end;
        const days = [];
        person.cells.forEach((cell, index) => {
            if (["", "W"].includes(cell[0])) {
                return;
            }
            const day = this.state.data.days[index];
            const row = { index, label: day.label, name: `${day.name} ${day.day}`, cell, text: this.cellText(cell, index) };
            if (cell[0] === "P") {
                row.kind = cell[4] ? "late" : cell[5].includes("short") ? "short" : cell[5].includes("auto") ? "auto" : "p";
                row.from = minutes(cell[1]);
                // past midnight the bar runs to the end of its own day
                row.to = cell[2] ? minutes(cell[2]) : row.from + 15;
                if (row.to < row.from) {
                    row.to = 1440;
                }
                low = Math.min(low, row.from);
                high = Math.max(high, row.to);
            }
            days.push(row);
        });
        low = Math.floor(low / 60) * 60;
        high = Math.ceil(high / 60) * 60;
        const at = (minute) => `${(100 * (minute - low)) / (high - low)}%`;
        const wide = (a, b) => `${(100 * (b - a)) / (high - low)}%`;
        const clock = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
        return {
            low: clock(low), high: clock(high),
            due: person.flexible ? "display:none" : `left:${at(start)};width:${wide(start, end)}`,
            dueText: person.flexible ? _t("%s hours a day, at any time", person.flexible)
                : _t("working hours %s", `${clock(start)} – ${clock(end)}`),
            days: days.reverse().map((row) => ({
                ...row, bar: row.from === undefined ? "" : `left:${at(row.from)};width:${wide(row.from, row.to)}`,
            })),
        };
    }

    // ------------------------------------------------------------- the records
    openEntries(person) {
        const { from, to } = this.state.data;
        this.action.doAction({
            type: "ir.actions.act_window",
            name: person.name,
            res_model: "hr.attendance",
            views: [[false, "list"], [false, "form"]],
            domain: [
                ["date", ">=", from], ["date", "<=", to],
                ["employee_id", "=", person.id],
            ],
        });
    }
}

registry.category("actions").add("attendance_dashboard", AttendanceDashboard);
