/** @odoo-module **/

import { Component, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/**
 * A yes/no flag of the order as a chip that carries its own name: one tap turns it on,
 * one turns it off. Seven of these used to take seven rows of the form, a label and a
 * toggle each; as chips they share one line. The update goes through the record, so
 * the field's onchange runs as it did with the toggle.
 *
 * options: tone - the colour of the chip when on (amber, blue, violet, teal, green,
 * red); label - a shorter name than the field's.
 */
export class FlagChip extends Component {
    static template = "lab_order_form.FlagChip";
    props = useProps({
        ...standardFieldProps,
        label: t.string().optional(),
        tone: t.string().optional(),
    });

    get on() {
        return Boolean(this.props.record.data[this.props.name]);
    }

    get label() {
        return this.props.label || this.props.record.fields[this.props.name].string;
    }

    get help() {
        return this.props.record.fields[this.props.name].help || "";
    }

    get classes() {
        const tone = this.props.tone ? `o_flag_${this.props.tone}` : "";
        return [this.on ? "o_flag_chip_on" : "", this.props.readonly ? "o_flag_chip_ro" : "", tone].join(" ");
    }

    toggle() {
        if (this.props.readonly) {
            return;
        }
        this.props.record.update({ [this.props.name]: !this.on });
    }
}

registry.category("fields").add("flag_chip", {
    component: FlagChip,
    displayName: _t("Flag chip"),
    supportedTypes: ["boolean"],
    isEmpty: () => false,
    extractProps: ({ options }) => ({
        label: (options && options.label) || undefined,
        tone: (options && options.tone) || undefined,
    }),
});
