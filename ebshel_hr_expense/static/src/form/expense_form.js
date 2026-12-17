/** @odoo-module **/
// Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
// The expense form: what it was for is a tile, the amount takes a sum, the day is a
// strip, who paid is two buttons, the bill is dropped, pasted or photographed.

import { Component, onMounted, onWillDestroy, proxy, signal, t, useEffect, usePlugin, useProps } from "@odoo/owl";
import { getCurrency } from "@web/core/currency";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { ExpenseFormView, ExpenseFormController } from "@hr_expense/views/expense_form_view";
import { useInputField } from "@web/views/fields/input_field_hook";
import { useNumpadDecimal } from "@web/views/fields/numpad_decimal_hook";
import { parseFloat as parseAmount } from "@web/views/fields/parsers";
import { formatFloat } from "@web/views/fields/formatters";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { useFileViewer } from "@web/core/file_viewer/file_viewer_hook";
import { FileModel } from "@web/core/file_viewer/file_model";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";
import { billToSend, fileOf, fileToBill } from "../bill";

const { DateTime } = luxon;
const TILES = 8;

/** "250+120-20" is an amount too: what it comes to, or undefined. */
export function sumOf(text) {
    // Odoo reads a lone comma as a decimal point, so "4,243" would be 4.24: here the
    // language's own thousands separator is one
    const plain = String(text ?? "").replace(/[\s₹]/g, "").replaceAll(localization.thousandsSep || "\u0000", "");
    if (!plain) {
        return 0;
    }
    try {
        return parseAmount(/[+*/-]/.test(plain.slice(1)) && !plain.startsWith("=") ? `=${plain}` : plain, {
            allowOperation: true,
        });
    } catch {
        return undefined;
    }
}

// ------------------------------------------------------------------ what it was for
export class ExpenseTiles extends Component {
    static template = "ebshel_hr_expense.Tiles";
    props = useProps({ ...standardFieldProps });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ categories: [], all: false, query: "" });
        useEffect(() => {
            this.load(this.props.record.data.employee_id?.id || false);
        });
    }

    async load(employeeId) {
        if (this.loadedFor === employeeId) {
            return;
        }
        this.loadedFor = employeeId;
        const categories = await this.orm.silent.call("hr.expense", "form_categories", [employeeId]);
        if (this.loadedFor === employeeId) {
            this.state.categories = categories;
        }
    }

    get value() {
        return this.props.record.data[this.props.name] || null;
    }

    get current() {
        return this.value && this.state.categories.find((c) => c.id === this.value.id);
    }

    get invalid() {
        return this.props.record.isFieldInvalid(this.props.name);
    }

    /** The chosen one is always among the tiles, wherever it stands in the list. */
    get tiles() {
        const words = this.state.query.toLowerCase().split(/\s+/).filter(Boolean);
        const found = this.state.categories.filter((c) => words.every((w) => c.name.toLowerCase().includes(w)));
        if (this.state.all) {
            return found;
        }
        const first = found.slice(0, TILES);
        return this.current && !first.includes(this.current) ? [...first.slice(0, TILES - 1), this.current] : first;
    }

    pick(category) {
        const { record, name } = this.props;
        const before = this.value;
        const values = { [name]: { id: category.id, display_name: category.name } };
        // a description nobody typed is the category's own name: it changes with it
        const said = (record.data.name || "").trim();
        const own = this.current ? [this.current.name, before.display_name] : [before && before.display_name];
        if (!said || own.includes(said)) {
            values.name = category.name;
        }
        this.state.all = false;
        this.state.query = "";
        return record.update(values);
    }
}

registry.category("fields").add("expense_tiles", {
    component: ExpenseTiles,
    displayName: _t("Expense categories as tiles"),
    supportedTypes: ["many2one"],
    isEmpty: () => false,
});

// ------------------------------------------------------------------ how much
export class ExpenseAmount extends Component {
    static template = "ebshel_hr_expense.Amount";
    props = useProps({
        ...standardFieldProps,
        add: t.array().optional(),
    });
    input = signal.ref();

    setup() {
        this.state = proxy({ sum: null });
        useInputField({
            ref: this.input,
            getValue: () => (this.value ? this.format(this.value) : ""),
            parse: (text) => {
                const value = sumOf(text);
                if (value === undefined || value < 0) {
                    throw new Error("amount");
                }
                return value;
            },
        });
        useNumpadDecimal(this.input);
    }

