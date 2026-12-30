/** @odoo-module **/

import { Component, onMounted, onPatched, onWillUnmount, proxy, signal, t, useProps } from "@odoo/owl";
import { formatCurrency } from "@web/core/currency";
import { _t } from "@web/core/l10n/translation";
import { usePopover } from "@web/core/popover/popover_hook";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * Aligner trays, counted instead of noted.
 *
 * Clear aligners are one line of quantity 1 whose price is the number of trays -
 * so many upper, so many lower - times a price per tray. The counts used to be a
 * note under the line and the unit price a sum done on a calculator. Here the
 * line has a tray pad: two racks of numbered trays, where tapping tray 14 says
 * "fourteen", a price per tray that starts at the product's, and a total that
 * can be typed instead when one was agreed. The line prices itself from it.
 */

export const TRAY_MAX = 99;
const RACK = 30;          // trays on a rack before it grows
const RACK_ROW = 10;

export function clampTrays(n) {
    const value = Math.round(Number(n) || 0);
    return Math.min(TRAY_MAX, Math.max(0, value));
}

/** How many numbered trays a rack shows for a count: 30, or the next full row. */
export function rackSize(count) {
    return Math.min(TRAY_MAX, Math.max(RACK, Math.ceil((count + 1) / RACK_ROW) * RACK_ROW));
}

/** "U 14 · L 12" - the counts as the lab writes them, shortest form. */
export function trayShort(upper, lower) {
    const parts = [];
    if (upper) {
        parts.push("U " + upper);
    }
    if (lower) {
        parts.push("L " + lower);
    }
    return parts.join(" · ");
}

/** The jaw the counts say: written on the line with them. */
export function trayJaw(upper, lower) {
    return upper && lower ? "ul" : upper ? "upper" : lower ? "lower" : false;
}

/** "1,234.5" / "1234,5" typed by a hand -> a number, or NaN. */
export function parseAmount(text) {
    const clean = String(text || "").replace(/[^0-9.]/g, "");
    return clean ? parseFloat(clean) : NaN;
}

/** A rate without noise: 500, 833.33, never 833.333333. */
export function rateLabel(rate) {
    const rounded = Math.round((rate || 0) * 100) / 100;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(2);
}

