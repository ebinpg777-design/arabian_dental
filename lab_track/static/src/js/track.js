/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, proxy, signal, usePlugin, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

const RECENT_KEY = "lab_track.recent";
const RECENT_MAX = 6;
// The dental formula the way a lab slip draws it: the patient's right on the left.
const QUADRANTS = [
    { key: "ur", label: _t("Upper right"), teeth: ["18", "17", "16", "15", "14", "13", "12", "11"] },
    { key: "ul", label: _t("Upper left"), teeth: ["21", "22", "23", "24", "25", "26", "27", "28"] },
    { key: "lr", label: _t("Lower right"), teeth: ["48", "47", "46", "45", "44", "43", "42", "41"] },
    { key: "ll", label: _t("Lower left"), teeth: ["31", "32", "33", "34", "35", "36", "37", "38"] },
];
const TEETH_GROUPS = [
    { key: "uf", label: _t("Upper front"), teeth: ["13", "12", "11", "21", "22", "23"] },
    { key: "lf", label: _t("Lower front"), teeth: ["43", "42", "41", "31", "32", "33"] },
    { key: "ub", label: _t("Upper back"), teeth: ["18", "17", "16", "15", "14", "24", "25", "26", "27", "28"] },
    { key: "lb", label: _t("Lower back"), teeth: ["48", "47", "46", "45", "44", "34", "35", "36", "37", "38"] },
];
const TOOTH = /^[1-8][1-8]$/;
const NO_FILTERS = () => ({
    scope: "all", teeth: [], teethMode: "any", jaw: "", stages: [], flags: [], due: "",
    period: "", dateFrom: "", dateTo: "", bench: 0, technician: 0, route: 0, category: 0,
    clinic: 0, clinicName: "", sort: "new",
});

/**
 * Track Order - find the case, then see everything about it.
 *
 * The whole design constraint is that this is used while somebody is waiting on the
 * phone. So: the search box holds focus, Enter is enough, every section of a case is
 * already expanded, and one call fills the page. What changed on 2026-12-22 is the
 * way IN: a case is as often asked for by its teeth, its bench or its due date as by
 * its number, so the box now has filters, a tooth chart and rows under it.
 */
export class LabTrack extends Component {
    static template = "lab_track.Track";
    props = useProps();
    // The Station Board's tracker: every name is plain text, nothing opens a record.
    static readonly = false;

    setup() {
        this.orm = useService("orm");
        this.action = usePlugin(ActionPlugin);
        this.notification = usePlugin(NotificationPlugin);
        this.input = signal.ref();
        this.state = proxy({
            ref: "",
            // The case on screen, and the list it was opened from.
            data: null,
            results: null,
            searched: false,
            loading: false,
            loadingMore: false,
            refreshing: false,
            // What narrows the list, and which panel under the box is open.
            f: NO_FILTERS(),
            panel: "",
            options: null,
            // The counts on the quick tiles, and the cases last opened on this device.
            overview: null,
            recent: this.readRecent(),
            // The floor as it stands: what each station holds right now.
            floor: null,
            floorBusy: false,
            openStation: null,
            stationJobs: {},
            stationBusy: null,
        });
        this.quadrants = QUADRANTS;
        this.teethGroups = TEETH_GROUPS;
        onWillStart(async () => {
            if (this.readonly) {
                // Opened from a bench with a number already typed: track it at once.
                const ref = (this.props.ref || "").trim();
                if (ref) {
                    this.state.ref = ref;
                    await this.search(ref);
                }
            } else {
                this.state.floor = await this.orm.call("lab.track", "floor_now", []);
            }
            // The tiles are a help, not the page: never wait for them.
            this.loadOverview();
        });
        onMounted(() => {
            this._onKey = (ev) => this.onGlobalKey(ev);
            document.addEventListener("keydown", this._onKey);
        });
        onWillUnmount(() => {
            document.removeEventListener("keydown", this._onKey);
            clearTimeout(this._liveTimer);
        });
    }

    get readonly() {
        return this.constructor.readonly;
    }

    /** A client action has no breadcrumb bar: on a bench tablet this is the way back. */
    get canGoBack() {
        return (this.env.config?.breadcrumbs?.length || 0) > 1;
    }

