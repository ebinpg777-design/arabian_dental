/** @odoo-module **/
// Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.

import { Component, onWillStart, proxy, usePlugin, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatFloat } from "@web/views/fields/formatters";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

// A bill is read, not printed: 1600 px on its long side keeps every figure legible
// and turns a 6 MB phone photo into a few hundred KB.
const RECEIPT_SIDE = 1600;
const RECEIPT_MAX = 8 * 1024 * 1024;
const TAB_KEY = "ebshel_hr_expense.desk.tab";

/**
 * THE EXPENSE DESK.
 *
 *   My expenses  - tap a category, type the amount, photograph the bill, save.
 *                  The month under it, day by day, with what is still to submit.
 *   To approve   - everyone's submitted expenses with the bill beside each;
 *                  Approve or Refuse in the row, or a person's whole list at once.
 *   Reports      - a period and a grouping, one click each; any row opens into its
 *                  expenses; Excel and PDF as it stands.
 *
 * The server does everything through Odoo's own expense methods, as the user.
 */
export class ExpenseDesk extends Component {
    static template = "ebshel_hr_expense.Desk";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = usePlugin(ActionPlugin);
        const params = (this.props.action && this.props.action.params) || {};
        this.state = proxy({
            data: null,
            busy: false,
            tab: params.tab || this.recallTab(),
            period: params.period || null,
            // whose expenses: null = my own
            person: null,
            personOpen: false,
            personQuery: "",
            // the expense being entered
            pick: null,
            amount: "",
            quantity: "",
            day: null,
            name: "",
            companyPaid: false,
            receipt: null,
            saved: "",
            // approving
            refusing: null,
            reason: "",
            // a bill being looked at
            viewing: null,
            // the report
            report: null,
            preset: "month",
            options: { date_from: null, date_to: null, group: "category", states: [], scope: "all" },
            openKey: null,
            lines: null,
        });
        onWillStart(async () => {
            await this.load();
            if (this.state.tab === "approve" && !this.state.data.approve) {
                this.state.tab = "mine";
            }
            if (this.state.tab === "report") {
                await this.loadReport();
            }
        });
    }

    recallTab() {
        const tab = browser.localStorage.getItem(TAB_KEY);
        return ["mine", "approve", "report"].includes(tab) ? tab : "mine";
    }

    // ------------------------------------------------------------ server
    async call(method, args, kwargs) {
        if (this.state.busy) {
            return false;
        }
        this.state.busy = true;
        try {
            const data = await this.orm.call("hr.expense", method, args, method === "desk_add" ? kwargs : { ...(kwargs || {}), employee_id: this.state.person });
            this.state.data = data;
            this.state.period = data.period;
            if (!this.state.day) {
                this.state.day = data.today;
            }
            return data;
        } finally {
            this.state.busy = false;
        }
    }

    // ------------------------------------------------------------ for whom
    get peopleFound() {
        const words = this.state.personQuery.toLowerCase().split(/\s+/).filter(Boolean);
        return (this.state.data.people || [])
            .filter((p) => words.every((w) => `${p.name} ${p.department}`.toLowerCase().includes(w)))
            .slice(0, 30);
    }

    togglePeople() {
        this.state.personOpen = !this.state.personOpen;
        this.state.personQuery = "";
    }

    async pickPerson(id) {
        const before = this.state.person;
        this.state.person = id;
        this.state.personOpen = false;
        this.state.saved = "";
        try {
            await this.load();
        } catch (error) {
            this.state.person = before;
            throw error;
        }
    }

    onPersonKey(ev) {
        if (ev.key === "Enter" && this.peopleFound.length) {
            this.pickPerson(this.peopleFound[0].id);
        } else if (ev.key === "Escape") {
            this.state.personOpen = false;
        }
    }

    load() {
        return this.call("desk_data", [], { period: this.state.period });
    }

    go(period) {
        this.state.period = period;
        return this.load();
    }

    async setTab(tab) {
        this.state.tab = tab;
        browser.localStorage.setItem(TAB_KEY, tab);
        if (tab === "report" && !this.state.report) {
            await this.loadReport();
        }
    }

    // ------------------------------------------------------------ figures
    money(value) {
        const cur = this.state.data.currency;
        const text = formatFloat(value || 0, { digits: [16, cur.digits] });
        return cur.position === "after" ? `${text} ${cur.symbol}` : `${cur.symbol} ${text}`;
    }

    amount(value) {
        return formatFloat(value || 0, { digits: [16, this.state.data.currency.digits] });
    }

    parse(text) {
        const clean = String(text ?? "").replace(/[,\s₹]/g, "");
        if (clean === "") {
            return null;
        }
        const value = Number(clean);
        return Number.isFinite(value) && value > 0 ? value : undefined;
    }

    // ------------------------------------------------------------ entering
    get picked() {
        return this.state.data.categories.find((c) => c.id === this.state.pick) || null;
    }

    pickCategory(category) {
        this.state.pick = this.state.pick === category.id ? null : category.id;
        this.state.saved = "";
    }

    /** What the quantity typed comes to, for a category claimed by quantity. */
    get quantityTotal() {
        const quantity = this.parse(this.state.quantity);
        return quantity && this.picked ? quantity * this.picked.price : 0;
    }

    get canSave() {
        if (!this.picked || this.state.busy) {
            return false;
        }
        return !!this.parse(this.picked.has_cost ? this.state.quantity : this.state.amount);
    }

    readFile(file) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.onerror = () => reject(reader.error);
            reader.readAsDataURL(file);
        });
    }

    loadImage(url) {
        return new Promise((resolve, reject) => {
            const image = new Image();
            image.onload = () => resolve(image);
            image.onerror = () => reject(new Error("image"));
            image.src = url;
        });
    }

    /** A photo made small enough to send from a phone on mobile data. */
    async shrink(file) {
        const url = await this.readFile(file);
        if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
            return { url, mimetype: file.type };
        }
        try {
            const image = await this.loadImage(url);
            const scale = Math.min(1, RECEIPT_SIDE / Math.max(image.width, image.height));
            if (scale === 1 && file.size < 600 * 1024) {
                return { url, mimetype: file.type };
            }
            const canvas = document.createElement("canvas");
            canvas.width = Math.round(image.width * scale);
            canvas.height = Math.round(image.height * scale);
            canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
            return { url: canvas.toDataURL("image/jpeg", 0.82), mimetype: "image/jpeg" };
        } catch {
            return { url, mimetype: file.type };
        }
    }

    async fileToReceipt(file) {
        if (!file) {
            return null;
        }
        if (!(file.type.startsWith("image/") || file.type === "application/pdf")) {
            this.notification.add(_t("A bill is a photo or a PDF."), { type: "warning" });
            return null;
        }
        const { url, mimetype } = await this.shrink(file);
        const data = url.slice(url.indexOf(",") + 1);
        if (data.length * 0.75 > RECEIPT_MAX) {
            this.notification.add(_t("The bill is larger than 8 MB: attach a smaller photo."), { type: "warning" });
            return null;
        }
        return { name: file.name || "bill.jpg", data, mimetype, preview: mimetype.startsWith("image/") ? url : "" };
    }

    async onReceipt(ev) {
        const file = ev.target.files && ev.target.files[0];
        ev.target.value = "";
        const receipt = await this.fileToReceipt(file);
        if (receipt) {
            this.state.receipt = receipt;
        }
    }

    /** A bill added to an expense already saved. */
    async onRowReceipt(row, ev) {
        const file = ev.target.files && ev.target.files[0];
        ev.target.value = "";
        const receipt = await this.fileToReceipt(file);
        if (receipt) {
            const { name, data, mimetype } = receipt;
            await this.call("desk_attach", [[row.id], { name, data, mimetype }], { period: this.state.period });
        }
    }

    async save(submit) {
        const category = this.picked;
        if (!this.canSave) {
            return;
        }
        const receipt = this.state.receipt;
        const values = {
            product_id: category.id,
            date: this.state.day,
            name: this.state.name,
            company_paid: this.state.companyPaid,
            submit: !!submit,
            receipt: receipt ? { name: receipt.name, data: receipt.data, mimetype: receipt.mimetype } : false,
        };
        if (category.has_cost) {
            values.quantity = this.parse(this.state.quantity);
        } else {
            values.amount = this.parse(this.state.amount);
        }
        values.employee_id = this.state.person;
        const data = await this.call("desk_add", [values], { period: this.state.period });
        if (data) {
            // the next bill is usually the same kind, on the same day
            this.state.amount = "";
            this.state.quantity = "";
            this.state.name = "";
            this.state.receipt = null;
            this.state.saved = submit ? _t("Saved and submitted") : _t("Saved");
        }
    }

    onEntryKey(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.save(false);
        }
    }

    // ------------------------------------------------------------ my rows
    act(ids, action, extra) {
        return this.call("desk_act", [ids, action], { period: this.state.period, ...(extra || {}) });
    }

    submitAll() {
        return this.call("desk_submit_all", [], { period: this.state.period });
    }

    openForm(row) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "hr.expense",
            res_id: row.id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    view(row) {
        if (!row.receipt) {
            return;
        }
        if (row.receipt_image) {
            this.state.viewing = { id: row.receipt, name: row.name, amount: row.amount };
        } else {
            browser.open(`/web/content/${row.receipt}`, "_blank");
        }
    }

    // ------------------------------------------------------------ approving
    get approveCount() {
        return this.state.data.approve ? this.state.data.approve.count : 0;
    }

    approvePerson(person) {
        return this.act(person.rows.map((row) => row.id), "approve");
    }

    startRefuse(row) {
        this.state.refusing = row.id;
        this.state.reason = "";
    }

    async confirmRefuse(row) {
        if (!this.state.reason.trim()) {
            return;
        }
        const done = await this.act([row.id], "refuse", { reason: this.state.reason });
        if (done) {
            this.state.refusing = null;
        }
    }

    // ------------------------------------------------------------ the report
    async loadReport() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const report = await this.orm.call("hr.expense", "desk_report", [this.reportOptions]);
            this.state.report = report;
            this.state.options.date_from = report.date_from;
            this.state.options.date_to = report.date_to;
            this.state.options.group = report.group;
            this.state.openKey = null;
            this.state.lines = null;
        } finally {
            this.state.busy = false;
        }
    }

    get reportOptions() {
        const { date_from, date_to, group, states, scope } = this.state.options;
        return { date_from, date_to, group, states: [...states], scope };
    }

    setPreset(preset) {
        this.state.preset = preset.key;
        this.state.options.date_from = preset.from;
        this.state.options.date_to = preset.to;
        return this.loadReport();
    }

    setDate(which, value) {
        if (!value) {
            return;
        }
        this.state.preset = "";
        this.state.options[which] = value;
        return this.loadReport();
    }

    setGroup(group) {
        this.state.options.group = group;
        return this.loadReport();
    }

    setScope(scope) {
        this.state.options.scope = scope;
        return this.loadReport();
    }

    /** The status chips: all on to begin with; a click leaves that one out. */
    toggleState(chip) {
        const all = this.state.report.states.map((s) => s.key);
        const on = this.state.options.states.length ? [...this.state.options.states] : all;
        const next = on.includes(chip.key) ? on.filter((key) => key !== chip.key) : [...on, chip.key];
        this.state.options.states = next.length === all.length || !next.length ? [] : next;
        return this.loadReport();
    }

    async toggleRow(row) {
        if (this.state.openKey === row.key) {
            this.state.openKey = null;
            this.state.lines = null;
            return;
        }
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            this.state.lines = await this.orm.call("hr.expense", "desk_report_lines", [this.reportOptions, row.key]);
            this.state.openKey = row.key;
        } finally {
            this.state.busy = false;
        }
    }

    async openList(row) {
        const action = await this.orm.call("hr.expense", "desk_report_open", [this.reportOptions], {
            key: row ? row.key : null,
        });
        this.action.doAction(action);
    }

    exportXlsx() {
        const options = encodeURIComponent(JSON.stringify(this.reportOptions));
        this.action.doAction({ type: "ir.actions.act_url", url: `/ebshel_hr_expense/report.xlsx?options=${options}`, target: "download" });
    }

    async print() {
        const action = await this.orm.call("hr.expense", "desk_report_print", [this.reportOptions]);
        this.action.doAction(action);
    }
}

registry.category("actions").add("ebshel_hr_expense.desk", ExpenseDesk);
