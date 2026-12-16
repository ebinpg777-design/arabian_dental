/** @odoo-module **/
// Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.

import { Component, onWillStart, proxy, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";
import { useService } from "@web/core/utils/hooks";
import { formatFloat } from "@web/views/fields/formatters";

const COLUMNS_KEY = "ebshel_hr_payroll.pay_grid.columns";

/**
 * THE PAY GRID. Every employee of a pay run down the side, every earning and
 * deduction across the top, a box where they meet. Type in a box and that
 * payslip is computed again; paste a column from a spreadsheet and it fills
 * downwards.
 *
 * Three kinds of column, told apart by how they look:
 *   entry     - incentive, overtime, a fine: typed for this month, gone the next;
 *   salary    - the employee's own amount: for this month only, or from now on;
 *   computed  - provident fund, professional tax...: the formula's figure, which
 *               one payslip may need typed over.
 * A box that differs from the usual is marked, says what the usual is, and goes
 * back to it in one click.
 */
export class PayGridDialog extends Component {
    static template = "ebshel_hr_payroll.PayGridDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        runId: t.number(),
    });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({
            data: null,
            search: "",
            scope: "month",
            onlyTyped: false,
            shown: this.recallColumns(),      // {key: true|false} where the user chose
            choosing: false,
            menu: "",                         // the column whose tools are open
            fill: "",
            saving: false,
            error: "",
            flash: "",
        });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            this.state.data = await this.orm.call("hr.payslip.run", "get_pay_grid", [[this.props.runId]]);
        } catch (error) {
            this.state.error = error.data?.message || error.message;
        }
    }

    // ------------------------------------------------------------ columns
    recallColumns() {
        try {
            return JSON.parse(browser.localStorage.getItem(COLUMNS_KEY) || "{}") || {};
        } catch {
            return {};
        }
    }

    /** Shown unless hidden by hand: what the run uses. Shown by hand: anything. */
    isShown(col) {
        const chosen = this.state.shown[col.key];
        return chosen === undefined ? col.used : chosen;
    }

    toggleColumn(col) {
        this.state.shown = { ...this.state.shown, [col.key]: !this.isShown(col) };
        browser.localStorage.setItem(COLUMNS_KEY, JSON.stringify(this.state.shown));
    }

    hideColumn(col) {
        this.state.menu = "";
        this.toggleColumn(col);
    }

    get columns() {
        return (this.state.data?.columns || []).filter((c) => this.isShown(c));
    }

    get earningColumns() {
        return this.columns.filter((c) => c.kind === "earning");
    }

    get deductionColumns() {
        return this.columns.filter((c) => c.kind !== "earning");
    }

    get allEarnings() {
        return (this.state.data?.columns || []).filter((c) => c.kind === "earning");
    }

    get allDeductions() {
        return (this.state.data?.columns || []).filter((c) => c.kind !== "earning");
    }

    sourceWord(col) {
        return { entry: _t("typed each month"), salary: _t("on the salary"), computed: _t("computed") }[col.source];
    }

    // ------------------------------------------------------------ rows
    get rows() {
        const term = this.state.search.trim().toLowerCase();
        return (this.state.data?.rows || []).filter((row) => {
            if (this.state.onlyTyped && !Object.values(row.cells).some((c) => c.typed)) {
                return false;
            }
            return !term || `${row.employee} ${row.department} ${row.job}`.toLowerCase().includes(term);
        });
    }

    get editable() {
        return !!this.state.data?.editable && !this.state.saving;
    }

    cell(row, col) {
        return row.cells[col.key] || (col.source === "entry" ? { value: 0, source: "entry" } : null);
    }

    canType(row, col) {
        const cell = this.cell(row, col);
        return this.editable && row.state === "draft" && !!cell && !cell.locked;
    }

    number(value) {
        return value ? formatFloat(value, { digits: [16, 2], trailingZeros: false }) : "";
    }

    money(value) {
        const cur = this.state.data.currency;
        const text = formatFloat(value || 0, { digits: [16, cur.digits] });
        return cur.position === "after" ? `${text} ${cur.symbol}` : `${cur.symbol} ${text}`;
    }

    cellClass(row, col) {
        const cell = this.cell(row, col);
        return {
            o_pg_typed: !!cell?.typed,
            o_pg_entry: cell?.source === "entry",
            o_pg_computed: cell?.source === "computed",
            o_pg_none: !cell,
            o_pg_locked: !!cell?.locked,
            o_pg_part: !!cell && cell.source === "salary" && Math.abs((cell.paid || 0) - (cell.value || 0)) > 0.005,
        };
    }

    cellTitle(row, col) {
        const cell = this.cell(row, col);
        if (!cell) {
            return _t("Not part of this employee's salary structure");
        }
        if (cell.locked) {
            return _t("An instalment of an advance or a loan: changed on the loan");
        }
        const bits = [];
        if (cell.typed) {
            bits.push(_t("Typed for this month. Usually %s", this.money(cell.usual)));
        } else if (cell.source === "computed") {
            bits.push(_t("Computed. Type a figure to use it for this payslip instead"));
        }
        if (cell.source === "salary" && Math.abs((cell.paid || 0) - (cell.value || 0)) > 0.005) {
            bits.push(_t("For the days paid: %s", this.money(cell.paid)));
        }
        return bits.join(" · ");
    }

    // ------------------------------------------------------------ typing
    parse(text) {
        const clean = String(text ?? "").replace(/[,\s₹]/g, "");
        if (clean === "") {
            return null;
        }
        const value = Number(clean);
        return Number.isFinite(value) && value >= 0 ? value : undefined;
    }

    /** What a typed text means for a cell, or undefined when it means nothing new. */
    changeFor(row, col, text) {
        const cell = this.cell(row, col);
        if (!this.canType(row, col)) {
            return undefined;
        }
        let amount = this.parse(text);
        if (amount === undefined) {
            return undefined;
        }
        if (cell.source === "entry") {
            amount = amount || 0;
            return Math.abs(amount - (cell.value || 0)) < 0.005 ? undefined : { slip: row.id, key: col.key, amount };
        }
        if (amount === null) {
            // emptied: back to what the salary or the formula says
            return cell.typed ? { slip: row.id, key: col.key, amount: null } : undefined;
        }
        return Math.abs(amount - (cell.value || 0)) < 0.005 ? undefined : { slip: row.id, key: col.key, amount };
    }

    async save(changes, what) {
        if (!changes.length || this.state.saving) {
            return;
        }
        this.state.saving = true;
        this.state.error = "";
        try {
            this.state.data = await this.orm.call("hr.payslip.run", "set_pay_amounts",
                                                  [[this.props.runId], changes, this.state.scope]);
            const slips = new Set(changes.map((c) => c.slip)).size;
            this.state.flash = what || _t("Saved - %s payslip(s) computed again", slips);
        } catch (error) {
            this.state.error = error.data?.message || error.message;
            await this.load();
        } finally {
            this.state.saving = false;
        }
    }

    async onChange(row, col, ev) {
        const change = this.changeFor(row, col, ev.target.value);
        if (change === undefined) {
            const cell = this.cell(row, col);
            ev.target.value = cell ? this.number(cell.value) : "";
            return;
        }
        await this.save([change]);
    }

    reset(row, col) {
        return this.save([{ slip: row.id, key: col.key, amount: null }], _t("Back to the usual amount"));
    }

    /** A block copied from a spreadsheet lands from this box downwards and to the right. */
    async onPaste(row, col, ev) {
        const text = ev.clipboardData?.getData("text") || "";
        if (!/[\n\t]/.test(text.trim())) {
            return;
        }
        ev.preventDefault();
        const lines = text.replace(/\r/g, "").split("\n");
        if (lines[lines.length - 1] === "") {
            lines.pop();
        }
        const rows = this.rows;
        const cols = this.columns;
        const r0 = rows.findIndex((r) => r.id === row.id);
        const c0 = cols.findIndex((c) => c.key === col.key);
        const changes = [];
        lines.forEach((line, i) => {
            line.split("\t").forEach((value, j) => {
                const target = rows[r0 + i];
                const column = cols[c0 + j];
                if (target && column) {
                    const change = this.changeFor(target, column, value);
                    if (change) {
                        changes.push(change);
                    }
                }
            });
        });
        await this.save(changes, _t("%s box(es) pasted", changes.length));
    }

    onKeydown(ev) {
        const move = { Enter: 1, ArrowDown: 1, ArrowUp: -1 }[ev.key];
        if (!move) {
            return;
        }
        ev.preventDefault();
        const input = ev.target;
        const r = Number(input.dataset.r) + move;
        const next = input.closest("table").querySelector(`input[data-r="${r}"][data-c="${input.dataset.c}"]`);
        if (next) {
            next.focus();
            next.select();
        } else {
            input.blur();
        }
    }

    // ------------------------------------------------------------ a whole column
    openMenu(col) {
        this.state.menu = this.state.menu === col.key ? "" : col.key;
        this.state.fill = "";
    }

    columnChanges(col, amountOf) {
        const changes = [];
        for (const row of this.rows) {
            if (!this.canType(row, col)) {
                continue;
            }
            const cell = this.cell(row, col);
            const amount = amountOf(row, cell);
            if (amount === undefined) {
                continue;
            }
            if (amount === null ? cell.typed : Math.abs(amount - (cell.value || 0)) > 0.005) {
                changes.push({ slip: row.id, key: col.key, amount });
            }
        }
        return changes;
    }

    async fillColumn(col) {
        const amount = this.parse(this.state.fill);
        if (amount === undefined || amount === null) {
            return;
        }
        this.state.menu = "";
        await this.save(this.columnChanges(col, () => amount),
                        _t("%(label)s set for the employees shown", { label: col.label }));
    }

    async clearColumn(col) {
        this.state.menu = "";
        await this.save(this.columnChanges(col, (row, cell) => (cell.source === "entry" ? 0 : null)),
                        col.source === "entry" ? _t("%s cleared", col.label) : _t("%s back to the usual", col.label));
    }

    async lastMonth(col) {
        this.state.menu = "";
        const previous = await this.orm.call("hr.payslip.run", "pay_grid_last_month", [[this.props.runId], col.key]);
        await this.save(this.columnChanges(col, (row) => previous[row.id]),
                        _t("%s as on the last payslips", col.label));
    }
}