    goBack() {
        this.action.restore();
    }

    /** The same questions, asked through the floor's own door when read-only. */
    callTrack(method, args) {
        return this.orm.call(
            "lab.track", this.readonly ? `floor_${method}` : method, args);
    }

    // ------------------------------------------------------------------ what is asked
    /** The filters as the server reads them. */
    get criteria() {
        const f = this.state.f;
        return {
            text: this.state.ref.trim(), scope: f.scope,
            teeth: [...f.teeth], teeth_mode: f.teethMode, jaw: f.jaw,
            stages: [...f.stages], flags: [...f.flags], due: f.due,
            period: f.period, date_from: f.dateFrom || false, date_to: f.dateTo || false,
            bench: f.bench, technician: f.technician, route: f.route, category: f.category,
            clinic: f.clinic, sort: f.sort,
        };
    }

    /** How many filters are set, the teeth apart: the badge on the Filters button. */
    get filterCount() {
        const f = this.state.f;
        return f.stages.length + f.flags.length + (f.due ? 1 : 0) + (f.period ? 1 : 0)
            + (f.bench ? 1 : 0) + (f.technician ? 1 : 0) + (f.route ? 1 : 0)
            + (f.category ? 1 : 0) + (f.clinic ? 1 : 0) + (f.scope !== "all" ? 1 : 0);
    }

    get teethCount() {
        return this.state.f.teeth.length + (this.state.f.jaw ? 1 : 0);
    }

    /** Is there anything to search on? Two letters, or any filter at all. */
    get active() {
        return this.state.ref.trim().length >= 2 || this.filterCount > 0 || this.teethCount > 0;
    }

    /** The landing page: nothing asked, no case open. */
    get landing() {
        return !this.state.data && !this.active;
    }

    /**
     * Run the search the box and the filters describe.
     *
     * Every keystroke and every chip lands here, so an answer is thrown away when a
     * newer question has gone out since: the list must never jump back to what was
     * asked two letters ago.
     */
    async runFind(more = false) {
        clearTimeout(this._liveTimer);
        if (!this.active) {
            this.state.results = null;
            this.state.searched = false;
            return;
        }
        this._findToken = (this._findToken || 0) + 1;
        const token = this._findToken;
        const offset = more && this.state.results ? this.state.results.rows.length : 0;
        this.state[more ? "loadingMore" : "loading"] = true;
        try {
            const answer = await this.callTrack("find", [this.criteria, offset]);
            if (token !== this._findToken) {
                return;
            }
            if (more && this.state.results) {
                answer.rows = this.state.results.rows.concat(answer.rows);
            }
            this.state.results = answer;
            this.state.searched = true;
        } finally {
            if (token === this._findToken) {
                this.state.loading = false;
                this.state.loadingMore = false;
            }
        }
    }

    /** A filter changed: back to the list, and ask again. */
    refind() {
        this.state.data = null;
        return this.runFind();
    }

    /**
     * Enter, or the Track button: a number somebody is reading out opens its case at
     * once - order, delivery note, invoice, consignment or job. Anything else is a
     * search, and shows the list.
     */
    async search(ref) {
        const term = (ref ?? this.state.ref).trim();
        clearTimeout(this._liveTimer);
        if (!term) {
            return this.refind();
        }
        this.state.loading = true;
        try {
            const result = await this.callTrack("search_work", [term]);
            if (result.found) {
                // The list on screen answered an earlier question: it is not the
                // way back from a case opened by its own number.
                this._findToken = (this._findToken || 0) + 1;
                this.state.results = null;
                this.show(result);
                return;
            }
        } finally {
            this.state.loading = false;
        }
        await this.refind();
        if (this.state.results && !this.state.results.total) {
            this.notification.add(_t("Nothing found for “%s”.", term), { type: "warning" });
        }
    }

    async open(orderId) {
        if (!orderId) {
            return;
        }
        this.state.loading = true;
        try {
            this.show(await this.callTrack("get_work", [orderId]));
        } finally {
            this.state.loading = false;
        }
    }

