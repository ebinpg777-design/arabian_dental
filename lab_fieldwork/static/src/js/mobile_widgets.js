/** @odoo-module **/

import { Component, proxy, signal, t, usePlugin, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { formatMonetary } from "@web/views/fields/formatters";
import { imageUrl } from "@web/core/utils/urls";
import { fileTypeMagicWordMap } from "@web/views/fields/image/image_field";
import { getFieldDomain } from "@web/model/relational_model/utils";
import { useSpecialData } from "@web/views/fields/relational_utils";
import { useService } from "@web/core/utils/hooks";
import { PaymentQrDialog } from "@lab_fieldwork/js/payment_qr";

/**
 * Widgets for a person filling this in one-handed, standing at a clinic door.
 *
 * The shared constraint: **never make the phone keyboard appear if a tap will do.** The
 * on-screen keyboard covers half the display, moves the field being edited, and is the
 * single biggest reason field staff stop filling records in properly. Every widget here
 * exists to replace a keyboard or a dropdown with a target big enough to hit while
 * walking.
 */

// ---------------------------------------------------------------------------
// A selection as big tappable chips.
// ---------------------------------------------------------------------------
export class FwChoice extends Component {
    static template = "lab_fieldwork.FwChoice";
    props = useProps({
        ...standardFieldProps,
        colors: t.object().optional(),
        // options this form does not offer, e.g. "At the clinic" on a case with no visit
        exclude: t.array().optional(),
    });

    /** The colour class of one option: `options="{'colors': {'urgent': 'amber'}}"`. */
    tone(value) {
        const name = this.props.colors && this.props.colors[value];
        return name ? `o_fw_c_${name}` : "";
    }

    get choices() {
        const exclude = this.props.exclude || [];
        return this.props.record.fields[this.props.name].selection.filter(
            ([value]) => value && !exclude.includes(value)
        );
    }

    get value() {
        return this.props.record.data[this.props.name];
    }

    onPick(value) {
        if (this.props.readonly) {
            return;
        }
        // Tapping the current choice clears it, so a mis-tap is undone with the same
        // finger rather than by finding a dropdown and scrolling to the empty row.
        // ...unless the field must have an answer: then the tap just keeps it.
        const required = this.props.record.fields[this.props.name].required;
        this.props.record.update({
            [this.props.name]: this.value === value && !required ? false : value,
        });
    }
}

export const fwChoice = {
    component: FwChoice,
    displayName: _t("Touch choice"),
    supportedTypes: ["selection"],
    isEmpty: (record, fieldName) => record.data[fieldName] === false,
    extractProps: ({ options }) => ({
        colors: options && options.colors,
        exclude: (options && options.exclude) || undefined,
    }),
};
registry.category("fields").add("fw_choice", fwChoice);

// ---------------------------------------------------------------------------
// The same chip, for a many2many: several purposes really can be true of one
// visit at once — deliver AND collect a new impression AND take payment — so this
// toggles membership instead of picking one. Visually identical to FwChoice on
// purpose: one concept (a set of tappable chips), one widget family, so a person who
// has learned one has learned the other.
// ---------------------------------------------------------------------------
export class FwChoiceMulti extends Component {
    static template = "lab_fieldwork.FwChoiceMulti";
    props = useProps({
        ...standardFieldProps,
        domain: t.or([t.array(), t.function()]).optional(),
        context: t.object().optional(),
    });

    setup() {
        this.specialData = useSpecialData((orm, props) => {
            const { relation } = props.record.fields[props.name];
            const domain = getFieldDomain(props.record, props.name, props.domain);
            // sequence order, so the chips read in the same order as everywhere
            // else this master is shown (kanban, list, config screen).
            return orm.searchRead(relation, domain, ["display_name"], {
                order: "sequence, id",
                context: this.props.context || {},
            });
        });
    }

    get choices() {
        return this.specialData.data;
    }

    get currentIds() {
        return this.props.record.data[this.props.name].currentIds;
    }

    isOn(id) {
        return this.currentIds.includes(id);
    }

    onPick(id) {
        if (this.props.readonly) {
            return;
        }
        const on = this.isOn(id);
        this.props.record.data[this.props.name].addAndRemove({
            add: on ? [] : [id],
            remove: on ? [id] : [],
        });
    }
}

registry.category("fields").add("fw_choice_multi", {
    component: FwChoiceMulti,
    displayName: _t("Touch choice (multi)"),
    supportedTypes: ["many2many"],
    extractProps: ({ options }) => ({ domain: options?.domain }),
});

// ---------------------------------------------------------------------------
// Money, without the keyboard where possible.
// ---------------------------------------------------------------------------
export class FwAmount extends Component {
    static template = "lab_fieldwork.FwAmount";
    props = useProps({ ...standardFieldProps });
    input = signal.ref();

    get value() {
        return this.props.record.data[this.props.name] || 0;
    }

    get currencyId() {
        const currency = this.props.record.data.currency_id;
        return currency && (currency.id || currency[0]);
    }

    get display() {
        return formatMonetary(this.value, { currencyId: this.currencyId });
    }

    // Notes people are actually handed. Cash at a clinic arrives in round numbers, so
    // four taps beat a keyboard for almost every real amount.
    get steps() {
        return [100, 500, 1000, 5000];
    }

    add(step) {
        if (this.props.readonly) {
            return;
        }
        this.props.record.update({ [this.props.name]: this.value + step });
    }

    clear() {
        if (!this.props.readonly) {
            this.props.record.update({ [this.props.name]: 0 });
        }
    }

    onInput(ev) {
        const parsed = parseFloat(ev.target.value.replace(/[^0-9.]/g, ""));
        this.props.record.update({
            [this.props.name]: Number.isFinite(parsed) ? parsed : 0,
        });
    }
}

export const fwAmount = {
    component: FwAmount,
    displayName: _t("Touch amount"),
    supportedTypes: ["monetary", "float"],
};
registry.category("fields").add("fw_amount", fwAmount);

// ---------------------------------------------------------------------------
// How the money came. The same chips as FwChoice, plus "Split": a doctor pays
// part in cash and the rest by cheque or UPI at one counter, and one amount with
// one mode could only say one of them (client, 2026-11-09). Split opens an amount
// per way; the total above it is their sum, and only the cash part is held as
// field cash. The amount already typed stays where it was said to be, and what
// is taken off one way is offered to the others with one tap.
// ---------------------------------------------------------------------------
const PAY_ROWS = [
    { mode: "cash", icon: "fa-money" },
    { mode: "cheque", icon: "fa-pencil-square-o" },
    { mode: "online", icon: "fa-mobile" },
];

export class FwPayMode extends Component {
    static template = "lab_fieldwork.FwPayMode";
    props = useProps({
        ...standardFieldProps,
        partFields: t.object(),
        totalField: t.string(),
    });

    setup() {
        // The whole payment as it stood when Split was chosen: what the parts
        // are expected to add up to, until they add up to more.
        this.state = proxy({ target: 0 });
        this.dialog = useService("dialog");
    }

    /** What is being paid by UPI now: the whole, or the UPI part of a split. */
    get upiAmount() {
        if (this.value === "online") {
            return this.record.data[this.props.totalField] || this.amount("online");
        }
        return this.value === "mixed" ? this.amount("online") : 0;
    }

    get showQr() {
        return !this.props.readonly && (this.value === "online" || (this.value === "mixed" && this.amount("online") > 0));
    }

    /** The lab's QR on this phone, for the doctor to scan. (client, 2026-12-14) */
    openQr() {
        const partner = this.record.data.partner_id;
        this.dialog.add(PaymentQrDialog, {
            amount: this.upiAmount || undefined,
            reference: (partner && partner.display_name) || undefined,
        });
    }

    get record() {
        return this.props.record;
    }

    get choices() {
        return this.record.fields[this.props.name].selection.filter(([value]) => value);
    }

    get value() {
        return this.record.data[this.props.name];
    }

    get isSplit() {
        return this.value === "mixed";
    }

    get currencyId() {
        const currency = this.record.data.currency_id;
        return currency && (currency.id || currency[0]);
    }

    money(amount) {
        return formatMonetary(amount || 0, { currencyId: this.currencyId });
    }

    amount(mode) {
        return this.record.data[this.props.partFields[mode]] || 0;
    }

    get total() {
        return PAY_ROWS.reduce((sum, row) => sum + this.amount(row.mode), 0);
    }

    get rows() {
        const labels = Object.fromEntries(this.choices);
        return PAY_ROWS.map((row) => ({
            ...row,
            label: labels[row.mode] || row.mode,
            amount: this.amount(row.mode),
        }));
    }

    /** What was taken off one way and not yet put on another. */
    get remaining() {
        const left = Math.round((this.state.target - this.total) * 100) / 100;
        return left > 0 ? left : 0;
    }

    onPick(value) {
        if (this.props.readonly) {
            return;
        }
        const was = this.value;
        const next = was === value ? false : value;
        const whole = this.record.data[this.props.totalField] || 0;
        const changes = { [this.props.name]: next };
        if (next === "mixed") {
            // The parts are kept when they already say the amount (a split looked
            // at again); else all of it starts where it was said to be - cash, if
            // nothing was said - and the person moves the rest.
            if (!this.total || Math.abs(this.total - whole) > 0.005) {
                const home = PAY_ROWS.some((row) => row.mode === was) ? was : "cash";
                for (const row of PAY_ROWS) {
                    changes[this.props.partFields[row.mode]] = row.mode === home ? whole : 0;
                }
            }
            this.state.target = whole;
        } else {
            // One way, or none said: the whole amount is that way's.
            for (const row of PAY_ROWS) {
                changes[this.props.partFields[row.mode]] = row.mode === next ? whole : 0;
            }
            this.state.target = 0;
        }
        this.record.update(changes);
    }

    setPart(mode, amount) {
        let total = 0;
        for (const row of PAY_ROWS) {
            total += row.mode === mode ? amount : this.amount(row.mode);
        }
        if (total > this.state.target) {
            this.state.target = total;
        }
        this.record.update({
            [this.props.partFields[mode]]: amount,
            [this.props.totalField]: total,
        });
    }

    onInput(mode, ev) {
        const parsed = parseFloat(ev.target.value.replace(/[^0-9.]/g, ""));
        this.setPart(mode, Number.isFinite(parsed) && parsed > 0 ? parsed : 0);
    }

    putRemaining(mode) {
        this.setPart(mode, this.amount(mode) + this.remaining);
    }
}

export const fwPayMode = {
    component: FwPayMode,
    displayName: _t("Touch payment mode, with a split"),
    supportedTypes: ["selection"],
    isEmpty: (record, fieldName) => record.data[fieldName] === false,
    // The visit's own field names unless the view says otherwise (the no-visit
    // collection calls them amount_*).
    extractProps: ({ options }) => ({
        partFields: {
            cash: (options && options.cash) || "collected_cash",
            cheque: (options && options.cheque) || "collected_cheque",
            online: (options && options.online) || "collected_online",
        },
        totalField: (options && options.total) || "collected",
    }),
};
registry.category("fields").add("fw_pay_mode", fwPayMode);

// ---------------------------------------------------------------------------
// A photo, straight from the rear camera.
// ---------------------------------------------------------------------------
export class FwCamera extends Component {
    static template = "lab_fieldwork.FwCamera";
    props = useProps({ ...standardFieldProps });

    setup() {
        this.notification = usePlugin(NotificationPlugin);
        this.state = proxy({ busy: false });
    }

    get value() {
        return this.props.record.data[this.props.name];
    }

    /**
     * Where the picture actually lives.
     *
     * A saved binary field does NOT hand back its bytes: Odoo 20 sends
     * `{size, checksum}` and no `content`, so a stored photo is fetched by URL,
     * while a freshly captured one carries its base64 `content` and is shown from
     * the browser. (In 19 the stored value was a SIZE string, "12.50 Kb", and
     * reading it as base64 broke every saved photo - the same rule, new shape.)
     * The checksum is the cache key, or the old photo survives a retake.
     */
    get src() {
        const value = this.value;
        if (!value) {
            return "";
        }
        const content = typeof value === "object" ? value.content : value;
        if (!content) {
            return imageUrl(
                this.props.record.resModel,
                this.props.record.resId,
                this.props.name,
                { unique: value.checksum || this.props.record.data.write_date }
            );
        }
        if (content.startsWith("data:")) {
            return content;
        }
        // The magic word: the first base64 character identifies the format, so a JPEG
        // straight off a phone camera is not mislabelled as a PNG.
        const magic = fileTypeMagicWordMap[content[0]] || "png";
        return `data:image/${magic};base64,${content}`;
    }

    async onFile(ev) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) {
            return;
        }
        this.state.busy = true;
        try {
            const data = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result.split(",")[1]);
                reader.onerror = reject;
                reader.readAsDataURL(file);
            });
            // Odoo 20: a binary is set as {filename, content}, as core's image field does.
            await this.props.record.update({
                [this.props.name]: { filename: file.name || "", content: data },
            });
        } catch {
            this.notification.add(_t("That photo could not be read. Try again."), {
                type: "warning",
            });
        } finally {
            this.state.busy = false;
            ev.target.value = "";
        }
    }

    remove() {
        this.props.record.update({ [this.props.name]: false });
    }
}