export class TrayPad extends Component {
    static template = "sale_custom.TrayPad";
    props = useProps({
        upper: t.number(),
        lower: t.number(),
        rate: t.number(),
        included: t.boolean(),
        currencyId: t.any().optional(),
        title: t.string().optional(),
        productId: t.any().optional(),
        partnerId: t.any().optional(),
        lineId: t.any().optional(),
        // the price typed by hand is off the tray price by this much (0: it is not)
        gap: t.number().optional(),
        showPrice: t.boolean().optional(),
        onChange: t.function(),
        onReprice: t.function().optional(),
        close: t.function().optional(),
    });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({
            upper: clampTrays(this.props.upper),
            lower: clampTrays(this.props.lower),
            rate: this.props.rate || 0,
            hint: null,
            gap: this.props.gap || 0,
        });
        onMounted(() => this.loadHint());
    }

    get showPrice() {
        return this.props.showPrice !== false;
    }
    get jaws() {
        return [
            { key: "upper", name: _t("Upper"), count: this.state.upper },
            { key: "lower", name: _t("Lower"), count: this.state.lower },
        ];
    }
    rack(jaw) {
        const size = rackSize(jaw.count);
        return Array.from({ length: size }, (_, i) => i + 1);
    }
    get total() {
        return this.state.upper + this.state.lower;
    }
    get amount() {
        return Math.round(this.total * this.state.rate * 100) / 100;
    }
    money(value) {
        return formatCurrency(value || 0, this.props.currencyId);
    }
    rateText(rate) {
        return formatCurrency(Math.round((rate || 0) * 100) / 100, this.props.currencyId,
            { digits: [16, Number.isInteger(Math.round((rate || 0) * 100) / 100) ? 0 : 2] });
    }
    get rateValue() {
        return this.state.rate ? rateLabel(this.state.rate) : "";
    }
    get amountValue() {
        return this.total && this.state.rate ? this.amount.toFixed(2) : "";
    }
    get taxWord() {
        return this.props.included ? _t("incl. tax") : _t("plus tax");
    }

    async loadHint() {
        if (!this.showPrice || !this.props.productId) {
            return;
        }
        try {
            this.state.hint = await this.orm.call("sale.order.line", "tray_price_hint", [
                this.props.productId, this.props.partnerId || false, this.props.lineId || false,
            ]);
        } catch {
            this.state.hint = null;
            return;
        }
        // a line with no rate of its own yet starts at the product's
        if (!this.state.rate && this.state.hint.standard) {
            this.state.rate = this.state.hint.standard;
        }
    }
    get standard() {
        return this.state.hint ? this.state.hint.standard : 0;
    }
    get last() {
        const last = this.state.hint && this.state.hint.last;
        return last && Math.abs(last.rate - this.standard) > 0.004 ? last : null;
    }
    isRate(rate) {
        return Math.abs((this.state.rate || 0) - (rate || 0)) < 0.004;
    }

    // ------------------------------------------------------------ the counts
    set(jaw, count) {
        this.state[jaw] = clampTrays(count);
        this.emit();
    }
    /** Tap tray N: N trays. Tap the last one again: one less. */
    tap(jaw, n) {
        this.set(jaw.key, jaw.count === n ? n - 1 : n);
    }
    step(jaw, by) {
        this.set(jaw.key, jaw.count + by);
    }
    onCount(jaw, ev) {
        this.set(jaw.key, parseAmount(ev.target.value));
        ev.target.value = String(this.state[jaw.key]);
    }
    sameAsUpper() {
        this.set("lower", this.state.upper);
    }
    clear() {
        this.state.upper = 0;
        this.state.lower = 0;
        this.emit();
    }

    // ------------------------------------------------------------ the price
    setRate(rate) {
        this.state.rate = Math.max(0, Math.round((rate || 0) * 1e6) / 1e6);
        this.emit();
    }
    onRate(ev) {
        const rate = parseAmount(ev.target.value);
        if (Number.isFinite(rate)) {
            this.setRate(rate);
        }
        ev.target.value = this.rateValue;
    }
    /** A total agreed with the doctor is a rate: what it comes to per tray. */
    onAmount(ev) {
        const amount = parseAmount(ev.target.value);
        if (Number.isFinite(amount) && this.total) {
            this.setRate(amount / this.total);
        }
        ev.target.value = this.amountValue;
    }
    reprice() {
        this.state.gap = 0;
        this.props.onReprice?.();
    }

    emit() {
        this.props.onChange({
            upper: this.state.upper, lower: this.state.lower, rate: this.state.rate,
        });
    }
    done() {
        this.props.close?.();
    }
    onKeydown(ev) {
        if (ev.key === "Enter" && ev.target.tagName === "INPUT") {
            ev.preventDefault();
            ev.stopPropagation();
            ev.target.blur();
        }
    }
}

export class TrayField extends Component {
    static template = "sale_custom.TrayField";
    props = useProps({ ...standardFieldProps });
    rootRef = signal.ref();
    buttonRef = signal.ref();

    setup() {
        this.popover = usePopover(TrayPad, {
            position: "bottom-start",
            onClose: () => this.flush(),
        });
        this.pending = null;
        this.hadButton = false;
        this.editableAt = 0;
        onWillUnmount(() => this.flush());
        onMounted(() => this.noteButton());
        onPatched(() => this.noteButton());
    }

    /** When the cell became something that can be pressed: the row has just been
     *  put in edition (the same component, drawn again - not a new one). */
    noteButton() {
        const has = !!this.buttonRef();
        if (has && !this.hadButton) {
            this.editableAt = performance.now();
        }
        this.hadButton = has;
    }

    /**
     * A click on the cell of a row not yet in edition puts the row in edition, and a
     * tick later the list hands this field the focus: that click was for the pad.
     * Focus that arrives any later is somebody tabbing along the row, or the pad
     * handing the focus back as it closes - neither asked for it to open.
     */
    onFocus() {
        if (performance.now() - this.editableAt < 500) {
            this.open();
        }
    }