    /** Put one case on screen, and remember it as recently opened. */
    show(data) {
        if (!data || !data.found) {
            this.notification.add(_t("That case can no longer be read."), { type: "warning" });
            return;
        }
        this.state.data = data;
        this.state.searched = true;
        this.state.panel = "";
        this.remember(data.order);
        const root = this.input()?.closest(".o_trk");
        if (root) {
            root.scrollTop = 0;
        }
    }

    /** From a case back to the list it was opened from. */
    back() {
        this.state.data = null;
        if (this.active && !this.state.results) {
            this.runFind();
        }
    }

    // ------------------------------------------------------------------ recently opened
    readRecent() {
        try {
            const rows = JSON.parse(browser.localStorage.getItem(RECENT_KEY) || "[]");
            return Array.isArray(rows) ? rows.slice(0, RECENT_MAX) : [];
        } catch {
            return [];
        }
    }

    remember(order) {
        const rows = [{ id: order.id, name: order.name, patient: order.patient || "" }]
            .concat(this.state.recent.filter((row) => row.id !== order.id))
            .slice(0, RECENT_MAX);
        this.state.recent = rows;
        try {
            browser.localStorage.setItem(RECENT_KEY, JSON.stringify(rows));
        } catch {
            // private browsing: the list simply lasts for this visit
        }
    }

    // ------------------------------------------------------------------ quick tiles
    async loadOverview() {
        try {
            this.state.overview = await this.callTrack("overview", []);
        } catch {
            this.state.overview = null;
        }
    }

    get tiles() {
        const n = this.state.overview || {};
        return [
            { key: "overdue", label: _t("Overdue"), icon: "fa-exclamation-circle", tone: "danger", count: n.overdue },
            { key: "today", label: _t("Due today"), icon: "fa-calendar-check-o", tone: "warn", count: n.today },
            { key: "urgent", label: _t("Urgent in the lab"), icon: "fa-bolt", tone: "warn", count: n.urgent },
            { key: "pending", label: _t("Pending"), icon: "fa-pause-circle", tone: "pending", count: n.pending },
            { key: "ready", label: _t("Ready to send"), icon: "fa-check-square-o", tone: "ok", count: n.ready },
            { key: "watch", label: _t("Watching"), icon: "fa-star", tone: "star", count: n.watch },
        ];
    }

    /** One tap on a tile is a whole search: the filters are set to exactly that. */
    quick(key) {
        const f = NO_FILTERS();
        if (key === "overdue" || key === "today") {
            f.due = key;
            f.sort = "due";
        } else if (key === "urgent") {
            f.flags = ["urgent"];
            f.stages = ["lab"];
        } else if (key === "pending") {
            f.flags = ["pending"];
        } else if (key === "ready") {
            f.stages = ["ready"];
        } else if (key === "watch") {
            f.flags = ["watch"];
        }
        this.state.ref = "";
        this.state.f = f;
        return this.refind();
    }

    // ------------------------------------------------------------------ filters
    togglePanel(name) {
        this.state.panel = this.state.panel === name ? "" : name;
        if (this.state.panel === "filters" && !this.state.options) {
            this.callTrack("find_options", []).then((options) => {
                this.state.options = options;
            });
        }
    }

    toggleIn(list, value) {
        const at = list.indexOf(value);
        if (at >= 0) {
            list.splice(at, 1);
        } else {
            list.push(value);
        }
    }

    toggleStage(key) {
        this.toggleIn(this.state.f.stages, key);
        return this.refind();
    }

    /** The "All" chip: back to every stage. */
    clearStages() {
        if (!this.state.f.stages.length) {
            return;
        }
        this.state.f.stages = [];
        return this.refind();
    }

    toggleFlag(key) {
        this.toggleIn(this.state.f.flags, key);
        return this.refind();
    }

    setDue(key) {
        this.state.f.due = this.state.f.due === key ? "" : key;
        return this.refind();
    }

    setPeriod(key) {
        this.state.f.period = this.state.f.period === key ? "" : key;
        if (this.state.f.period === "range" && !this.state.f.dateFrom) {
            return;                          // wait for a date before asking
        }
        return this.refind();
    }