export const fwCamera = {
    component: FwCamera,
    displayName: _t("Camera capture"),
    supportedTypes: ["binary"],
    isEmpty: (record, fieldName) => !record.data[fieldName],
};
registry.category("fields").add("fw_camera", fwCamera);

// ---------------------------------------------------------------------------
// Navigate, call, WhatsApp — the three things done with a phone, not in a form.
// ---------------------------------------------------------------------------
export class FwContactBar extends Component {
    static template = "lab_fieldwork.FwContactBar";
    props = useProps({ ...standardWidgetProps });

    get data() {
        return this.props.record.data;
    }

    get mapUrl() {
        return this.data.map_url || "";
    }

    get telUrl() {
        return this.data.call_number ? `tel:${this.data.call_number}` : "";
    }

    get waUrl() {
        return this.data.whatsapp_number
            ? `https://wa.me/${this.data.whatsapp_number}`
            : "";
    }
}

export const fwContactBar = {
    component: FwContactBar,
    fieldDependencies: [
        { name: "map_url", type: "char" },
        { name: "call_number", type: "char" },
        { name: "whatsapp_number", type: "char" },
    ],
};
registry.category("view_widgets").add("fw_contact_bar", fwContactBar);

// ---------------------------------------------------------------------------
// Upper / lower, as the arches themselves.
// ---------------------------------------------------------------------------
export class FwArch extends Component {
    static template = "lab_fieldwork.FwArch";
    props = useProps({ ...standardFieldProps });

