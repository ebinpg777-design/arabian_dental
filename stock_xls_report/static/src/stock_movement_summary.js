/** @odoo-module **/

import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { download } from "@web/core/network/download";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";

const { DateTime } = luxon;
const KEPT = ["tab", "mode", "period", "from", "to", "locations", "categ", "term", "only", "sort", "open", "untracked"];
const EPS = 1e-6;
const iso = (d) => d.toISODate();

export class StockMovementSummary extends Component {
    static template = "stock_xls_report.Summary";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        const back = (this.props.state && this.props.state.stockSummary) || {};
        this.state = proxy({
            data: null,
            busy: false,
            error: "",
            tab: "products",    // products, transfers, locations
            mode: "value",      // value, qty
            period: "month",
            from: "",
            to: "",
            locations: [],      // none chosen = all of them
            categ: 0,
            term: "",
            only: "",           // the column a product must have moved in
            sort: "",
            untracked: false,   // also the products Odoo keeps no stock on hand for
            open: {},
            picker: false,
            panel: null,        // the movements behind a figure
            exporting: false,
            ...back,
        });
        this.asked = 0;
        this.panelAsked = 0;
        useSetupAction({
            getLocalState: () => ({
                stockSummary: JSON.parse(JSON.stringify(Object.fromEntries(KEPT.map((k) => [k, this.state[k]])))),
            }),
        });
        onWillStart(() => this.load());