    setDate(name, ev) {
        this.state.f[name] = ev.target.value || "";
        this.state.f.period = "range";
        if (this.state.f.dateFrom || this.state.f.dateTo) {
            return this.refind();
        }
    }

    /** A drop-down changed. Ids arrive as text; 0 is "any". */
    setChoice(name, ev) {
        const value = ev.target.value;
        this.state.f[name] = ["scope", "sort"].includes(name) ? value : parseInt(value, 10) || 0;
        return this.refind();
    }

    /** Which period the list is reading: the one picked, else what the server chose. */
    get period() {
        return this.state.f.period || (this.state.results && this.state.results.period) || "";
    }

    get periods() {
        return [
            ["open", _t("Open work")], ["today", _t("Today")], ["7", _t("7 days")],
            ["30", _t("30 days")], ["90", _t("90 days")], ["all", _t("All time")],
            ["range", _t("Dates…")],
        ];
    }

    get dues() {
        return [
            ["overdue", _t("Overdue")], ["today", _t("Due today")],
            ["tomorrow", _t("Due tomorrow")], ["week", _t("Due in 7 days")],
        ];
    }

    get flagChoices() {
        return [
            ["urgent", _t("Urgent")], ["pending", _t("Pending")], ["rework", _t("Rework")],
            ["trial", _t("Trial")], ["scan", _t("Scan")], ["hold", _t("On hold")],
            ["watch", _t("Watching")],
        ];
    }

    get scopes() {
        return [
            ["all", _t("Everything")], ["order", _t("Order no.")], ["patient", _t("Patient")],
            ["clinic", _t("Clinic / doctor")], ["product", _t("Product")],
            ["paper", _t("Invoice, delivery, consignment")], ["job", _t("Job (MO) no.")],
        ];
    }

    get sorts() {
        return [["new", _t("Newest first")], ["due", _t("Due soonest")], ["old", _t("Oldest first")]];
    }

    /** The stage chips: every stage that has orders, and any that is pressed. */
    get stageChips() {
        const results = this.state.results;
        if (!results) {
            return [];
        }
        const pressed = this.state.f.stages;
        return results.stages
            .map((stage) => ({
                key: stage.key, label: stage.label,
                count: results.counts[stage.key] || 0,
                on: pressed.includes(stage.key),
            }))
            .filter((stage) => stage.count || stage.on);
    }

    get stagesPicked() {
        return this.state.f.stages.length > 0;
    }

    /** What the list holds before a stage is picked - the number on the "All" chip. */
    get stageTotal() {
        const counts = (this.state.results && this.state.results.counts) || {};
        return Object.values(counts).reduce((sum, count) => sum + count, 0);
    }

    /** What is narrowing the list, as pills that can each be taken off. */
    get pills() {
        const f = this.state.f;
        const named = (rows, key) => (rows.find((row) => row[0] === key) || [])[1] || key;
        const option = (list, id) =>
            ((this.state.options && this.state.options[list]) || []).find((row) => row.id === id);
        const pills = [];
        if (f.teeth.length) {
            pills.push({
                key: "teeth",
                label: f.teethMode === "all" && f.teeth.length > 1
                    ? _t("All of teeth %s", [...f.teeth].sort().join(", "))
                    : _t("Teeth %s", [...f.teeth].sort().join(", ")),
            });
        }
        if (f.jaw) {
            pills.push({ key: "jaw", label: f.jaw === "upper" ? _t("Upper jaw") : _t("Lower jaw") });
        }
        if (f.scope !== "all") {
            pills.push({ key: "scope", label: _t("In: %s", named(this.scopes, f.scope)) });
        }
        if (f.period) {
            pills.push({ key: "period", label: named(this.periods, f.period) });
        }
        if (f.due) {
            pills.push({ key: "due", label: named(this.dues, f.due) });
        }
        for (const flag of f.flags) {
            pills.push({ key: `flag:${flag}`, label: named(this.flagChoices, flag) });
        }
        for (const [name, list, word] of [
            ["bench", "benches", (n) => _t("At %s", n)], ["technician", "technicians", (n) => _t("With %s", n)],
            ["route", "routes", (n) => _t("Route %s", n)], ["category", "categories", (n) => n],
        ]) {
            if (f[name]) {
                const row = option(list, f[name]);
                pills.push({ key: name, label: word(row ? row.name : "…") });
            }
        }
        if (f.clinic) {
            pills.push({ key: "clinic", label: f.clinicName || _t("One clinic") });
        }
        return pills;
    }

