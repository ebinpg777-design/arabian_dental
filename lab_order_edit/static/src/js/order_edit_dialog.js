/** @odoo-module **/

import { Component, onWillUnmount, proxy, signal, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { FdiTeethChart, parseTeeth } from "@sale_custom/js/fdi_teeth_field";

const HEAD_TEXT = ["patient", "modification", "instruction", "lab_note"];
const UPPER = "1256";

/** The jaw the chosen teeth are in: "upper", "lower", "ul", or false for none. */
export function jawOfTeeth(text) {
    const { teeth } = parseTeeth(text);
    if (!teeth.length) {
        return false;
    }
    const up = teeth.some((n) => UPPER.includes(n[0]));
    const low = teeth.some((n) => !UPPER.includes(n[0]));
    return up && low ? "ul" : up ? "upper" : "lower";
}

let NEW_KEY = 0;

/**
 * "Edit order" — the order, opened at the bench the way the Scans desk opens a
 * new scan: the patient, each item (what is made, jaw, teeth, how many, shade, a
 * remark), the order's shade and due date, and Anything special.
 *
 * Nothing is saved until Review: the server says what the change will do to
 * production (a new job, a job that follows, a job stopped) and to the invoice,
 * in the floor's words, and only then "Save to order". The pickers (product,
 * teeth, shade) take the dialog's place rather than stacking more dialogs on a
 * phone; Back returns to the same place in the order. No prices: the bench has
 * none to see. (client, 2026-12-27)
 */
export class OrderEditDialog extends Component {
    static template = "lab_order_edit.OrderEditDialog";
    static components = { Dialog, FdiTeethChart };
    props = useProps({
        close: t.function(),
        sheet: t.object(),          // lab.order.edit._sheet
        workcenterId: t.number(),
        onSaved: t.function(),      // (result) => void
    });

    setup() {
        this.orm = useService("orm");
        this.bodyRef = signal.ref();
        const s = this.props.sheet;
        this.state = proxy({
            head: {
                patient: s.patient,
                shade: s.shade,
                date_due: s.date_due || "",
                modification: s.modification,
                instruction: s.instruction,
                lab_note: s.lab_note,
            },
            items: s.lines.map((l) => this.itemFrom(l)),
            special: !!(s.modification || s.instruction || s.lab_note),
            sheet: "",              // "" (the order) | product | teeth | shade | review
            target: null,           // an item's key, "head", or "new"
            teethDraft: "",
            picker: { query: "", categ: false, data: null, loading: false, added: [] },
            shadeQuery: "",
            shadeList: null,
            review: null,
            amendmentDone: false,
            busy: "",
            error: "",
        });
        this.scrollTop = 0;
        this.searchTimer = null;
        onWillUnmount(() => clearTimeout(this.searchTimer));
    }

    // ------------------------------------------------------------ the items
    itemFrom(line) {
        return {
            key: `l${line.id}`,
            id: line.id,
            product: line.product,
            ul: line.ul || false,
            teeth: line.teeth || "",
            qty: line.qty,
            shade: line.shade || false,
            note: line.note || "",
            job: line.job || false,
            locked: line.locked,
            remove: false,
            qtyTouched: true,
            orig: {
                product: line.product.id,
                ul: line.ul || false,
                teeth: line.teeth || "",
                qty: line.qty,
                shade: line.shade ? line.shade.id : false,
                note: line.note || "",
            },
        };
    }

    newItem(product) {
        return {
            key: `n${++NEW_KEY}`,
            id: false,
            product: { id: product.id, name: product.name },
            ul: false,
            teeth: "",
            qty: 1,
            shade: this.state.head.shade || false,
            note: "",
            job: false,
            locked: false,
            remove: false,
            qtyTouched: false,
            orig: null,
        };
    }

    item(key) {
        return this.state.items.find((i) => i.key === key);
    }

    isChanged(item) {
        if (!item.orig || item.remove) {
            return true;
        }
        const o = item.orig;
        return (
            o.product !== item.product.id ||
            (o.ul || false) !== (item.ul || false) ||
            (o.teeth || "") !== (item.teeth || "").trim() ||
            Number(o.qty) !== Number(item.qty) ||
            (o.shade || false) !== (item.shade ? item.shade.id : false) ||
            (o.note || "") !== (item.note || "").trim()
        );
    }

    itemClass(item) {
        return {
            o_oe_item_new: !item.orig,
            o_oe_item_changed: item.orig && !item.remove && this.isChanged(item),
            o_oe_item_removed: item.remove,
            o_oe_item_locked: item.locked,
        };
    }

    jawOn(item, jaw) {
        return item.ul === "ul" || item.ul === jaw;
    }

    toggleJaw(item, jaw) {
        const up = this.jawOn(item, "upper") !== (jaw === "upper");
        const low = this.jawOn(item, "lower") !== (jaw === "lower");
        item.ul = up && low ? "ul" : up ? "upper" : low ? "lower" : false;
    }

    /** A tooth the jaw does not take, said on the card before the server refuses it. */
    jawClash(item) {
        if (!item.ul || item.ul === "ul") {
            return "";
        }
        const stray = parseTeeth(item.teeth).teeth.filter(
            (n) => UPPER.includes(n[0]) !== (item.ul === "upper")
        );
        return stray.join(", ");
    }

    teethCount(item) {
        return parseTeeth(item.teeth).teeth.length;
    }

    /** The number of teeth chosen, where the quantity says otherwise; else 0. */
    suggestQty(item) {
        const n = this.teethCount(item);
        return n && n !== Number(item.qty) ? n : 0;
    }

    step(item, by) {
        const next = Math.max(1, Math.min(999, Math.round((Number(item.qty) || 0) + by)));
        item.qty = next;
        item.qtyTouched = true;
    }

    onQty(item, ev) {
        const value = parseFloat(ev.target.value);
        item.qty = value > 0 ? Math.min(999, value) : 1;
        item.qtyTouched = true;
        ev.target.value = item.qty;
    }

    qtyFromTeeth(item) {
        const n = this.teethCount(item);
        if (n) {
            item.qty = n;
            item.qtyTouched = true;
        }
    }

    removeItem(item) {
        if (!item.orig) {
            this.state.items.splice(this.state.items.indexOf(item), 1);
            return;
        }
        item.remove = true;
    }

    undoRemove(item) {
        item.remove = false;
    }

    get keptCount() {
        return this.state.items.filter((i) => !i.remove).length;
    }

    // ------------------------------------------------------------ the sheets
    openSheet(name, target) {
        const body = this.bodyRef()?.closest(".modal-body");
        if (!this.state.sheet && body) {
            this.scrollTop = body.scrollTop;
        }
        this.state.error = "";
        this.state.sheet = name;
        this.state.target = target;
        if (body) {
            body.scrollTop = 0;
        }
    }

    back() {
        this.state.sheet = "";
        this.state.target = null;
        this.state.review = null;
        const top = this.scrollTop;
        // after the order is drawn again
        setTimeout(() => {
            const body = this.bodyRef()?.closest(".modal-body");
            if (body) {
                body.scrollTop = top;
            }
        });
    }

    // product
    async openProducts(target) {
        this.state.picker.query = "";
        this.state.picker.categ = false;
        this.state.picker.added = [];
        this.openSheet("product", target);
        await this.loadProducts();
    }

    async loadProducts() {
        const picker = this.state.picker;
        picker.loading = true;
        try {
            picker.data = await this.orm.call("lab.order.edit", "products", [], {
                query: picker.query,
                categ_id: picker.categ || false,
                partner_id: this.props.sheet.partner_id,
                workcenter_id: this.props.workcenterId,
            });
        } catch (error) {
            this.state.error = error.data?.message || error.message;
        } finally {
            picker.loading = false;
        }
    }

    onSearch(ev) {
        this.state.picker.query = ev.target.value;
        clearTimeout(this.searchTimer);
        this.searchTimer = setTimeout(() => this.loadProducts(), 250);
    }

    pickCategory(categ) {
        this.state.picker.categ = this.state.picker.categ === categ.id ? false : categ.id;
        this.loadProducts();
    }

    addedCount(product) {
        return this.state.picker.added.filter((id) => id === product.id).length;
    }

    pickProduct(product) {
        if (this.state.target === "new") {
            // the picker stays open: a case of three different things is three taps
            this.state.items.push(this.newItem(product));
            this.state.picker.added.push(product.id);
            return;
        }
        const item = this.item(this.state.target);
        if (item) {
            item.product = { id: product.id, name: product.name };
        }
        this.back();
    }

    // teeth
    openTeeth(item) {
        this.state.teethDraft = item.teeth || "";
        this.openSheet("teeth", item.key);
    }

    get teethItem() {
        return this.item(this.state.target);
    }

    get draftCount() {
        return parseTeeth(this.state.teethDraft).teeth.length;
    }

    get draftQtyDiffers() {
        const item = this.teethItem;
        return !!(item && this.draftCount && this.draftCount !== Number(item.qty));
    }

    setTeethDraft(value) {
        this.state.teethDraft = value;
    }

    applyTeeth(withQty = false) {
        const item = this.teethItem;
        if (item) {
            item.teeth = this.state.teethDraft;
            const jaw = jawOfTeeth(item.teeth);
            // the jaw follows the teeth where it was not set, or no longer fits
            if (jaw && (!item.ul || (item.ul !== "ul" && item.ul !== jaw))) {
                item.ul = jaw;
            }
            const n = parseTeeth(item.teeth).teeth.length;
            if (n && (withQty || !item.qtyTouched)) {
                item.qty = n;
                item.qtyTouched = withQty || item.qtyTouched;
            }
        }
        this.back();
    }

    // shade
    async openShades(target) {
        this.state.shadeQuery = "";
        this.openSheet("shade", target);
        await this.loadShades();
    }

    async loadShades() {
        try {
            this.state.shadeList = await this.orm.call("lab.order.edit", "shades", [], {
                query: this.state.shadeQuery,
                workcenter_id: this.props.workcenterId,
            });
        } catch (error) {
            this.state.error = error.data?.message || error.message;
        }
    }

    onShadeSearch(ev) {
        this.state.shadeQuery = ev.target.value;
        clearTimeout(this.searchTimer);
        this.searchTimer = setTimeout(() => this.loadShades(), 250);
    }

    get shadeCurrent() {
        if (this.state.target === "head") {
            return this.state.head.shade;
        }
        return this.item(this.state.target)?.shade || false;
    }

    pickShade(shade) {
        if (this.state.target === "head") {
            const was = this.state.head.shade ? this.state.head.shade.id : false;
            this.state.head.shade = shade || false;
            // the order's items on its old shade go with it, as the order itself does
            for (const item of this.state.items) {
                const mine = item.shade ? item.shade.id : false;
                if (!mine || mine === was) {
                    item.shade = shade || false;
                }
            }
        } else {
            const item = this.item(this.state.target);
            if (item) {
                item.shade = shade || false;
            }
        }
        this.back();
    }

    // ------------------------------------------------------------ the change
    get changes() {
        const s = this.props.sheet;
        const h = this.state.head;
        const head = {};
        for (const key of HEAD_TEXT) {
            if ((h[key] || "").trim() !== (s[key] || "").trim()) {
                head[key] = (h[key] || "").trim();
            }
        }
        if ((h.shade ? h.shade.id : false) !== (s.shade ? s.shade.id : false)) {
            head.shade_id = h.shade ? h.shade.id : false;
        }
        if ((h.date_due || false) !== (s.date_due || false)) {
            head.date_due = h.date_due || false;
        }
        const lines = [];
        for (const item of this.state.items) {
            if (item.remove) {
                lines.push({ id: item.id, remove: true });
            } else if (this.isChanged(item)) {
                lines.push({
                    id: item.id || false,
                    product_id: item.product.id,
                    ul: item.ul || false,
                    teeth: (item.teeth || "").trim(),
                    qty: Number(item.qty) || 0,
                    shade_id: item.shade ? item.shade.id : false,
                    note: (item.note || "").trim(),
                });
            }
        }
        return { head, lines };
    }

    get changeCount() {
        const { head, lines } = this.changes;
        return Object.keys(head).length + lines.length;
    }

    get canMarkDone() {
        return !!this.props.sheet.amendment;
    }

    async openReview() {
        if (this.state.busy) {
            return;
        }
        if (!this.changeCount && !this.canMarkDone) {
            return;
        }
        this.state.busy = "review";
        this.state.error = "";
        try {
            const review = await this.orm.call("lab.order.edit", "review", [
                this.props.sheet.id,
                this.changes,
            ], { workcenter_id: this.props.workcenterId });
            this.state.review = review;
            this.openSheet("review", null);
        } catch (error) {
            this.state.error = error.data?.message || error.message;
        } finally {
            this.state.busy = "";
        }
    }

    async save() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = "save";
        this.state.error = "";
        try {
            const result = await this.orm.call("lab.order.edit", "save", [
                this.props.sheet.id,
                this.changes,
            ], {
                token: this.props.sheet.token,
                amendment_done: this.state.amendmentDone,
                workcenter_id: this.props.workcenterId,
            });
            this.props.onSaved(result);
            this.props.close();
        } catch (error) {
            this.state.error = error.data?.message || error.message;
        } finally {
            this.state.busy = "";
        }
    }

    // ------------------------------------------------------------ words
    jawLabel(ul) {
        return { upper: _t("Upper"), lower: _t("Lower"), ul: _t("Upper + Lower") }[ul] || "";
    }

    qtyText(qty) {
        return Number.isInteger(Number(qty)) ? String(Number(qty)) : String(qty);
    }

    dueText(value) {
        if (!value) {
            return _t("Not set");
        }
        const d = new Date(`${value}T00:00:00`);
        return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    }

    stepIcon(kind) {
        return {
            add: "fa-plus-circle",
            change: "fa-pencil",
            remove: "fa-minus-circle",
            head: "fa-file-text-o",
        }[kind] || "fa-circle";
    }
}