    get value() {
        return this.props.record.data[this.props.name];
    }

    has(arch) {
        return this.value === arch || this.value === "ul";
    }

    /**
     * Two independent arches that combine, rather than a three-way choice.
     *
     * "U", "L" and "UL" as three separate options is how the data is stored, but it is
     * not how anyone thinks: a technician looks at a slip and asks "is the upper in this
     * job, is the lower in it". Selecting both to mean UL needs no explaining, and it
     * makes the impossible fourth state — neither — unreachable rather than merely
     * discouraged.
     */
    toggle(arch) {
        if (this.props.readonly) {
            return;
        }
        const upper = arch === "upper" ? !this.has("upper") : this.has("upper");
        const lower = arch === "lower" ? !this.has("lower") : this.has("lower");
        let value = false;
        if (upper && lower) {
            value = "ul";
        } else if (upper) {
            value = "upper";
        } else if (lower) {
            value = "lower";
        } else {
            // Untoggling the last arch would leave a required field empty, so the tap
            // moves to the other arch instead of clearing the line.
            value = arch === "upper" ? "lower" : "upper";
        }
        this.props.record.update({ [this.props.name]: value });
    }

    get label() {
        return { upper: "Upper", lower: "Lower", ul: "Upper + Lower" }[this.value] || "—";
    }
}

