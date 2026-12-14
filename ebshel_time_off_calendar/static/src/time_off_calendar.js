/** @odoo-module **/
// Part of ebshel_time_off_calendar. See LICENSE file for full copyright and licensing details.

import { onWillStart, proxy } from "@odoo/owl";
import { serializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { Cache } from "@web/core/utils/cache";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { TimeOffCalendarModel } from "@hr_holidays/views/calendar/calendar_model";
import { TimeOffCalendarCommonRenderer } from "@hr_holidays/views/calendar/common/calendar_common_renderer";
import { TimeOffCalendarYearRenderer } from "@hr_holidays/views/calendar/year/calendar_year_renderer";
import { TimeOffCalendarSidePanel } from "@hr_holidays/views/calendar/calendar_side_panel/calendar_side_panel";
import { getLeaveLastMoment } from "@hr_holidays/views/calendar/utils";

const OFF_SHOWN = 8;

function isoDay(jsDate) {
    return luxon.DateTime.fromJSDate(jsDate).toISODate();
}

// ------------------------------------------------------------------ the data
// The public holidays of the days on screen, as {"2026-12-25": "Christmas Day"},
// loaded with the leaves so the cells are drawn knowing them.
patch(TimeOffCalendarModel.prototype, {
    setup() {
        super.setup(...arguments);
        this.data.publicHolidays = {};
        this._publicHolidaysCache = new Cache(
            (data) => this.orm.call("hr.leave", "get_calendar_holidays", [
                serializeDateTime(data.range.start),
                serializeDateTime(data.range.end),
            ], { context: { employee_id: this.employeeId } }),
            (data) => `${serializeDateTime(data.range.start)},${serializeDateTime(data.range.end)},${this.employeeId}`
        );
    },

    async updateData(data) {
        const [result, holidays] = await Promise.all([
            super.updateData(data),
            this._publicHolidaysCache.read(data).catch(() => ({})),
        ]);
        data.publicHolidays = holidays || {};
        return result;
    },

    get publicHolidays() {
        return this.data.publicHolidays || {};
    },

    /** The people off on each day among the leaves loaded: {iso: [names]}. */
    get offByDay() {
        const byDay = {};
        for (const record of Object.values(this.records)) {
            const raw = record.rawRecord || {};
            if (["refuse", "cancel"].includes(raw.state)) {
                continue;
            }
            const who = (raw.employee_id && raw.employee_id[1]) || record.title;
            let day = record.start.startOf("day");
            const last = getLeaveLastMoment(record).startOf("day");
            for (let guard = 0; day <= last && guard < 92; guard++) {
                const key = day.toISODate();
                (byDay[key] ||= new Set()).add(who);
                day = day.plus({ days: 1 });
            }
        }
        return Object.fromEntries(Object.entries(byDay).map(([key, set]) => [key, [...set]]));
    },
});

// ------------------------------------------------- month, week and day views
patch(TimeOffCalendarCommonRenderer.prototype, {
    get options() {
        return {
            ...super.options,
            dayCellDidMount: (info) => this.markHoliday(info),
            // after the leaves are drawn (and drawn again): the day counts
            eventsSet: () => setTimeout(() => this.markCounts(), 0),
        };
    },

    holidayOn(date) {
        return this.props.model.publicHolidays[isoDay(date)];
    },

    getDayCellClassNames(info) {
        const classes = super.getDayCellClassNames(info);
        return this.holidayOn(info.date) ? [...classes, "o_tocal_holiday"] : classes;
    },

    /** The holiday's name in its day, under the date. */
    markHoliday({ date, el }) {
        const name = this.holidayOn(date);
        if (!name || el.querySelector(".o_tocal_holiday_name")) {
            return;
        }
        const label = document.createElement("div");
        label.className = "o_tocal_holiday_name";
        label.textContent = name;
        label.title = _t("Public holiday: %s", name);
        const top = el.querySelector(".fc-daygrid-day-top");
        if (top) {
            top.after(label);
        } else {
            (el.querySelector(".fc-daygrid-day-frame") || el).prepend(label);
        }
    },

    onDayHeaderDidMount(info) {
        super.onDayHeaderDidMount(...arguments);
        // a week or a day: the holiday is said in the column's header
        const name = ["day", "week"].includes(this.props.model.scale) && this.holidayOn(info.date);
        if (name && !info.el.querySelector(".o_tocal_head_holiday")) {
            info.el.classList.add("o_tocal_holiday_head");
            const label = document.createElement("div");
            label.className = "o_tocal_head_holiday";
            label.textContent = name;
            label.title = _t("Public holiday: %s", name);
            (info.el.querySelector(".fc-scrollgrid-sync-inner") || info.el).append(label);
        }
    },

    /** How many are off each day of the month, the names on hover. */
    markCounts() {
        const fc = this.fc && this.fc();
        if (!fc || !fc.el || this.props.model.scale !== "month") {
            return;
        }
        const byDay = this.props.model.offByDay;
        for (const cell of fc.el.querySelectorAll(".fc-daygrid-day[data-date]")) {
            cell.querySelector(".o_tocal_count")?.remove();
            const names = byDay[cell.dataset.date];
            const frame = cell.querySelector(".fc-daygrid-day-frame");
            if (!names || !names.length || !frame) {
                continue;
            }
            const chip = document.createElement("span");
            chip.className = "o_tocal_count" + (names.length >= 5 ? " o_tocal_count_many" : "");
            chip.textContent = _t("%s off", names.length);
            chip.title = [...names].sort().join("\n");
            frame.prepend(chip);
        }
    },
});

// ------------------------------------------------------------- the year view
patch(TimeOffCalendarYearRenderer.prototype, {
    get options() {
        return {
            ...super.options,
            dayCellDidMount: ({ date, el }) => {
                const name = this.props.model.publicHolidays[isoDay(date)];
                if (name) {
                    el.title = _t("Public holiday: %s", name);
                }
            },
        };
    },

    getDayCellClassNames(info) {
        const classes = super.getDayCellClassNames(info);
        return this.props.model.publicHolidays[isoDay(info.date)]
            ? [...classes, "o_tocal_holiday"]
            : classes;
    },
});

// -------------------------------------------------------------- beside it
patch(TimeOffCalendarSidePanel.prototype, {
    setup() {
        super.setup();
        this.action = useService("action");
        this.board = proxy({ data: null, allOff: false });
        onWillStart(() => this.loadBoard());
    },

    async loadBoard() {
        try {
            this.board.data = await this.orm.call("hr.leave", "get_calendar_today", [], {
                context: { employee_id: this.props.model.employeeId },
            });
        } catch {
            this.board.data = null;     // the calendar itself must still open
        }
    },

    get offShown() {
        const off = (this.board.data && this.board.data.off) || [];
        return this.board.allOff ? off : off.slice(0, OFF_SHOWN);
    },

    get offHidden() {
        const data = this.board.data;
        return data ? Math.max(0, data.off_count - this.offShown.length) : 0;
    },

    shortDate(iso) {
        return luxon.DateTime.fromISO(iso).toFormat("d LLL");
    },

    dayChip(iso) {
        const date = luxon.DateTime.fromISO(iso);
        return { day: date.toFormat("d"), month: date.toFormat("LLL"), weekday: date.toFormat("ccc") };
    },

    untilText(person) {
        const today = this.board.data.today;
        return person.until === today ? _t("today only") : _t("till %s", this.shortDate(person.until));
    },

    inDaysText(holiday) {
        if (holiday.in_days === 0) {
            return _t("today");
        }
        if (holiday.in_days === 1) {
            return _t("tomorrow");
        }
        return _t("in %s days", holiday.in_days);
    },

    /** The calendar goes to the holiday's month. */
    showHoliday(holiday) {
        this.props.model.load({ date: luxon.DateTime.fromISO(holiday.date), scale: "month" });
    },

    openPending() {
        this.action.doAction("hr_holidays.hr_leave_action_action_approve_department");
    },
});
