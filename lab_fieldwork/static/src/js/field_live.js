/** @odoo-module **/

import { onMounted, onWillUnmount } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { LiveMap } from "@lab_fieldwork/js/live_map";

/**
 * Field Live (2026-10-20): the managers' and the CEO's one screen.
 *
 * The map, the trails, the doors, the halts, the replay and the follow mode are
 * the Live Map's, unchanged - this component extends it. What it adds is what the
 * three desks it replaced never had in one place: the team's numbers across the
 * top, every executive as a card with their day's facts, the alerts worth a
 * manager's minute, the phones (who is on ADL Pro, who has gone quiet), the
 * feed of what is happening, and - for the person in focus - the day as a story.
 *
 * Beside the map, three reports on the same payload (2026-10-21): the day as a
 * timeline of everyone (on duty, at a clinic, stopped, not recorded, over the
 * limit, on one clock), a scoreboard by person and by route, and the trends -
 * fourteen days of visits, cases, money and km, and the month so far.
 *
 * And it is pushed. The server announces every batch of positions on the bus to
 * the manager group; a marker here moves within a second of the phone, and the
 * poll (every minute, down from every twenty seconds) only fetches what the push
 * does not carry.
 */

// After a push the full payload (statuses, alerts, facts) is re-read once, a
// little later - never more than once per this interval however many phones post.
const RELOAD_AFTER_PUSH_MS = 15000;
const MOVING_KMH = 4;
const STATUS_RANK = { moving: 0, at_clinic: 1, stopped: 2, offline: 3, off: 4 };
const STATUS_WORDS = {
    moving: _t("on the road"), at_clinic: _t("at a clinic"), stopped: _t("stopped"),
    offline: _t("no signal"), off: _t("off"),
};
const EVENT_ICONS = {
    start: "fa-play-circle", end: "fa-stop-circle", visit_in: "fa-sign-in",
    visit_out: "fa-sign-out", halt: "fa-pause-circle", speed: "fa-tachometer",
    gap: "fa-eye-slash", cash: "fa-money", sheet: "fa-file-text-o",
    location_off: "fa-ban", location_on: "fa-map-marker", permission_off: "fa-lock",
    recorder_restarted: "fa-refresh",
    gps_saver_on: "fa-battery-quarter", gps_saver_off: "fa-battery-full", gps_silent: "fa-crosshairs",
    // ADL Pro 1.0.18: the connection, said when the phone is back online (2026-11-23)
    internet_lost: "fa-chain-broken", internet_back: "fa-link",
    mobile_data_off: "fa-signal", mobile_data_on: "fa-signal",
    airplane_on: "fa-plane", airplane_off: "fa-plane", late: "fa-clock-o",
};
const LEVEL_ICONS = { danger: "fa-exclamation-circle", warning: "fa-exclamation-triangle", info: "fa-info-circle" };
const MOBILE = "(max-width: 767.98px)";
// The timeline's clock: the working day, stretched to whatever was recorded.
const AXIS_START = 7;
const AXIS_END = 20;
const FEED_MAX = 60;
const SORT_KEYS = {
    name: (ex) => String(ex.name).toLowerCase(),
    route: (ex) => String(ex.route || "").toLowerCase(),
    visits: (ex) => ex.visits_done,
    cases: (ex) => (ex.facts || {}).cases || 0,
    collected: (ex) => (ex.facts || {}).collected || 0,
    cash: (ex) => (ex.facts || {}).cash_with || 0,
    km: (ex) => ex.km,
    claimed: (ex) => (ex.trip && ex.trip.claimed_km) || 0,
    clinic: (ex) => (ex.split || {}).clinic || 0,
    halts: (ex) => ex.halt_minutes,
    speed: (ex) => ex.overspeed,
};

function pad(n) {
    return String(n).padStart(2, "0");
}