export const fwArch = {
    component: FwArch,
    displayName: _t("Dental arch"),
    supportedTypes: ["selection"],
};
registry.category("fields").add("fw_arch", fwArch);

// ---------------------------------------------------------------------------
// A quantity, without the keyboard.
// ---------------------------------------------------------------------------
export class FwStepper extends Component {
    static template = "lab_fieldwork.FwStepper";
    props = useProps({ ...standardFieldProps });

    get value() {
        return this.props.record.data[this.props.name] || 0;
    }

    get display() {
        // Whole numbers are the normal case for appliances; only show a decimal when
        // one is genuinely there.
        return Number.isInteger(this.value) ? this.value : this.value.toFixed(2);
    }

    step(by) {
        if (this.props.readonly) {
            return;
        }
        this.props.record.update({
            [this.props.name]: Math.max(0, this.value + by),
        });
    }

    /**
     * The number is typed as well as stepped.
     *
     * Stepping alone is fine for a quantity, which is almost always 1 or 2, and absurd
     * for an age: reaching 34 is thirty-four taps. The buttons are for the common small
     * adjustment and the field is for everything else — and it asks the phone for a
     * numeric pad, so typing it is still one keyboard shorter than a plain field.
     */
    onInput(ev) {
        if (this.props.readonly) {
            return;
        }
        const isInt = this.props.record.fields[this.props.name].type === "integer";
        const raw = (ev.target.value || "").replace(/[^0-9.]/g, "");
        const parsed = isInt ? parseInt(raw, 10) : parseFloat(raw);
        const value = Number.isFinite(parsed) ? Math.max(0, parsed) : 0;
        this.props.record.update({ [this.props.name]: value });
        // Put the cleaned value back, so "abc" does not sit in the box reading as data.
        ev.target.value = value;
    }
}