    dropPill(key) {
        const f = this.state.f;
        if (key === "teeth") {
            f.teeth = [];
        } else if (key === "jaw") {
            f.jaw = "";
        } else if (key === "scope") {
            f.scope = "all";
        } else if (key === "period") {
            f.period = "";
        } else if (key === "due") {
            f.due = "";
        } else if (key.startsWith("flag:")) {
            f.flags = f.flags.filter((flag) => flag !== key.slice(5));
        } else if (key === "clinic") {
            f.clinic = 0;
            f.clinicName = "";
        } else {
            f[key] = 0;
        }
        return this.refind();
    }

    /** Everything this clinic has with the lab: from a case, one tap. */
    findClinic() {
        const order = this.order;
        if (!order) {
            return;
        }
        const f = NO_FILTERS();
        f.clinic = this.state.data.case.clinic_id;
        f.clinicName = order.doctor;
        this.state.ref = "";
        this.state.f = f;
        return this.refind();
    }

    // ------------------------------------------------------------------ teeth
    toothOn(tooth) {
        return this.state.f.teeth.includes(tooth);
    }

    toggleTooth(tooth) {
        this.toggleIn(this.state.f.teeth, tooth);
        return this.refind();
    }

    /** A named group: all on if any of it is missing, all off if it is all there. */
    pickTeeth(teeth) {
        const picked = this.state.f.teeth;
        const full = teeth.every((tooth) => picked.includes(tooth));
        this.state.f.teeth = full
            ? picked.filter((tooth) => !teeth.includes(tooth))
            : picked.concat(teeth.filter((tooth) => !picked.includes(tooth)));
        return this.refind();
    }

    groupOn(teeth) {
        return teeth.every((tooth) => this.state.f.teeth.includes(tooth));
    }

    setTeethMode(mode) {
        this.state.f.teethMode = mode;
        if (this.state.f.teeth.length > 1) {
            return this.refind();
        }
    }

    setJaw(jaw) {
        this.state.f.jaw = this.state.f.jaw === jaw ? "" : jaw;
        return this.refind();
    }

    clearTeeth() {
        this.state.f.teeth = [];
        this.state.f.jaw = "";
        return this.refind();
    }

    /**
     * Tooth numbers typed into the box: "11 21", "11,21", "t 46". Offered as a tooth
     * search rather than taken as one - "11" is also the end of an order number.
     */
    get typedTeeth() {
        const text = this.state.ref.trim().toLowerCase().replace(/^(t|teeth|tooth)\b[\s:]*/, "");
        const bits = text.split(/[\s,;+&-]+/).filter(Boolean);
        return bits.length && bits.every((bit) => TOOTH.test(bit)) ? [...new Set(bits)] : [];
    }

    useTypedTeeth() {
        const teeth = this.typedTeeth;
        if (!teeth.length) {
            return;
        }
        this.state.f.teeth = teeth;
        this.state.ref = "";
        return this.refind();
    }

    /** Is this tooth one the list was asked for? Lights it up on the rows. */
    toothHit(tooth) {
        return this.state.f.teeth.includes(String(tooth));
    }

    /** Every tooth of the case on screen, for its own chart. */
    get caseTeeth() {
        const teeth = new Set();
        for (const item of (this.state.data && this.state.data.case.items) || []) {
            item.teeth.forEach((tooth) => teeth.add(String(tooth)));
        }
        return teeth;
    }

    // ------------------------------------------------------------------ rows
    get rows() {
        return (this.state.results && this.state.results.rows) || [];
    }

    get hasMore() {
        const results = this.state.results;
        return !!results && results.rows.length < results.total;
    }

    /** "3 days late", "today", "in 2 days" - or nothing once the work is delivered. */
    dueWords(row) {
        const days = row.due_days;
        if (days === false || days === undefined || days === null) {
            return "";
        }
        if (days < 0) {
            return days === -1 ? _t("1 day late") : _t("%s days late", -days);
        }
        if (days === 0) {
            return _t("due today");
        }
        return days === 1 ? _t("due tomorrow") : _t("in %s days", days);
    }