    get data() {
        return this.props.record.data;
    }
    get priced() {
        return !!this.data.tray_priced;
    }
    get upper() {
        return this.data[this.props.name] || 0;
    }
    get lower() {
        return this.data.tray_lower || 0;
    }
    get count() {
        return this.upper + this.lower;
    }
    get short() {
        return trayShort(this.upper, this.lower);
    }
    get currencyId() {
        const currency = this.data.currency_id;
        return currency ? currency.id : false;
    }
    get rate() {
        return this.data.tray_price || 0;
    }
    get sub() {
        if (!this.count) {
            return "";
        }
        const trays = this.count === 1 ? _t("1 tray") : _t("%s trays", this.count);
        if (!this.rate) {
            return trays;
        }
        return trays + " × " + formatCurrency(Math.round(this.rate * 100) / 100, this.currencyId,
            { digits: [16, Number.isInteger(Math.round(this.rate * 100) / 100) ? 0 : 2] });
    }
    get off() {
        return !!this.data.tray_off;
    }
    get offTitle() {
        const gap = this.data.tray_gap || 0;
        const amount = formatCurrency(Math.abs(gap), this.currencyId);
        return gap < 0
            ? _t("The unit price was typed by hand: %s less than the trays × the rate.", amount)
            : _t("The unit price was typed by hand: %s more than the trays × the rate.", amount);
    }

    open() {
        if (this.props.readonly || this.popover.isOpen || !this.rootRef() || !this.priced) {
            return;
        }
        const data = this.data;
        const parent = this.props.record._parentRecord;
        const partner = data.order_partner_id || (parent && parent.data.partner_id) || false;
        this.popover.open(this.rootRef(), {
            upper: this.upper,
            lower: this.lower,
            rate: this.rate,
            included: !!data.tray_price_included,
            currencyId: this.currencyId,
            title: data.product_id ? data.product_id.display_name : "",
            productId: data.product_id ? data.product_id.id : false,
            partnerId: partner ? partner.id : false,
            lineId: this.props.record.resId || false,
            gap: this.off ? data.tray_gap || 0 : 0,
            onChange: (vals) => this.queue(vals),
            onReprice: () => this.reprice(),
        });
    }
    onKeydown(ev) {
        if (["Enter", " ", "ArrowDown"].includes(ev.key) && !this.popover.isOpen) {
            ev.preventDefault();
            ev.stopPropagation();
            this.open();
        }
    }

    /** What the pad says, written a moment after the hand stops: every tap asks the
     *  server for the price, and five taps in a second need one answer. */
    queue(vals) {
        this.pending = vals;
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.flush(), 350);
    }
    async flush() {
        clearTimeout(this.timer);
        const vals = this.pending;
        this.pending = null;
        if (!vals || this.props.readonly) {
            return;
        }
        const changes = {};
        if (vals.upper !== this.upper) {
            changes[this.props.name] = vals.upper;
        }
        if (vals.lower !== this.lower) {
            changes.tray_lower = vals.lower;
        }
        if (Math.abs((vals.rate || 0) - this.rate) > 1e-7 && (vals.upper + vals.lower || this.rate)) {
            changes.tray_price = vals.rate || 0;
        }
        // the jaw follows the trays, as it follows the teeth
        const jaw = trayJaw(vals.upper, vals.lower);
        if (jaw && "ul" in this.props.record.activeFields && this.data.ul !== jaw
                && (changes[this.props.name] !== undefined || changes.tray_lower !== undefined)) {
            changes.ul = jaw;
        }
        if (Object.keys(changes).length) {
            await this.props.record.update(changes);
        }
    }
    /** The hand-typed price, put back to what the trays come to. */
    async reprice() {
        await this.flush();
        const price = this.data.tray_unit_price;
        if (price && !this.props.readonly) {
            await this.props.record.update({ price_unit: price });
        }
    }
}

export const trayField = {
    component: TrayField,
    displayName: _t("Aligner trays"),
    supportedTypes: ["integer"],
    // The pad writes the lower count and the rate too. They are asked for here so the
    // field works wherever it is put; a view that should SAVE them names them itself
    // (a dependency alone is read-only, and a read-only field is never sent).
    fieldDependencies: [
        { name: "tray_lower", type: "integer", readonly: false },
        { name: "tray_price", type: "float", readonly: false },
        { name: "tray_priced", type: "boolean" },
        { name: "tray_price_included", type: "boolean" },
        { name: "tray_off", type: "boolean" },
        { name: "tray_gap", type: "monetary" },
        { name: "tray_unit_price", type: "float" },
        { name: "currency_id", type: "many2one", relation: "res.currency" },
    ],
    listViewWidth: [96, 150],
};

registry.category("fields").add("lab_trays", trayField);