    get value() {
        return this.props.record.data[this.props.name];
    }

    get isMoney() {
        return this.props.record.fields[this.props.name].type === "monetary";
    }

    get symbol() {
        const currency = this.isMoney && this.props.record.data.currency_id;
        return currency ? currencyOf(currency.id).symbol : "";
    }

    format(value) {
        return formatFloat(value || 0, { digits: [16, Number.isInteger(value) ? 0 : 2] });
    }

    onInput(ev) {
        const text = ev.target.value;
        const sum = /\d\s*[+*/-]/.test(text) ? sumOf(text) : null;
        this.state.sum = sum ? this.format(sum) : null;
    }

    onChange() {
        this.state.sum = null;
    }

    more(step) {
        this.state.sum = null;
        const typed = sumOf(this.input() ? this.input().value : "") || 0;
        return this.props.record.update({ [this.props.name]: typed + step });
    }
}

function currencyOf(id) {
    return getCurrency(id) || { symbol: "" };
}

const amountField = {
    component: ExpenseAmount,
    displayName: _t("Amount that takes a sum"),
    supportedTypes: ["monetary", "float"],
    isEmpty: () => false,
    extractProps: ({ options }) => ({ add: options.add }),
};
registry.category("fields").add("expense_amount", amountField);

// ------------------------------------------------------------------ which day
export class ExpenseDay extends Component {
    static template = "ebshel_hr_expense.Day";
    props = useProps({ ...standardFieldProps });

    get value() {
        return this.props.record.data[this.props.name] || null;
    }

    get iso() {
        return this.value ? this.value.toISODate() : "";
    }

    get today() {
        return DateTime.local().toISODate();
    }

    get late() {
        return this.iso > this.today;
    }

    get days() {
        const now = DateTime.local().startOf("day");
        return [6, 5, 4, 3, 2, 1, 0].map((back) => {
            const day = now.minus({ days: back });
            return { iso: day.toISODate(), week: back ? day.toFormat("ccc") : _t("Today"), day: day.toFormat("d") };
        });
    }

    get label() {
        return this.value ? this.value.toFormat("cccc d LLLL yyyy") : "";
    }

    set(iso) {
        if (iso) {
            this.props.record.update({ [this.props.name]: DateTime.fromISO(iso) });
        }
    }
}

registry.category("fields").add("expense_day", {
    component: ExpenseDay,
    displayName: _t("The last seven days"),
    supportedTypes: ["date"],
    isEmpty: () => false,
});

// ------------------------------------------------------------------ who paid
export class ExpensePaidBy extends Component {
    static template = "ebshel_hr_expense.PaidBy";
    props = useProps({ ...standardFieldProps });

    get choices() {
        return [
            { key: "own_account", icon: "fa-user", name: _t("Employee"), say: _t("to be paid back") },
            { key: "company_account", icon: "fa-building-o", name: _t("Company"), say: _t("nothing to pay back") },
        ];
    }

    get value() {
        return this.props.record.data[this.props.name];
    }

    set(key) {
        if (!this.props.readonly) {
            this.props.record.update({ [this.props.name]: key });
        }
    }
}

registry.category("fields").add("expense_paid_by", {
    component: ExpensePaidBy,
    displayName: _t("Who paid"),
    supportedTypes: ["selection"],
    isEmpty: () => false,
});