    dueClass(row) {
        if (row.late) {
            return "o_trk_due_late";
        }
        return row.due_days === 0 || row.due_days === 1 ? "o_trk_due_soon" : "";
    }

    /** The small marks beside a case: what makes it not an ordinary one. */
    marks(row) {
        const flags = row.flags || [];
        const marks = [];
        if (row.emergency) {
            marks.push({ key: "emergency", label: _t("EMERGENCY"), tone: "o_trk_chip_danger" });
        } else if (flags.includes("urgent")) {
            marks.push({ key: "urgent", label: _t("URGENT"), tone: "o_trk_chip_warn" });
        }
        if (row.pending) {
            marks.push({ key: "pending", label: _t("PENDING"), tone: "o_trk_chip_pending" });
        }
        for (const [flag, label, tone] of [
            ["rework", _t("REWORK"), "o_trk_chip_info"], ["trial", _t("TRIAL"), "o_trk_chip_info"],
            ["repair", _t("REPAIR"), "o_trk_chip_info"], ["scan", _t("SCAN"), "o_trk_chip_soft"],
            ["hold", _t("ON HOLD"), "o_trk_chip_warn"], ["amended", _t("AMENDED"), "o_trk_chip_soft"],
        ]) {
            if (flags.includes(flag)) {
                marks.push({ key: flag, label, tone });
            }
        }
        return marks;
    }

    watched(row) {
        return (row.flags || []).includes("watch");
    }

    /** Star or unstar a case - the reader's own list, nobody else's. */
    async toggleWatch(row, ev) {
        ev?.stopPropagation();
        const on = await this.callTrack("toggle_watch", [row.id]);
        const open = this.state.data && this.state.data.case;
        // The same case may be on screen twice: in the list, and open above it.
        for (const target of [this.rows.find((other) => other.id === row.id),
            open && open.id === row.id ? open : null]) {
            if (target) {
                target.flags = (target.flags || []).filter((flag) => flag !== "watch")
                    .concat(on ? ["watch"] : []);
            }
        }
        this.loadOverview();
    }

    // ------------------------------------------------------------------ the floor
    /**
     * Read the floor again.
     *
     * The landing page is left open on a desk while the benches keep scanning,
     * so what it shows is a photograph. This takes another one, and says when
     * it was taken. (client, 2026-09-09)
     */
    async refreshFloor() {
        if (this.state.floorBusy) {
            return;
        }
        this.state.floorBusy = true;
        try {
            this.state.floor = await this.orm.call("lab.track", "floor_now", []);
            this.loadOverview();
            // A reading taken again is a reading of the jobs too.
            this.state.stationJobs = {};
            if (this.state.openStation) {
                const open = this.state.openStation;
                this.state.openStation = null;
                await this.toggleStation({ id: open });
            }
        } finally {
            this.state.floorBusy = false;
        }
    }

    /**
     * Open one station and read its cases.
     *
     * Fetched on the tap, not with the page: twelve stations of six rows is a
     * payload nobody reads, and the number that matters - how many are there -
     * is already on the row. Kept once fetched, so closing and reopening a
     * station costs nothing. (client, 2026-09-09)
     */
    async toggleStation(station) {
        if (this.state.openStation === station.id) {
            this.state.openStation = null;
            return;
        }
        this.state.openStation = station.id;
        if (this.state.stationJobs[station.id]) {
            return;
        }
        this.state.stationBusy = station.id;
        try {
            this.state.stationJobs[station.id] = await this.orm.call(
                "lab.track", "station_jobs", [station.id]);
        } finally {
            this.state.stationBusy = null;
        }
    }

    stationJobs(id) {
        return this.state.stationJobs[id] || [];
    }

    /** Every case standing at one bench, as a list: the station row's "see all". */
    findBench(station) {
        const f = NO_FILTERS();
        f.bench = station.id;
        this.state.ref = "";
        this.state.f = f;
        if (!this.state.options) {
            this.callTrack("find_options", []).then((options) => {
                this.state.options = options;
            });
        }
        return this.refind();
    }

