/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, proxy, signal, usePlugin, useProps } from "@odoo/owl";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { registry } from "@web/core/registry";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { useDebounced } from "@web/core/utils/timing";
import { _t } from "@web/core/l10n/translation";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { deserializeDate, serializeDate } from "@web/core/l10n/dates";
import { useLayoutEffect } from "@web/owl2/utils";

/**
 * The report viewer: one screen for every dynamic financial report.
 *
 * The server owns the numbers and their text; this component owns what the
 * reader is looking at - the filters, which lines are open, which figure is
 * being explained, the notes, the trends. Every change of filter is one call
 * that returns the whole report again; opening a line is one call that
 * returns its children. Nothing is computed here that the PDF or the workbook
 * could compute differently.
 */
// lines drawn at once: a statement of every customer is thousands of rows, and drawing
// them all held the screen for seconds
const PAGE_OF_LINES = 300;

export class FinReportViewer extends Component {
    static template = "ebshel_account_reports.Viewer";
    static components = { DateTimeInput };
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = usePlugin(NotificationPlugin);
        this.tableRef = signal.ref();
        const params = (this.props.action && this.props.action.params) || {};
        // back from an entry by the breadcrumb: the screen as the reader left it. The action
        // opened the report afresh and every filter set was gone. (client, 2026-12-14)
        const back = (this.props.state && this.props.state.finScreen) || null;
        this.back = back;
        this.reportKey = (back && back.reportKey) || params.report_key;
        this.state = proxy({
            loading: true,
            error: null,
            report: null,
            options: (back && back.options) || params.options || {},
            columns: [],
            lines: [],
            choices: { journals: [], analytic: [], partners: [], presets: [], comparison_modes: [], account_types: [] },
            annotations: {},
            savedViews: [],
            currency: null,
            canDesign: false,
            canAnnotate: false,
            menu: null,                 // which toolbar popover is open
            search: (back && back.search) || "",
            trends: {},
            explain: null,              // {title, accounts, partners, months}
            modal: null,                // {kind, ...}
            partnerQuery: "",
            partnerHits: [],
            busy: false,
            focus: null,                // keyboard cursor: line id
            unitLabel: "",
            periodText: "",
            reports: [],
            items: {},                  // line id -> the journal items opened under it
            movers: null,               // the "what changed" panel
            chart: false,
            selected: {},               // "line|col" -> value, for the totals bar
            help: false,
            full: false,
            display: this.loadDisplay(),
            draft: {},                  // the More filters panel, before Apply
            since: null,                // {at, changes: {line id: delta}}: what moved since the reader last looked
            pick: null,                 // a list filter being chosen: {key, ids, query, hits, loading}
            acct: null,                 // the account filter being chosen: {query, hits}
            wideQ: {},                  // what is typed in each list of the wider filters
            fiscal: null,               // the fiscal years around the period, for its shortcuts
            pins: [],                   // line ids kept in sight above the table
            collapsed: (back && back.collapsed) || {}, // heading line id -> true: its accounts are folded away on the screen
            took: 0,                    // seconds the last reading took, as the reader felt it
            exporter: null,             // the export panel: {format, scope, orientation, filters, notes, preview}
            refreshing: false,          // a reload under a report already on the screen
            limit: PAGE_OF_LINES,       // how many lines are drawn; the rest come as the reader scrolls
        });
        this.loadToken = 0;
        this.countToken = 0;
        // what the action hands back when the reader returns by the breadcrumb
        useSetupAction({
            getLocalState: () => ({
                finScreen: {
                    reportKey: (this.state.report && this.state.report.key) || this.reportKey,
                    // plain copies: the screen's own objects go with it
                    options: JSON.parse(JSON.stringify(this.state.options)),
                    search: this.state.search,
                    collapsed: { ...this.state.collapsed },
                    limit: this.state.limit,
                    scroll: (this.tableRef() && this.tableRef().parentElement
                             && this.tableRef().parentElement.scrollTop) || 0,
                },
            }),
        });
        // the lines drawn and the place in them, once the report is back on the screen
        useLayoutEffect((loading, count) => {
            if (!this.back || loading || !count) {
                return;
            }
            const { scroll } = this.back;
            this.back = null;
            const wrap = this.tableRef() && this.tableRef().parentElement;
            if (wrap && scroll) {
                wrap.scrollTop = scroll;
            }
        }, () => [this.state.loading, this.state.lines.length, this.state.limit]);
        this.onDocClick = (ev) => {
            if (this.state.menu && !ev.target.closest(".o_efr_pop, .o_efr_popbtn")) {
                this.state.menu = null;
                this.state.pick = null;
                this.state.acct = null;
            }
        };
        this.onKey = (ev) => this.keyboard(ev);
        this.partnerSearch = useDebounced(() => this.loadPartnerHits(), 250);
        this.accountSearch = useDebounced(() => this.loadAccountHits(), 200);
        // the first column at the width the report asks for, whenever the table is drawn anew
        this.onResize = () => this.fitFirstColumn();
        useLayoutEffect(() => {
            this.fitFirstColumn();
        }, () => [this.state.report && this.state.report.key, this.state.columns.length, this.state.lines.length,
                  this.state.limit, this.state.display.density, !!this.state.movers, !!this.state.explain,
                  this.state.options.trend, this.state.options.share, this.state.loading]);
        // once a popover is drawn, it is pulled back inside the window
        useLayoutEffect((menu) => {
            if (menu) {
                this.fitPopover();
            }
        }, () => [this.state.menu]);
        // not awaited: the screen is drawn at once with the shape of what is coming, and fills
        // in when the ledger answers - awaiting here left it blank for as long as the query ran
        onWillStart(() => {
            this.load();
        });
        onMounted(() => {
            document.addEventListener("click", this.onDocClick);
            document.addEventListener("keydown", this.onKey);
            window.addEventListener("resize", this.onResize);
        });
        onWillUnmount(() => {
            window.removeEventListener("resize", this.onResize);
            document.removeEventListener("click", this.onDocClick);
            document.removeEventListener("keydown", this.onKey);
        });
    }

    // ------------------------------------------------------------------ loading
    async load() {
        const token = ++this.loadToken;
        const started = performance.now();
        if (this.state.report && this.state.lines.length) {
            this.state.refreshing = true;
        } else {
            this.state.loading = true;
        }
        this.state.error = null;
        try {
            // under a report already on the screen, what the filters can be set to, the list of
            // reports and the saved views are already here: only the figures are asked for
            const lean = !!this.state.report;
            const data = lean
                ? await this.orm.call("ebshel.fin.report", "get_report_data", [[this.state.report.id]], { options: this.state.options, lean: true })
                : await this.orm.call("ebshel.fin.report", "open_by_key", [this.reportKey], { options: this.state.options });
            if (token !== this.loadToken) {
                return;
            }
            this.state.report = data.report;
            this.state.options = data.options;
            this.state.columns = data.columns;
            for (const l of data.lines) {
                if (l.kind === "group" && this.state.collapsed[l.id]) {
                    l.unfolded = false;
                }
            }
            this.state.lines = data.lines;
            if (data.choices) {
                this.state.choices = data.choices;
            }
            this.state.annotations = data.annotations || {};
            if (data.saved_views) {
                this.state.savedViews = data.saved_views;
            }
            this.state.currency = data.currency;
            this.state.canDesign = data.can_design;
            this.state.canAnnotate = data.can_annotate;
            this.state.trends = {};
            this.state.explain = null;
            this.state.unitLabel = data.unit_label || "";
            this.state.periodText = data.period_label || "";
            this.state.fiscal = data.fiscal || this.state.fiscal;
            if (data.reports) {
                this.state.reports = data.reports;
            }
            this.state.items = {};
            this.state.selected = {};
            this.state.limit = this.back ? Math.max(PAGE_OF_LINES, this.back.limit || 0) : PAGE_OF_LINES;
            this.state.took = (performance.now() - started) / 1000;
            this.state.pins = this.readPins();
            this.compareWithLastLook();
            if (this.state.movers) {
                this.loadMovers();
            }
            if (this.state.options.trend) {
                this.loadTrends();
            }
        } catch (error) {
            this.state.error = (error && error.data && error.data.message) || String(error);
        } finally {
            if (token === this.loadToken) {
                this.state.loading = false;
                this.state.refreshing = false;
            }
        }
    }

    reload(patch) {
        this.state.options = { ...this.state.options, ...patch };
        this.state.menu = null;
        return this.load();
    }

    get rid() {
        return this.state.report ? [this.state.report.id] : null;
    }

    get amountColumns() {
        return this.state.columns.filter((c) => c.type !== "growth");
    }

    get isSingle() {
        return this.state.report && this.state.report.date_mode === "single";
    }

    // The company's date format (Settings > Accounting > Dynamic Reports), sent with the
    // report; the pickers used to be fixed at dd/MM/yyyy whatever the company wrote.
    get dateFormat() {
        return (this.state.report && this.state.report.date_format) || "dd/MM/yyyy";
    }

    deserialize(iso) {
        return deserializeDate(iso);
    }

    // ------------------------------------------------------------------ filters
    dateValue(key) {
        const iso = this.state.options.date && this.state.options.date[key];
        return iso ? deserializeDate(iso) : false;
    }

    onDate(key, value) {
        if (!value || !value.isValid) {
            return;
        }
        const date = { ...this.state.options.date, [key]: serializeDate(value), preset: "custom" };
        this.reload({ date });
    }

    setPreset(preset) {
        this.reload({ date: { ...this.state.options.date, preset } });
    }

    shift(steps) {
        const d = this.state.options.date;
        const from = deserializeDate(d.from), to = deserializeDate(d.to);
        const whole = from.day === 1 && to.hasSame(to.endOf("month"), "day");
        let nf, nt;
        if (whole) {
            const months = (to.year - from.year) * 12 + to.month - from.month + 1;
            nf = from.plus({ months: months * steps });
            nt = nf.plus({ months }).minus({ days: 1 });
        } else {
            const span = to.diff(from, "days").days + 1;
            nf = from.plus({ days: span * steps });
            nt = to.plus({ days: span * steps });
        }
        this.reload({ date: { preset: "custom", from: serializeDate(nf), to: serializeDate(nt) } });
    }

    setComparison(mode) {
        this.reload({ comparison: { ...this.state.options.comparison, mode } });
    }

    setPeriods(n) {
        const periods = Math.max(1, Math.min(12, parseInt(n) || 1));
        this.reload({ comparison: { ...this.state.options.comparison, periods } });
    }

    toggleIn(key, id) {
        const current = this.state.options[key] || [];
        const next = current.includes(id) ? current.filter((i) => i !== id) : [...current, id];
        this.state.options = { ...this.state.options, [key]: next };
    }

    applyMenu() {
        this.load();
        this.state.menu = null;
    }

    clearKey(key) {
        this.reload({ [key]: [] });
    }

    toggleFlag(key) {
        this.reload({ [key]: !this.state.options[key] });
    }

    setExtra(key, value) {
        this.reload({ [key]: value });
    }

    toggleExtraMulti(key, value) {
        const current = this.state.options[key] || [];
        const next = current.includes(value) ? current.filter((v) => v !== value) : [...current, value];
        this.reload({ [key]: next });
    }

    onAccountsQuery(ev) {
        if (ev.key === "Enter") {
            this.reload({ accounts_query: ev.target.value });
        }
    }

    async searchPartners(ev) {
        this.state.partnerQuery = ev.target.value;
        if (this.state.partnerQuery.length < 2) {
            this.state.partnerHits = [];
            return;
        }
        const hits = await this.orm.call("res.partner", "name_search", [this.state.partnerQuery], { limit: 8 });
        this.state.partnerHits = hits.map(([id, name]) => ({ id, name }));
    }

    addPartner(hit) {
        if (!(this.state.options.partners || []).includes(hit.id)) {
            this.state.choices.partners = [...this.state.choices.partners, hit];
            this.reload({ partners: [...(this.state.options.partners || []), hit.id] });
        }
        this.state.partnerQuery = "";
        this.state.partnerHits = [];
    }

    removePartner(id) {
        this.reload({ partners: (this.state.options.partners || []).filter((i) => i !== id) });
    }

    partnerName(id) {
        const p = this.state.choices.partners.find((x) => x.id === id);
        return p ? p.name : "#" + id;
    }

    openMenu(name) {
        this.state.menu = this.state.menu === name ? null : name;
    }

    /**
     * The first column takes what the figures leave. A report may ask for a share of that
     * (the aged reports ask for seven eighths): the width it would have is measured, the
     * share is set, and what it gives up goes to the figures.
     */
    // ------------------------------------------------------------------ the splitter
    get splitKey() {
        return `ebshel_fin_namew:${this.state.report ? this.state.report.key : ""}`;
    }

    savedSplit() {
        try {
            const w = parseInt(window.localStorage.getItem(this.splitKey) || "", 10);
            return Number.isFinite(w) && w > 0 ? w : null;
        } catch {
            return null;
        }
    }

    /** The name column at `width` px, and remembered for this report on this browser. */
    applySplit(width, save) {
        const table = this.tableRef();
        if (!table) {
            return;
        }
        const wrap = table.closest(".o_efr_table_wrap");
        const most = Math.max(200, Math.round((wrap ? wrap.clientWidth : window.innerWidth) * 0.75));
        const w = Math.round(Math.min(Math.max(width, 120), most));
        table.style.setProperty("--efr-name-w", w + "px");
        table.style.setProperty("--efr-name-min", w + "px");
        if (save) {
            try {
                window.localStorage.setItem(this.splitKey, String(w));
            } catch {
                // the width lasts as long as the page
            }
        }
        return w;
    }

    /** Drag the divider between the names and the figures. */
    startSplit(ev) {
        if (ev.button !== undefined && ev.button !== 0) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        const handle = ev.currentTarget;
        const head = handle.closest("th");
        const table = this.tableRef();
        const startX = ev.clientX;
        const startW = head.getBoundingClientRect().width;
        let last = startW;
        table.classList.add("o_efr_splitting");
        handle.setPointerCapture && handle.setPointerCapture(ev.pointerId);
        const move = (e) => {
            last = this.applySplit(startW + (e.clientX - startX), false) || last;
        };
        const up = () => {
            handle.removeEventListener("pointermove", move);
            handle.removeEventListener("pointerup", up);
            handle.removeEventListener("pointercancel", up);
            table.classList.remove("o_efr_splitting");
            this.applySplit(last, true);
        };
        handle.addEventListener("pointermove", move);
        handle.addEventListener("pointerup", up);
        handle.addEventListener("pointercancel", up);
    }

    /** As wide as the longest name on the screen needs - no wider. */
    fitNames(ev) {
        if (ev) {
            ev.preventDefault();
            ev.stopPropagation();
        }
        const table = this.tableRef();
        if (!table) {
            return;
        }
        let need = 0;
        for (const cell of table.querySelectorAll("tbody td.o_efr_name")) {
            const label = cell.querySelector(".o_efr_label, .o_efr_parts");
            if (!label) {
                continue;
            }
            const left = label.getBoundingClientRect().left - cell.getBoundingClientRect().left;
            const marks = cell.querySelector(".o_efr_marks");
            need = Math.max(need, left + label.scrollWidth + (marks ? marks.getBoundingClientRect().width + 8 : 0) + 18);
        }
        if (need) {
            this.applySplit(need, true);
        }
    }

    resetSplit() {
        try {
            window.localStorage.removeItem(this.splitKey);
        } catch {
            // nothing was kept
        }
        this.fitFirstColumn();
    }

    get hasSplit() {
        return this.savedSplit() !== null;
    }

    fitFirstColumn() {
        const table = this.tableRef();
        if (!table) {
            return;
        }
        table.style.removeProperty("--efr-name-w");
        table.style.removeProperty("--efr-name-share");
        table.style.removeProperty("--efr-name-min");
        const saved = window.innerWidth >= 768 ? this.savedSplit() : null;
        if (saved) {
            this.applySplit(saved, false);      // the reader's own width beats the report's
            return;
        }
        const share = (this.state.report && this.state.report.first_column) || 1;
        const head = table.querySelector("th.o_efr_th_name");
        if (share === 1 || !head || window.innerWidth < 768) {
            return;                     // on a phone the column is already as narrow as a name allows
        }
        const usual = head.getBoundingClientRect().width;
        table.style.setProperty("--efr-name-share", String(share));
        table.style.setProperty("--efr-name-w", Math.round(usual * share) + "px");
    }

    /** A popover hangs from its button; near the right edge it is pulled back into the window. */
    fitPopover() {
        const el = document.querySelector(".o_efr .o_efr_pop");
        if (!el || window.innerWidth < 768) {
            return;                     // on a phone a popover is a sheet, laid out by the stylesheet
        }
        el.style.transform = "";
        const box = el.getBoundingClientRect();
        const over = box.right - (window.innerWidth - 8);
        if (over > 0) {
            el.style.transform = `translateX(${-Math.min(over, Math.max(0, box.left - 8))}px)`;
        } else if (box.left < 8) {
            el.style.transform = `translateX(${8 - box.left}px)`;
        }
    }

    get periodLabel() {
        return this.state.periodText || (this.state.columns.length ? this.state.columns[0].label : "");
    }

    presetLabel(key) {
        const found = (this.state.choices.presets || []).find((p) => p[0] === key);
        return found ? found[1] : key;
    }

    comparisonLabel() {
        const mode = this.state.options.comparison && this.state.options.comparison.mode;
        const found = (this.state.choices.comparison_modes || []).find((m) => m[0] === mode);
        return found ? found[1] : _t("Compare");
    }

    // ------------------------------------------------------------------ lines
    /** The lines on the screen now: the first page of what the search leaves, grown by scrolling. */
    get shownLines() {
        const all = this.visibleLines;
        return all.length > this.state.limit ? all.slice(0, this.state.limit) : all;
    }

    /** Nothing but a total of nothing: the report has nothing to say. */
    get isEmpty() {
        return !this.visibleLines.some((l) => l.kind !== "total");
    }

    get linesLeft() {
        return Math.max(0, this.visibleLines.length - this.state.limit);
    }

    showMoreLines() {
        this.state.limit += PAGE_OF_LINES;
    }

    onTableScroll(ev) {
        const el = ev.target;
        if (this.linesLeft && el.scrollTop + el.clientHeight > el.scrollHeight - 600) {
            this.showMoreLines();
        }
    }

    cellClass(line, cell, index) {
        const cls = ["o_efr_cell", "o_efr_c_" + cell.display];
        if (cell.class) cls.push("o_efr_" + cell.class);
        if (cell.drill) cls.push("o_efr_drill");
        if (cell.value < 0) cls.push("o_efr_neg");
        if (cell.value === 0 && cell.display === "amount" && !line.bold) cls.push("o_efr_zero");
        if (this.isSelected(line, index)) cls.push("o_efr_sel");
        return cls.join(" ");
    }

    get visibleLines() {
        return this.withoutFolded(this.searchedLines);
    }

    /** Out of the lines, those under a heading folded on the screen. */
    withoutFolded(lines) {
        const folded = this.state.collapsed;
        if (!Object.keys(folded).length) {
            return lines;
        }
        const hidden = new Set();
        return lines.filter((l) => {
            if (l.parent_id && (folded[l.parent_id] || hidden.has(l.parent_id))) {
                hidden.add(l.id);
                return false;
            }
            return true;
        });
    }

    get searchedLines() {
        const q = this.state.search.trim().toLowerCase();
        if (!q) {
            return this.state.lines;
        }
        const byId = new Map(this.state.lines.map((l) => [l.id, l]));
        const keep = new Set();
        for (const line of this.state.lines) {
            if (line.name.toLowerCase().includes(q)) {
                let cur = line;
                while (cur) {
                    keep.add(cur.id);
                    cur = cur.parent_id ? byId.get(cur.parent_id) : null;
                }
            }
        }
        for (const line of this.state.lines) {
            if (line.parent_id && keep.has(line.parent_id) && byId.get(line.parent_id).name.toLowerCase().includes(q)) {
                keep.add(line.id);
            }
        }
        return this.state.lines.filter((l) => keep.has(l.id));
    }

    async toggle(line) {
        if (!line.unfoldable) {
            return;
        }
        if (line.kind === "group") {
            // a heading folds on the screen: its accounts are already here, nothing is read again
            if (this.state.collapsed[line.id]) {
                delete this.state.collapsed[line.id];
                line.unfolded = true;
            } else {
                this.state.collapsed[line.id] = true;
                line.unfolded = false;
            }
            return;
        }
        if (line.unfolded) {
            const ids = new Set([line.id]);
            const rest = [];
            for (const l of this.state.lines) {
                if (l.parent_id && ids.has(l.parent_id)) {
                    ids.add(l.id);
                } else {
                    rest.push(l);
                }
            }
            this.state.lines = rest;
            line.unfolded = false;
            if (line.held) {
                // folded again, a section carries its own total
                line.columns = line.held;
                line.held = null;
                line.total_last = false;
            }
            this.state.options.expanded = (this.state.options.expanded || []).filter((i) => i !== line.id);
            return;
        }
        const res = await this.orm.call("ebshel.fin.report", "expand_line", [this.rid], {
            options: this.state.options, line_id: line.id, offset: 0,
        });
        const at = this.state.lines.indexOf(line);
        // the next page starts after the entries shown: an opening row is not one of them, and not
        // every heading has one - a journal or a day counted one too few and repeated an entry
        const extra = res.has_more
            ? [...res.lines, { id: line.id + ":more", parent_id: line.id, name: res.more_label || _t("Load more…"), level: line.level + 1,
                              kind: "more", columns: [], unfoldable: false,
                              offset: res.lines.filter((l) => l.kind !== "initial").length }]
            : res.lines;
        if (res.totals_last) {
            extra.push({ ...line, id: line.id + ":total", total_of: line.id, parent_id: line.id, name: _t("Total %s", line.name),
                         bold: true, kind: "total", unfoldable: false, unfolded: false,
                         columns: line.columns.map((c) => ({ ...c })) });
            line.held = line.columns;
            line.columns = line.columns.map(() => ({ value: null, text: "", display: "text" }));
            line.total_last = true;
        }
        this.state.lines.splice(at + 1, 0, ...extra);
        line.unfolded = true;
        this.state.options.expanded = [...(this.state.options.expanded || []), line.id];
        if (this.state.options.trend) {
            this.loadTrends(res.lines.map((l) => l.id));
        }
    }

    async loadMore(more) {
        const parent = this.state.lines.find((l) => l.id === more.parent_id);
        const res = await this.orm.call("ebshel.fin.report", "expand_line", [this.rid], {
            options: this.state.options, line_id: more.parent_id, offset: more.offset,
        });
        const at = this.state.lines.indexOf(more);
        const rows = res.lines.filter((l) => l.kind !== "initial");
        this.state.lines.splice(at, 1, ...rows);
        if (res.has_more) {
            this.state.lines.splice(at + rows.length, 0, { ...more, offset: more.offset + rows.length, name: res.more_label || more.name });
        }
        if (parent && this.state.options.trend) {
            this.loadTrends(rows.map((l) => l.id));
        }
    }

    unfoldAll() {
        this.reload({ unfold_all: !this.state.options.unfold_all, expanded: [] });
    }

    /**
     * A click on a figure opens the journal items behind it, in place.
     * Shift+click adds the figure to the totals bar; Ctrl/Cmd+click opens the list view.
     */
    async drill(line, col, ev) {
        ev.stopPropagation();
        const index = line.columns.indexOf(col);
        if (ev.shiftKey) {
            this.select(line, col, index);
            return;
        }
        if (!col.drill) {
            return;
        }
        const colKey = this.state.columns[index].key;
        if (ev.ctrlKey || ev.metaKey) {
            return this.openList(line, colKey);
        }
        return this.openItems(line, colKey);
    }

    async openList(line, colKey) {
        const action = await this.orm.call("ebshel.fin.report", "get_drill_action", [this.rid], {
            options: this.state.options, line_id: this.sourceId(line), column_key: colKey,
        });
        if (action) {
            this.action.doAction(action);
        }
    }

    // ------------------------------------------------------------------ journal items, in place
    /** The id the server knows a line by: a total stands for the section it closes. */
    sourceId(line) {
        return line.total_of || line.id;
    }

    canOpenItems(line) {
        return !["more", "move_line", "open_item", "initial", "header"].includes(line.kind)
            && (line.columns || []).some((c) => c.drill);
    }

    /** Which figure the Items button opens: the line's total where it has one, else the first
     *  figure that is not nothing - on an aged report the first bucket is usually empty, and
     *  a ledger's opening is what came before the period, not what happened in it. */
    firstDrillKey(line) {
        const cols = line.columns || [];
        const keyAt = (i) => (this.state.columns[i] || {}).key;
        // a report may name the column its Items stand for (a ledger: the period, not the opening)
        let index = cols.findIndex((c, i) => c.drill && (this.state.columns[i] || {}).items);
        if (index < 0) index = cols.findIndex((c, i) => c.drill && c.value && keyAt(i) === "total");
        if (index < 0) index = cols.findIndex((c) => c.drill && c.value);
        if (index < 0) index = cols.findIndex((c) => c.drill);
        return index >= 0 ? keyAt(index) : null;
    }

    itemColumns(line) {
        return this.state.columns.filter((c, i) => line.columns[i] && line.columns[i].drill);
    }

    async toggleItems(line, ev) {
        if (ev) {
            ev.stopPropagation();
        }
        const open = this.state.items[line.id];
        if (open) {
            delete this.state.items[line.id];
            return;
        }
        const key = this.firstDrillKey(line);
        if (key) {
            await this.openItems(line, key);
        }
    }

    async openItems(line, colKey) {
        const current = this.state.items[line.id];
        if (current && current.colKey === colKey) {
            delete this.state.items[line.id];
            return;
        }
        this.state.items[line.id] = { colKey, rows: [], total: 0, loading: true, search: "", order: "date desc",
                                      sums: {}, title: line.name, has_more: false };
        await this.fetchItems(line, false);
    }

    async fetchItems(line, more) {
        const it = this.state.items[line.id];
        if (!it) {
            return;
        }
        it.loading = true;
        try {
            const res = await this.orm.call("ebshel.fin.report", "get_items", [this.rid], {
                options: this.state.options, line_id: this.sourceId(line), column_key: it.colKey,
                offset: more ? it.rows.length : 0, limit: 40, search: it.search, order: it.order,
            });
            const live = this.state.items[line.id];
            if (!live) {
                return;
            }
            if (res.other_model) {
                delete this.state.items[line.id];
                return this.openList(line, it.colKey);
            }
            live.rows = more ? [...live.rows, ...res.rows] : res.rows;
            live.total = res.total;
            live.sums = res.sums;
            live.has_more = res.has_more;
            live.title = res.title || line.name;
        } finally {
            if (this.state.items[line.id]) {
                this.state.items[line.id].loading = false;
            }
        }
    }

    onItemsSearch(line, ev) {
        if (ev.key === "Enter") {
            this.state.items[line.id].search = ev.target.value;
            this.fetchItems(line, false);
        }
    }

    setItemsOrder(line, ev) {
        this.state.items[line.id].order = ev.target.value;
        this.fetchItems(line, false);
    }

    setItemsColumn(line, colKey) {
        const it = this.state.items[line.id];
        if (it.colKey !== colKey) {
            it.colKey = colKey;
            this.fetchItems(line, false);
        }
    }

    openEntry(row, ev) {
        if (ev) {
            ev.stopPropagation();
        }
        this.action.doAction({ type: "ir.actions.act_window", res_model: "account.move", res_id: row.move_id,
                               views: [[false, "form"]], target: "current" });
    }

    closeItems(line) {
        delete this.state.items[line.id];
    }

    openRecord(line, ev) {
        ev.stopPropagation();
        if (!line.model || !line.res_id) {
            return;
        }
        this.action.doAction({ type: "ir.actions.act_window", res_model: line.model, res_id: line.res_id,
                               views: [[false, "form"]], target: "current" });
    }

    /** What went wrong, in words, from whatever a call threw. */
    errorText(error) {
        return (error && error.data && error.data.message) || (error && error.message) || String(error);
    }

    async explain(line, col, ev) {
        ev.stopPropagation();
        const colKey = this.state.columns[line.columns.indexOf(col)].key;
        this.state.movers = null;
        this.state.explain = { loading: true, title: line.name, retry: () => this.explain(line, col, { stopPropagation() {} }) };
        let data;
        try {
            data = await this.orm.call("ebshel.fin.report", "explain_cell", [this.rid], {
                options: this.state.options, line_id: this.sourceId(line), column_key: colKey,
            });
        } catch (error) {
            // a panel left on its spinner for good is worse than one that says what happened
            if (this.state.explain) {
                this.state.explain = { ...this.state.explain, loading: false, failed: this.errorText(error) };
            }
            return;
        }
        if (!this.state.explain) {
            return;
        }
        if (!data || !Object.keys(data).length) {
            this.state.explain = null;
            this.notification.add(_t("Nothing to break down for this line."), { type: "info" });
            return;
        }
        this.state.explain = { loading: false, ...data };
    }

    retryExplain() {
        const retry = this.state.explain && this.state.explain.retry;
        if (retry) {
            retry();
        }
    }

    barWidth(item, items) {
        const top = Math.max(...items.map((i) => Math.abs(i.value)), 1);
        return Math.round(Math.abs(item.value) / top * 100);
    }

    // ------------------------------------------------------------------ trends
    async loadTrends(ids) {
        const want = (ids || this.state.lines.map((l) => l.id)).filter(
            (id) => ["sum", "account", "partner", "line"].includes((this.state.lines.find((l) => l.id === id) || {}).kind)
                || id.startsWith("ln:") || id.startsWith("ac:"));
        if (!want.length) {
            return;
        }
        try {
            const trends = await this.orm.call("ebshel.fin.report", "get_trends", [this.rid], {
                options: this.state.options, line_ids: want.slice(0, 200),
            });
            this.state.trends = { ...this.state.trends, ...trends };
        } catch {
            // the trend is an extra: without it the lines are still right
        }
    }

    spark(points) {
        // An SVG path of bars, 12 months: up for positive, down for negative.
        const w = 4, gap = 2, h = 18, mid = 9;
        const top = Math.max(...points.map((p) => Math.abs(p.value)), 1);
        return points.map((p, i) => {
            const bh = Math.max(1, Math.round(Math.abs(p.value) / top * mid));
            const y = p.value >= 0 ? mid - bh : mid;
            return { x: i * (w + gap), y, h: bh, w, neg: p.value < 0, title: `${p.label}: ${p.value}` };
        });
    }

    // ------------------------------------------------------------------ notes
    notesFor(line) {
        return this.state.annotations[line.id] || [];
    }

    openNote(line, ev) {
        ev.stopPropagation();
        this.state.modal = { kind: "note", line, text: "" };
    }

    async saveNote() {
        const m = this.state.modal;
        if (!m.text.trim()) {
            return;
        }
        await this.orm.call("ebshel.fin.report.annotation", "add_note", [this.rid[0], m.line.id, m.text.trim()], {
            line_name: m.line.name,
        });
        this.state.modal = null;
        await this.refreshNotes();
    }

    async refreshNotes() {
        // only the notes: reading the whole report again recomputed every figure to redraw a bubble
        this.state.annotations = (await this.orm.call("ebshel.fin.report", "get_annotations", [this.rid])) || {};
        return this.state.annotations;
    }

    async deleteNote(note, ev) {
        ev.stopPropagation();
        await this.orm.unlink("ebshel.fin.report.annotation", [note.id]);
        await this.refreshNotes();
    }

    // ------------------------------------------------------------------ views & exports
    openSave() {
        this.state.modal = { kind: "save", name: "", shared: false, is_default: false };
    }

    async saveView() {
        const m = this.state.modal;
        if (!m.name.trim()) {
            return;
        }
        const id = await this.orm.call("ebshel.fin.report.view", "save_view", [this.rid[0], m.name.trim(), this.state.options], {
            shared: m.shared, is_default: m.is_default,
        });
        // the reload below is a lean one that does not send the saved views again: the new view
        // is added here, or the Views menu kept saying "None yet" until the report was reopened
        const options = { ...this.state.options };
        delete options.expanded;
        const views = this.state.savedViews.map((v) => (m.is_default && v.mine ? { ...v, is_default: false } : v));
        views.push({ id, name: m.name.trim(), shared: !!m.shared, mine: true, is_default: !!m.is_default, options });
        views.sort((a, b) => a.name.localeCompare(b.name));
        this.state.savedViews = views;
        this.state.modal = null;
        this.notification.add(_t("View saved."), { type: "success" });
        await this.load();
    }

    applyView(view) {
        this.state.menu = null;
        this.state.options = { ...this.state.options, ...view.options, expanded: [] };
        this.load();
    }

    async deleteView(view, ev) {
        ev.stopPropagation();
        await this.orm.unlink("ebshel.fin.report.view", [view.id]);
        this.state.savedViews = this.state.savedViews.filter((v) => v.id !== view.id);
    }

    // ------------------------------------------------------------------ since the last look
    /** What a reading is known by: the report, its period and everything that narrows it. */
    get lookKey() {
        const o = this.state.options;
        const narrow = ["journals", "journal_types", "partners", "partner_categories", "salespeople", "teams", "product_categories",
                        "analytic", "accounts_query", "label", "amount_min", "amount_max", "unreconciled", "posted_only"]
            .map((k) => JSON.stringify(o[k] ?? null)).join("|");
        return `ebshel_fin_look:${this.state.report.key}:${o.date.from}:${o.date.to}:${(o.companies || []).join(",")}:${narrow}`;
    }

    figureOf(line) {
        const cell = (line.columns || []).find((c) => c.display === "amount" && c.value !== null && c.value !== undefined);
        return cell ? cell.value : null;
    }

    snapshot() {
        const values = {};
        for (const line of this.state.lines) {
            const v = this.figureOf(line);
            if (v !== null && !line.parts && line.kind !== "more") {
                values[line.id] = v;
            }
        }
        return { at: new Date().toISOString(), values };
    }

    /**
     * The figures as the reader last saw them are kept in the browser; what differs now
     * is marked. The first look at a period has nothing to compare with and is only
     * remembered. "Seen" makes the present the new last look.
     */
    compareWithLastLook() {
        this.state.since = null;
        if (!this.state.report) {
            return;
        }
        let last = null;
        try {
            last = JSON.parse(window.localStorage.getItem(this.lookKey) || "null");
        } catch {
            last = null;
        }
        if (!last || !last.values) {
            this.markSeen();
            return;
        }
        const changes = {};
        for (const line of this.state.lines) {
            const now = this.figureOf(line);
            const was = last.values[line.id];
            if (now !== null && was !== undefined && Math.abs(now - was) >= 0.005) {
                changes[line.id] = now - was;
            }
        }
        if (Object.keys(changes).length) {
            this.state.since = { at: last.at, changes, count: Object.keys(changes).length };
        } else {
            this.markSeen();
        }
    }

    markSeen() {
        this.state.since = null;
        try {
            window.localStorage.setItem(this.lookKey, JSON.stringify(this.snapshot()));
        } catch {
            // private mode or a full store: the next look simply has nothing to compare with
        }
    }

    get sinceWhen() {
        if (!this.state.since) {
            return "";
        }
        const at = new Date(this.state.since.at);
        return at.toLocaleString(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
    }

    changeOf(line, index) {
        if (!this.state.since) {
            return null;
        }
        const first = (line.columns || []).findIndex((c) => c.display === "amount" && c.value !== null && c.value !== undefined);
        const delta = this.state.since.changes[line.id];
        if (delta === undefined || index !== first) {
            return null;
        }
        return { up: delta > 0, text: (delta > 0 ? "+" : "−") + this.number(Math.abs(delta)) };
    }

    // ------------------------------------------------------------------ figures kept in sight
    get pinKey() {
        return `ebshel_fin_pins:${this.state.report ? this.state.report.key : ""}`;
    }

    readPins() {
        try {
            const pins = JSON.parse(window.localStorage.getItem(this.pinKey) || "[]");
            return Array.isArray(pins) ? pins : [];
        } catch {
            return [];
        }
    }

    isPinned(line) {
        return this.state.pins.includes(line.id);
    }

    togglePin(line, ev) {
        if (ev) {
            ev.stopPropagation();
        }
        this.state.pins = this.isPinned(line) ? this.state.pins.filter((id) => id !== line.id) : [...this.state.pins, line.id].slice(-6);
        try {
            window.localStorage.setItem(this.pinKey, JSON.stringify(this.state.pins));
        } catch {
            // the pins last as long as the page
        }
    }

    /** The pinned lines that this reading holds, with the figure of each column that has one. */
    get pinned() {
        const out = [];
        for (const id of this.state.pins) {
            const line = this.state.lines.find((l) => l.id === id);
            if (!line) {
                continue;
            }
            const source = line.total_last ? this.state.lines.find((l) => l.total_of === id) || line : line;
            const cells = (source.columns || []).map((c, i) => ({ ...c, label: (this.state.columns[i] || {}).label, index: i }))
                .filter((c) => c.text);
            if (cells.length) {
                out.push({ id, line, name: line.name, main: cells[0], rest: cells.slice(1, 3), change: this.changeOf(source, cells[0].index) });
            }
        }
        return out;
    }

    goToLine(id) {
        // a line under a folded heading is brought out: the headings above it open again
        const byId = new Map(this.state.lines.map((l) => [l.id, l]));
        for (let up = byId.get(id); up && up.parent_id; up = byId.get(up.parent_id)) {
            if (this.state.collapsed[up.parent_id]) {
                delete this.state.collapsed[up.parent_id];
                const head = byId.get(up.parent_id);
                if (head) {
                    head.unfolded = true;
                }
            }
        }
        const at = this.visibleLines.findIndex((l) => l.id === id);
        if (at >= this.state.limit) {
            this.state.limit = at + PAGE_OF_LINES;
        }
        this.state.focus = id;
        requestAnimationFrame(() => {
            const row = this.tableRef() && this.tableRef().querySelector(`[data-line="${CSS.escape(id)}"]`);
            if (row) {
                row.scrollIntoView({ block: "center" });
            }
        });
    }

    // ------------------------------------------------------------------ out of the screen
    exportPrefs() {
        const base = { format: "xlsx", scope: "screen", orientation: "auto", filters: true, notes: true };
        try {
            const kept = JSON.parse(window.localStorage.getItem("ebshel_fin_export") || "{}");
            const prefs = { ...base, ...kept };
            if (!["xlsx", "pdf", "csv", "copy"].includes(prefs.format)) prefs.format = base.format;
            if (!["screen", "summary", "full"].includes(prefs.scope)) prefs.scope = base.scope;
            if (!["auto", "portrait", "landscape"].includes(prefs.orientation)) prefs.orientation = base.orientation;
            return prefs;
        } catch {
            return base;
        }
    }

    openExport(format) {
        this.state.menu = null;
        const prefs = this.exportPrefs();
        this.state.exporter = { ...prefs, format: format || prefs.format, preview: null, counting: false, busy: false };
        this.countExport();
    }

    closeExport() {
        if (this.state.exporter && !this.state.exporter.busy) {
            this.state.exporter = null;
        }
    }

    setExport(key, value) {
        const x = this.state.exporter;
        x[key] = value;
        try {
            window.localStorage.setItem("ebshel_fin_export", JSON.stringify(
                { format: x.format, scope: x.scope, orientation: x.orientation, filters: x.filters, notes: x.notes }));
        } catch {
            // private mode: the choice lasts as long as the panel
        }
        if (key === "scope" || key === "orientation") {
            this.countExport();
        }
    }

    get exportLayout() {
        const x = this.state.exporter;
        // the search box and the folded headings are the screen's own: without them
        // "As on the screen" printed every account of a ledger searched for one
        // (client, 2026-12-14)
        return {
            scope: x.scope, orientation: x.orientation, filters: x.filters, notes: x.notes,
            search: this.state.search.trim(), collapsed: Object.keys(this.state.collapsed),
        };
    }

    async countExport() {
        const token = ++this.countToken;
        this.state.exporter.counting = true;
        try {
            const res = await this.orm.call("ebshel.fin.report", "get_export_preview", [this.rid],
                                            { options: this.state.options, layout: this.exportLayout });
            if (token === this.countToken && this.state.exporter) {
                this.state.exporter.preview = res;
            }
        } finally {
            if (token === this.countToken && this.state.exporter) {
                this.state.exporter.counting = false;
            }
        }
    }

    get exportFormats() {
        return [
            { key: "xlsx", tone: "green", icon: "fa-file-excel-o", name: _t("Excel"), text: _t("To work in, and to print") },
            { key: "pdf", tone: "red", icon: "fa-file-pdf-o", name: _t("PDF"), text: _t("To read and to send") },
            { key: "csv", tone: "blue", icon: "fa-file-text-o", name: _t("CSV"), text: _t("Plain rows, for another program") },
            { key: "copy", tone: "amber", icon: "fa-clipboard", name: _t("Copy"), text: _t("To paste into a sheet") },
        ];
    }

    get exportScopes() {
        return [
            { key: "screen", icon: "fa-desktop", name: _t("As on the screen"), text: _t("What you have unfolded") },
            { key: "summary", icon: "fa-compress", name: _t("Summary"), text: _t("Every line folded") },
            { key: "full", icon: "fa-expand", name: _t("Everything"), text: _t("Down to the entries") },
        ];
    }

    /** What the chosen export comes to, in words. */
    get exportSize() {
        const x = this.state.exporter, p = x.preview;
        if (!p) {
            return "";
        }
        const lines = p.lines.toLocaleString();
        if (x.format !== "pdf") {
            return p.lines === 1 ? _t("1 line") : _t("%s lines", lines);
        }
        const side = p.landscape ? _t("landscape") : _t("portrait");
        const shown = p.cut ? p.cap.toLocaleString() : lines;
        return p.pages === 1 ? _t("%(n)s lines · 1 page, %(side)s", { n: shown, side })
            : _t("%(n)s lines · about %(p)s pages, %(side)s", { n: shown, p: p.pages, side });
    }

    get exportTone() {
        return this.exportFormats.find((f) => f.key === this.state.exporter.format).tone;
    }

    get exportButton() {
        const x = this.state.exporter;
        // a hundred pages take the server a quarter of a minute: say so while it works,
        // a spinner alone looked like nothing happening (client, 2026-12-14)
        if (x.busy && x.format === "pdf") {
            const pages = x.preview && x.preview.pages;
            return pages > 20 ? _t("Making %s pages, about %s s…", pages, Math.max(5, Math.round(pages / 6)))
                : _t("Making the PDF…");
        }
        if (x.busy && x.format === "xlsx") {
            return _t("Making the workbook…");
        }
        const names = { xlsx: _t("Download the workbook"), pdf: _t("Make the PDF"), csv: _t("Download the CSV"), copy: _t("Copy the rows") };
        return names[x.format];
    }

    saveFile(name, blob) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = name;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
    }

    saveBase64(file) {
        const bytes = Uint8Array.from(atob(file.content), (c) => c.charCodeAt(0));
        this.saveFile(file.filename, new Blob([bytes], { type: file.mimetype }));
    }

    async runExport() {
        const x = this.state.exporter;
        if (!x || x.busy) {
            return;
        }
        x.busy = true;
        const args = { options: this.state.options, layout: this.exportLayout };
        try {
            if (x.format === "xlsx") {
                this.saveBase64(await this.orm.call("ebshel.fin.report", "export_xlsx", [this.rid], args));
            } else if (x.format === "pdf") {
                this.saveBase64(await this.orm.call("ebshel.fin.report", "export_pdf", [this.rid], args));
            } else {
                const res = await this.orm.call("ebshel.fin.report", "export_rows", [this.rid], args);
                if (x.format === "csv") {
                    const csv = res.rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\r\n");
                    this.saveFile(res.filename + ".csv", new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" }));
                } else {
                    const clean = (v) => String(v).replace(/[\t\n\r]+/g, " ");
                    const text = res.rows.map((r, i) => ["  ".repeat(res.levels[i] || 0) + clean(r[0]), ...r.slice(1).map(clean)].join("\t")).join("\n");
                    try {
                        await navigator.clipboard.writeText(text);
                        this.notification.add(_t("%s rows copied. Paste them into a sheet.", res.rows.length - 1), { type: "success" });
                    } catch {
                        this.notification.add(_t("The browser did not allow copying; take the CSV instead."), { type: "warning" });
                        return;
                    }
                }
            }
            this.state.exporter = null;
        } finally {
            if (this.state.exporter) {
                this.state.exporter.busy = false;
            }
        }
    }

    /** The journal items open under a line, as a sheet of their own. */
    async downloadItems(line) {
        const it = this.state.items[line.id];
        if (!it || it.saving) {
            return;
        }
        it.saving = true;
        try {
            const file = await this.orm.call("ebshel.fin.report", "export_items_xlsx", [this.rid], {
                options: this.state.options, line_id: this.sourceId(line), column_key: it.colKey, search: it.search, order: it.order,
            });
            this.saveBase64(file);
            if (file.total > file.items) {
                this.notification.add(_t("The sheet holds the first %(n)s of %(t)s items.", { n: file.items, t: file.total }), { type: "warning" });
            }
        } finally {
            if (this.state.items[line.id]) {
                this.state.items[line.id].saving = false;
            }
        }
    }

    schedule() {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: "ebshel.fin.report.schedule", views: [[false, "form"]],
            target: "new", context: { default_report_id: this.rid[0], default_name: this.state.report.name },
        });
    }

    design() {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: "ebshel.fin.report", res_id: this.rid[0],
            views: [[false, "form"]], target: "current",
        });
    }

    async sendStatements() {
        if (!window.confirm(_t("Email a PDF statement to every partner on this screen who has an email address?"))) {
            return;
        }
        this.state.busy = true;
        try {
            const res = await this.orm.call("ebshel.fin.report", "action_send_statements", [this.rid], { options: this.state.options });
            this.notification.add(_t("%s statement(s) sent, %s partner(s) without an email skipped.", res.sent, res.skipped), { type: "success" });
        } finally {
            this.state.busy = false;
        }
    }

    // ------------------------------------------------------------------ how it looks
    loadDisplay() {
        const base = { density: "cozy", bars: false, zebra: true, signs: true };
        try {
            return { ...base, ...JSON.parse(window.localStorage.getItem("ebshel_fin_display") || "{}") };
        } catch {
            return base;
        }
    }

    setDisplay(key, value) {
        this.state.display[key] = value;
        try {
            window.localStorage.setItem("ebshel_fin_display", JSON.stringify(this.state.display));
        } catch {
            // private mode: the choice lasts as long as the page
        }
    }

    get rootClass() {
        const d = this.state.display;
        return ["o_efr", "o_action", "d-flex", "flex-column", "o_efr_" + d.density, d.zebra ? "o_efr_zebra" : "",
                d.signs ? "o_efr_signs" : "", this.state.full ? "o_efr_full" : "",
                this.state.refreshing ? "o_efr_refreshing" : ""].join(" ");
    }

    get barTops() {
        // the largest leaf figure of each column: what a full bar stands for
        const tops = [];
        for (const line of this.visibleLines) {
            if (line.bold || !line.columns) {
                continue;
            }
            line.columns.forEach((c, i) => {
                if (c.display === "amount" && c.value) {
                    tops[i] = Math.max(tops[i] || 0, Math.abs(c.value));
                }
            });
        }
        return tops;
    }

    barStyle(line, cell, index) {
        if (!this.state.display.bars || line.bold || cell.display !== "amount" || !cell.value) {
            return "";
        }
        const top = this.barTops[index] || 0;
        if (!top) {
            return "";
        }
        const pct = Math.max(2, Math.round((Math.abs(cell.value) / top) * 100));
        const colour = cell.value < 0 ? "rgba(220, 38, 38, .14)" : "rgba(37, 99, 235, .14)";
        return `background-image: linear-gradient(to left, ${colour} ${pct}%, transparent ${pct}%);`;
    }

    get shareBase() {
        const code = this.state.report && this.state.report.share_code;
        return code ? this.state.lines.find((l) => l.code === code && (l.columns || []).some((c) => c.value !== null && c.value !== undefined)) : null;
    }

    shareText(line, cell, index) {
        if (!this.state.options.share || cell.display !== "amount" || cell.value === null || cell.value === undefined) {
            return "";
        }
        const base = this.shareBase;
        const b = base && base.columns[index] && base.columns[index].value;
        if (!b) {
            return "";
        }
        return ((cell.value / b) * 100).toFixed(1) + "%";
    }

    setUnit(unit) {
        this.reload({ unit });
    }

    toggleFull() {
        this.state.full = !this.state.full;
    }

    // ------------------------------------------------------------------ periods, quickly
    byMonth(count) {
        const d = this.state.options.date;
        const to = deserializeDate(d.to);
        const from = to.startOf("month");
        const end = to.endOf("month");
        this.reload({
            date: { preset: "custom", from: serializeDate(from), to: serializeDate(end) },
            comparison: { mode: "previous", periods: count - 1, from: null, to: null }, growth: false,
        });
    }

    // ------------------------------------------------------------------ a list filter, chosen before it is applied
    /**
     * Journals, analytic accounts and partners are chosen in their panel and applied
     * together: ticking one does not reload the report, and closing the panel without
     * applying leaves the report as it was.
     */
    openPick(key) {
        if (this.state.menu === key) {
            this.state.menu = null;
            return;
        }
        this.state.pick = { key, ids: [...(this.state.options[key] || [])], query: "", hits: null, loading: false,
                            exclude: !!this.state.options[`${key}_exclude`] };
        this.openMenu(key);
        if (key === "partners") {
            this.loadPartnerHits();
        }
    }

    pickHas(id) {
        return !!this.state.pick && this.state.pick.ids.includes(id);
    }

    pickToggle(id) {
        const ids = this.state.pick.ids;
        const at = ids.indexOf(id);
        if (at >= 0) {
            ids.splice(at, 1);
        } else {
            ids.push(id);
        }
    }

    /** All of a group on - or, when they all are already, off. */
    pickGroup(items) {
        const ids = items.map((i) => i.id);
        const allOn = ids.every((id) => this.pickHas(id));
        const kept = this.state.pick.ids.filter((id) => !ids.includes(id));
        this.state.pick.ids = allOn ? kept : [...kept, ...ids];
    }

    groupState(items) {
        const on = items.filter((i) => this.pickHas(i.id)).length;
        return on === 0 ? "none" : on === items.length ? "all" : "some";
    }

    pickClear() {
        this.state.pick.ids = [];
    }

    get pickChanges() {
        const p = this.state.pick;
        if (!p) {
            return 0;
        }
        const before = new Set(this.state.options[p.key] || []);
        const after = new Set(p.ids);
        let n = 0;
        for (const id of after) if (!before.has(id)) n++;
        for (const id of before) if (!after.has(id)) n++;
        // show these / leave these out: a change only while there is a list to turn round
        if (p.key === "partners" && p.ids.length && !!p.exclude !== !!this.state.options.partners_exclude) {
            n++;
        }
        return n;
    }

    /** Partners and Sales Routes: the list chosen is the one to show, or the one to leave out. */
    setPickExclude(exclude) {
        this.state.pick.exclude = exclude;
    }

    applyPick() {
        const p = this.state.pick;
        if (p.key === "partners") {
            const known = new Map((this.state.choices.partners || []).map((x) => [x.id, x]));
            for (const hit of p.hits || []) {
                if (p.ids.includes(hit.id)) {
                    known.set(hit.id, { id: hit.id, name: hit.name });
                }
            }
            this.state.choices.partners = [...known.values()];
        }
        this.state.pick = null;
        const patch = { [p.key]: [...p.ids] };
        if (p.key === "partners") {
            patch.partners_exclude = p.ids.length ? !!p.exclude : false;
        }
        this.reload(patch);
    }

    cancelPick() {
        this.state.pick = null;
        this.state.menu = null;
    }

    onPickQuery(ev) {
        this.state.pick.query = ev.target.value;
        if (this.state.pick.key === "partners") {
            this.partnerSearch();
        }
    }

    matches(q, ...texts) {
        q = (q || "").trim().toLowerCase();
        return !q || texts.some((t) => (t || "").toLowerCase().includes(q));
    }

    /** Journals by type, in the order the types are offered; the chosen ones first. */
    get journalGroups() {
        const p = this.state.pick;
        const labels = new Map((this.state.choices.journal_types || []).map(([k, v]) => [k, v]));
        const order = [...labels.keys()];
        const groups = new Map();
        for (const j of this.state.choices.journals || []) {
            if (!this.matches(p && p.query, j.code, j.name)) continue;
            if (!groups.has(j.type)) groups.set(j.type, []);
            groups.get(j.type).push(j);
        }
        return [...groups.entries()]
            .sort((a, b) => (order.indexOf(a[0]) + 99 * (order.indexOf(a[0]) < 0)) - (order.indexOf(b[0]) + 99 * (order.indexOf(b[0]) < 0)))
            .map(([type, items]) => ({ key: type, label: labels.get(type) || type, items, state: this.groupState(items) }));
    }

    get analyticGroups() {
        const p = this.state.pick;
        const groups = new Map();
        for (const a of this.state.choices.analytic || []) {
            if (!this.matches(p && p.query, a.name, a.plan)) continue;
            const plan = a.plan || _t("No plan");
            if (!groups.has(plan)) groups.set(plan, []);
            groups.get(plan).push(a);
        }
        return [...groups.entries()].map(([plan, items]) => ({ key: plan, label: plan, items, state: this.groupState(items) }));
    }

    async loadPartnerHits() {
        const p = this.state.pick;
        if (!p || p.key !== "partners") {
            return;
        }
        p.loading = true;
        try {
            const hits = await this.orm.call("ebshel.fin.report", "get_partner_suggestions", [this.rid],
                                             { options: this.state.options, query: p.query });
            if (this.state.pick === p) {
                p.hits = hits;
            }
        } finally {
            p.loading = false;
        }
    }

    /** The partners chosen, then what the ledger suggests. */
    get partnerRows() {
        const p = this.state.pick;
        const hits = (p && p.hits) || [];
        const byId = new Map(hits.map((h) => [h.id, h]));
        const chosen = p.ids.map((id) => byId.get(id) || { id, name: this.partnerName(id), amount_text: "", count: 0, active: true });
        return { chosen, others: hits.filter((h) => !p.ids.includes(h.id)) };
    }

    // ------------------------------------------------------------------ accounts
    openAccounts() {
        if (this.state.menu === "accounts") {
            this.state.menu = null;
            return;
        }
        this.state.acct = { query: this.state.options.accounts_query || "", hits: null };
        this.openMenu("accounts");
        this.loadAccountHits();
    }

    onAcctQuery(ev) {
        if (ev.key === "Enter") {
            this.useAccountQuery();
            return;
        }
        this.state.acct.query = ev.target.value;
        this.accountSearch();
    }

    async loadAccountHits() {
        const a = this.state.acct;
        if (!a) {
            return;
        }
        const hits = await this.orm.call("ebshel.fin.report", "get_account_suggestions", [this.rid],
                                         { options: this.state.options, query: a.query });
        if (this.state.acct === a) {
            a.hits = hits;
        }
    }

    chooseAccount(account) {
        this.state.acct = null;
        this.reload({ accounts_query: account.code });
    }

    useAccountQuery() {
        const q = (this.state.acct.query || "").trim();
        this.state.acct = null;
        this.reload({ accounts_query: q });
    }

    // ------------------------------------------------------------------ the period, in a tap
    iso(d) {
        return serializeDate(d);
    }

    get periodShortcuts() {
        const today = luxon.DateTime.now().startOf("day");
        const f = this.state.fiscal;
        const out = { months: [], quarters: [], years: [], ends: [] };
        for (let i = 11; i >= 0; i--) {
            const m = today.minus({ months: i }).startOf("month");
            out.months.push({ key: m.toFormat("yyyy-MM"), label: m.toFormat("LLL"), year: m.month === 1 || i === 11 ? m.toFormat("yyyy") : "",
                              from: this.iso(m), to: this.iso(m.endOf("month")) });
        }
        if (f) {
            const start = deserializeDate(f.start);
            for (let q = 0; q < 4; q++) {
                const a = start.plus({ months: 3 * q });
                const b = a.plus({ months: 3 }).minus({ days: 1 });
                out.quarters.push({ key: "q" + q, label: "Q" + (q + 1), sub: a.toFormat("LLL") + "–" + b.toFormat("LLL"),
                                    from: this.iso(a), to: this.iso(b), later: a > today });
            }
            const fy = (a, b) => (a.year === b.year ? String(a.year) : a.toFormat("yyyy") + "–" + b.toFormat("yy"));
            const s = deserializeDate(f.start), e = deserializeDate(f.end);
            const ps = deserializeDate(f.prev_start), pe = deserializeDate(f.prev_end);
            out.years.push({ key: "ytd", label: _t("Year to date"), sub: fy(s, e), from: f.start, to: this.iso(today < e ? today : e) });
            out.years.push({ key: "fy", label: _t("Whole year"), sub: fy(s, e), from: f.start, to: f.end });
            out.years.push({ key: "pfy", label: _t("Last year"), sub: fy(ps, pe), from: f.prev_start, to: f.prev_end });
            out.ends = [
                { key: "today", label: _t("Today"), to: this.iso(today) },
                { key: "lm", label: _t("End of last month"), to: this.iso(today.startOf("month").minus({ days: 1 })) },
                { key: "lq", label: _t("End of last quarter"), to: this.iso(today.startOf("quarter").minus({ days: 1 })) },
                { key: "lfy", label: _t("End of last year"), sub: fy(ps, pe), to: f.prev_end },
                { key: "pfy", label: _t("The year before"), to: this.iso(ps.minus({ days: 1 })) },
            ];
        }
        return out;
    }

    isRange(from, to) {
        const d = this.state.options.date || {};
        return d.from === from && d.to === to;
    }

    isAsOf(to) {
        return (this.state.options.date || {}).to === to;
    }

    setRange(from, to) {
        this.reload({ date: { preset: "custom", from, to } });
    }

    get periodDays() {
        const d = this.state.options.date;
        if (!d || !d.from || !d.to) {
            return 0;
        }
        return Math.round(deserializeDate(d.to).diff(deserializeDate(d.from), "days").days) + 1;
    }

    // ------------------------------------------------------------------ the wider filters
    /**
     * One list of the wider filters, narrowed by what is typed over it.
     *
     * What the report is ALREADY filtered by comes first; what is ticked now stays
     * where it is. Sorting by the live ticks moved a row to the top under the cursor
     * the moment it was clicked, so the next click landed on a different name.
     */
    wideList(key) {
        const q = this.state.wideQ[key] || "";
        const chosen = new Set(this.state.draft[key] || []);
        const applied = new Set(this.state.options[key] || []);
        const items = (this.state.choices[key] || []).filter((i) => chosen.has(i.id) || this.matches(q, i.name));
        return items.sort((a, b) => Number(applied.has(b.id)) - Number(applied.has(a.id)));
    }

    /** The lists as cards: only those this database has anything to offer for. */
    get wideCards() {
        const cards = [];
        for (const [key, title, icon] of [
            ["salespeople", _t("Salesperson"), "fa-user"], ["teams", _t("Sales team"), "fa-users"],
            ["partner_categories", _t("Partner tag"), "fa-tag"], ["product_categories", _t("Product category"), "fa-cubes"],
        ]) {
            const all = this.state.choices[key] || [];
            if (!all.length) {
                continue;
            }
            const chosen = new Set(this.state.draft[key] || []);
            const applied = new Set(this.state.options[key] || []);
            // a root every name shares ("ALL / …") says nothing under each row
            const nested = all.map((i) => String(i.name).split(" / ")).filter((p) => p.length > 1);
            const root = nested.length && nested.every((p) => p[0] === nested[0][0]) ? nested[0][0] : null;
            let wasApplied = false;
            const items = this.wideList(key).map((i) => {
                // "ALL / SALEABLE / CLASSIC FIXED APPLIANCES" is its last word, under its path
                let parts = String(i.name).split(" / ");
                if (root && parts.length > 1 && parts[0] === root) {
                    parts = parts.slice(1);
                }
                const isApplied = applied.has(i.id);
                const sep = wasApplied && !isApplied;
                wasApplied = isApplied;
                return { id: i.id, name: i.name, on: chosen.has(i.id), sep, leaf: parts[parts.length - 1],
                         path: parts.length > 1 ? parts.slice(0, -1).join(" / ") : "" };
            });
            cards.push({ key, title, icon, total: all.length, chosen: chosen.size, items,
                         // a Sales Route can be left out as well as kept ("exclude partner or sales route")
                         excludable: key === "teams", exclude: key === "teams" && !!this.state.draft.teams_exclude });
        }
        return cards;
    }

    /** How many of the filters are set in the panel as it stands. */
    get draftActive() {
        const d = this.state.draft;
        if (!d || !d.journal_types) {
            return 0;
        }
        let n = 0;
        for (const key of ["journal_types", "partner_categories", "salespeople", "teams", "product_categories"]) {
            n += (d[key] || []).length ? 1 : 0;
        }
        return n + (d.label ? 1 : 0) + (d.amount_min !== "" || d.amount_max !== "" ? 1 : 0) + (d.unreconciled ? 1 : 0);
    }

    /** What is chosen, one chip a filter, for the line above the buttons. */
    get draftSummary() {
        const d = this.state.draft, c = this.state.choices, out = [];
        if (!d || !d.journal_types) {
            return out;
        }
        const few = (names) => (names.length > 3 ? `${names.slice(0, 3).join(", ")} +${names.length - 3}` : names.join(", "));
        const leaf = (name) => String(name || "").split(" / ").pop();
        const named = (key) => few((d[key] || []).map((id) => leaf(this.nameIn(c[key], id))).filter(Boolean));
        for (const [key, label] of [["journal_types", _t("Journal")], ["salespeople", _t("Salesperson")], ["teams", _t("Team")],
                                    ["partner_categories", _t("Tag")], ["product_categories", _t("Category")]]) {
            if ((d[key] || []).length) {
                const out_ = key === "teams" && d.teams_exclude;
                out.push({ key, label: out_ ? _t("Not team") : label, text: named(key), exclude: out_ });
            }
        }
        if (d.label) {
            out.push({ key: "label", label: _t("Contains"), text: d.label });
        }
        if (d.amount_min !== "" || d.amount_max !== "") {
            out.push({ key: "amount", label: _t("Amount"), text: `${d.amount_min === "" ? "0" : d.amount_min} – ${d.amount_max === "" ? _t("no limit") : d.amount_max}` });
        }
        if (d.unreconciled) {
            out.push({ key: "unreconciled", label: _t("Unreconciled"), text: "" });
        }
        return out;
    }

    clearWide(key) {
        const d = this.state.draft;
        if (key === "label") {
            d.label = "";
        } else if (key === "amount") {
            d.amount_min = "";
            d.amount_max = "";
        } else if (key === "unreconciled") {
            d.unreconciled = false;
        } else {
            d[key] = [];
            delete this.state.wideQ[key];
            if (key === "teams") {
                d.teams_exclude = false;
            }
        }
    }

    /** The Sales team card: the routes ticked are the only ones shown, or the ones left out. */
    setTeamsExclude(exclude) {
        this.state.draft.teams_exclude = exclude;
    }

    // what the report alone can be asked (bucket sizes, accounts without movement…)
    setDraftExtra(key, value) {
        const n = parseInt(value);
        this.state.draft.extra[key] = Number.isFinite(n) ? Math.max(1, n) : 1;
    }
    bumpExtra(key, step) {
        this.setDraftExtra(key, (parseInt(this.state.draft.extra[key]) || 0) + step);
    }
    draftExtraMulti(key, value) {
        const list = this.state.draft.extra[key] || [];
        this.state.draft.extra[key] = list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
    }

    get draftChanges() {
        const o = this.state.options, d = this.state.draft;
        if (!d || !d.journal_types) {
            return 0;
        }
        let n = 0;
        for (const key of ["journal_types", "partner_categories", "salespeople", "teams", "product_categories"]) {
            const a = new Set(o[key] || []), b = new Set(d[key] || []);
            for (const x of b) if (!a.has(x)) n++;
            for (const x of a) if (!b.has(x)) n++;
        }
        n += (o.label || "") !== (d.label || "") ? 1 : 0;
        n += String(o.amount_min ?? "") !== String(d.amount_min ?? "") ? 1 : 0;
        n += String(o.amount_max ?? "") !== String(d.amount_max ?? "") ? 1 : 0;
        n += !!o.unreconciled !== !!d.unreconciled ? 1 : 0;
        n += (d.teams || []).length && !!o.teams_exclude !== !!d.teams_exclude ? 1 : 0;
        // the switches and this report's own settings wait for Apply like the rest
        const r = this.state.report || {};
        if (r.allow_posted_toggle) {
            n += !o.posted_only !== !!d.drafts ? 1 : 0;
        }
        if (r.allow_hierarchy) {
            n += !!o.hierarchy !== !!d.hierarchy ? 1 : 0;
        }
        const same = (a, b) => (Array.isArray(a) || Array.isArray(b)
            ? JSON.stringify([...(a || [])].sort()) === JSON.stringify([...(b || [])].sort())
            : String(a ?? "") === String(b ?? ""));
        for (const f of r.extra_filters || []) {
            n += same(o[f.key], (d.extra || {})[f.key]) ? 0 : 1;
        }
        return n;
    }

    resetDraft() {
        Object.assign(this.state.draft, { journal_types: [], partner_categories: [], salespeople: [], teams: [], teams_exclude: false,
                                          product_categories: [], label: "", amount_min: "", amount_max: "", unreconciled: false });
        this.state.wideQ = {};
    }

    // ------------------------------------------------------------------ every filter, on a phone
    get hubRows() {
        const o = this.state.options, r = this.state.report, rows = [];
        rows.push({ key: "period", icon: "fa-calendar", tone: "period", name: _t("Period"), value: this.periodLabel });
        if (r.allow_comparison) {
            rows.push({ key: "compare", icon: "fa-columns", tone: "compare", name: _t("Compare"), value: this.comparisonLabel() });
        }
        if (r.allow_journals) {
            rows.push({ key: "journals", icon: "fa-book", tone: "journals", name: _t("Journals"), count: (o.journals || []).length, value: (o.journals || []).length ? "" : _t("All") });
        }
        if (r.allow_analytic && (this.state.choices.analytic || []).length) {
            rows.push({ key: "analytic", icon: "fa-sitemap", tone: "analytic", name: _t("Analytic"), count: (o.analytic || []).length, value: (o.analytic || []).length ? "" : _t("All") });
        }
        if (r.allow_partners) {
            rows.push({ key: "partners", icon: "fa-user", tone: "partners", name: o.partners_exclude ? _t("Partners left out") : _t("Partners"),
                        count: (o.partners || []).length, value: (o.partners || []).length ? "" : _t("All") });
        }
        if (r.allow_accounts) {
            rows.push({ key: "accounts", icon: "fa-list-ol", tone: "accounts", name: _t("Accounts"), value: o.accounts_query || _t("All") });
        }
        if (r.wide_filters) {
            rows.push({ key: "filters", icon: "fa-filter", tone: "more", name: _t("More filters"), count: this.moreCount, value: this.moreCount ? "" : _t("None") });
        }
        return rows;
    }

    get hubCount() {
        const o = this.state.options;
        return (o.journals || []).length + (o.analytic || []).length + (o.partners || []).length
            + (o.accounts_query ? 1 : 0) + this.moreCount + (o.comparison && o.comparison.mode !== "none" ? 1 : 0);
    }

    openFromHub(key) {
        this.state.menu = null;
        if (["journals", "analytic", "partners"].includes(key)) {
            this.openPick(key);
        } else if (key === "accounts") {
            this.openAccounts();
        } else if (key === "filters") {
            this.openMore();
        } else {
            this.openMenu(key);
        }
    }

    // ------------------------------------------------------------------ the wider filters
    async openMore() {
        if (this.state.menu !== "filters" && !this.state.choices.wide_loaded) {
            const wide = await this.orm.call("ebshel.fin.report", "get_wide_choices", [this.rid], { options: this.state.options });
            this.state.choices = { ...this.state.choices, ...wide };
        }
        const o = this.state.options;
        this.state.draft = {
            journal_types: [...(o.journal_types || [])], partner_categories: [...(o.partner_categories || [])],
            salespeople: [...(o.salespeople || [])], teams: [...(o.teams || [])], teams_exclude: !!o.teams_exclude,
            product_categories: [...(o.product_categories || [])], label: o.label || "",
            amount_min: o.amount_min === null || o.amount_min === undefined ? "" : o.amount_min,
            amount_max: o.amount_max === null || o.amount_max === undefined ? "" : o.amount_max,
            unreconciled: !!o.unreconciled,
            drafts: !o.posted_only, hierarchy: !!o.hierarchy,
            extra: Object.fromEntries(((this.state.report || {}).extra_filters || []).map(
                (f) => [f.key, Array.isArray(o[f.key]) ? [...o[f.key]] : o[f.key]])),
        };
        this.state.wideQ = {};
        this.openMenu("filters");
    }

    draftToggle(key, id) {
        const list = this.state.draft[key];
        const i = list.indexOf(id);
        if (i >= 0) {
            list.splice(i, 1);
        } else {
            list.push(id);
        }
    }

    applyMore() {
        const d = this.state.draft, r = this.state.report || {};
        const patch = {
            journal_types: d.journal_types, partner_categories: d.partner_categories, salespeople: d.salespeople,
            teams: d.teams, teams_exclude: d.teams.length ? !!d.teams_exclude : false,
            product_categories: d.product_categories, label: d.label,
            amount_min: d.amount_min === "" ? null : Number(d.amount_min),
            amount_max: d.amount_max === "" ? null : Number(d.amount_max), unreconciled: d.unreconciled,
            ...(d.extra || {}),
        };
        if (r.allow_posted_toggle) {
            patch.posted_only = !d.drafts;
        }
        if (r.allow_hierarchy) {
            patch.hierarchy = !!d.hierarchy;
        }
        this.reload(patch);
    }

    get moreCount() {
        const o = this.state.options;
        let n = 0;
        for (const key of ["journal_types", "partner_categories", "salespeople", "teams", "product_categories"]) {
            n += (o[key] || []).length ? 1 : 0;
        }
        n += o.label ? 1 : 0;
        n += o.amount_min !== null && o.amount_min !== undefined ? 1 : 0;
        n += o.amount_max !== null && o.amount_max !== undefined ? 1 : 0;
        n += o.unreconciled ? 1 : 0;
        return n;
    }

    nameIn(list, id) {
        const found = (list || []).find((x) => (Array.isArray(x) ? x[0] : x.id) === id);
        return found ? (Array.isArray(found) ? found[1] : found.name) : "#" + id;
    }

    /** Every filter that narrows the report, as a chip that can be taken off. */
    get activeChips() {
        const o = this.state.options, c = this.state.choices, chips = [];
        const many = (key, label, list, icon) => {
            const ids = o[key] || [];
            if (ids.length) {
                const names = ids.slice(0, 2).map((id) => this.nameIn(list, id)).join(", ");
                const out = !!o[`${key}_exclude`];
                chips.push({ key, icon, tone: key, exclude: out,
                             text: `${out ? _t("%s left out", label) : label}: ${names}${ids.length > 2 ? " +" + (ids.length - 2) : ""}`,
                             clear: out ? { [key]: [], [`${key}_exclude`]: false } : { [key]: [] } });
            }
        };
        many("journals", _t("Journals"), c.journals, "fa-book");
        many("journal_types", _t("Journal type"), c.journal_types, "fa-tags");
        many("analytic", _t("Analytic"), c.analytic, "fa-sitemap");
        many("partners", _t("Partners"), c.partners, "fa-user");
        many("partner_categories", _t("Partner tag"), c.partner_categories, "fa-tag");
        many("salespeople", _t("Salesperson"), c.salespeople, "fa-id-badge");
        many("teams", _t("Sales team"), c.teams, "fa-users");
        many("product_categories", _t("Product category"), c.product_categories, "fa-cubes");
        if (o.accounts_query) {
            chips.push({ key: "accounts_query", icon: "fa-search", tone: "accounts", text: _t("Account: %s", o.accounts_query), clear: { accounts_query: "" } });
        }
        if (o.label) {
            chips.push({ key: "label", icon: "fa-quote-left", tone: "label", text: _t("Label contains: %s", o.label), clear: { label: "" } });
        }
        if (o.amount_min !== null && o.amount_min !== undefined || o.amount_max !== null && o.amount_max !== undefined) {
            chips.push({ key: "amount", icon: "fa-sliders", tone: "amount",
                         text: _t("Amount: %(a)s to %(b)s", { a: o.amount_min ?? 0, b: o.amount_max ?? "∞" }), clear: { amount_min: null, amount_max: null } });
        }
        if (o.unreconciled) {
            chips.push({ key: "unreconciled", icon: "fa-chain-broken", tone: "unreconciled", text: _t("Unreconciled only"), clear: { unreconciled: false } });
        }
        if (o.posted_only === false) {
            chips.push({ key: "posted_only", icon: "fa-pencil-square-o", tone: "draft", text: _t("Draft entries included"), clear: { posted_only: true } });
        }
        if (o.unit && o.unit !== 1) {
            chips.push({ key: "unit", icon: "fa-compress", tone: "unit", text: _t("In %s", this.state.unitLabel), clear: { unit: 1 } });
        }
        if (o.share) {
            chips.push({ key: "share", icon: "fa-percent", tone: "share", text: _t("Share of %s", this.shareBase ? this.shareBase.name : ""), clear: { share: false } });
        }
        return chips;
    }

    clearChip(chip) {
        this.reload(chip.clear);
    }

    clearAll() {
        const patch = {};
        for (const chip of this.activeChips) {
            Object.assign(patch, chip.clear);
        }
        this.reload(patch);
    }

    // ------------------------------------------------------------------ another report
    switchReport(report) {
        this.state.menu = null;
        if (report.key === this.state.report.key) {
            return;
        }
        this.reportKey = report.key;
        const keep = { date: { ...this.state.options.date }, unit: this.state.options.unit };
        this.state.report = null;
        this.state.options = keep;
        this.state.search = "";
        this.state.movers = null;
        this.state.chart = false;
        this.state.explain = null;
        this.state.lines = [];
        this.load();
    }

    get reportGroups() {
        const families = [
            [_t("Statements"), ["statement"]],
            [_t("Ledgers"), ["general_ledger", "trial_balance", "journal", "day_book", "cash_book"]],
            [_t("Partners"), ["partner_ledger", "aged", "statement_of_account"]],
            [_t("Tax and analysis"), ["tax", "analytic"]],
        ];
        const used = new Set();
        const groups = families.map(([label, kinds]) => {
            const items = this.state.reports.filter((r) => kinds.includes(r.kind));
            items.forEach((r) => used.add(r.key));
            return { label, items };
        });
        groups.push({ label: _t("More"), items: this.state.reports.filter((r) => !used.has(r.key)) });
        return groups.filter((g) => g.items.length);
    }

    // ------------------------------------------------------------------ what changed
    async toggleMovers() {
        if (this.state.movers) {
            this.state.movers = null;
            return;
        }
        this.state.explain = null;
        this.state.movers = { loading: true, rows: [] };
        await this.loadMovers();
    }

    async loadMovers() {
        try {
            const data = await this.orm.call("ebshel.fin.report", "get_movers", [this.rid], { options: this.state.options, limit: 10 });
            if (this.state.movers) {
                this.state.movers = { loading: false, ...data };
            }
        } catch (error) {
            if (this.state.movers) {
                this.state.movers = { loading: false, rows: [], failed: this.errorText(error) };
            }
        }
    }

    retryMovers() {
        this.state.movers = { loading: true, rows: [] };
        this.loadMovers();
    }

    moverWidth(row) {
        const top = Math.max(...this.state.movers.rows.map((r) => Math.abs(r.change)), 1);
        return Math.max(3, Math.round((Math.abs(row.change) / top) * 100));
    }

    openMover(row) {
        const m = this.state.movers;
        this.action.doAction({
            type: "ir.actions.act_window", name: row.name, res_model: "account.move.line",
            views: [[false, "list"], [false, "pivot"]], domain: [...m.domain_now, ["account_id", "=", row.account_id]],
            context: { create: false },
        });
    }

    // ------------------------------------------------------------------ the chart
    get chartData() {
        const cols = this.state.columns.map((c, i) => ({ ...c, index: i })).filter((c) => c.type === "amount").slice(0, 3);
        const lines = this.state.lines.filter((l) => (l.level || 0) <= 1 && l.columns && l.columns.length
            && l.columns[0].display === "amount" && l.columns[0].value !== null && l.kind !== "header"
            && !["more", "move_line", "open_item", "initial"].includes(l.kind)).slice(0, 14);
        if (!lines.length || !cols.length) {
            return null;
        }
        const top = Math.max(...lines.flatMap((l) => cols.map((c) => Math.abs((l.columns[c.index] || {}).value || 0))), 1);
        const tones = ["#2563eb", "#f59e0b", "#0d9488"];
        return {
            cols: cols.map((c, i) => ({ label: c.label, tone: tones[i] })),
            rows: lines.map((l) => ({
                id: l.id, name: l.name, bold: l.bold,
                bars: cols.map((c, i) => {
                    const cell = l.columns[c.index] || {};
                    const v = cell.value || 0;
                    return { width: Math.max(v ? 1 : 0, Math.round((Math.abs(v) / top) * 100)), tone: v < 0 ? "#dc2626" : tones[i], text: cell.text || "" };
                }),
            })),
        };
    }

    // ------------------------------------------------------------------ adding figures up
    /** Shift+click picks figures; the browser would also sweep a text selection across the page. */
    keepText(ev) {
        if (ev.shiftKey) {
            ev.preventDefault();
        }
    }

    select(line, cell, index) {
        if (cell.value === null || cell.value === undefined) {
            return;
        }
        const key = line.id + "|" + index;
        if (key in this.state.selected) {
            delete this.state.selected[key];
        } else {
            this.state.selected[key] = { value: cell.value, display: cell.display };
        }
    }

    isSelected(line, index) {
        return (line.id + "|" + index) in this.state.selected;
    }

    get selection() {
        const values = Object.values(this.state.selected).map((s) => s.value);
        if (!values.length) {
            return null;
        }
        const sum = values.reduce((t, v) => t + v, 0);
        return { count: values.length, sum: this.number(sum), avg: this.number(sum / values.length),
                 min: this.number(Math.min(...values)), max: this.number(Math.max(...values)) };
    }

    number(v) {
        const c = this.state.currency || {};
        const unit = this.state.options.unit || 1;
        const scaled = Math.abs(v / unit) < 0.005 ? 0 : v / unit;
        const style = (this.state.report && this.state.report.negative) || "minus";
        const below = scaled < 0 && style !== "minus";
        const figure = (below ? -scaled : scaled).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        const text = unit !== 1 ? figure : c.position === "before" ? `${c.symbol || ""} ${figure}` : `${figure} ${c.symbol || ""}`;
        if (!below) {
            return text;
        }
        return style === "brackets" ? `(${text})` : `${text}-`;
    }

    clearSelection() {
        this.state.selected = {};
    }

    // ------------------------------------------------------------------ keyboard
    keyboard(ev) {
        if (ev.target && /INPUT|TEXTAREA|SELECT/.test(ev.target.tagName)) {
            return;
        }
        if (ev.key === "Escape") {
            this.closeExport();
            this.state.menu = null;
            this.state.pick = null;
            this.state.acct = null;
            this.state.help = false;
            this.state.explain = null;
            this.state.movers = null;
            this.clearSelection();
            return;
        }
        if (ev.key === "?") {
            this.state.help = !this.state.help;
            return;
        }
        if (ev.key === "/") {
            const input = document.querySelector(".o_efr_search input");
            if (input) {
                ev.preventDefault();
                input.focus();
            }
            return;
        }
        if (ev.key === "i" || ev.key === "e") {
            const line = this.visibleLines.find((l) => l.id === this.state.focus);
            if (line && ev.key === "i" && this.canOpenItems(line)) {
                this.toggleItems(line);
            } else if (line && ev.key === "e") {
                const col = (line.columns || []).find((c) => c.drill);
                if (col) {
                    this.explain(line, col, ev);
                }
            }
            return;
        }
        if (!["ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft", "Enter"].includes(ev.key)) {
            return;
        }
        const lines = this.shownLines;
        if (!lines.length) {
            return;
        }
        let idx = lines.findIndex((l) => l.id === this.state.focus);
        if (ev.key === "ArrowDown") {
            idx = Math.min(lines.length - 1, idx + 1);
        } else if (ev.key === "ArrowUp") {
            idx = Math.max(0, idx - 1);
        } else if (idx >= 0) {
            const line = lines[idx];
            if (ev.key === "ArrowRight" && line.unfoldable && !line.unfolded) {
                this.toggle(line);
            } else if (ev.key === "ArrowLeft" && line.unfoldable && line.unfolded) {
                this.toggle(line);
            } else if (ev.key === "Enter") {
                const col = line.columns.find((c) => c.drill);
                if (col) {
                    this.drill(line, col, ev);
                }
            }
            ev.preventDefault();
            return;
        }
        if (idx >= 0) {
            this.state.focus = lines[idx].id;
            ev.preventDefault();
            const el = this.tableRef() && this.tableRef().querySelector(`[data-line="${CSS.escape(lines[idx].id)}"]`);
            if (el) {
                el.scrollIntoView({ block: "nearest" });
            }
        }
    }

    rowClass(line) {
        const cls = ["o_efr_row", "o_efr_k_" + (line.kind || "line"), "o_efr_l" + Math.min(line.level || 0, 6)];
        if (this.state.items[line.id]) cls.push("o_efr_has_items");
        if (line.bold) cls.push("o_efr_bold");
        if (line.unfoldable) cls.push("o_efr_foldable");
        if (line.unfolded) cls.push("o_efr_open");
        if (line.class) cls.push("o_efr_" + line.class);
        if (this.state.focus === line.id) cls.push("o_efr_focus");
        return cls.join(" ");
    }
}

registry.category("actions").add("ebshel_fin_report", FinReportViewer);
