/** @odoo-module **/

import { Component, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * The calculation, on the sheet: from the month's money to the incentive, in the
 * order it is worked out, with the two figures a person decides typed in place.
 *
 *   Received − GST in it = Collected − Reworks = Base      (the strip)
 *   the base through the slabs: what fell in each, at what rate, what it gave
 *
 * Accounts types the month's rework amount in its box; a manager may pay a slab at
 * another rate, for this sheet only - the rule's own rate stays beside it. Both are
 * sent to the server, which works the sheet out again: nothing is calculated here,
 * so the screen cannot disagree with the sheet. (client, 2026-12-17)
 */
export class LabSlabWidget extends Component {
    static template = "lab_incentive.SlabWidget";
    props = useProps(standardFieldProps);

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ busy: false });
    }

    get data() {
        return this.props.record.data[this.props.name] || {};
    }

    get slabs() {
        return this.data.slabs || [];
    }

    get chain() {
        return this.data.chain || [];
    }

    get can() {
        return this.data.can || {};
    }

    get rework() {
        return this.data.rework || {};
    }

    /** A typed figure as a number, null when emptied, undefined when it is not one. */
    parse(text) {
        const clean = String(text ?? "").replace(/[,\s₹%]/g, "");
        if (clean === "") {
            return null;
        }
        const value = Number(clean);
        return Number.isFinite(value) && value >= 0 ? value : undefined;
    }

    plain(value) {
        return value ? String(Math.round(value * 100) / 100) : "";
    }

    /** One call to the sheet, then the form reads itself again. */
    async send(method, args, input, back) {
        if (this.state.busy) {
            return;
        }
        const record = this.props.record;
        this.state.busy = true;
        try {
            if (await record.isDirty()) {
                await record.save();
            }
            await this.orm.call("lab.incentive.sheet", method, [[record.resId], ...args]);
            await record.load();
        } catch (error) {
            if (input) {
                input.value = back;      // refused: the box says what the sheet still holds
            }
            throw error;
        } finally {
            this.state.busy = false;
        }
    }

    onRework(ev) {
        const amount = this.parse(ev.target.value);
        const old = this.plain(this.rework.amount);
        if (amount === undefined) {
            ev.target.value = old;
            return;
        }
        if (Math.abs((amount || 0) - (this.rework.amount || 0)) < 0.005) {
            return;
        }
        return this.send("set_rework", [amount || 0], ev.target, old);
    }

    onReworkNote(ev) {
        const note = ev.target.value.trim();
        if (note === (this.rework.note || "")) {
            return;
        }
        return this.send("set_rework", [this.rework.amount || 0, note], ev.target, this.rework.note || "");
    }

    /** The guide figure - the month's rework orders at price list - as the amount. */
    useReference() {
        return this.send("set_rework", [this.rework.reference || 0]);
    }

    onRate(slab, ev) {
        const value = this.parse(ev.target.value);
        const old = this.plain(slab.value) || "0";
        if (value === undefined || value === null || (slab.percent && value > 100)) {
            ev.target.value = old;
            return;
        }
        if (Math.abs(value - slab.value) < 1e-9) {
            return;
        }
        return this.send("set_slab_rate", [slab.id, value], ev.target, old);
    }

    resetRate(slab) {
        return this.send("set_slab_rate", [slab.id, slab.rule_value]);
    }

    resetRates() {
        return this.send("action_reset_rates", []);
    }

    onKey(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.target.blur();
        }
    }
}

registry.category("fields").add("lab_slab_widget", {
    component: LabSlabWidget,
    supportedTypes: ["json"],
});
