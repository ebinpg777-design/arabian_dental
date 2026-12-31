/** @odoo-module **/

import { Component, onMounted, onPatched, onWillStart, onWillUnmount, proxy, signal, usePlugin, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/**
 * Route Orders: every order on the executive's routes, on one phone screen.
 * (client, 2026-12-21)
 *
 * The server sends the period's orders once, as light rows (lab.route.orders
 * get_board). Everything after that happens here, in the phone: the search, the
 * stage tiles, the flag chips, the tooth chart, the clinics and products, the
 * sorting and the grouping all answer at once, with no round trip - a field
 * phone's connection is the slowest part of it. Only an order's own journey is
 * fetched when it is opened.
 *
 * Nothing on this screen opens a form or shows a price: an order is read through
 * a fixed list of keys, for this person's routes.
 */

const PREFS_KEY = "lab_fieldwork.route_orders";
const PAGE = 30;
const GROUP_PEEK = 5;
const STALE_MS = 3 * 60 * 1000;

const PERIODS = [
    ["open", _t("Open")], ["today", _t("Today")], ["7", _t("7 days")],
    ["30", _t("30 days")], ["90", _t("90 days")], ["range", _t("Dates")],
];
const SCOPES = [
    ["all", _t("Everything"), "fa-search"], ["patient", _t("Patient"), "fa-user"],
    ["clinic", _t("Clinic"), "fa-hospital-o"], ["product", _t("Product"), "fa-cube"],
    ["teeth", _t("Teeth"), "fa-th"], ["order", _t("Order no."), "fa-hashtag"],
    ["shade", _t("Shade"), "fa-tint"],
];
const FLAGS = [
    // made at the lab from a scan and not acknowledged by its route yet (2026-12-22)
    ["ack", _t("To acknowledge"), "fa-bell"],
    ["scan", _t("Scan orders"), "fa-cube"], ["urgent", _t("Urgent"), "fa-bolt"],
    ["rework", _t("Rework"), "fa-repeat"], ["trial", _t("Trial"), "fa-flask"],
    ["repair", _t("Repair"), "fa-wrench"], ["hold", _t("On hold"), "fa-pause"],
    ["call", _t("Doctor call"), "fa-phone"], ["amended", _t("Amended"), "fa-pencil"],
    ["sent_back", _t("Sent back"), "fa-reply"], ["bag", _t("In my bag"), "fa-shopping-bag"],
    ["watch", _t("Watching"), "fa-star"],
];
const FLAG_WORDS = Object.fromEntries(FLAGS.map(([key, label]) => [key, label]));
// On a card the flag is one word; on a chip it says what the chip shows.
const TAG_WORDS = {
    scan: _t("Scan"), urgent: _t("Urgent"), rework: _t("Rework"), trial: _t("Trial"),
    repair: _t("Repair"), hold: _t("On hold"), call: _t("Doctor call"), amended: _t("Amended"),
    sent_back: _t("Sent back"), bag: _t("In my bag"), ack: _t("To acknowledge"),
};
const SORTS = [
    ["newest", _t("Newest first")], ["oldest", _t("Oldest first")], ["due", _t("Due date")],
    ["clinic", _t("Clinic A-Z")], ["patient", _t("Patient A-Z")], ["stage", _t("Stage")],
];
const GROUPS = [
    ["none", _t("No groups")], ["stage", _t("By stage")], ["clinic", _t("By clinic")],
    ["due", _t("By due date")], ["product", _t("By product")], ["route", _t("By route")],
];
const OPEN_STAGES = ["registered", "waiting", "lab", "ready", "out"];
const STAGE_ORDER = ["registered", "waiting", "lab", "ready", "out", "billed", "delivered", "cancel"];
// The mouth as the dentist looks at it: the patient's right on the left.
const QUADRANTS = [
    { key: "ur", label: _t("Upper right"), teeth: [18, 17, 16, 15, 14, 13, 12, 11] },
    { key: "ul", label: _t("Upper left"), teeth: [21, 22, 23, 24, 25, 26, 27, 28] },
    { key: "lr", label: _t("Lower right"), teeth: [48, 47, 46, 45, 44, 43, 42, 41] },
    { key: "ll", label: _t("Lower left"), teeth: [31, 32, 33, 34, 35, 36, 37, 38] },
];

function readPrefs() {
    try {
        return JSON.parse(browser.localStorage.getItem(PREFS_KEY) || "{}") || {};
    } catch {
        return {};
    }
}

function daysBetween(fromIso, toIso) {
    return Math.round((Date.parse(toIso) - Date.parse(fromIso)) / 86400000);
}

export class LabRouteOrders extends Component {
    static template = "lab_fieldwork.RouteOrders";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.notification = usePlugin(NotificationPlugin);
        this.periods = PERIODS;
        this.scopes = SCOPES;
        this.flagDefs = FLAGS;
        this.sorts = SORTS;
        this.quadrants = QUADRANTS;
        const action = this.props.action || {};
        const asked = Object.assign({}, action.params || {}, action.context || {});
        const prefs = readPrefs();
        // The rows are kept OUT of the reactive state: two thousand of them wrapped
        // one by one made every keystroke slow. `version` is what the screen watches.
        this.rows = [];
        this.state = proxy({
            loading: true, refreshing: false, version: 0, meta: null,
            period: asked.fw_partner_id ? "open" : (prefs.period || "open"),
            teamId: prefs.teamId || false,
            dateFrom: prefs.dateFrom || "", dateTo: prefs.dateTo || "",
            partnerId: asked.fw_partner_id || false, partnerName: asked.fw_partner_name || "",
            q: "", scope: "all",
            stage: "all", flags: [], teeth: [], jaw: "", clinic: "", product: "",
            sort: prefs.sort || "newest", group: prefs.group || "none",
            shown: PAGE, expanded: {},
            panel: "",             // "" | "filters" | "teeth" | "scope"
            open: null,            // the order whose journey is shown
            scrolled: false,       // deep in the list: the way back up is offered
        });
        // The page's own scroller (see route_orders.scss: the action root cannot scroll).
        this.scroller = signal.ref();
        this.sentinel = signal.ref();
        this.searchBox = signal.ref();
        onWillStart(() => this.load());
        onMounted(() => {
            this._onVisible = () => {
                if (document.visibilityState === "visible" && Date.now() - this._readAt > STALE_MS) {
                    this.load(true);
                }
            };
            document.addEventListener("visibilitychange", this._onVisible);
            this.watchSentinel();
        });
        onPatched(() => this.watchSentinel());
        onWillUnmount(() => {
            document.removeEventListener("visibilitychange", this._onVisible);
            this._observer?.disconnect();
            clearTimeout(this._typing);
        });
    }

    // ------------------------------------------------------------------ reading
    async load(quiet = false) {
        const s = this.state;
        s.loading = !quiet;
        s.refreshing = quiet;
        const token = (this._token = (this._token || 0) + 1);
        try {
            const data = await this.orm.call("lab.route.orders", "get_board", [], {
                period: s.period, team_id: s.teamId || false,
                date_from: s.dateFrom || false, date_to: s.dateTo || false,
                partner_id: s.partnerId || false,
            });
            if (token !== this._token) {
                return;
            }
            this.today = data.today;
            this.rows = data.rows.map((row) => this.prepare(row));
            delete data.rows;
            s.meta = data;
            s.teamId = data.team_id || false;
            if (data.date_from) {
                s.dateFrom = data.date_from;
                s.dateTo = data.date_to;
            }
            s.version++;
            s.shown = PAGE;
            this._readAt = Date.now();
        } finally {
            if (token === this._token) {
                s.loading = false;
                s.refreshing = false;
            }
        }
    }

    /** What the filters read, worked out once a row instead of on every keystroke. */
    prepare(row) {
        const teeth = new Set();
        const products = [];
        const shades = new Set(row.shade ? [row.shade] : []);
        const jaws = new Set();
        for (const item of row.items) {
            item.teeth.forEach((tooth) => teeth.add(tooth));
            if (item.product && !products.includes(item.product)) {
                products.push(item.product);
            }
            if (item.shade) {
                shades.add(item.shade);
            }
            if (item.jaw) {
                jaws.add(item.jaw);
            }
        }
        const open = OPEN_STAGES.includes(row.stage);
        const dueIn = row.due ? daysBetween(this.today, row.due) : null;
        row.x = {
            teeth, jaws, products,
            order: row.name.toLowerCase(),
            patient: row.patient.toLowerCase(),
            clinic: row.clinic.toLowerCase(),
            product: products.join(" | ").toLowerCase(),
            shade: [...shades].join(" ").toLowerCase(),
            open, dueIn,
            late: open && dueIn !== null && dueIn < 0,
            dueToday: open && dueIn === 0,
            dueSoon: open && dueIn !== null && dueIn > 0 && dueIn <= 3,
            age: row.date ? daysBetween(row.date, this.today) : 0,
        };
        row.x.all = [row.x.order, row.x.patient, row.x.clinic, row.x.product, row.x.shade,
                     row.route.toLowerCase()].join(" ¦ ");
        return row;
    }

    savePrefs() {
        const s = this.state;
        try {
            browser.localStorage.setItem(PREFS_KEY, JSON.stringify({
                period: s.period, teamId: s.teamId, sort: s.sort, group: s.group,
                dateFrom: s.dateFrom, dateTo: s.dateTo,
            }));
        } catch {
            // a private window: the choice simply is not remembered
        }
    }

    // ------------------------------------------------------------------ the answer
    get tokens() {
        return this.state.q.toLowerCase().split(/[\s,]+/).filter(Boolean);
    }

    matchesSearch(row, tokens, scope) {
        const x = row.x;
        for (const token of tokens) {
            let hit;
            if (scope === "teeth") {
                hit = x.teeth.has(token);
            } else if (scope === "all") {
                hit = x.all.includes(token) || x.teeth.has(token);
            } else {
                hit = x[scope].includes(token);
            }
            if (!hit) {
                return false;
            }
        }
        return true;
    }

    matchesStage(row, stage) {
        if (stage === "all") {
            return true;
        }
        if (stage === "late") {
            return row.x.late;
        }
        if (stage === "due_today") {
            return row.x.dueToday;
        }
        if (stage === "due_soon") {
            return row.x.dueSoon;
        }
        if (stage === "open") {
            return row.x.open;
        }
        return row.stage === stage;
    }

    /** The whole answer for the filters as they stand, remembered until one changes. */
    get view() {
        const s = this.state;
        const key = [s.version, s.q, s.scope, s.stage, s.flags.join(","), s.teeth.join(","), s.jaw,
                     s.clinic, s.product, s.sort, s.group].join("\u0001");
        if (this._viewKey !== key) {
            this._viewKey = key;
            this._view = this.compute();
        }
        return this._view;
    }

    compute() {
        const s = this.state;
        const tokens = this.tokens;
        const flags = [...s.flags];
        const teeth = [...s.teeth];
        const stages = { all: 0, open: 0, late: 0, due_today: 0, due_soon: 0 };
        STAGE_ORDER.forEach((key) => (stages[key] = 0));
        const flagCounts = Object.fromEntries(FLAGS.map(([key]) => [key, 0]));
        const toothCounts = {};
        const clinics = new Map();
        const products = new Map();
        const found = [];
        for (const row of this.rows) {
            const x = row.x;
            const mSearch = !tokens.length || this.matchesSearch(row, tokens, s.scope);
            if (!mSearch) {
                continue;
            }
            const mFlags = flags.every((flag) => row.flags.includes(flag));
            const mTeeth = (!teeth.length || teeth.some((tooth) => x.teeth.has(tooth)))
                && (!s.jaw || x.jaws.has(s.jaw));
            const mFacet = (!s.clinic || row.clinic === s.clinic)
                && (!s.product || x.products.includes(s.product));
            const mStage = this.matchesStage(row, s.stage);
            // each set of counts is taken over the rows the OTHER filters leave, so a
            // chip says what tapping it would show
            if (mFlags && mTeeth && mFacet) {
                stages.all++;
                stages[row.stage]++;
                stages.open += x.open;
                stages.late += x.late;
                stages.due_today += x.dueToday;
                stages.due_soon += x.dueSoon;
            }
            if (mStage && mTeeth && mFacet) {
                for (const flag of row.flags) {
                    flagCounts[flag]++;
                }
            }
            if (mStage && mFlags && mFacet) {
                for (const tooth of x.teeth) {
                    toothCounts[tooth] = (toothCounts[tooth] || 0) + 1;
                }
            }
            if (mStage && mFlags && mTeeth) {
                if (!s.product || x.products.includes(s.product)) {
                    clinics.set(row.clinic, (clinics.get(row.clinic) || 0) + 1);
                }
                if (!s.clinic || row.clinic === s.clinic) {
                    for (const product of x.products) {
                        products.set(product, (products.get(product) || 0) + 1);
                    }
                }
            }
            if (mStage && mFlags && mTeeth && mFacet) {
                found.push(row);
            }
        }
        this.sortRows(found, s.sort);
        const top = (map) => [...map.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
            .slice(0, 40).map(([name, count]) => ({ name, count }));
        return {
            rows: found,
            groups: s.group === "none" ? null : this.groupRows(found, s.group),
            stages, flagCounts, toothCounts,
            toothMax: Math.max(1, ...Object.values(toothCounts)),
            clinics: top(clinics), products: top(products),
        };
    }

    sortRows(rows, sort) {
        const text = (a, b) => a.localeCompare(b);
        const newest = (a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : b.id - a.id);
        const sorters = {
            newest,
            oldest: (a, b) => -newest(a, b),
            due: (a, b) => (a.due || "9999").localeCompare(b.due || "9999") || newest(a, b),
            clinic: (a, b) => text(a.clinic, b.clinic) || newest(a, b),
            patient: (a, b) => text(a.patient || "~", b.patient || "~") || newest(a, b),
            stage: (a, b) => STAGE_ORDER.indexOf(a.stage) - STAGE_ORDER.indexOf(b.stage) || newest(a, b),
        };
        rows.sort(sorters[sort] || newest);
    }

    groupRows(rows, group) {
        const buckets = new Map();
        const put = (key, label, row, order = 0) => {
            if (!buckets.has(key)) {
                buckets.set(key, { key, label, order, rows: [], late: 0 });
            }
            const bucket = buckets.get(key);
            bucket.rows.push(row);
            bucket.late += row.x.late;
        };
        for (const row of rows) {
            if (group === "stage") {
                put(row.stage, this.stageLabel(row.stage), row, STAGE_ORDER.indexOf(row.stage));
            } else if (group === "clinic") {
                put(row.clinic, row.clinic, row);
            } else if (group === "route") {
                put(row.route || "-", row.route || _t("No route"), row);
            } else if (group === "product") {
                const names = row.x.products.length ? row.x.products : [_t("Nothing listed")];
                names.forEach((name) => put(name, name, row));
            } else {
                const [key, label, order] = this.dueBucket(row);
                put(key, label, row, order);
            }
        }
        const groups = [...buckets.values()];
        if (group === "stage" || group === "due") {
            groups.sort((a, b) => a.order - b.order);
        } else {
            groups.sort((a, b) => b.rows.length - a.rows.length || a.label.localeCompare(b.label));
        }
        return groups;
    }

    dueBucket(row) {
        const x = row.x;
        if (!x.open) {
            return ["done", _t("Delivered or closed"), 9];
        }
        if (x.dueIn === null) {
            return ["none", _t("No due date"), 8];
        }
        if (x.dueIn < 0) {
            return ["late", _t("Late"), 0];
        }
        if (x.dueIn === 0) {
            return ["today", _t("Due today"), 1];
        }
        if (x.dueIn === 1) {
            return ["tomorrow", _t("Due tomorrow"), 2];
        }
        if (x.dueIn <= 7) {
            return ["week", _t("Due this week"), 3];
        }
        return ["later", _t("Due later"), 4];
    }

    /** The rows on screen: a page at a time, or a few of each group. */
    get page() {
        return this.view.rows.slice(0, this.state.shown);
    }

    groupPage(group) {
        return this.state.expanded[group.key] ? group.rows : group.rows.slice(0, GROUP_PEEK);
    }

    get more() {
        return this.view.rows.length > this.state.shown;
    }

    watchSentinel() {
        const el = this.sentinel();
        if (this._watched === el) {
            return;
        }
        this._observer?.disconnect();
        this._watched = el;
        if (!el || !window.IntersectionObserver) {
            return;
        }
        this._observer = new IntersectionObserver((entries) => {
            if (entries.some((entry) => entry.isIntersecting) && this.more) {
                this.state.shown += PAGE;
            }
        }, { root: this.scroller() || null, rootMargin: "500px" });
        this._observer.observe(el);
    }

    onScroll() {
        const el = this.scroller();
        const scrolled = Boolean(el) && el.scrollTop > 900;
        if (scrolled !== this.state.scrolled) {
            this.state.scrolled = scrolled;
        }
    }

    toTop() {
        this.scroller()?.scrollTo({ top: 0, behavior: "smooth" });
    }

    // ------------------------------------------------------------------ the tiles and chips
    get tiles() {
        const counts = this.view.stages;
        const tiles = [
            { key: "all", label: _t("All"), n: counts.all, tone: "all" },
            { key: "late", label: _t("Late"), n: counts.late, tone: "late" },
            { key: "due_today", label: _t("Due today"), n: counts.due_today, tone: "due" },
            { key: "due_soon", label: _t("Due in 3 days"), n: counts.due_soon, tone: "soon" },
        ];
        for (const key of STAGE_ORDER) {
            if (counts[key] || this.state.stage === key) {
                tiles.push({ key, label: this.stageLabel(key), n: counts[key], tone: key });
            }
        }
        return tiles;
    }

    /** The flags worth a chip on the main screen: those present, and those switched on. */
    get quickFlags() {
        const counts = this.view.flagCounts;
        return FLAGS.filter(([key]) => counts[key] || this.state.flags.includes(key))
            .map(([key, label, icon]) => ({ key, label, icon, n: counts[key], on: this.state.flags.includes(key) }));
    }

    get activeFilters() {
        const s = this.state;
        const pills = [];
        if (s.partnerId) {
            pills.push({ kind: "partner", label: s.partnerName || _t("One clinic") });
        }
        if (s.stage !== "all") {
            pills.push({ kind: "stage", label: this.stageLabel(s.stage) });
        }
        s.flags.forEach((flag) => pills.push({ kind: "flag", value: flag, label: FLAG_WORDS[flag] }));
        if (s.teeth.length) {
            pills.push({ kind: "teeth", label: _t("Teeth %s", [...s.teeth].sort().join(", ")) });
        }
        if (s.jaw) {
            pills.push({ kind: "jaw", label: _t("Jaw %s", s.jaw) });
        }
        if (s.clinic) {
            pills.push({ kind: "clinic", label: s.clinic });
        }
        if (s.product) {
            pills.push({ kind: "product", label: s.product });
        }
        return pills;
    }

    get filterCount() {
        const s = this.state;
        return s.flags.length + (s.clinic ? 1 : 0) + (s.product ? 1 : 0);
    }

    stageLabel(key) {
        const words = {
            all: _t("All"), late: _t("Late"), due_today: _t("Due today"),
            due_soon: _t("Due in 3 days"), open: _t("Open"),
        };
        if (words[key]) {
            return words[key];
        }
        const stage = (this.state.meta?.stages || []).find((entry) => entry.key === key);
        return stage ? stage.label : key;
    }

    flagWord(flag) {
        return FLAG_WORDS[flag] || flag;
    }

    tagWord(flag) {
        return TAG_WORDS[flag] || FLAG_WORDS[flag] || flag;
    }

    get placeholder() {
        const scope = this.state.scope;
        if (scope === "teeth") {
            return _t("Tooth numbers, e.g. 11 21");
        }
        if (scope === "all") {
            return _t("Patient, clinic, product, tooth…");
        }
        return _t("Search by %s", String(this.scopeNow[1]).toLowerCase());
    }

    get scopeNow() {
        return SCOPES.find(([key]) => key === this.state.scope) || SCOPES[0];
    }

    get sortsNow() {
        return SORTS;
    }

    get groupsNow() {
        const many = (this.state.meta?.routes || []).length > 1;
        return GROUPS.filter(([key]) => key !== "route" || many);
    }

    get periodWords() {
        const meta = this.state.meta;
        if (!meta) {
            return "";
        }
        if (meta.period === "open") {
            return _t("Everything still open");
        }
        if (meta.date_from === meta.date_to) {
            return this.dayWords(meta.date_from);
        }
        return `${this.dayWords(meta.date_from)} - ${this.dayWords(meta.date_to)}`;
    }

    // ------------------------------------------------------------------ changing the filters
    reset() {
        this.state.shown = PAGE;
        this.state.expanded = {};
        // a new answer is read from its first order, not from where the old list was
        const el = this.scroller();
        if (el && el.scrollTop > 0) {
            el.scrollTop = 0;
        }
    }

    onSearch(ev) {
        const value = ev.target.value;
        clearTimeout(this._typing);
        this._typing = setTimeout(() => {
            this.state.q = value;
            this.reset();
        }, 120);
    }

    clearSearch() {
        clearTimeout(this._typing);
        this.state.q = "";
        const box = this.searchBox();
        if (box) {
            box.value = "";
            box.focus();
        }
        this.reset();
    }

    setScope(scope) {
        this.state.scope = scope;
        this.state.panel = "";
        this.reset();
        this.searchBox()?.focus();
    }

    setStage(stage) {
        // the lit tile tapped again goes back to All
        this.state.stage = this.state.stage === stage ? "all" : stage;
        this.reset();
    }

    toggleFlag(flag) {
        const flags = this.state.flags;
        const at = flags.indexOf(flag);
        if (at >= 0) {
            flags.splice(at, 1);
        } else {
            flags.push(flag);
        }
        this.reset();
    }

    toggleTooth(tooth) {
        const teeth = this.state.teeth;
        const key = String(tooth);
        const at = teeth.indexOf(key);
        if (at >= 0) {
            teeth.splice(at, 1);
        } else {
            teeth.push(key);
        }
        this.reset();
    }

    setJaw(jaw) {
        this.state.jaw = this.state.jaw === jaw ? "" : jaw;
        this.reset();
    }

    pickClinic(name) {
        this.state.clinic = this.state.clinic === name ? "" : name;
        this.reset();
    }

    pickProduct(name) {
        this.state.product = this.state.product === name ? "" : name;
        this.reset();
    }

    dropFilter(pill) {
        const s = this.state;
        if (pill.kind === "stage") {
            s.stage = "all";
        } else if (pill.kind === "flag") {
            this.toggleFlag(pill.value);
            return;
        } else if (pill.kind === "teeth") {
            s.teeth = [];
        } else if (pill.kind === "jaw") {
            s.jaw = "";
        } else if (pill.kind === "clinic") {
            s.clinic = "";
        } else if (pill.kind === "product") {
            s.product = "";
        } else if (pill.kind === "partner") {
            s.partnerId = false;
            s.partnerName = "";
            this.load();
            return;
        }
        this.reset();
    }

    clearAll() {
        const s = this.state;
        const reload = Boolean(s.partnerId);
        Object.assign(s, { stage: "all", flags: [], teeth: [], jaw: "", clinic: "", product: "",
                           partnerId: false, partnerName: "" });
        this.clearSearch();
        if (reload) {
            this.load();
        }
    }

    setSort(ev) {
        this.state.sort = ev.target.value;
        this.reset();
        this.savePrefs();
    }

    setGroup(ev) {
        this.state.group = ev.target.value;
        this.reset();
        this.savePrefs();
    }

    toggleGroup(group) {
        this.state.expanded[group.key] = !this.state.expanded[group.key];
    }

    togglePanel(panel) {
        this.state.panel = this.state.panel === panel ? "" : panel;
    }

    async setPeriod(period) {
        if (period === "range") {
            const s = this.state;
            if (!s.dateTo) {
                s.dateTo = this.today;
                s.dateFrom = this.today;
            }
            s.panel = s.panel === "dates" ? "" : "dates";
            if (s.period === "range") {
                return;
            }
        } else {
            this.state.panel = this.state.panel === "dates" ? "" : this.state.panel;
        }
        this.state.period = period;
        this.savePrefs();
        await this.load();
    }

    async setDate(which, ev) {
        this.state[which] = ev.target.value;
        if (this.state.dateFrom && this.state.dateTo) {
            this.savePrefs();
            await this.load();
        }
    }

    async setRoute(ev) {
        this.state.teamId = parseInt(ev.target.value, 10) || false;
        this.savePrefs();
        await this.load();
    }

    // ------------------------------------------------------------------ one order
    async openOrder(row) {
        this.state.open = { id: row.id, row, loading: true, data: null };
        await this.readOrder(row.id);
    }

    async readOrder(orderId) {
        let data;
        try {
            data = await this.orm.call("lab.route.orders", "get_order", [orderId]);
        } catch (error) {
            // the refresh button works again: it waited for ever on a lost signal
            if (this.state.open && this.state.open.id === orderId) {
                this.state.open.loading = false;
            }
            throw error;
        }
        const open = this.state.open;
        if (!open || open.id !== orderId) {
            return;
        }
        open.loading = false;
        if (!data.ok) {
            open.data = null;
            open.gone = true;
            return;
        }
        open.data = data;
        // the line in the list as it stands NOW
        const at = this.rows.findIndex((row) => row.id === orderId);
        if (at >= 0) {
            this.rows[at] = this.prepare(data.row);
            open.row = this.rows[at];
            this.state.version++;
        }
    }

    async refreshOrder() {
        const open = this.state.open;
        if (open && !open.loading) {
            open.loading = true;
            await this.readOrder(open.id);
        }
    }

    closeOrder() {
        this.state.open = null;
    }

    /** The lab made this order from a scan: the route says it has seen it. */
    async acknowledgeOrder() {
        const open = this.state.open;
        if (!open || open.loading) {
            return;
        }
        open.loading = true;
        await this.orm.call("lab.order.inbox", "acknowledge", [[open.id]]);
        await this.readOrder(open.id);
    }

    async toggleWatch(row, ev) {
        if (ev) {
            ev.stopPropagation();
        }
        const watching = await this.orm.call("lab.route.orders", "toggle_watch", [row.id]);
        const flags = row.flags.filter((flag) => flag !== "watch");
        if (watching) {
            flags.push("watch");
        }
        row.flags = flags;
        this.state.version++;
    }

    isWatched(row) {
        return row.flags.includes("watch");
    }

    get shareText() {
        const open = this.state.open;
        return (open && open.data && open.data.summary) || "";
    }

    get whatsappLink() {
        const data = this.state.open && this.state.open.data;
        if (!data || !data.whatsapp) {
            return "";
        }
        return `https://wa.me/${data.whatsapp}?text=${encodeURIComponent(this.shareText)}`;
    }

    async share() {
        const text = this.shareText;
        if (!text) {
            return;
        }
        try {
            if (navigator.share) {
                await navigator.share({ text });
                return;
            }
            await navigator.clipboard.writeText(text);
            this.notification.add(_t("Status copied."), { type: "success" });
        } catch {
            // the share sheet was closed, or the clipboard is not allowed here
        }
    }

    // ------------------------------------------------------------------ classes
    // One dynamic class directive a node is all this OWL takes, so each is a method.
    tileClass(tile) {
        const on = this.state.stage === tile.key;
        return `o_fw_ro_tone_${tile.tone}${on ? " o_fw_ro_tile_on" : ""}`;
    }

    flagClass(key, on, none = false) {
        return `o_fw_ro_flag_${key}${on ? " o_fw_ro_chip_on" : ""}${none && !on ? " o_fw_ro_chip_none" : ""}`;
    }

    toothClass(tooth) {
        return `o_fw_ro_heat_${this.toothHeat(tooth)}${this.toothOn(tooth) ? " o_fw_ro_tooth_on" : ""}`;
    }

    cardClass(row) {
        return `o_fw_ro_edge_${row.stage}${row.x.late ? " o_fw_ro_card_late" : ""}`;
    }

    dueBoxClass(row) {
        const tone = this.dueTone(row);
        return tone === "late" ? "o_fw_ro_factbox_late" : tone === "today" ? "o_fw_ro_factbox_today" : "";
    }

    /** The journey's steps: done, the one it is waiting on, still to come. */
    journeyClass(steps, index) {
        if (steps[index].done) {
            return "o_fw_ro_j_done";
        }
        return steps.findIndex((step) => !step.done) === index ? "o_fw_ro_j_next" : "";
    }

    clearTeeth() {
        this.state.teeth = [];
        this.state.jaw = "";
        this.reset();
    }

    showMore() {
        this.state.shown += PAGE;
    }

    // ------------------------------------------------------------------ words
    dayWords(iso) {
        if (!iso) {
            return "";
        }
        const [year, month, day] = iso.split("-").map(Number);
        const date = new Date(year, month - 1, day);
        const sameYear = iso.slice(0, 4) === (this.today || "").slice(0, 4);
        return date.toLocaleDateString(undefined, sameYear
            ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "2-digit" });
    }

    dueWords(row) {
        const x = row.x;
        if (!row.due) {
            return "";
        }
        if (!x.open) {
            return _t("Due %s", this.dayWords(row.due));
        }
        if (x.dueIn < 0) {
            return x.dueIn === -1 ? _t("Late 1 day") : _t("Late %s days", -x.dueIn);
        }
        if (x.dueIn === 0) {
            return _t("Due today");
        }
        if (x.dueIn === 1) {
            return _t("Due tomorrow");
        }
        return _t("Due %s", this.dayWords(row.due));
    }

    dueTone(row) {
        const x = row.x;
        return x.late ? "late" : x.dueToday ? "today" : x.dueSoon ? "soon" : "plain";
    }

    /** "in 2 days", "Late 3 days", "Today" - the due date said from today. */
    dueRelative(row) {
        const x = row.x;
        if (!row.due || !x.open) {
            return "";
        }
        if (x.dueIn < 0) {
            return x.dueIn === -1 ? _t("Late 1 day") : _t("Late %s days", -x.dueIn);
        }
        if (x.dueIn === 0) {
            return _t("Today");
        }
        if (x.dueIn === 1) {
            return _t("Tomorrow");
        }
        return _t("in %s days", x.dueIn);
    }

    /** "6 of 13" once the order is read; the share of them until then. */
    labStepsWords(row, detail) {
        const jobs = (detail && detail.now) || [];
        const total = jobs.reduce((sum, job) => sum + job.total, 0);
        if (total) {
            return `${jobs.reduce((sum, job) => sum + job.done, 0)} / ${total}`;
        }
        return row.progress ? `${row.progress}%` : "—";
    }

    /** A job's steps as segments: done, the one it stands at, still to do. */
    segments(job) {
        const total = Math.max(1, Math.min(job.total || 1, 40));
        const done = Math.min(total, Math.round(((job.done || 0) / (job.total || 1)) * total));
        const out = [];
        for (let i = 0; i < total; i++) {
            out.push(i < done ? "done" : (i === done && !job.finished ? "now" : "todo"));
        }
        return out;
    }

    stageNote(row) {
        if (row.stage === "lab") {
            return row.where || "";
        }
        if (row.stage === "out") {
            return row.carrier ? _t("With %s", row.carrier) : "";
        }
        if (row.stage === "delivered") {
            return row.delivered_on ? this.dayWords(row.delivered_on) : "";
        }
        if (row.stage === "registered") {
            return _t("Waiting for the office");
        }
        return "";
    }

    who(row) {
        const bits = [];
        if (row.age) {
            bits.push(String(row.age));
        }
        if (row.gender) {
            bits.push(row.gender);
        }
        return bits.join(" ");
    }

    toothHeat(tooth) {
        const count = this.view.toothCounts[tooth] || 0;
        if (!count) {
            return 0;
        }
        return Math.max(1, Math.ceil((4 * count) / this.view.toothMax));
    }

    toothOn(tooth) {
        return this.state.teeth.includes(String(tooth));
    }

    /** `text` cut where the search words are, so the screen can mark them. */
    marked(text, field) {
        const scope = this.state.scope;
        const tokens = scope === "all" || scope === field ? this.tokens : [];
        if (!text || !tokens.length) {
            return [{ text: text || "", hit: false }];
        }
        const lower = text.toLowerCase();
        const spans = [];
        for (const token of tokens) {
            let at = lower.indexOf(token);
            while (at >= 0) {
                spans.push([at, at + token.length]);
                at = lower.indexOf(token, at + token.length);
            }
        }
        if (!spans.length) {
            return [{ text, hit: false }];
        }
        spans.sort((a, b) => a[0] - b[0]);
        const parts = [];
        let pos = 0;
        for (const [start, end] of spans) {
            if (start < pos) {
                continue;
            }
            if (start > pos) {
                parts.push({ text: text.slice(pos, start), hit: false });
            }
            parts.push({ text: text.slice(start, end), hit: true });
            pos = end;
        }
        if (pos < text.length) {
            parts.push({ text: text.slice(pos), hit: false });
        }
        return parts;
    }

    toothHit(tooth) {
        const scope = this.state.scope;
        return this.state.teeth.includes(tooth)
            || ((scope === "all" || scope === "teeth") && this.tokens.includes(tooth));
    }
}

registry.category("actions").add("lab_route_orders", LabRouteOrders);