export const fwStepper = {
    component: FwStepper,
    displayName: _t("Stepper"),
    supportedTypes: ["integer", "float"],
};
registry.category("fields").add("fw_stepper", fwStepper);

// ---------------------------------------------------------------------------
// A row of booleans as toggle chips.
// ---------------------------------------------------------------------------
export class FwToggles extends Component {
    static template = "lab_fieldwork.FwToggles";
    props = useProps({
        ...standardWidgetProps,
        fieldNames: t.array(),
        colors: t.array().optional(),
    });

    get items() {
        const record = this.props.record;
        return this.props.fieldNames
            .filter((name) => name in record.fields)
            .map((name, index) => ({
                name,
                label: record.fields[name].string,
                on: !!record.data[name],
                tone: this.props.colors && this.props.colors.length
                    ? `o_fw_c_${this.props.colors[index % this.props.colors.length]}` : "",
            }));
    }

    toggle(item) {
        if (this.props.readonly) {
            return;
        }
        this.props.record.update({ [item.name]: !item.on });
    }
}

export const fwToggles = {
    component: FwToggles,
    extractProps: ({ attrs }) => ({
        fieldNames: (attrs.fields || "").split(",").map((f) => f.trim()).filter(Boolean),
        colors: (attrs.colors || "").split(",").map((f) => f.trim()).filter(Boolean),
    }),
    fieldDependencies: [],
};
registry.category("view_widgets").add("fw_toggles", fwToggles);

// ---------------------------------------------------------------------------
// A flag that has to be noticed.
// ---------------------------------------------------------------------------
export class FwFlag extends Component {
    static template = "lab_fieldwork.FwFlag";
    props = useProps({
        ...standardFieldProps,
        icon: t.string().optional(),
        // what it says when on and when off; the doctor call's words by default
        onText: t.string().optional(),
        offText: t.string().optional(),
    });

    get on() {
        return !!this.props.record.data[this.props.name];
    }

    get field() {
        return this.props.record.fields[this.props.name];
    }

    toggle() {
        if (!this.props.readonly) {
            this.props.record.update({ [this.props.name]: !this.on });
        }
    }
}

export const fwFlag = {
    component: FwFlag,
    displayName: _t("Attention flag"),
    supportedTypes: ["boolean"],
    extractProps: ({ options }) => ({
        icon: options.icon,
        onText: options.on_text || undefined,
        offText: options.off_text || undefined,
    }),
};
registry.category("fields").add("fw_flag", fwFlag);