function isoDate(date) {
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export class FieldLive extends LiveMap {
    static template = "lab_fieldwork.FieldLive";

    setup() {
        super.setup();
        this.busService = useService("bus_service");
        // The Live Map's state, plus this screen's own.
        Object.assign(this.state, {
            view: "map",             // "map" | "timeline" | "scoreboard" | "trends"
            rail: "people",          // "people" | "alerts" | "phones" | "feed"
            query: "",
            storyOpen: true,         // the day story beside the map, when somebody is in focus
            pushes: 0,               // positions that arrived by push this session
            sortKey: "visits",
            sortDir: -1,
        });
        this.reloadTimer = null;
        this.unsubscribe = null;
        onMounted(() => {
            this.unsubscribe = this.busService.subscribe(
                "lab_fieldwork.live", (payload) => this.onLive(payload));
            // The web client sizes the action a beat after mounting: frame the
            // territory once the canvas has its real size.
            setTimeout(() => {
                if (this.map) {
                    this.map.invalidateSize({ animate: false });
                    if (!this.fitted) {
                        this.fitAll();
                    }
                }
            }, 400);
        });
        onWillUnmount(() => {
            if (this.unsubscribe) {
                this.unsubscribe();
            }
            clearTimeout(this.reloadTimer);
        });
    }

    // --------------------------------------------------------------- loading
    async load(quiet = false) {
        if (!quiet) {
            this.state.loading = true;
        }
        try {
            const data = await this.orm.call("lab.field.live", "get_board", [], {
                day: this.state.day || null,
                user_ids: null,
            });
            // What the last load drew is kept only for the same day (2026-11-23: a
            // person in focus carried the day before's trail - empty after a day off -
            // onto the next day picked, which then showed its stops but no line).
            const held = this.state.data;
            const before = (held && held.day === data.day && held.executives) || [];
            this.state.data = data;
            this.state.day = data.day;
            this.state.isToday = Boolean(data.is_today);
            this.keepFullTrail(before);
            this.keepRoads(before);
            this.state.lost = false;
            this.loadedAt = Date.now();
            this.state.range = this.rangeOf(data);
            if (!data.is_today && !quiet && this.state.show === "duty" && !this.touchedShow) {
                this.state.show = "all";
            }
            this.state.updatedAt = new Date().toLocaleTimeString(
                [], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        } catch (error) {
            // Keep the last drawing: a manager would rather see where everybody
            // was a minute ago than a blank screen with an Oops dialog.
            this.state.lost = true;
            if (!this.state.data) {
                this.state.data = {
                    day: this.state.day, is_today: true, now_epoch: Math.floor(Date.now() / 1000),
                    tiles: "", attribution: "", config: {}, executives: [], clinics: [],
                    kpis: null, alerts: [], phones: [], leaders: [], routes: [], month: [],
                    trend: null, currency: "",
                };
            }
            console.warn("field live: reload failed", error?.message || error);
        } finally {
            this.state.loading = false;
        }
        this.loadRoads();
    }

    // --------------------------------------------------------------- the push
    /**
     * A phone just posted: move its marker now, extend its trail, and re-read
     * the whole board a little later for everything a position alone cannot say.
     */
    onLive(payload) {
        const data = this.state.data;
        if (!data || !this.state.isToday || !payload || !payload.user_id) {
            return;
        }
        const ex = (data.executives || []).find((e) => e.user_id === payload.user_id);
        if (!ex) {
            // Somebody the last load did not know (a day just started): fetch.
            this.scheduleReload();
            return;
        }
        const speed = Number(payload.speed_kmh) || 0;
        const accuracy = Number(payload.accuracy_m) || 0;
        const roadLeg = ex.road_legs && ex.road_legs.length ? ex.road_legs[ex.road_legs.length - 1] : null;
        // A fix the phone puts at 100 m or worse (a cell tower's position) moves
        // the marker but never extends the trail - the rule the server draws by.
        const limit = Number(this.config.trail_accuracy_m) || 0;
        if (!limit || !accuracy || accuracy < limit) {
            const point = [payload.lat, payload.lon, payload.epoch, speed];
            const legs = ex.legs || (ex.legs = []);
            const lastLeg = legs[legs.length - 1];
            if (lastLeg && lastLeg.length && payload.epoch - lastLeg[lastLeg.length - 1][2] <= 900) {
                lastLeg.push(point);
            } else {
                legs.push([point]);
            }
            // ...and the road trail grows by a straight stub until the next look
            if (roadLeg && roadLeg.length && payload.epoch - roadLeg[roadLeg.length - 1][2] <= 900) {
                roadLeg.push([payload.lat, payload.lon, payload.epoch, speed, "still"]);
            }
        }
        ex.last = {
            lat: payload.lat, lon: payload.lon, epoch: payload.epoch, age_s: 0,
            speed_kmh: speed, accuracy_m: accuracy || (ex.last ? ex.last.accuracy_m : 0),
            battery: payload.battery ?? (ex.last ? ex.last.battery : null),
            source: payload.source || "browser",
        };
        if (["moving", "stopped", "offline"].includes(ex.status)) {
            ex.status = speed >= MOVING_KMH ? "moving" : "stopped";
            ex.status_label = STATUS_WORDS[ex.status];
        }
        if (ex.phone_app) {
            ex.phone_app.last_age_s = 0;
            ex.phone_app.silent = false;
            if (payload.battery !== null && payload.battery !== undefined) {
                ex.phone_app.battery = payload.battery;
            }
            if (payload.source) {
                ex.phone_app.source = payload.source;
                // has the app and this position came from a browser: said at once,
                // the board's own reading follows on the reload
                ex.phone_app.in_browser = Boolean(ex.phone_app.on_app) && payload.source === "browser";
            }
        }
        this.state.pushes++;
        // Only this one marker and trail move now; the full redraw waits for the reload.
        if (this.map && this.state.replayAt === null && this.executives.includes(ex)) {
            this.drawExecutive(ex, null);
            this.followFocus();
        }
        this.scheduleReload();
    }

    /** One reload per interval, however many pushes arrive meanwhile. */
    scheduleReload() {
        if (this.reloadTimer) {
            return;
        }
        this.reloadTimer = setTimeout(() => {
            this.reloadTimer = null;
            this.tick();
        }, RELOAD_AFTER_PUSH_MS);
    }

    /**
     * The overview carries a light trail per person; the person in focus gets the
     * full one, fetched once and kept until the next reload.
     */
    /**
     * The person in focus keeps their full trail across reloads. The board carries
     * 300 points a person for the overview; a reload replaced the focused person's
     * full trail with that thinned one until they were focused again. (2026-10-23)
     */
    keepFullTrail(before) {
        if (!this.state.focusId) {
            return;
        }
        const prev = before.find((e) => e.user_id === this.state.focusId && e.full_trail);
        const cur = ((this.state.data && this.state.data.executives) || [])
            .find((e) => e.user_id === this.state.focusId);
        if (!cur) {
            return;
        }
        if (!prev) {
            // another day, or nothing full held yet: the person in focus gets their
            // own full trail for the day now shown
            this.loadTrail(cur);
            return;
        }
        Object.assign(cur, {
            legs: prev.legs, gaps: prev.gaps, overspeed_points: prev.overspeed_points,
            road_legs: prev.road_legs, full_trail: true,
        });
        if (this.state.isToday) {
            // ...and today's grows: fetch it again, with the fixes since
            cur.full_trail = false;
            this.loadTrail(cur);
        }
    }

    async loadTrail(ex) {
        if (!ex || ex.full_trail || this.state.view === "trends") {
            return;
        }
        try {
            const data = await this.orm.call("lab.location.ping", "get_live_map", [], {
                day: this.state.day || null,
                user_ids: [ex.user_id],
            });
            const full = (data.executives || []).find((e) => e.user_id === ex.user_id);
            const current = ((this.state.data && this.state.data.executives) || [])
                .find((e) => e.user_id === ex.user_id);
            if (full && current) {
                Object.assign(current, {
                    legs: full.legs, gaps: full.gaps, overspeed_points: full.overspeed_points,
                    full_trail: true,
                });
                this.redraw();
                this.loadRoad(current);
            }
        } catch (error) {
            console.warn("field live: full trail not loaded", error?.message || error);
        }
    }

    /**
     * The same trail along the roads (2026-10-23): asked after the plain one is up,
     * since the first look at a long day takes the routing service a few seconds;
     * a day not finished in one answer is asked again until it is.
     */
    async loadRoad(ex, attempt = 0) {
        if (!ex || this.state.view === "trends") {
            return;
        }
        try {
            const road = await this.orm.call("lab.location.ping", "get_road_trail", [], {
                user_id: ex.user_id,
                day: this.state.day || null,
            });
            const current = ((this.state.data && this.state.data.executives) || [])
                .find((e) => e.user_id === ex.user_id);
            if (!current || !road || !road.legs) {
                return;
            }
            current.road_legs = road.legs.length ? road.legs : null;
            current.road_through = road.through || null;
            current.road_count = road.vertices || 0;
            current.road_complete = Boolean(road.complete);
            this.redraw();
            if (!road.complete && road.state === "ok" && attempt < 12) {
                setTimeout(() => this.loadRoad(current, attempt + 1), 400);
            }
        } catch (error) {
            console.warn("field live: roads not loaded", error?.message || error);
        }
    }

    // --------------------------------------------------------------- what is shown
    /** The Live Map's filter plus the search box; the people with alerts first. */
    get executives() {
        const all = (this.state.data && this.state.data.executives) || [];
        const focus = this.state.focusId;
        const needle = this.state.query.trim().toLowerCase();
        const rows = all.filter((ex) => {
            if (!(this.state.show === "all" || ex.on_duty || ex.user_id === focus)) {
                return false;
            }
            if (!needle) {
                return true;
            }
            return String(ex.name).toLowerCase().includes(needle)
                || String(ex.route || "").toLowerCase().includes(needle);
        });
        return [...rows].sort(
            (a, b) => this.alertRank(a) - this.alertRank(b)
                || (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9)
                || String(a.name).localeCompare(String(b.name)));
    }

    alertRank(ex) {
        const levels = (ex.alerts || []).map((a) => a.level);
        if (levels.includes("danger")) {
            return 0;
        }
        if (levels.includes("warning")) {
            return 1;
        }
        return 2;
    }

    get kpis() {
        return (this.state.data && this.state.data.kpis) || null;
    }

    get alerts() {
        return (this.state.data && this.state.data.alerts) || [];
    }

    get phones() {
        return (this.state.data && this.state.data.phones) || [];
    }

    get leaders() {
        return (this.state.data && this.state.data.leaders) || [];
    }

    get routes() {
        return (this.state.data && this.state.data.routes) || [];
    }

    get month() {
        return (this.state.data && this.state.data.month) || [];
    }

    get trend() {
        return (this.state.data && this.state.data.trend) || null;
    }

    get currency() {
        return (this.state.data && this.state.data.currency) || "";
    }

    get story() {
        const ex = this.focused;
        return ex ? ex.story || [] : [];
    }

    get showStory() {
        return Boolean(this.focused) && this.state.storyOpen;
    }

    get pulseMax() {
        const kpis = this.kpis;
        return kpis ? Math.max(1, ...kpis.pulse.map((p) => p.count)) : 1;
    }

    get dangerCount() {
        return this.alerts.filter((a) => a.level === "danger").length;
    }

    get silentPhones() {
        return this.phones.filter((p) => p.silent).length;
    }

    get onAppPhones() {
        return this.phones.filter((p) => p.on_app).length;
    }

    get browserPhones() {
        return this.phones.filter((p) => p.in_browser && p.on_duty).length;
    }

    /** The app's chip: green on the app, amber where the app is there and a browser records. */
    appClass(phone) {
        return {
            o_fw_fl_app_on: Boolean(phone.on_app) && !phone.in_browser,
            o_fw_fl_app_warn: Boolean(phone.in_browser),
        };
    }

    /** Everyone's events in one stream, newest first: what is happening. */
    get feed() {
        const all = (this.state.data && this.state.data.executives) || [];
        const items = [];
        for (const ex of all) {
            for (const event of ex.story || []) {
                if (event.epoch && event.kind !== "sheet") {
                    items.push({ ...event, user_id: ex.user_id, name: ex.name, colour: ex.colour });
                }
            }
        }
        items.sort((a, b) => b.epoch - a.epoch);
        return items.slice(0, FEED_MAX);
    }

    // --------------------------------------------------------------- the timeline
    get dayStart() {
        return (this.state.data && this.state.data.day_start_epoch) || 0;
    }

    /** The clock across the top: the working day, stretched to what was recorded.
        Computed once per render - every band asks for it twice. */
    get axis() {
        const key = [this.state.data, this.state.show, this.state.query, this.state.focusId];
        if (this.axisCache && key.every((part, i) => part === this.axisCache.key[i])) {
            return this.axisCache.axis;
        }
        const axis = this.computeAxis();
        this.axisCache = { key, axis };
        return axis;
    }

    computeAxis() {
        let start = AXIS_START;
        let end = AXIS_END;
        for (const ex of this.executives) {
            for (const band of ex.bands || []) {
                start = Math.min(start, Math.floor(this.hourOf(band.from_epoch)));
                end = Math.max(end, Math.ceil(this.hourOf(band.to_epoch)));
            }
        }
        start = Math.max(0, start);
        end = Math.min(24, Math.max(end, start + 1));
        const hours = [];
        for (let h = start; h <= end; h++) {
            hours.push(h);
        }
        return { start, end, hours };
    }

    hourOf(epoch) {
        return (epoch - this.dayStart) / 3600;
    }

    pctOf(epoch) {
        const axis = this.axis;
        const hour = Math.min(axis.end, Math.max(axis.start, this.hourOf(epoch)));
        return ((hour - axis.start) / (axis.end - axis.start)) * 100;
    }

    bandStyle(band) {
        const left = this.pctOf(band.from_epoch);
        const right = this.pctOf(band.to_epoch);
        const width = Math.max(right - left, band.kind === "speed" ? 0.3 : 0.6);
        return `left: ${left.toFixed(2)}%; width: ${width.toFixed(2)}%;`;
    }

    bandTitle(band) {
        const span = `${this.clock(band.from_epoch)} – ${band.open ? _t("now") : this.clock(band.to_epoch)}`;
        return `${band.label} · ${span}`;
    }

    openBand(band) {
        if (band.visit_id) {
            this.openRecord("lab.visit", band.visit_id);
        } else if (band.halt_id) {
            this.openRecord("lab.location.halt", band.halt_id);
        }
    }

    get nowPct() {
        if (!this.state.isToday) {
            return null;
        }
        const hour = this.hourOf(this.nowEpoch());
        const axis = this.axis;
        if (hour < axis.start || hour > axis.end) {
            return null;
        }
        return ((hour - axis.start) / (axis.end - axis.start)) * 100;
    }

    hourLabel(hour) {
        return `${pad(hour)}`;
    }

    // --------------------------------------------------------------- the scoreboard
    get scoreRows() {
        const key = SORT_KEYS[this.state.sortKey] || SORT_KEYS.visits;
        const dir = this.state.sortDir;
        return [...this.executives].sort((a, b) => {
            const va = key(a);
            const vb = key(b);
            if (va === vb) {
                return String(a.name).localeCompare(String(b.name));
            }
            return (va > vb ? 1 : -1) * dir;
        });
    }

    setSort(key) {
        if (this.state.sortKey === key) {
            this.state.sortDir = -this.state.sortDir;
        } else {
            this.state.sortKey = key;
            this.state.sortDir = key === "name" || key === "route" ? 1 : -1;
        }
    }

    sortIcon(key) {
        if (this.state.sortKey !== key) {
            return "fa-sort";
        }
        return this.state.sortDir > 0 ? "fa-sort-asc" : "fa-sort-desc";
    }

    get scoreTotals() {
        const rows = this.scoreRows;
        const sum = (fn) => rows.reduce((acc, ex) => acc + (Number(fn(ex)) || 0), 0);
        return {
            people: rows.length,
            visits: sum((ex) => ex.visits_done),
            planned: sum((ex) => ex.visits_planned),
            cases: sum(SORT_KEYS.cases),
            collected: sum(SORT_KEYS.collected),
            cash: sum(SORT_KEYS.cash),
            km: sum((ex) => ex.km),
            claimed: sum(SORT_KEYS.claimed),
            clinic: sum(SORT_KEYS.clinic),
            halts: sum((ex) => ex.halt_minutes),
            speed: sum((ex) => ex.overspeed),
        };
    }

    // --------------------------------------------------------------- the trends
    trendMax(metric) {
        const trend = this.trend;
        if (!trend) {
            return 1;
        }
        return Math.max(1, ...trend.days.map((d) => Number(d[metric]) || 0));
    }

    trendHeight(day, metric) {
        return Math.max(2, Math.round(((Number(day[metric]) || 0) / this.trendMax(metric)) * 100));
    }

    trendTotal(metric) {
        const trend = this.trend;
        return trend ? trend.days.reduce((acc, d) => acc + (Number(d[metric]) || 0), 0) : 0;
    }

    dayNum(iso) {
        return String(Number(String(iso).split("-")[2]) || "");
    }

    dayLabel(iso) {
        const [y, m, d] = String(iso).split("-").map(Number);
        const date = new Date(y, m - 1, d);
        return date.toLocaleDateString([], { weekday: "short" }).slice(0, 2) + " " + d;
    }

    dotClass(cell) {
        if (!cell) {
            return "o_fw_fl_dot_none";
        }
        if (cell.state === "live") {
            return "o_fw_fl_dot_live";
        }
        if (cell.clean) {
            return "o_fw_fl_dot_clean";
        }
        return "o_fw_fl_dot_flag";
    }

    dotTitle(cell, iso) {
        if (!cell) {
            return `${iso}: ${_t("no day sheet")}`;
        }
        const state = cell.state === "live" ? _t("running now") : cell.clean ? _t("clean day") : _t("with issues");
        return `${iso}: ${cell.visits} ${_t("visits")} · ${state}`;
    }

    // --------------------------------------------------------------- the split
    /** The duty minutes as shares: at clinics, on the road, stopped. */
    splitParts(ex) {
        const split = ex.split || {};
        const total = Math.max(1, split.duty || 0);
        const parts = [
            ["clinic", _t("at clinics")], ["road", _t("on the road")],
            ["stopped", _t("stopped")],
        ];
        return parts.map(([key, label]) => ({
            key, label, minutes: split[key] || 0,
            pct: Math.round(((split[key] || 0) / total) * 100),
        })).filter((p) => p.minutes > 0);
    }

    hoursWord(minutes) {
        const m = Math.max(0, Math.round(minutes || 0));
        if (m < 60) {
            return `${m} min`;
        }
        return `${Math.floor(m / 60)}h ${pad(m % 60)}`;
    }

    // --------------------------------------------------------------- actions
    setView(name) {
        this.state.view = name;
        if (name === "map") {
            setTimeout(() => this.map && this.map.invalidateSize(), 50);
        }
    }

    setRail(name) {
        this.state.rail = name;
        if (window.matchMedia(MOBILE).matches) {
            this.state.panelOpen = true;
        }
    }

    clearQuery() {
        this.state.query = "";
        this.redraw();
    }

    onQuery(ev) {
        this.state.query = ev.target.value;
        this.fitted = false;
        this.redraw();
    }

    shiftDay(days) {
        const [y, m, d] = String(this.state.day).split("-").map(Number);
        const date = new Date(y, m - 1, d + days);
        const today = new Date();
        if (date > today) {
            return;
        }
        this.pickDate(isoDate(date));
    }

    get dayWord() {
        const [y, m, d] = String(this.state.day || "").split("-").map(Number);
        if (!y) {
            return "";
        }
        return new Date(y, m - 1, d).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
    }

    focus(ex, fit = true) {
        super.focus(ex, fit);
        if (this.state.focusId === ex.user_id) {
            this.state.storyOpen = true;
            setTimeout(() => this.map && this.map.invalidateSize(), 250);
            this.loadTrail(ex);
        }
    }

    clearFocus() {
        super.clearFocus();
        setTimeout(() => this.map && this.map.invalidateSize(), 250);
    }

    toggleStory() {
        this.state.storyOpen = !this.state.storyOpen;
        setTimeout(() => this.map && this.map.invalidateSize(), 250);
    }

    focusUser(userId) {
        const ex = ((this.state.data && this.state.data.executives) || [])
            .find((e) => e.user_id === userId);
        if (!ex) {
            return;
        }
        if (this.state.focusId !== ex.user_id) {
            this.focus(ex, true);
        } else {
            this.state.storyOpen = true;
        }
    }

    /** An alert about a person focuses them; one about records opens the records. */
    openAlert(alert) {
        if (alert.user_id) {
            this.focusUser(alert.user_id);
            return;
        }
        if (alert.model && alert.ids && alert.ids.length) {
            this.action.doAction({
                type: "ir.actions.act_window",
                res_model: alert.model,
                views: [[false, "list"], [false, "form"]],
                domain: [["id", "in", alert.ids]],
                name: alert.title,
            });
        }
    }

    openRecord(model, id) {
        if (!id) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window", res_model: model, res_id: id,
            views: [[false, "form"]], target: "current",
        });
    }

    openEvent(event) {
        if (event.visit_id) {
            this.openRecord("lab.visit", event.visit_id);
        } else if (event.sheet_id) {
            this.openRecord("lab.daily.update", event.sheet_id);
        } else if (event.halt_id) {
            this.openRecord("lab.location.halt", event.halt_id);
        }
    }

    openVisits(ex) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "lab.visit",
            views: [[false, "list"], [false, "form"]],
            domain: [["user_id", "=", ex.user_id], ["date", "=", this.state.day]],
            name: _t("%(name)s — visits", { name: ex.name }),
        });
    }

    // --------------------------------------------------------------- words and numbers
    money(value) {
        const amount = Number(value || 0);
        return `${this.currency}${amount.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
    }

    statusWord(ex) {
        return ex.status_label || STATUS_WORDS[ex.status] || ex.status;
    }

    /** "12 of 95 clinics on the route called at: WAYANAD" - the round, said in full.
     * A clinic visited twice counts once (2026-12-20). */
    routeClinicsTitle(ex) {
        const routes = ex.route ? `: ${ex.route}` : "";
        const off = ex.clinics_off_route
            ? ` · ${ex.clinics_off_route} more off the route` : "";
        if (!ex.route_clinics) {
            return `On no route today${off}`;
        }
        return `${ex.clinics_visited || 0} of ${ex.route_clinics} clinic${ex.route_clinics === 1 ? "" : "s"} `
            + `on the route called at${routes} (a clinic visited twice counts once)${off}`;
    }

    /** "since 09:40" for a state that started, or the last fix's age. */
    sinceLabel(ex) {
        if (ex.status === "at_clinic" && ex.at_clinic) {
            return _t("since %s", this.clock(ex.at_clinic.since_epoch));
        }
        if (ex.status === "off") {
            return ex.on_duty ? "" : _t("not on duty");
        }
        return this.lastSeen(ex);
    }

    batteryClass(level) {
        if (level === null || level === undefined) {
            return "";
        }
        return level < 15 ? "o_fw_fl_bat_low" : level < 40 ? "o_fw_fl_bat_mid" : "o_fw_fl_bat_ok";
    }

    batteryIcon(level) {
        if (level === null || level === undefined) {
            return "fa-battery-empty";
        }
        if (level >= 85) {
            return "fa-battery-full";
        }
        if (level >= 60) {
            return "fa-battery-three-quarters";
        }
        if (level >= 35) {
            return "fa-battery-half";
        }
        if (level >= 15) {
            return "fa-battery-quarter";
        }
        return "fa-battery-empty";
    }

    /**
     * The phone's connection as it said at its last report (ADL Pro 1.0.18; client,
     * 2026-11-23: "show the info if the user's location is off or mobile data is not
     * ON or wifi is not connected"). `problems` keeps only what needs a word.
     */
    netChips(phone, problems = false) {
        const net = phone && phone.net;
        if (!net) {
            return [];
        }
        const chips = [];
        if (net.airplane) {
            chips.push({ key: "airplane", level: "danger", icon: "fa-plane", label: _t("Airplane mode") });
        }
        if (net.location === false) {
            chips.push({ key: "location", level: "danger", icon: "fa-map-marker", label: _t("Location OFF") });
        }
        if (net.online === false || net.network === "none") {
            chips.push({ key: "online", level: "danger", icon: "fa-chain-broken", label: _t("No internet") });
        }
        // On Wi-Fi with internet, mobile data off is nothing to chase: the chip says
        // "Wi-Fi connected" in green instead. (client, 2026-12-16)
        const onWifi = !!net.wifi && net.online !== false && net.network !== "none";
        if (net.mobile_data === false && !onWifi) {
            chips.push({ key: "data", level: "warning", icon: "fa-signal", label: _t("Mobile data OFF") });
        } else if (net.mobile_data === true) {
            chips.push({ key: "data", level: "ok", icon: "fa-signal", label: _t("Mobile data on") });
        }
        if (onWifi) {
            chips.push({ key: "wifi", level: "ok", icon: "fa-wifi", label: _t("Wi-Fi connected"), strong: true });
        } else if (net.wifi) {
            chips.push({ key: "wifi", level: "muted", icon: "fa-wifi", label: _t("Wi-Fi, no internet") });
        } else {
            chips.push({ key: "wifi", level: "muted", icon: "fa-wifi",
                         label: net.wifi_on === false ? _t("Wi-Fi off") : _t("Wi-Fi not connected") });
        }
        return problems ? chips.filter((c) => c.level === "danger" || c.level === "warning") : chips;
    }

    netTitle(phone) {
        const net = phone && phone.net;
        if (!net) {
            return "";
        }
        return _t("As the phone said at its last report, %s ago", this.ageLabel(net.age_s));
    }

    phoneWord(phone) {
        if (phone.in_browser) {
            // ADL Pro is on the phone, and the day is running in a browser
            return _t("browser, not ADL Pro");
        }
        if (phone.on_app) {
            return phone.app_version ? _t("ADL Pro %s", phone.app_version) : _t("ADL Pro");
        }
        if (phone.traccar) {
            return _t("Traccar");
        }
        return _t("browser");
    }

    ageLabel(seconds) {
        if (seconds === null || seconds === undefined) {
            return this.state.isToday ? _t("not today") : "";
        }
        const minutes = Math.round(seconds / 60);
        if (minutes < 1) {
            return _t("just now");
        }
        if (minutes < 60) {
            return _t("%s min", minutes);
        }
        return _t("%(h)sh %(m)sm", { h: Math.floor(minutes / 60), m: minutes % 60 });
    }

    eventIcon(kind) {
        return EVENT_ICONS[kind] || "fa-circle";
    }

    eventClass(event) {
        const classes = [`o_fw_fl_ev_${event.kind}`];
        if (event.open) {
            classes.push("o_fw_fl_ev_open");
        }
        if (event.visit_id || event.sheet_id || event.halt_id) {
            classes.push("o_fw_fl_ev_link");
        }
        return classes.join(" ");
    }

    eventIconClass(event) {
        const classes = [this.eventIcon(event.kind)];
        if (event.state) {
            classes.push(`o_fw_fl_door_${event.state}`);
        }
        return classes.join(" ");
    }

    levelIcon(level) {
        return LEVEL_ICONS[level] || "fa-circle";
    }

    pct(part, whole) {
        return whole ? Math.min(100, Math.round((part / whole) * 100)) : 0;
    }

    pulseHeight(count) {
        return Math.max(8, Math.round((count / this.pulseMax) * 100));
    }
}

registry.category("actions").add("lab_field_live", FieldLive);