// ------------------------------------------------------------------ the bill
export class ExpenseBill extends Component {
    static template = "ebshel_hr_expense.Bill";
    props = useProps({ ...standardWidgetProps });

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.viewer = useFileViewer();
        this.state = proxy({ bills: [], over: false, busy: false });
        useEffect(() => {
            const { resId, data } = this.props.record;
            this.load(resId, data.nb_attachment);
        });
        // a picture copied anywhere - WhatsApp, a screenshot - is pasted with Ctrl+V
        this.onPaste = (ev) => {
            const file = fileOf(ev.clipboardData);
            if (file && this.editable) {
                ev.preventDefault();
                this.add(file);
            }
        };
        onMounted(() => document.addEventListener("paste", this.onPaste));
        onWillDestroy(() => document.removeEventListener("paste", this.onPaste));
    }

    get editable() {
        return this.props.record.data.is_editable;
    }

    async load(resId) {
        this.state.bills = resId ? await this.orm.silent.call("hr.expense", "form_bills", [[resId]]) : [];
    }

    get removable() {
        return this.editable && ["draft", "submitted"].includes(this.props.record.data.state);
    }

    isImage(bill) {
        return bill.mimetype.startsWith("image/");
    }

    async add(file) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const bill = await fileToBill(file, this.notification);
            const { record } = this.props;
            // the bill hangs on the expense: it is saved first, as Odoo's own button does
            if (bill && (await record.save()) !== false) {
                await this.orm.call("hr.expense", "form_attach", [[record.resId], billToSend(bill)]);
                await record.load();
                await this.load(record.resId);
            }
        } finally {
            this.state.busy = false;
        }
    }

    onFile(ev) {
        const file = ev.target.files && ev.target.files[0];
        ev.target.value = "";
        return file && this.add(file);
    }

    onDrop(ev) {
        this.state.over = false;
        const file = fileOf(ev.dataTransfer);
        return file && this.editable && this.add(file);
    }

    open(bill) {
        const files = this.state.bills.map((b) => Object.assign(new FileModel(), { ...b, type: "binary" }));
        this.viewer.open(files.find((f) => f.id === bill.id), files);
    }

    async remove(bill) {
        const { record } = this.props;
        if ((await record.save()) === false) {
            return;
        }
        await this.orm.call("hr.expense", "form_remove_bill", [[record.resId], bill.id]);
        await record.load();
        await this.load(record.resId);
    }
}

registry.category("view_widgets").add("expense_bill", { component: ExpenseBill });

// ------------------------------------------------------------------ beside the form
export class ExpenseHabits extends Component {
    static template = "ebshel_hr_expense.Habits";
    props = useProps({ ...standardWidgetProps });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ info: null });
        useEffect(() => {
            const { resId, data } = this.props.record;
            const day = data.date ? data.date.toISODate() : false;
            this.load(data.employee_id?.id || false, day, resId || false, data.state);
        });
    }

    async load(...about) {
        const key = JSON.stringify(about);
        if (this.loaded === key) {
            return;
        }
        this.loaded = key;
        const info = await this.orm.silent.call("hr.expense", "form_habits", about.slice(0, 3));
        if (this.loaded === key) {
            this.state.info = info;
        }
    }

    get editable() {
        const { is_editable, state } = this.props.record.data;
        return is_editable && state === "draft";
    }

    money(value) {
        const { symbol, position, digits } = this.state.info.currency;
        const text = formatFloat(value || 0, { digits: [16, digits] });
        return position === "after" ? `${text} ${symbol}` : `${symbol} ${text}`;
    }

    /** With this one, what the month comes to. */
    get monthWith() {
        const { data } = this.props.record;
        return this.state.info.month.total + (data.state === "refused" ? 0 : data.total_amount || 0);
    }

    async again(row) {
        const { record } = this.props;
        await record.update({
            product_id: { id: row.product_id, display_name: row.product },
            name: row.name,
            payment_mode: row.payment_mode,
        });
        await record.update(row.has_cost ? { quantity: row.quantity } : { total_amount_currency: row.amount });
    }
}

registry.category("view_widgets").add("expense_habits", { component: ExpenseHabits });

// ------------------------------------------------------------------ the form itself
export class DeskExpenseFormController extends ExpenseFormController {
    setup() {
        super.setup();
        this.actionPlugin = usePlugin(ActionPlugin);
    }

    /** "Submit and New" asks about a duplicate as Submit does, then the next expense
     *  takes the place of this one instead of piling up in the breadcrumb. */
    async beforeExecuteActionButton(clickParams) {
        if (clickParams.name !== "action_submit_and_new") {
            return super.beforeExecuteActionButton(...arguments);
        }
        const go = await super.beforeExecuteActionButton({ ...clickParams, name: "action_submit" });
        if (go !== false) {
            const next = await this.orm.call("hr.expense", "action_submit_and_new", [[this.model.root.resId]]);
            await this.actionPlugin.doAction({ ...next, context: { ...user.context, ...next.context } }, {
                index: Math.max(0, this.env.config.breadcrumbs.length - 1),
            });
        }
        return false;
    }
}

registry.category("views").add("ebshel_expense_form", { ...ExpenseFormView, Controller: DeskExpenseFormController });