    /** "3 h" beside a job, or nothing at all while it is fresh. */
    waited(hours) {
        if (!hours) {
            return "";
        }
        if (hours < 24) {
            return _t("%s h", hours);
        }
        const days = Math.floor(hours / 24);
        return days === 1 ? _t("1 day") : _t("%s days", days);
    }

    /**
     * Read the same case again.
     *
     * The screen is opened and left open - on a desk, beside a phone call - while
     * the floor keeps scanning. This asks for the one case already on screen; what
     * is showing stays showing until the answer arrives, so nothing blanks under
     * the reader. (client, 2026-09-09)
     */
    async refresh() {
        const current = this.state.data && this.state.data.order;
        if (!current || this.state.refreshing) {
            return;
        }
        this.state.refreshing = true;
        try {
            const fresh = await this.callTrack("get_work", [current.id]);
            if (fresh && fresh.found) {
                this.state.data = fresh;
            } else {
                this.notification.add(_t("That case can no longer be read."), {
                    type: "warning",
                });
            }
        } finally {
            this.state.refreshing = false;
        }
    }

    // ------------------------------------------------------------------ keys
    onKeydown(ev) {
        if (ev.key === "Enter") {
            this.search();
        }
    }

    /** "/" puts the cursor in the box from anywhere; Esc steps back one level. */
    onGlobalKey(ev) {
        const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(ev.target?.tagName)
            || ev.target?.isContentEditable;
        if (ev.key === "/" && !typing && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
            ev.preventDefault();
            this.input()?.focus();
            this.input()?.select();
        } else if (ev.key === "Escape" && (!typing || ev.target === this.input())) {
            if (this.state.panel) {
                this.state.panel = "";
            } else if (this.state.data) {
                this.back();
            } else if (this.state.ref) {
                this.state.ref = "";
                this.runFind();
            }
        }
    }

    /**
     * Search as the person types, debounced. Typing never JUMPS to a case on its
     * own: while somebody is typing, the list narrowing down is the helpful
     * behaviour, and being teleported to the wrong record is not.
     */
    onInput() {
        clearTimeout(this._liveTimer);
        this.state.data = null;
        if (!this.active) {
            this._findToken = (this._findToken || 0) + 1;
            this.state.results = null;
            this.state.searched = false;
            this.state.loading = false;
            return;
        }
        this._liveTimer = setTimeout(() => this.runFind(), 300);
    }

    /** Empty the box and every filter: back to the landing page. */
    clear() {
        clearTimeout(this._liveTimer);
        this._findToken = (this._findToken || 0) + 1;
        this.state.ref = "";
        this.state.f = NO_FILTERS();
        this.state.panel = "";
        this.state.data = null;
        this.state.results = null;
        this.state.searched = false;
        this.state.loading = false;
        this.input()?.focus();
    }

    // ------------------------------------------------------------------ one case
    get order() {
        return this.state.data ? this.state.data.order : null;
    }

    /** The jobs of this case the bench has marked pending - waiting, and why. */
    get pendingJobs() {
        return ((this.state.data && this.state.data.productions) || []).filter((mo) => mo.pending);
    }

    /**
     * A job's steps, piece by piece. A case sold as Upper & Lower is made as two
     * chains inside one job: shown as two short rows that wrap, never one long
     * rail to drag sideways. (client, 2026-12-22)
     */
    chains(mo) {
        const standing = (this.state.data && this.state.data.standing) || [];
        // Once the work has left the lab no step is "where it stands": the ones
        // nobody scanned are shown as not done, and the card says why.
        const gone = !!(this.state.data && this.state.data.left_lab);
        const groups = [];
        for (const wo of mo.workorders) {
            let group = groups.find((g) => g.arch === wo.arch);
            if (!group) {
                group = {
                    arch: wo.arch, steps: [], done: 0, open: false,
                    label: wo.arch === "U" ? _t("Upper") : wo.arch === "L" ? _t("Lower") : "",
                };
                groups.push(group);
            }
            const done = wo.state === "done";
            // Where the piece stands: its first step not finished. The steps after
            // it have not been reached, and say nothing but their name - "Blocked,
            // here 8 days" on a bench the work has never seen was noise.
            const current = !gone && !done && wo.state !== "cancel" && !group.open;
            if (current) {
                group.open = true;
            }
            const here = current
                ? standing.find((row) => row.job === mo.name && row.arch_short === wo.arch)
                : null;
            group.steps.push({
                wo, n: group.steps.length + 1, current,
                reached: done || current || wo.state === "progress",
                here: here ? this.waited(here.hours) : "",
            });
            group.done += done ? 1 : 0;
        }
        return groups;
    }

