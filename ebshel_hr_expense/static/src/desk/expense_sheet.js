/** @odoo-module **/
// Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.

import { Component, onWillStart, proxy, signal, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { formatFloat } from "@web/views/fields/formatters";
import { billToSend, fileOf, fileToBill } from "../bill";

const MAX_COLUMNS = 6;
// submitted together: an approver's own make their accounting entries on the way
const GROUP = 20;

export function emptySheet() {
    return {
        columns: [], // {id, name, icon, has_cost, uom, price, fill, note}
        cells: {}, // "employee-category": what was typed
        ticked: {}, // employee: true
        day: null,
        companyPaid: false,
        bill: null,
        query: "",
        department: "",
        onlyFilled: false,
        info: { same: {}, last: {} },
        unmatched: [],
        saved: null,
        busy: false,
        progress: null, // {say, done, total}
    };
}

/**
 * THE SHEET: employees down, categories across, an amount in each cell.
 *
 * A category tapped becomes a column. Its head fills the column: the same amount each,
 * a total split between them, or what each had the last time - for the employees
 * ticked, or for everyone listed when nobody is. Cells are typed like a spreadsheet's
 * (Enter and the arrows move down), and a paste from Excel fills them, by the names
 * when the paste carries names. One save makes every expense, and one tap takes the
 * whole save back.
 */
export class ExpenseSheet extends Component {
    static template = "ebshel_hr_expense.Sheet";
    props = useProps({ desk: t.object(), sheet: t.object(), onData: t.function() });
    root = signal.ref();

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.over = proxy({ bill: false });
        onWillStart(() => {
            if (!this.s.day) {
                this.s.day = this.props.desk.today;
            }
            return this.loadInfo();
        });
    }

    get s() {
        return this.props.sheet;
    }

    // ------------------------------------------------------------ figures
    money(value) {
        const cur = this.props.desk.currency;
        const text = formatFloat(value || 0, { digits: [16, cur.digits] });
        return cur.position === "after" ? `${text} ${cur.symbol}` : `${cur.symbol} ${text}`;
    }

    short(value) {
        return formatFloat(value || 0, { digits: [16, Number.isInteger(value) ? 0 : 2] });
    }

    /** null: empty; undefined: not an amount. */
    parse(text) {
        const clean = String(text ?? "").replace(/[,\s₹]/g, "");
        if (clean === "") {
            return null;
        }
        const value = Number(clean);
        return Number.isFinite(value) && value > 0 ? value : undefined;
    }

    key(person, column) {
        return `${person.id}-${column.id}`;
    }

    text(person, column) {
        return this.s.cells[this.key(person, column)] || "";
    }

    isBad(person, column) {
        return this.parse(this.text(person, column)) === undefined;
    }

    /** What a cell comes to in money. */
    worth(person, column) {
        const value = this.parse(this.text(person, column)) || 0;
        return column.has_cost ? value * column.price : value;
    }

    rowTotal(person) {
        return this.s.columns.reduce((sum, column) => sum + this.worth(person, column), 0);
    }

    // ------------------------------------------------------------ who
    get departments() {
        const names = new Set(this.props.desk.people.map((p) => p.department).filter(Boolean));
        return [...names].sort();
    }

    isFilled(person) {
        return this.s.columns.some((column) => this.text(person, column).trim());
    }

    get listed() {
        const words = this.s.query.toLowerCase().split(/\s+/).filter(Boolean);
        return this.props.desk.people.filter(
            (p) =>
                (!this.s.department || p.department === this.s.department) &&
                (!this.s.onlyFilled || this.isFilled(p) || this.s.ticked[p.id]) &&
                words.every((w) => `${p.name} ${p.department}`.toLowerCase().includes(w))
        );
    }

    get tickedCount() {
        return this.listed.filter((p) => this.s.ticked[p.id]).length;
    }

    /** Whom the head of a column fills. */
    get targets() {
        const ticked = this.listed.filter((p) => this.s.ticked[p.id]);
        return ticked.length ? ticked : this.listed;
    }

    toggleAll() {
        const on = this.tickedCount < this.listed.length;
        for (const person of this.listed) {
            this.s.ticked[person.id] = on;
        }
    }

    // ------------------------------------------------------------ columns
    hasColumn(category) {
        return this.s.columns.some((c) => c.id === category.id);
    }

    async toggleColumn(category) {
        this.s.saved = null;
        if (this.hasColumn(category)) {
            for (const person of this.props.desk.people) {
                delete this.s.cells[this.key(person, category)];
            }
            this.s.columns = this.s.columns.filter((c) => c.id !== category.id);
            return;
        }
        if (this.s.columns.length >= MAX_COLUMNS) {
            this.notification.add(_t("Save these first: a sheet takes six categories."), { type: "warning" });
            return;
        }
        this.s.columns = [...this.s.columns, { ...category, fill: "", note: "" }];
        await this.loadInfo();
    }

    async setDay(day) {
        if (!day) {
            return;
        }
        this.s.day = day;
        await this.loadInfo();
    }

    async loadInfo() {
        const ids = this.s.columns.map((c) => c.id);
        const day = this.s.day;
        const info = ids.length ? await this.orm.call("hr.expense", "desk_many_info", [day, ids]) : { same: {}, last: {} };
        if (day === this.s.day) {
            this.s.info = info;
        }
    }

    same(person, column) {
        return this.s.info.same[this.key(person, column)] || 0;
    }

    last(person, column) {
        return this.s.info.last[this.key(person, column)] || null;
    }

    hasLast(column) {
        return Object.keys(this.s.info.last).some((key) => key.endsWith(`-${column.id}`));
    }

    set(person, column, value) {
        this.s.saved = null;
        this.s.cells[this.key(person, column)] = value;
    }

    fillEach(column) {
        const value = this.parse(column.fill);
        if (!value) {
            return;
        }
        for (const person of this.targets) {
            this.set(person, column, String(value));
        }
        column.fill = "";
    }

    /** A total shared out to the paisa: the first ones carry what does not divide. */
    fillSplit(column) {
        const value = this.parse(column.fill);
        const people = this.targets;
        if (!value || !people.length) {
            return;
        }
        const unit = 10 ** this.props.desk.currency.digits;
        const total = Math.round(value * unit);
        const share = Math.floor(total / people.length);
        if (!share) {
            return;
        }
        let rest = total - share * people.length;
        for (const person of people) {
            const part = share + (rest > 0 ? 1 : 0);
            rest -= 1;
            this.set(person, column, String(part / unit));
        }
        column.fill = "";
    }

    fillLast(column) {
        for (const person of this.targets) {
            const last = this.last(person, column);
            if (last) {
                this.set(person, column, String(last.value));
            }
        }
    }

    clearColumn(column) {
        for (const person of this.targets) {
            this.set(person, column, "");
        }
    }

    // ------------------------------------------------------------ typing
    onCellKey(ev, row, col) {
        const step = { Enter: 1, ArrowDown: 1, ArrowUp: -1 }[ev.key];
        if (!step) {
            return;
        }
        ev.preventDefault();
        const next = this.root().querySelector(`input[data-cell="${row + step}:${col}"]`);
        if (next) {
            next.focus();
            next.select();
        }
    }

    /** The one employee a pasted name means, or null. */
    named(text) {
        const plain = (value) => value.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
        const name = plain(text);
        if (!name) {
            return null;
        }
        const people = this.props.desk.people;
        const exact = people.filter((p) => plain(p.name) === name);
        if (exact.length) {
            return exact.length === 1 ? exact[0] : null;
        }
        const words = name.split(" ");
        const near = people.filter((p) => {
            const has = plain(p.name).split(" ");
            return words.every((w) => has.includes(w));
        });
        return near.length === 1 ? near[0] : null;
    }

    onPaste(ev, row, col) {
        const text = ev.clipboardData ? ev.clipboardData.getData("text/plain") : "";
        if (!/[\t\n]/.test(text.trim())) {
            return;
        }
        ev.preventDefault();
        const lines = text.replace(/\r/g, "").split("\n").filter((line) => line.trim()).map((line) => line.split("\t"));
        const withNames = lines.some((line) => line.length > 1 && /\p{L}/u.test(line[0]));
        const people = this.listed;
        const unmatched = [];
        lines.forEach((line, index) => {
            const person = withNames ? this.named(line[0]) : people[row + index];
            const values = withNames ? line.slice(1) : line;
            if (!person) {
                if (values.some((value) => this.parse(value))) {
                    unmatched.push(line.join(" "));
                }
                return;
            }
            values.forEach((value, offset) => {
                const column = this.s.columns[col + offset];
                if (column && value.trim()) {
                    this.set(person, column, value.trim());
                }
            });
        });
        this.s.unmatched = unmatched;
    }

    // ------------------------------------------------------------ the bill
    async takeBill(file) {
        const bill = await fileToBill(file, this.notification);
        if (bill) {
            this.s.bill = bill;
        }
    }

    onBill(ev) {
        const file = ev.target.files && ev.target.files[0];
        ev.target.value = "";
        return this.takeBill(file);
    }

    onDropBill(ev) {
        this.over.bill = false;
        return this.takeBill(fileOf(ev.dataTransfer));
    }

    // ------------------------------------------------------------ saving
    /** Everything typed, whether or not the search shows it just now. */
    get entered() {
        const lines = [];
        let bad = 0;
        let amount = 0;
        let twice = 0;
        const who = new Set();
        for (const person of this.props.desk.people) {
            for (const column of this.s.columns) {
                const value = this.parse(this.text(person, column));
                if (value === undefined) {
                    bad += 1;
                }
                if (!value) {
                    continue;
                }
                who.add(person.id);
                amount += this.worth(person, column);
                twice += this.same(person, column) ? 1 : 0;
                lines.push({
                    employee_id: person.id,
                    product_id: column.id,
                    name: column.note,
                    [column.has_cost ? "quantity" : "amount"]: value,
                });
            }
        }
        return { lines, bad, amount, twice, people: who.size };
    }

    async inGroups(ids, say, send) {
        for (let at = 0; at < ids.length; at += GROUP) {
            this.s.progress = { say, done: at, total: ids.length };
            await send(ids.slice(at, at + GROUP), at + GROUP >= ids.length);
        }
    }

    async save(submit) {
        const { lines, bad } = this.entered;
        if (this.s.busy || bad || !lines.length) {
            return;
        }
        const atOnce = lines.length <= GROUP;
        const period = this.props.desk.period;
        this.s.busy = true;
        this.s.progress = { say: _t("Saving"), done: 0, total: lines.length };
        try {
            const data = await this.orm.call(
                "hr.expense",
                "desk_add_many",
                [{ date: this.s.day, company_paid: this.s.companyPaid, submit: submit && atOnce, lines, receipt: billToSend(this.s.bill) }],
                { period }
            );
            const { day, companyPaid, columns } = this.s;
            Object.assign(this.s, emptySheet(), { day, companyPaid, columns, busy: true, saved: data.many });
            this.props.onData(data);
            if (submit && !atOnce) {
                await this.inGroups(data.many.ids, _t("Submitting"), async (ids) => {
                    this.s.saved.sent += await this.orm.call("hr.expense", "desk_submit_many", [ids]);
                });
                this.props.onData(await this.orm.call("hr.expense", "desk_data", [], { period }));
            }
        } finally {
            this.s.busy = false;
            this.s.progress = null;
        }
        await this.loadInfo();
    }

    async undo() {
        if (this.s.busy || !this.s.saved) {
            return;
        }
        this.s.busy = true;
        try {
            await this.inGroups([...this.s.saved.ids], _t("Taking back"), async (ids, last) => {
                const data = await this.orm.call("hr.expense", "desk_undo_many", [ids], {
                    period: this.props.desk.period,
                    refresh: last,
                });
                this.s.saved.ids = this.s.saved.ids.filter((id) => !ids.includes(id));
                if (last) {
                    this.props.onData(data);
                }
            });
            this.s.saved = null;
            this.notification.add(_t("Taken back."), { type: "success" });
        } finally {
            this.s.busy = false;
            this.s.progress = null;
        }
        await this.loadInfo();
    }
}
