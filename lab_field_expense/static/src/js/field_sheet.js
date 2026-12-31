/** @odoo-module **/

import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/**
 * The collection and expense sheet (client, 2026-12-31): the executives' paper one. A
 * card a day on a phone, the paper's own table on a wider screen. On each day the
 * kilometres are the Travel's or the GPS's, as the executive says.
 */
export class FieldSheet extends Component {
    static template = "lab_field_expense.FieldSheet";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.ui = useService("ui");
        this.state = proxy({ data: null, busy: false, empty: false });
        onWillStart(() => this.load());
    }

    get data() {
        return this.state.data;
    }

    async call(method, args) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            return await this.orm.call("lab.field.sheet", method, args);
        } finally {
            this.state.busy = false;
        }
    }

    async load(from = null, to = null, person = null) {
        const data = await this.call("sheet", [from, to, person]);
        if (data) {
            this.state.data = data;
        }
    }

    period(one) {
        return this.load(one.from, one.to, this.data.person.id);
    }

    isPeriod(one) {
        return one.from === this.data.from && one.to === this.data.to;
    }

    setDate(which, value) {
        if (!value) {
            return;
        }
        let { from, to } = this.data;
        if (which === "from") {
            from = value;
            to = to < from ? from : to;
        } else {
            to = value;
            from = from > to ? to : from;
        }
        return this.load(from, to, this.data.person.id);
    }

    setPerson(value) {
        return this.load(this.data.from, this.data.to, parseInt(value));
    }

    async choose(rows, source) {
        const ids = rows.filter((row) => row.trip_id && !row.locked && row.source !== source).map((row) => row.trip_id);
        if (!ids.length) {
            return;
        }
        const { from, to, person } = this.data;
        const data = await this.call("choose_km", [ids, source, from, to, person.id]);
        if (data) {
            this.state.data = data;
            if (rows.length > 1) {
                this.notification.add(_t("%s day(s) changed.", data.changed), { type: "success" });
            }
        }
    }

    /** The days that are not all one or the other can be set in one tap. */
    get open() {
        return this.data.rows.filter((row) => row.trip_id && !row.locked && row.gps_km);
    }

    get shown() {
        return this.state.empty ? this.data.rows : this.data.rows.filter((row) => row.trip_id || row.collected || row.expense);
    }

    get hidden() {
        return this.data.rows.length - this.data.rows.filter((row) => row.trip_id || row.collected || row.expense).length;
    }

    async print() {
        const { from, to, person } = this.data;
        const action = await this.call("print_sheet", [from, to, person.id]);
        if (action) {
            await this.action.doAction(action);
        }
    }

    back() {
        window.history.back();
    }

    number(value, digits) {
        const whole = Math.abs(value - Math.round(value)) < 0.005;
        return (value || 0).toLocaleString("en-IN", { minimumFractionDigits: whole ? 0 : digits, maximumFractionDigits: digits });
    }

    money(value) {
        return this.data.symbol + this.number(value, 2);
    }

    /** In the table: nothing for nothing, as on the paper. */
    cell(value) {
        return value ? this.number(value, 2) : "";
    }

    km(value) {
        return this.number(value, 1);
    }
}

registry.category("actions").add("lab_field_sheet", FieldSheet);
