/** @odoo-module **/

import { Component, onWillUnmount, t, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { ScanStation } from "@lab_delivery/js/scan_station";

/**
 * The Scan Station, opened from the visit the executive is standing in.
 *
 * On a visit, handing work over meant "Hand Over Work" - a form to fill, the case
 * picked from a list - while the quick way, pointing the phone at the case's
 * sticker, was a button on My Day only: to use it the executive left the visit,
 * scanned, and came back. This is the same station, one tap from the visit.
 * (client, 2027-01-01: "Add Scan button for handover in the visit form view")
 *
 * Nothing is told to the station about the visit: a hand-over confirmed while a
 * visit to that clinic is open finds the visit by itself (lab.delivery), exactly as
 * one scanned from My Day does. When the station closes the visit is read again,
 * so what was just handed over is on its Deliveries tab.
 */
export class ScanHandOverButton extends Component {
    static template = "lab_delivery.ScanHandOverButton";
    props = useProps({
        ...standardWidgetProps,
        label: t.string().optional(),
        icon: t.string().optional(),
        btn_class: t.string().optional(),
    });

    setup() {
        this.dialog = useService("dialog");
        this.gone = false;
        onWillUnmount(() => {
            this.gone = true;
        });
    }

    async onClick() {
        const record = this.props.record;
        // What was typed on the visit is kept before the station covers it: the
        // visit is read again afterwards, and a reading drops what was not saved.
        if (record.isDirty && !(await record.save())) {
            return;
        }
        this.dialog.add(ScanStation, {}, {
            onClose: () => {
                // a card opened from the station may have left the visit behind
                if (!this.gone) {
                    record.model.root.load();
                }
            },
        });
    }
}

export const scanHandOverButton = {
    component: ScanHandOverButton,
    extractProps: ({ attrs }) => ({
        label: attrs.label,
        icon: attrs.icon,
        btn_class: attrs.btn_class,
    }),
};

registry.category("view_widgets").add("lab_scan_hand_over", scanHandOverButton);
