/** @odoo-module **/

import { Component, onWillStart, proxy, usePlugin, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatFloat } from "@web/views/fields/formatters";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

/**
 * THE INCENTIVE DESK: one month, every executive, one screen.
 *
 * A row per executive under the bands of the rule that pays them:
 *   Received − GST = Collected − Reworks = Base | what fell in each slab, at what rate | Incentive
 * Accounts types the Reworks box. A manager types a rate in a slab to pay that
 * executive's month at another percentage - the box turns amber and keeps the rule's
 * own rate beside it. Every box is sent as it is left and the row comes back worked
 * out by the server: nothing is calculated here. (client, 2026-12-17)
 */
export class LabIncentiveDesk extends Component {
    static template = "lab_incentive.Desk";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = usePlugin(ActionPlugin);
        const params = (this.props.action && this.props.action.params) || {};
        this.state = proxy({
            data: null,
            busy: false,
            period: params.period || null,
            search: "",
            show: "all",          // all | computed | approved | paid
            basis: null,          // what Generate counts on, when changed here
            leftOut: null,        // the month's receipts that count for nobody
            leftOpen: {},
        });
        onWillStart(() => this.load());
    }

    async call(method, args, kwargs) {
        if (this.state.busy) {
            return false;
        }
        this.state.busy = true;
        try {
            const data = await this.orm.call("lab.incentive.sheet", method, args, kwargs || {});
            this.take(data);
            return true;
        } finally {
            this.state.busy = false;
        }
    }

    take(data) {
        this.state.data = data;
        this.state.period = data.period;
        if (this.state.leftOut && this.state.leftOut.period !== data.period) {
            this.state.leftOut = null;
        }
    }

    load() {
        return this.call("desk_data", [], { period: this.state.period });
    }

    go(period) {
        this.state.period = period;
        this.state.search = "";
        return this.load();
    }

    // ------------------------------------------------------------ figures
    money(value) {
        const cur = this.state.data.currency;
        const text = formatFloat(value || 0, { digits: [16, cur.digits] });
        return cur.position === "after" ? `${text} ${cur.symbol}` : `${cur.symbol} ${text}`;
    }

    /** A zero is a dash on a desk of figures: the ones that are there stand out. */
    amount(value) {
        return Math.abs(value || 0) < 0.005 ? "—" : formatFloat(value, { digits: [16, this.state.data.currency.digits] });
    }

    plain(value) {
        return value ? String(Math.round(value * 100) / 100) : "";
    }

    parse(text) {
        const clean = String(text ?? "").replace(/[,\s₹%]/g, "");
        if (clean === "") {
            return null;
        }
        const value = Number(clean);
        return Number.isFinite(value) && value >= 0 ? value : undefined;
    }

    // ------------------------------------------------------------ rows
    get groups() {
        const term = this.state.search.trim().toLowerCase();
        const show = this.state.show;
        const groups = [];
        for (const group of this.state.data.groups) {
            const rows = group.rows.filter(
                (row) => (show === "all" || row.state === show) && (!term || row.executive.toLowerCase().includes(term))
            );
            if (rows.length) {
                groups.push({ ...group, rows, collected: rows.some((row) => row.collected) });
            }
        }
        return groups;
    }

    get allRows() {
        return this.state.data.groups.flatMap((group) => group.rows);
    }

    get totals() {
        const sum = (key) => this.allRows.reduce((total, row) => total + (row[key] || 0), 0);
        return {
            received: sum("received"),
            gst: sum("gst"),
            rework: this.allRows.reduce((t, row) => t + (row.deduct_rework ? row.rework : 0), 0),
            base: sum("base"),
            incentive: sum("incentive"),
            waiting: sum("waiting"),
        };
    }

    groupTotal(group, key) {
        return group.rows.reduce((total, row) => total + (row[key] || 0), 0);
    }

    get filters() {
        const counts = this.state.data.counts;
        return [
            { key: "all", label: _t("All"), count: this.state.data.sheets },
            { key: "computed", label: _t("To approve"), count: counts.computed },
            { key: "approved", label: _t("Approved"), count: counts.approved },
            { key: "paid", label: _t("Paid"), count: counts.paid },
        ];
    }

    canRework(row) {
        return this.state.data.can.rework && !row.locked && !row.mine && row.deduct_rework && row.state === "computed";
    }

    canRate(row) {
        return this.state.data.can.rates && !row.locked && !row.mine && row.state === "computed";
    }

    // ------------------------------------------------------------ typing
    async update(row, changes, input, back) {
        try {
            await this.call("desk_update", [[row.id], changes]);
        } catch (error) {
            if (input) {
                input.value = back;
            }
            throw error;
        }
    }

    onRework(row, ev) {
        const amount = this.parse(ev.target.value);
        const old = this.plain(row.rework);
        if (amount === undefined) {
            ev.target.value = old;
            return;
        }
        if (Math.abs((amount || 0) - (row.rework || 0)) < 0.005) {
            return;
        }
        return this.update(row, { rework: amount || 0 }, ev.target, old);
    }

    onRate(row, slab, ev) {
        const value = this.parse(ev.target.value);
        const old = this.plain(slab.value) || "0";
        if (value === undefined || value === null || (slab.percent && value > 100)) {
            ev.target.value = old;
            return;
        }
        if (Math.abs(value - slab.value) < 1e-9) {
            return;
        }
        return this.update(row, { rates: { [slab.id]: value } }, ev.target, old);
    }

    resetRate(row, slab) {
        return this.update(row, { rates: { [slab.id]: slab.rule_value } });
    }

    useReference(row) {
        return this.update(row, { rework: row.rework_reference });
    }

    /** Enter leaves the box (which sends it); the arrows walk the column. */
    onKey(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.target.blur();
            return;
        }
        if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp") {
            return;
        }
        const column = ev.target.dataset.col;
        const boxes = [...ev.target.closest(".o_incd").querySelectorAll(`input[data-col="${column}"]`)];
        const next = boxes[boxes.indexOf(ev.target) + (ev.key === "ArrowDown" ? 1 : -1)];
        if (next) {
            ev.preventDefault();
            next.focus();
            next.select();
        }
    }

    // ------------------------------------------------------------ the month
    rowAction(row, action) {
        return this.update(row, { action });
    }

    async generate() {
        const data = this.state.data;
        const done = await this.call("desk_generate", [data.period], { basis: this.state.basis || data.basis });
        if (done) {
            this.state.basis = null;
            this.notification.add(_t("%s: the sheets are computed.", this.state.data.month), { type: "success" });
        }
    }

    approveAll() {
        return this.call("desk_approve", [this.state.data.period]);
    }

    async toggleLeftOut() {
        if (this.state.leftOut) {
            this.state.leftOut = null;
            return;
        }
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const result = await this.orm.call("lab.incentive.sheet", "desk_left_out", [this.state.data.period]);
            this.state.leftOut = { ...result, period: this.state.data.period };
            this.state.leftOpen = {};
        } finally {
            this.state.busy = false;
        }
    }

    toggleBlock(key) {
        this.state.leftOpen = { ...this.state.leftOpen, [key]: !this.state.leftOpen[key] };
    }

    // ------------------------------------------------------------ elsewhere
    openSheet(row) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "lab.incentive.sheet",
            res_id: row.id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openSheets() {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Incentive Sheets — %s", this.state.data.month),
            res_model: "lab.incentive.sheet",
            views: [[false, "list"], [false, "form"]],
            domain: [["period", "=", this.state.data.period]],
            target: "current",
        });
    }

    openRules() {
        this.action.doAction("lab_incentive.action_incentive_rule");
    }

    async printAll() {
        const action = await this.orm.call("lab.incentive.sheet", "desk_print", [this.state.data.period]);
        if (action) {
            this.action.doAction(action);
        }
    }
}

registry.category("actions").add("lab_incentive.desk", LabIncentiveDesk);