    stepClass(step) {
        if (step.wo.state === "done") {
            return "o_trk_wo_done";
        }
        if (step.wo.state === "progress") {
            return "o_trk_wo_now";
        }
        return step.current ? "o_trk_wo_ready" : "o_trk_wo_todo";
    }

    /** What a step says under its name: the bench's word once the work is there. */
    /** The work has left the lab with bench steps nobody scanned. */
    get leftUnscanned() {
        const data = this.state.data;
        return !!data && !!data.left_lab && data.productions.some((mo) =>
            mo.workorders.some((wo) => !["done", "cancel"].includes(wo.state)));
    }

    stepWords(step) {
        if (!step.reached) {
            return "";
        }
        return step.current && step.wo.state !== "progress" ? _t("Waiting here") : step.wo.state_label;
    }

    /** The answer, as a few lines of plain text to send the doctor. */
    get statusText() {
        const data = this.state.data;
        if (!data) {
            return "";
        }
        const c = data.case;
        const lines = [[c.name, c.patient, c.clinic].filter(Boolean).join(" · ")];
        for (const item of c.items) {
            const teeth = item.teeth.length ? ` (${item.teeth.join(", ")})` : "";
            lines.push(`${item.product} x${item.qty}${teeth}`);
        }
        lines.push([data.now.title, data.now.detail].filter(Boolean).join(" - "));
        if (c.due_label) {
            lines.push(_t("Due %s", c.due_label));
        }
        return lines.join("\n");
    }

    async copyStatus() {
        const text = this.statusText;
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(text);
            } else {
                // Plain http has no clipboard API: the old way still works there.
                const box = document.createElement("textarea");
                box.value = text;
                box.style.position = "fixed";
                box.style.opacity = "0";
                document.body.appendChild(box);
                box.select();
                document.execCommand("copy");
                box.remove();
            }
            this.notification.add(_t("Status copied."), { type: "success" });
        } catch {
            this.notification.add(text, { title: _t("Copy this"), sticky: true });
        }
    }

    // --- drill-downs. The only clicks that leave this screen.
    openRecord(model, resId) {
        if (this.readonly) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: resId,
            views: [[false, "form"]],
        });
    }

    stageClass(stage) {
        return (
            {
                registered: "o_trk_stage_registered",
                waiting: "o_trk_stage_waiting",
                in_lab: "o_trk_stage_lab",
                lab: "o_trk_stage_lab",
                ready: "o_trk_stage_ready",
                sent: "o_trk_stage_sent",
                out: "o_trk_stage_sent",
                billed: "o_trk_stage_billed",
                delivered: "o_trk_stage_delivered",
                cancel: "o_trk_stage_cancel",
            }[stage] || ""
        );
    }

    stageChipClass(stage) {
        return `${this.stageClass(stage.key)}${stage.on ? " o_trk_filter_on" : ""}`;
    }

    eventClass(event) {
        if (event.stopped) {
            return "o_trk_event_stopped";
        }
        if (event.todo) {
            return "o_trk_event_todo";
        }
        return event.done ? "o_trk_event_done" : "o_trk_event_open";
    }

    woClass(state) {
        return (
            { done: "o_trk_wo_done", progress: "o_trk_wo_now", ready: "o_trk_wo_ready" }[
                state
            ] || "o_trk_wo_todo"
        );
    }
}

registry.category("actions").add("lab_track", LabTrack);

export class LabTrackReadonly extends LabTrack {
    static readonly = true;
}

registry.category("actions").add("lab_track_readonly", LabTrackReadonly);