        this.periods = [
            ["month", _t("This month")], ["last", _t("Last month")], ["quarter", _t("3 months")],
            ["year", _t("Financial year")], ["own", _t("Dates")],
        ];
        this.tabs = [
            ["products", _t("Products")], ["transfers", _t("Transfers")], ["locations", _t("Locations")],
        ];
        this.columns = [
            ["opening", _t("Opening")], ["purchase", _t("Purchase")], ["production", _t("Produced")],
            ["transfer_in", _t("Transfer in")], ["transfer_out", _t("Transfer out")], ["used", _t("Used")],
            ["issue", _t("To production")], ["sale", _t("Sale")], ["adjust", _t("Adjustment")],
            ["closing", _t("Closing")],
        ].map(([key, label], index) => ({ key, label, index }));
        this.labels = Object.fromEntries(this.columns.map((c) => [c.key, c.label]));
    }

    // ------------------------------------------------------------- reading
    range() {
        const now = DateTime.now();
        switch (this.state.period) {
            case "last": {
                const last = now.minus({ months: 1 });
                return [iso(last.startOf("month")), iso(last.endOf("month"))];
            }
            case "quarter":
                return [iso(now.minus({ months: 2 }).startOf("month")), iso(now)];
            case "year":
                return [iso(DateTime.local(now.month < 4 ? now.year - 1 : now.year, 4, 1)), iso(now)];
            case "own":
                return [this.state.from, this.state.to];
            default:
                return [iso(now.startOf("month")), iso(now)];
        }
    }

    async load() {
        const [from, to] = this.range();
        const ask = ++this.asked;
        this.state.busy = true;
        this.closePanel();
        try {
            const data = await this.orm.call("stock.movement.summary", "get_summary", [from, to]);
            if (ask !== this.asked) {
                return; // a later choice is already on its way
            }
            for (const c of data.categories) {
                c.path = new Set(c.path);
            }
            this.categories = new Map(data.categories.map((c) => [c.id, c]));
            this.places = new Map(data.locations.map((l) => [l.id, l]));
            this.state.data = data;
            this.state.error = "";
        } catch (error) {
            if (ask === this.asked) {
                this.state.error = (error && error.data && error.data.message)
                    || _t("The report could not be read. Check the connection and try again.");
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
        if (period !== "own") {
            this.load();
        }
    }

    setDate(which, ev) {
        this.state[which] = ev.target.value;
        if (this.state.from && this.state.to && this.state.from <= this.state.to) {
            this.load();
        }
    }

    get rangeLabel() {
        const say = (d) => DateTime.fromISO(d).toFormat("dd LLL yyyy");
        return `${say(this.state.data.from)} – ${say(this.state.data.to)}`;
    }

    // ------------------------------------------------------------- choices
    get stores() {
        return this.state.data.locations.filter((l) => l.internal);
    }

    /** "Z- Acrylic Department" is "Acrylic Department" to everybody who reads it. */
    placeName(id) {
        const place = this.places.get(id);
        return place ? this.short(place.name) : "";
    }

    short(name) {
        return name.replace(/^Z\s*-\s*/, "");
    }

    get placesLabel() {
        const chosen = this.state.locations;
        if (!chosen.length) {
            return _t("All locations");
        }
        return chosen.length === 1 ? this.placeName(chosen[0]) : _t("%s locations", chosen.length);
    }

    togglePlace(id) {
        const at = this.state.locations.indexOf(id);
        if (at >= 0) {
            this.state.locations.splice(at, 1);
        } else {
            this.state.locations.push(id);
        }
    }

    onlyPlace(id) {
        this.state.locations = [id];
        this.state.tab = "products";
    }

    get untrackedCount() {
        return Object.values(this.state.data.products).filter((p) => !p.tracked).length;
    }

    get narrowed() {
        const { locations, categ, term, only } = this.state;
        return Boolean(locations.length || categ || term.trim() || only);
    }

    clearAll() {
        Object.assign(this.state, { locations: [], categ: 0, term: "", only: "", picker: false });
    }

    toggleOnly(key) {
        this.state.only = this.state.only === key ? "" : key;
        this.state.tab = this.state.tab === "locations" ? "products" : this.state.tab;
    }

    sortBy(key) {
        this.state.sort = this.state.sort === key ? "" : key;
    }

    // ------------------------------------------------------------- figures
    wanted(id) {
        const product = this.state.data.products[id];
        const { categ } = this.state;
        if (!product.tracked && !this.state.untracked) {
            return false;
        }
        if (categ) {
            const group = this.categories.get(product.categ);
            if (!group || !group.path.has(categ)) {
                return false;
            }
        }
        const words = this.state.term.toLowerCase().split(/\s+/).filter(Boolean);
        const text = `${product.code} ${product.name}`.toLowerCase();
        return words.every((w) => text.includes(w));
    }

    /** One row per product over the chosen locations. */
    products(withOnly = true) {
        const chosen = new Set(this.state.locations);
        const found = new Map();
        for (const [place, id, values] of this.state.data.rows) {
            if ((chosen.size && !chosen.has(place)) || !this.wanted(id)) {
                continue;
            }
            const row = found.get(id);
            if (row) {
                values.forEach((v, i) => (row.qty[i] += v));
            } else {
                found.set(id, { id, ...this.state.data.products[id], qty: [...values] });
            }
        }
        let rows = [...found.values()];
        for (const row of rows) {
            row.qty = row.qty.map((v) => (Math.abs(v) < EPS ? 0 : v));
            row.value = row.qty.map((v) => v * row.cost);
        }
        if (withOnly && this.state.only) {
            const at = this.columns.findIndex((c) => c.key === this.state.only);
            rows = rows.filter((r) => r.qty[at]);
        }
        return rows.filter((r) => r.qty.some(Boolean));
    }

    sum(rows, what) {
        // kilos and pieces do not add up
        if (what === "qty" && new Set(rows.map((r) => r.uom)).size > 1) {
            return this.columns.map(() => null);
        }
        return this.columns.map((c) => rows.reduce((total, r) => total + r[what][c.index], 0));
    }

    grouped(rows, what) {
        const groups = new Map();
        for (const row of rows) {
            if (!groups.has(row.categ)) {
                const c = this.categories.get(row.categ);
                groups.set(row.categ, { id: row.categ, name: c ? c.name : _t("No category"), rows: [] });
            }
            groups.get(row.categ).rows.push(row);
        }
        const list = [...groups.values()];
        const at = this.columns.findIndex((c) => c.key === this.state.sort);
        for (const group of list) {
            group.total = this.sum(group.rows, what);
            group.worth = this.sum(group.rows, "value");
            group.ids = group.rows.map((r) => r.id);
            group.rows.sort((a, b) => at >= 0
                ? Math.abs(b[what][at]) - Math.abs(a[what][at]) || a.name.localeCompare(b.name)
                : a.name.localeCompare(b.name));
        }
        return list.sort((a, b) => at >= 0
            ? Math.abs(b.worth[at]) - Math.abs(a.worth[at]) : a.name.localeCompare(b.name));
    }

    /** What the page draws; read once for each drawing. */
    get view() {
        const all = this.products(false);
        const rows = this.state.only ? this.products() : all;
        const groups = this.grouped(rows, this.state.mode);
        const few = groups.length === 1 || ((this.state.term.trim() || this.state.only) && rows.length <= 60);
        for (const group of groups) {
            const said = this.state.open["g" + group.id];
            group.isOpen = said === undefined ? few : said;
        }
        return {
            tiles: this.sum(all, "value"),
            rows,
            groups,
            total: this.sum(rows, this.state.mode),
            noCost: rows.filter((r) => !r.cost).length,
            allOpen: groups.length > 0 && groups.every((g) => g.isOpen),
        };
    }

    toggle(key, isOpen) {
        this.state.open[key] = !isOpen;
    }

    toggleAll(groups, isOpen) {
        for (const group of groups) {
            this.state.open["g" + group.id] = !isOpen;
        }
    }

    // ----------------------------------------------------------- transfers
    get routes() {
        const chosen = new Set(this.state.locations);
        const { only } = this.state;
        const found = new Map();
        for (const [from, to, id, qty, moves] of this.state.data.routes) {
            const product = this.state.data.products[id];
            const out = chosen.has(from);
            const into = chosen.has(to);
            if (!product || (chosen.size && !out && !into) || !this.wanted(id)) {
                continue;
            }
            if (chosen.size && ((only === "transfer_in" && !into) || (only === "transfer_out" && !out))) {
                continue;
            }
            const key = `r${from}_${to}`;
            if (!found.has(key)) {
                found.set(key, { key, from, to, rows: [], value: 0, moves: 0,
                                 side: !chosen.size || (out && into) ? "" : into ? "in" : "out" });
            }
            const route = found.get(key);
            const value = qty * product.cost;
            route.rows.push({ id, ...product, qty, value, moves });
            route.value += value;
            route.moves += moves;
        }
        const list = [...found.values()].sort((a, b) => b.value - a.value);
        const most = Math.max(1, ...list.map((r) => r.value));
        for (const route of list) {
            route.rows.sort((a, b) => b.value - a.value || a.name.localeCompare(b.name));
            route.share = Math.round((100 * route.value) / most);
            const said = this.state.open[route.key];
            route.isOpen = said === undefined ? list.length === 1 : said;
        }
        return {
            list,
            value: list.reduce((t, r) => t + r.value, 0),
            moves: list.reduce((t, r) => t + r.moves, 0),
            into: list.filter((r) => r.side === "in").reduce((t, r) => t + r.value, 0),
            out: list.filter((r) => r.side === "out").reduce((t, r) => t + r.value, 0),
        };
    }

    // ----------------------------------------------------------- locations
    get placeRows() {
        const chosen = new Set(this.state.locations);
        const found = new Map();
        for (const [place, id, values] of this.state.data.rows) {
            if ((chosen.size && !chosen.has(place)) || !this.wanted(id)) {
                continue;
            }
            if (!found.has(place)) {
                found.set(place, { id: place, name: this.placeName(place), value: this.columns.map(() => 0) });
            }
            const { cost } = this.state.data.products[id];
            const row = found.get(place);
            values.forEach((v, i) => (row.value[i] += v * cost));
        }
        const at = this.columns.findIndex((c) => c.key === this.state.sort);
        const rows = [...found.values()].sort((a, b) => at >= 0
            ? Math.abs(b.value[at]) - Math.abs(a.value[at]) : a.name.localeCompare(b.name));
        return { rows, total: this.columns.map((c) => rows.reduce((t, r) => t + r.value[c.index], 0)) };
    }

    // ------------------------------------------------------------- writing
    money(value, digits = 0) {
        return value.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    }

    count(value) {
        return value.toLocaleString("en-IN", { maximumFractionDigits: 3 });
    }

    /** A figure of a table: nothing for zero, so the movements stand out. */
    figure(value, what = this.state.mode) {
        if (value === null) {
            return "";
        }
        const said = what === "value" ? this.money(value) : this.count(value);
        return said === "0" || said === "-0" ? (Math.abs(value) < EPS ? "–" : this.money(value, 2)) : said;
    }

    // ------------------------------------------------- behind the figures
    async openMoves(title, ids, { kind = "", route = null, unit = "" } = {}) {
        const ask = ++this.panelAsked;
        const places = this.state.locations.length ? [...this.state.locations] : this.stores.map((l) => l.id);
        const card = !kind && !route && ids.length === 1;
        this.state.panel = {
            title, unit, card, way: Boolean(route), many: ids.length > 1, busy: true, error: "", data: null,
            sub: route ? `${this.placeName(route[0])} → ${this.placeName(route[1])}`
                : `${kind ? this.labels[kind] : _t("All movements")} · ${this.placesLabel}`,
        };
        const { from, to } = this.state.data;
        try {
            const data = await this.orm.call("stock.movement.summary", "get_movements",
                [from, to, ids, places], { kind: kind || false, route: route || false });
            if (ask === this.panelAsked && this.state.panel) {
                Object.assign(this.state.panel, { data, busy: false });
            }
        } catch (error) {
            if (ask === this.panelAsked && this.state.panel) {
                Object.assign(this.state.panel, {
                    busy: false,
                    error: (error && error.data && error.data.message) || _t("The movements could not be read."),
                });
            }
        }
    }

    openCell(row, column) {
        const edge = column.key === "opening" || column.key === "closing";
        this.openMoves(row.code ? `[${row.code}] ${row.name}` : row.name, [row.id],
                       { kind: edge ? "" : column.key, unit: row.uom });
    }

    openRoute(route, row) {
        const ids = row ? [row.id] : route.rows.map((r) => r.id);
        this.openMoves(row ? row.name : _t("%s products", ids.length), ids,
                       { route: [route.from, route.to], unit: row ? row.uom : "" });
    }

    closePanel() {
        this.panelAsked++;
        this.state.panel = null;
    }

    onKey(ev) {
        if (ev.key === "Escape" && (this.state.panel || this.state.picker)) {
            ev.stopPropagation();
            this.state.picker = false;
            this.closePanel();
        }
    }

    openDocument(doc) {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: doc.model, res_id: doc.id,
            views: [[false, "form"]], target: "current",
        });
    }

    openProduct(id) {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: "product.product", res_id: id,
            views: [[false, "form"]], target: "current",
        });
    }

    // --------------------------------------------------------------- Excel
    productSheet(name, what) {
        const rows = this.products();
        const line = (values) => values.map((v) => (v === null ? "" : v));
        const out = [];
        for (const group of this.grouped(rows, what)) {
            out.push({ level: "group", cells: ["", group.name, "", ...line(group.total)] });
            for (const r of group.rows) {
                out.push({ cells: [r.code, r.name, r.uom, ...r[what]] });
            }
        }
        out.push({ level: "total", cells: ["", _t("Total"), "", ...line(this.sum(rows, what))] });
        return {
            name,
            columns: [
                { label: _t("Code"), width: 12 }, { label: _t("Product"), width: 44 }, { label: _t("Unit"), width: 9 },
                ...this.columns.map((c) => ({ label: c.label, width: 14, quantity: what === "qty" })),
            ],
            rows: out,
        };
    }

    async exportExcel() {
        const routes = this.routes;
        const places = this.placeRows;
        const transfers = [];
        for (const route of routes.list) {
            const way = [this.placeName(route.from), this.placeName(route.to)];
            transfers.push({ level: "group", cells: [...way, "", "", "", route.moves, "", route.value] });
            for (const r of route.rows) {
                transfers.push({ cells: [...way, r.code, r.name, r.uom, r.moves, r.qty, r.value] });
            }
        }
        transfers.push({ level: "total", cells: [_t("Total"), "", "", "", "", routes.moves, "", routes.value] });
        const { categ, term, only, locations } = this.state;
        const notes = [
            this.state.data.company, this.rangeLabel,
            locations.length ? locations.map((id) => this.placeName(id)).join(", ") : _t("All locations"),
            [categ && this.categories.get(categ) && this.categories.get(categ).name, term.trim(), only && this.labels[only]]
                .filter(Boolean).join(" · "),
            _t("Value = quantity x the product's present cost"),
            this.untrackedCount && !this.state.untracked ? _t("Products without stock tracking are left out") : "",
        ].filter(Boolean);
        this.state.exporting = true;
        try {
            await download({
                url: "/stock_movement_summary/xlsx",
                data: { data: JSON.stringify({
                    title: _t("Stock Movement Summary"),
                    notes,
                    sheets: [
                        this.productSheet(_t("Products by value"), "value"),
                        this.productSheet(_t("Products by quantity"), "qty"),
                        {
                            name: _t("Transfers"),
                            columns: [
                                { label: _t("From"), width: 26 }, { label: _t("To"), width: 26 },
                                { label: _t("Code"), width: 12 }, { label: _t("Product"), width: 44 },
                                { label: _t("Unit"), width: 9 }, { label: _t("Movements"), width: 12, quantity: true },
                                { label: _t("Quantity"), width: 13, quantity: true }, { label: _t("Value"), width: 15 },
                            ],
                            rows: transfers,
                        },
                        {
                            name: _t("Locations by value"),
                            freeze: 1,
                            columns: [{ label: _t("Location"), width: 32 },
                                      ...this.columns.map((c) => ({ label: c.label, width: 14 }))],
                            rows: [...places.rows.map((r) => ({ cells: [r.name, ...r.value] })),
                                   { level: "total", cells: [_t("Total"), ...places.total] }],
                        },
                    ],
                }) },
            });
        } catch {
            this.notification.add(_t("The Excel file could not be made. Try again."), { type: "danger" });
        } finally {
            this.state.exporting = false;
        }
    }
}

registry.category("actions").add("stock_movement_summary", StockMovementSummary);
