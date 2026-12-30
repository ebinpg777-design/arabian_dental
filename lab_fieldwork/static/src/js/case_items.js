/** @odoo-module **/

import { Component, proxy, signal, usePlugin, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { formatCurrency } from "@web/core/currency";
import { ARCHES, formatTeeth, parseTeeth } from "@sale_custom/js/fdi_teeth_field";
import { clampTrays, parseAmount, rackSize, trayJaw, trayShort } from "@sale_custom/js/tray_field";

/**
 * What is being made, entered with a thumb.
 *
 * The editable grid this replaces asked for a dropdown of 1,600 products, a column
 * of tiny cells and the phone keyboard for every row. Here each item is a card, and
 * every choice on it is a coloured target: the arch (blue upper, teal lower), the
 * quantity (amber), the shade (pink), urgent (red). Adding an item opens a full
 * screen picker that starts with what THIS clinic usually orders and what the lab
 * makes most, so the common appliance is one tap and the rare one is one search -
 * and the picker stays open, because a doctor seldom hands over just one thing.
 */
const PALETTE = ["blue", "teal", "violet", "amber", "pink", "green", "indigo", "orange", "cyan", "rose"];

// The mouth as four rows a thumb can hit: a quadrant is eight teeth, and eight fit the
// width of a phone at a size that can be tapped. Read as on any chart - the patient's
// right first, from the back tooth to the midline.
const QUADRANTS = ARCHES.flatMap((arch) => [
    { key: arch.key + "_r", arch: arch.key.startsWith("upper") ? "upper" : "lower", primary: arch.primary,
      name: arch.key.startsWith("upper") ? _t("Upper right") : _t("Lower right"), teeth: arch.right.map(String) },
    { key: arch.key + "_l", arch: arch.key.startsWith("upper") ? "upper" : "lower", primary: arch.primary,
      name: arch.key.startsWith("upper") ? _t("Upper left") : _t("Lower left"), teeth: arch.left.map(String) },
]);
const UPPER_FRONT = ["13", "12", "11", "21", "22", "23"];
const LOWER_FRONT = ["43", "42", "41", "31", "32", "33"];

export class FwCaseItems extends Component {
    static template = "lab_fieldwork.FwCaseItems";
    props = useProps({ ...standardFieldProps });
    newShadeInput = signal.ref();

    setup() {
        this.orm = useService("orm");
        this.notification = usePlugin(NotificationPlugin);
        this.state = proxy({
            sheet: null,            // null | "product" | "shade" | "teeth" | "trays"
            trayFor: null, trayUpper: 0, trayLower: 0,
            teethFor: null, teeth: [], extras: [], primary: false, follow: true,
            query: "", categ: null, catalog: null, loading: false, added: 0, lastAdded: "",
            shadeFor: null, shades: [], shadeQuery: "", addingShade: false,
            newShadeOpen: false, newShadeName: "",
            noteFor: null,
        });
        this.search = useDebounced(() => this.loadCatalog(), 250);
        this.searchShades = useDebounced(() => this.loadShades(), 250);
    }

    // ------------------------------------------------------------ the lines
    get list() {
        return this.props.record.data[this.props.name];
    }
    get readonly() {
        return this.props.readonly;
    }
    get lines() {
        return this.list.records.map((record) => {
            const d = record.data;
            const product = d.product_id || false;
            return {
                record, key: record.id,
                product: product ? product.display_name : "",
                productId: product ? product.id : false,
                ul: d.ul, qty: d.quantity || 0,
                shade: d.colour_id ? d.colour_id.display_name : "",
                teeth: d.teeth || "", teethCount: parseTeeth(d.teeth).teeth.length, cast: d.cast || false,
                urgent: !!d.is_urgent, note: d.note || "",
                // "3–5 units": one price for the range, so no quantity is asked
                unitRange: d.unit_range_label || "",
                // aligners: priced by the tray, so the card counts trays, not units
                trayPriced: !!d.tray_priced,
                trayUpper: d.tray_upper || 0, trayLower: d.tray_lower || 0,
                trays: (d.tray_upper || 0) + (d.tray_lower || 0),
                trayRate: d.tray_rate || 0, trayIncluded: !!d.tray_price_included,
                tone: this.tone(product ? product.id : 0),
            };
        });
    }
    get summary() {
        const lines = this.lines;
        return {
            items: lines.length,
            units: lines.reduce((t, l) => t + l.qty, 0),
            urgent: lines.filter((l) => l.urgent).length,
            teeth: lines.reduce((t, l) => t + l.teethCount, 0),
            trays: lines.reduce((t, l) => t + (l.trayPriced ? l.trays : 0), 0),
        };
    }
    tone(n) {
        return PALETTE[Math.abs(Number(n) || 0) % PALETTE.length];
    }
    has(line, arch) {
        return line.ul === arch || line.ul === "ul";
    }
    /** The teeth of an item that are not in its jaw - said on the card at once,
     *  and refused at submit. */
    teethOutsideJaw(line) {
        if (!line.teeth || !["upper", "lower"].includes(line.ul)) {
            return [];
        }
        const jaw = line.ul === "upper" ? "1256" : "3478";
        return (line.teeth.match(/\b[1-8][1-8]\b/g) || []).filter((t) => !jaw.includes(t[0]));
    }
    /** A cast that does not include the item's own jaw: often a stray tap, sometimes
     *  only the opposing cast came - so said, not refused. */
    castOffJaw(line) {
        if (!line.cast || !line.ul || line.cast === "ul" || line.ul === "ul") {
            return false;
        }
        return line.cast !== line.ul;
    }
    archLabel(line) {
        return { upper: _t("Upper"), lower: _t("Lower"), ul: _t("Upper + Lower") }[line.ul] || "";
    }
    qtyLabel(q) {
        return Number.isInteger(q) ? String(q) : q.toFixed(2);
    }

    // ------------------------------------------------------------ editing a line
    toggleArch(line, arch) {
        if (this.readonly) {
            return;
        }
        const upper = arch === "upper" ? !this.has(line, "upper") : this.has(line, "upper");
        const lower = arch === "lower" ? !this.has(line, "lower") : this.has(line, "lower");
        let value;
        if (upper && lower) {
            value = "ul";
        } else if (upper) {
            value = "upper";
        } else if (lower) {
            value = "lower";
        } else {
            // the last arch switched off: no jaw, and the card asks for one again
            value = false;
        }
        line.record.update({ ul: value });
    }
    step(line, by) {
        if (this.readonly) {
            return;
        }
        line.record.update({ quantity: Math.max(1, (line.qty || 0) + by) });
    }
    onQty(line, ev) {
        const n = parseFloat(String(ev.target.value || "").replace(/[^0-9.]/g, ""));
        const value = Number.isFinite(n) && n > 0 ? n : 1;
        line.record.update({ quantity: value });
        ev.target.value = this.qtyLabel(value);
    }
    toggleUrgent(line) {
        if (!this.readonly) {
            line.record.update({ is_urgent: !line.urgent });
        }
    }
    toggleNote(line) {
        this.state.noteFor = this.state.noteFor === line.key ? null : line.key;
    }
    onNote(line, ev) {
        line.record.update({ note: ev.target.value || false });
    }
    /**
     * Off the list, once. A second tap on the bin of an item not saved yet, before the
     * first has gone through, left a delete for a line that does not exist, and the case
     * could not be saved any more. (2026-12-17)
     */
    async takeOff(record) {
        this.goneRecords = this.goneRecords || new Set();
        if (this.goneRecords.has(record.id)) {
            return;
        }
        this.goneRecords.add(record.id);
        await this.list.delete(record);
    }
    async remove(line) {
        if (this.readonly) {
            return;
        }
        await this.takeOff(line.record);
    }
    async duplicate(line) {
        if (this.readonly || !line.productId) {
            return;
        }
        const other = line.ul === "upper" ? "lower" : line.ul === "lower" ? "upper" : "ul";
        await this.list.addNewRecord({
            position: "bottom", mode: "readonly",
            context: { default_product_id: line.productId, default_ul: other, default_quantity: line.qty || 1,
                       default_colour_id: line.record.data.colour_id ? line.record.data.colour_id.id : false,
                       default_cast: line.cast || false },
        });
    }

    // ------------------------------------------------------------ the cast that came
    setCast(line, cast) {
        if (!this.readonly) {
            // a second tap takes it off: not every case comes with a cast
            line.record.update({ cast: line.cast === cast ? false : cast });
        }
    }

    // ------------------------------------------------------------ the teeth
    get quadrants() {
        return QUADRANTS.filter((q) => !q.primary || this.state.primary);
    }
    get teethLine() {
        return this.lines.find((l) => l.key === this.state.teethFor);
    }
    openTeeth(line) {
        if (this.readonly) {
            return;
        }
        const parsed = parseTeeth(line.teeth);
        this.state.teethFor = line.key;
        this.state.teeth = parsed.teeth;
        this.state.extras = parsed.extras;
        this.state.primary = parsed.teeth.some((t) => t[0] >= "5");
        // the quantity follows the teeth while it still says what the teeth said -
        // never for work sold at one price for a range of units: five teeth made
        // five dentures of it (client, 2026-12-14)
        this.state.follow = !line.unitRange && (line.qty === 1 || line.qty === parsed.teeth.length);
        this.state.sheet = "teeth";
    }
    hasTooth(tooth) {
        return this.state.teeth.includes(tooth);
    }
    toggleTooth(tooth) {
        const at = this.state.teeth.indexOf(tooth);
        if (at >= 0) {
            this.state.teeth.splice(at, 1);
        } else {
            this.state.teeth.push(tooth);
        }
    }
    /** Every tooth of the set on - or, when they all are already, off. */
    toggleSet(teeth) {
        const allOn = teeth.every((t) => this.state.teeth.includes(t));
        for (const tooth of teeth) {
            const at = this.state.teeth.indexOf(tooth);
            if (allOn && at >= 0) {
                this.state.teeth.splice(at, 1);
            } else if (!allOn && at < 0) {
                this.state.teeth.push(tooth);
            }
        }
    }
    setOn(teeth) {
        return teeth.length > 0 && teeth.every((t) => this.state.teeth.includes(t));
    }
    get teethSets() {
        const of = (arch) => QUADRANTS.filter((q) => q.arch === arch && !q.primary).flatMap((q) => q.teeth);
        return [
            { key: "uf", name: _t("Upper front 13–23"), teeth: UPPER_FRONT, tone: "blue" },
            { key: "lf", name: _t("Lower front 33–43"), teeth: LOWER_FRONT, tone: "teal" },
            { key: "ua", name: _t("All upper"), teeth: of("upper"), tone: "blue" },
            { key: "la", name: _t("All lower"), teeth: of("lower"), tone: "teal" },
        ];
    }
    get teethText() {
        return formatTeeth(this.state.teeth, this.state.extras);
    }
    /** The arch the chosen teeth are in: it is written on the item with them. */
    get teethArch() {
        const upper = this.state.teeth.some((t) => "1256".includes(t[0]));
        const lower = this.state.teeth.some((t) => "3478".includes(t[0]));
        return upper && lower ? "ul" : upper ? "upper" : lower ? "lower" : false;
    }
    clearTeeth() {
        this.state.teeth = [];
        this.state.extras = [];
    }
    async saveTeeth() {
        const line = this.teethLine;
        if (line && line.unitRange && this.teethArch === "ul") {
            await this.saveTeethPerJaw(line);
        } else if (line) {
            const vals = { teeth: this.teethText || false };
            if (this.teethArch) {
                vals.ul = this.teethArch;
            }
            if (this.state.follow && this.state.teeth.length) {
                vals.quantity = this.state.teeth.length;
            }
            line.record.update(vals);
        }
        this.closeSheet();
    }
    /**
     * Work sold at one price for a range of units, with teeth tapped in both jaws:
     * a denture for each jaw, each of the size its own teeth say - so the item
     * keeps the upper teeth and the lower ones go to an item of their own. The
     * server picks each one's product from its teeth. (client, 2026-12-14)
     */
    async saveTeethPerJaw(line) {
        const upper = this.state.teeth.filter((t) => "1256".includes(t[0]));
        const lower = this.state.teeth.filter((t) => "3478".includes(t[0]));
        const data = line.record.data;
        await line.record.update({ teeth: formatTeeth(upper, this.state.extras), ul: "upper" });
        const added = await this.list.addNewRecord({
            position: "bottom", mode: "readonly",
            context: { default_product_id: line.productId, default_ul: "lower", default_quantity: 1,
                       default_colour_id: data.colour_id ? data.colour_id.id : false,
                       default_cast: line.cast || false },
        });
        const record = added || this.list.records[this.list.records.length - 1];
        await record.update({ teeth: formatTeeth(lower) });
    }

    // ------------------------------------------------------------ the trays
    // Aligners: how many trays for each jaw. Two racks of numbered trays - tap
    // tray 14 and the jaw has fourteen - and what they come to at the product's
    // price per tray, so the doctor can be told on the spot. The office can agree
    // another rate on the order; the slip only counts. (client, 2026-12-30)
    get trayLine() {
        return this.lines.find((l) => l.key === this.state.trayFor);
    }
    openTrays(line) {
        if (this.readonly) {
            return;
        }
        this.state.trayFor = line.key;
        this.state.trayUpper = line.trayUpper;
        this.state.trayLower = line.trayLower;
        this.state.sheet = "trays";
    }
    get trayJaws() {
        return [
            { key: "upper", name: _t("Upper"), count: this.state.trayUpper },
            { key: "lower", name: _t("Lower"), count: this.state.trayLower },
        ];
    }
    trayRack(jaw) {
        return Array.from({ length: rackSize(jaw.count) }, (_, i) => i + 1);
    }
    setTrays(jaw, count) {
        this.state[jaw === "upper" ? "trayUpper" : "trayLower"] = clampTrays(count);
    }
    /** Tap tray N: N trays. Tap the last one again: one less. */
    tapTray(jaw, n) {
        this.setTrays(jaw.key, jaw.count === n ? n - 1 : n);
    }
    stepTrays(jaw, by) {
        this.setTrays(jaw.key, jaw.count + by);
    }
    onTrayCount(jaw, ev) {
        this.setTrays(jaw.key, parseAmount(ev.target.value));
        ev.target.value = String(jaw.key === "upper" ? this.state.trayUpper : this.state.trayLower);
    }
    traysSame() {
        this.state.trayLower = this.state.trayUpper;
    }
    clearTrays() {
        this.state.trayUpper = 0;
        this.state.trayLower = 0;
    }
    get trayTotal() {
        return this.state.trayUpper + this.state.trayLower;
    }
    get currencyId() {
        const currency = this.props.record.data.currency_id;
        return currency ? currency.id : undefined;
    }
    money(amount, whole = false) {
        return formatCurrency(amount || 0, this.currencyId, whole ? { digits: [16, 0] } : {});
    }
    rateText(rate) {
        const rounded = Math.round((rate || 0) * 100) / 100;
        return this.money(rounded, Number.isInteger(rounded));
    }
    /** What a count of trays comes to at the line's price per tray. */
    trayAmount(line, trays) {
        return Math.round(trays * (line.trayRate || 0) * 100) / 100;
    }
    trayShort(line) {
        return trayShort(line.trayUpper, line.trayLower);
    }
    trayTaxWord(line) {
        return line.trayIncluded ? _t("incl. tax") : _t("plus tax");
    }
    async saveTrays() {
        const line = this.trayLine;
        if (line) {
            const vals = { tray_upper: this.state.trayUpper, tray_lower: this.state.trayLower };
            // the jaw follows the trays, as it follows the teeth
            const jaw = trayJaw(this.state.trayUpper, this.state.trayLower);
            if (jaw) {
                vals.ul = jaw;
            }
            line.record.update(vals);
        }
        this.closeSheet();
    }

    // ------------------------------------------------------------ the product picker
    get partnerId() {
        const p = this.props.record.data.partner_id;
        return p ? p.id : false;
    }
    async openPicker() {
        if (this.readonly) {
            return;
        }
        this.state.sheet = "product";
        this.state.query = "";
        this.state.categ = null;
        this.state.added = 0;
        this.state.lastAdded = "";
        await this.loadCatalog();
    }
    async loadCatalog() {
        this.state.loading = true;
        try {
            const res = await this.orm.call("lab.case", "picker_products", [], {
                query: this.state.query, categ_id: this.state.categ, partner_id: this.partnerId,
            });
            // the category chips come with the first, unfiltered read and then stay
            if (this.state.catalog && !res.categories.length) {
                res.categories = this.state.catalog.categories;
            }
            this.state.catalog = res;
        } finally {
            this.state.loading = false;
        }
    }
    onQuery(ev) {
        this.state.query = ev.target.value;
        this.search();
    }
    clearQuery() {
        this.state.query = "";
        this.loadCatalog();
    }
    pickCateg(id) {
        this.state.categ = this.state.categ === id ? null : id;
        this.loadCatalog();
    }
    /** How many of this product are on the case, in units. */
    inCase(productId) {
        return this.lines.filter((l) => l.productId === productId).reduce((t, l) => t + (l.qty || 0), 0);
    }
    /** One less of it: off the last card that has it - a unit, or the card when it is its last. */
    async takeOne(product) {
        if (this.readonly) {
            return;
        }
        const line = this.lines.filter((l) => l.productId === product.id).pop();
        if (!line) {
            return;
        }
        if (line.qty > 1) {
            line.record.update({ quantity: line.qty - 1 });
        } else {
            await this.takeOff(line.record);
        }
        this.state.added = Math.max(0, this.state.added - 1);
    }
    async add(product) {
        const shade = this.caseShade;
        await this.list.addNewRecord({
            position: "bottom", mode: "readonly",
            // No jaw until it is tapped (or the teeth say it): a pre-filled Upper was
            // left on lower work. (client, 2026-11-27)
            context: { default_product_id: product.id, default_ul: false, default_quantity: 1,
                       // the case's shade, so the new card shows it at once
                       default_colour_id: shade ? shade.id : false },
        });
        this.state.added += 1;
        this.state.lastAdded = product.name;
    }
    closeSheet() {
        this.state.sheet = null;
        this.state.shadeFor = null;
        this.state.teethFor = null;
        this.state.trayFor = null;
    }

    // ------------------------------------------------------------ the shade of the case
    /** The case's own shade: {id, display_name} or false. Every item takes it. */
    get caseShade() {
        return this.props.record.data.colour_id || false;
    }
    get shadeForCase() {
        return this.state.shadeFor === "case";
    }
    /** The shade the open picker is changing, by name - the tick in the list. */
    get shadeCurrent() {
        if (this.shadeForCase) {
            return this.caseShade ? this.caseShade.display_name : "";
        }
        return this.shadeLine ? this.shadeLine.shade : "";
    }
    async openCaseShades() {
        if (this.readonly) {
            return;
        }
        this.state.shadeFor = "case";
        this.state.shadeQuery = "";
        this.state.newShadeOpen = false;
        this.state.sheet = "shade";
        await this.loadShades();
    }
    /**
     * The case's shade, and with it every item that was carrying the old one or
     * none: an item given a shade of its own keeps it. The server does the same on
     * save; done here too so the cards say it as soon as it is picked.
     */
    async setCaseShade(shade) {
        const old = this.caseShade ? this.caseShade.id : false;
        const value = shade ? { id: shade.id, display_name: shade.name } : false;
        await this.props.record.update({ colour_id: value });
        for (const line of this.lines) {
            const own = line.record.data.colour_id ? line.record.data.colour_id.id : false;
            if (own !== (shade ? shade.id : false) && (!own || own === old)) {
                await line.record.update({ colour_id: value });
            }
        }
    }

    // ------------------------------------------------------------ the shade picker
    async openShades(line) {
        if (this.readonly) {
            return;
        }
        this.state.shadeFor = line.key;
        this.state.shadeQuery = "";
        this.state.newShadeOpen = false;
        this.state.sheet = "shade";
        await this.loadShades();
    }
    async loadShades() {
        this.state.shades = await this.orm.call("lab.case", "picker_colours", [], { query: this.state.shadeQuery });
    }
    onShadeQuery(ev) {
        this.state.shadeQuery = ev.target.value;
        this.searchShades();
    }
    get shadeQueryClean() {
        return this.state.shadeQuery.trim().replace(/\s+/g, " ");
    }
    /** Offer "Add shade" when what was typed is not, in any spelling, on the list. */
    get canAddShade() {
        const typed = this.shadeQueryClean;
        if (!typed || this.readonly) {
            return false;
        }
        const key = (name) => String(name || "").replace(/\s+/g, "").toUpperCase();
        return !this.state.shades.some((s) => key(s.name) === key(typed));
    }
    /**
     * Adding a shade is a small window of its own: one box for the name, Cancel and
     * Add. Typing a new shade into the search box and then finding a button was not
     * something anyone guessed. Opened empty from "New shade", or holding what was
     * searched for when the list has no such shade. (client, 2026-11-24: "show popup
     * view to add shade, otherwise it is confusing")
     */
    openNewShade(name = "") {
        this.state.newShadeName = name;
        this.state.newShadeOpen = true;
        setTimeout(() => this.newShadeInput()?.focus(), 50);
    }
    closeNewShade() {
        this.state.newShadeOpen = false;
    }
    onNewShadeInput(ev) {
        this.state.newShadeName = ev.target.value;
    }
    onNewShadeKey(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.addShade();
        } else if (ev.key === "Escape") {
            this.closeNewShade();
        }
    }
    get newShadeClean() {
        return this.state.newShadeName.trim().replace(/\s+/g, " ");
    }
    async addShade() {
        const name = this.newShadeClean;
        if (!name || this.state.addingShade) {
            return;
        }
        this.state.addingShade = true;
        try {
            const shade = await this.orm.call("lab.case", "picker_add_colour", [name]);
            this.notification.add(
                shade.created
                    ? _t("Shade %s added to the list.", shade.name)
                    : this.shadeForCase
                    ? _t("%s is already on the list: it is the shade of the case now.", shade.name)
                    : _t("%s is already on the list: it is on this item now.", shade.name),
                { type: "success" }
            );
            this.state.newShadeOpen = false;
            this.pickShade(shade);
        } finally {
            this.state.addingShade = false;
        }
    }
    get shadeLine() {
        return this.lines.find((l) => l.key === this.state.shadeFor);
    }
    async pickShade(shade) {
        if (this.shadeForCase) {
            this.closeSheet();
            await this.setCaseShade(shade);
            return;
        }
        const line = this.shadeLine;
        if (line) {
            line.record.update({ colour_id: shade ? { id: shade.id, display_name: shade.name } : false });
        }
        this.closeSheet();
    }
}

export const fwCaseItems = {
    component: FwCaseItems,
    displayName: _t("Case items (touch)"),
    supportedTypes: ["one2many"],
    // the inline <list> names the fields to load; the cards replace how it is drawn
    useSubView: true,
};
registry.category("fields").add("fw_case_items", fwCaseItems);
