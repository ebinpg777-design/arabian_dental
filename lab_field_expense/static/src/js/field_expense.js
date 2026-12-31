/** @odoo-module **/

import { Component, onMounted, onWillUnmount, proxy, t, usePlugin, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { useService } from "@web/core/utils/hooks";
import { billToSend, fileToBill } from "@ebshel_hr_expense/bill";

const KEYS = ["1", "2", "3", "back", "4", "5", "6", "+", "7", "8", "9", ".", "00", "0", "clear"];
const UNDO_MS = 7000;
// From here an amount is read back with "check the zeros".
const LARGE = 5000;

/** "50+70.5" -> 120.5; nothing typed, 0. */
export function sumOf(typed) {
    const total = String(typed || "").split("+").reduce((sum, part) => sum + (parseFloat(part) || 0), 0);
    return Math.round(total * 100) / 100;
}

/** What `typed` becomes after a key: only what can still be read as amounts. */
export function press(typed, key) {
    if (key === "clear") {
        return "";
    }
    if (key === "back") {
        return typed.slice(0, -1);
    }
    const part = typed.split("+").pop();
    if (key === "+") {
        return !part || typed.length > 40 ? typed : typed + "+";
    }
    if (key === ".") {
        return part.includes(".") ? typed : typed + (part ? "." : "0.");
    }
    const next = (part + key).replace(/^0+(?=\d)/, "");
    if (!/^\d{0,7}(\.\d{0,2})?$/.test(next)) {
        return typed;
    }
    return typed.slice(0, typed.length - part.length) + next;
}

/**
 * The expense sheet of My Day (client, 2026-12-31): what it was, how much, Add.
 *
 * The day is today and the clinic is a tap; the bill is one photo. What is claimed
 * again and again is offered whole at the top. Nothing here waits for the signal: see
 * outbox.js.
 */
export class FieldExpenseSheet extends Component {
    static template = "lab_field_expense.Sheet";
    props = useProps({ onClose: t.function() });

    setup() {
        this.book = useService("lab_field_expenses");
        this.orm = useService("orm");
        this.notification = usePlugin(NotificationPlugin);
        this.keys = KEYS;
        this.data = this.book.state;
        this.state = proxy({
            tab: "add", busy: false, open: null, undo: null, trouble: "",
            form: this.book.form || this.emptyForm(),
        });
        this.onKey = (ev) => this.typed(ev);
        onMounted(() => {
            window.addEventListener("keydown", this.onKey);
            this.book.refresh();
        });
        onWillUnmount(() => {
            window.removeEventListener("keydown", this.onKey);
            clearTimeout(this.undoTimer);
            const form = this.state.form;
            this.book.form = form.product_id && !form.id && !form.token ? { ...form } : null;
        });
    }

    emptyForm() {
        return { product_id: 0, typed: "", date: "", note: "", place: "", bill: null, id: 0, token: "", hasBill: false };
    }

    // ------------------------------------------------------------------ reading
    get sheet() {
        return this.data.sheet || { categories: [], usual: [], days: [], places: {}, figures: {}, employee: true };
    }

    get today() {
        // the phone's day: the copy kept on it may be yesterday's
        return luxon.DateTime.now().toISODate();
    }

    get kind() {
        return this.sheet.categories.find((one) => one.id === this.state.form.product_id);
    }

    get amount() {
        return sumOf(this.state.form.typed);
    }

    get date() {
        return this.state.form.date || this.today;
    }

    money(value) {
        const { symbol, digits } = this.sheet.currency || { symbol: "₹", digits: 2 };
        const whole = Math.abs(value % 1) < 0.005;
        return symbol + (value || 0).toLocaleString("en-IN", {
            minimumFractionDigits: whole ? 0 : digits, maximumFractionDigits: digits });
    }

    get days() {
        const now = luxon.DateTime.now();
        const rows = [0, 1, 2].map((back) => {
            const day = now.minus({ days: back });
            return {
                date: day.toISODate(),
                label: back === 0 ? _t("Today") : back === 1 ? _t("Yesterday") : day.toFormat("ccc d"),
            };
        });
        if (!rows.some((row) => row.date === this.date)) {
            rows.push({ date: this.date, label: luxon.DateTime.fromISO(this.date).toFormat("d LLL") });
        }
        return rows;
    }

    get places() {
        const names = ((this.sheet.places || {})[this.date] || []).slice(0, 3);
        const chosen = this.state.form.place;
        return chosen && !names.includes(chosen) ? [chosen, ...names] : names;
    }

    /** The line under a row: what was said of it, and where it was. */
    words(row) {
        return [row.note, row.place].filter((word) => word).join(" · ");
    }

    get drafts() {
        return this.sheet.days.some((day) => day.rows.some((row) => row.state === "draft"));
    }

    /** A second look, said beside the amount and never in the way. */
    get warning() {
        const form = this.state.form;
        if (!this.amount || !this.kind) {
            return "";
        }
        const same = (row) => row.product_id === form.product_id && row.amount === this.amount
            && row.date === this.date;
        const listed = this.sheet.days.some((day) => day.rows.some(
            (row) => same(row) && row.id !== form.id && row.state !== "refused"));
        if (listed || this.data.waiting.some((row) => same(row) && row.token !== form.token)) {
            return _t("The same is already entered for this day.");
        }
        if (this.amount >= LARGE) {
            return _t("%s: check the zeros.", this.money(this.amount));
        }
        return "";
    }

    get missing() {
        if (!this.amount) {
            return _t("Enter the amount");
        }
        if (this.kind && this.kind.say && !this.state.form.note.trim()) {
            return _t("Say what it was");
        }
        return "";
    }

    // ------------------------------------------------------------------ entering
    choose(kind) {
        this.state.form.product_id = kind.id;
        this.state.trouble = "";
    }

    otherKind() {
        this.state.form.product_id = 0;
    }

    key(key) {
        this.state.form.typed = press(this.state.form.typed, key);
    }

    typed(ev) {
        if (ev.key === "Escape") {
            return this.props.onClose();
        }
        if (this.state.tab !== "add" || !this.state.form.product_id
                || ["INPUT", "TEXTAREA"].includes(ev.target.tagName) || ev.ctrlKey || ev.metaKey) {
            return;
        }
        if (/^[0-9.+]$/.test(ev.key)) {
            this.key(ev.key);
        } else if (ev.key === "Backspace") {
            this.key("back");
        } else if (ev.key === "Enter" && !this.missing) {
            this.save();
        } else {
            return;
        }
        ev.preventDefault();
    }

    setAmount(amount) {
        this.state.form.typed = String(amount);
    }

    setDay(date) {
        const form = this.state.form;
        // a clinic of another day is not where this one was
        if (date !== this.date) {
            form.place = "";
        }
        form.date = date === this.today ? "" : date;
    }

    pickDay(ev) {
        if (ev.target.value && ev.target.value <= this.today) {
            this.setDay(ev.target.value);
        }
    }

    setPlace(name) {
        this.state.form.place = this.state.form.place === name ? "" : name;
    }

    async photo(ev) {
        const file = ev.target.files[0];
        ev.target.value = "";
        const bill = await fileToBill(file, this.notification);
        if (bill) {
            this.state.form.bill = bill;
        }
    }

    async save() {
        const form = this.state.form;
        if (this.missing || this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.trouble = "";
        const values = {
            product_id: form.product_id, name: this.kind.name, icon: this.kind.icon,
            amount: this.amount, date: this.date, note: form.note.trim(), place: form.place,
        };
        try {
            if (form.id) {
                this.book.take(await this.orm.call("lab.field.expense", "save", [{
                    ...values, id: form.id, token: form.token || "change", receipt: billToSend(form.bill) }]));
                this.state.tab = "list";
            } else {
                const token = await this.book.add(
                    { ...values, bill: billToSend(form.bill) }, form.token);
                this.said(token, values);
            }
            this.state.form = this.emptyForm();
        } catch (error) {
            this.state.trouble = this.book.refusal(error) || _t("No signal: the change is not saved. Try again.");
        } finally {
            this.state.busy = false;
        }
    }

    /** The whole thing in one tap: today, the clinic of the moment. */
    async addUsual(usual) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const values = {
                product_id: usual.product_id, name: usual.name, icon: usual.icon,
                amount: usual.amount, date: this.today, note: "",
                place: ((this.sheet.places || {})[this.today] || [])[0] || "", bill: false,
            };
            this.said(await this.book.add(values), values);
        } finally {
            this.state.busy = false;
        }
    }

    said(token, values) {
        clearTimeout(this.undoTimer);
        this.state.undo = { token, text: `${values.name} ${this.money(values.amount)}` };
        this.undoTimer = setTimeout(() => {
            this.state.undo = null;
        }, UNDO_MS);
    }

    async undo() {
        const { token } = this.state.undo;
        this.state.undo = null;
        await this.act(() => this.book.undo(token));
    }

    // ------------------------------------------------------------------ the list
    toggle(key) {
        this.state.trouble = "";
        this.state.open = this.state.open === key ? null : key;
    }

    /** The row back on the keys; one still on the phone keeps its token. */
    edit(row) {
        this.state.form = {
            product_id: row.product_id, typed: String(row.amount), note: row.note, place: row.place,
            date: row.date === this.today ? "" : row.date, token: row.token, id: row.id || 0,
            hasBill: Boolean(row.id && row.bill),
            bill: row.id || !row.bill ? null : {
                ...row.bill, preview: row.bill.mimetype.startsWith("image/")
                    ? `data:${row.bill.mimetype};base64,${row.bill.data}` : "" },
        };
        this.state.open = null;
        this.state.tab = "add";
    }

    /** A refused one entered again: a new expense, the old one stays as it was. */
    again(row) {
        this.edit({ ...row, id: 0, token: "", bill: null });
    }

    leaveEdit() {
        this.state.form = this.emptyForm();
        this.state.tab = "list";
    }

    async act(call) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.trouble = "";
        try {
            const sheet = await call();
            if (sheet) {
                this.book.take(sheet);
            }
            this.state.open = null;
        } catch (error) {
            this.state.trouble = this.book.refusal(error) || _t("No signal: nothing was changed. Try again.");
        } finally {
            this.state.busy = false;
        }
    }

    remove(row) {
        return this.act(() => (row.id
            ? this.orm.call("lab.field.expense", "remove", [row.id]) : this.book.undo(row.token)));
    }

    takeBack(row) {
        return this.act(() => this.orm.call("lab.field.expense", "take_back", [row.id]));
    }

    sendNow() {
        return this.act(() => this.orm.call("lab.field.expense", "send", []));
    }
}
