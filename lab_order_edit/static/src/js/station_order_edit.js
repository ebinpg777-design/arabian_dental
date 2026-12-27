/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { OrderEditDialog } from "@lab_order_edit/js/order_edit_dialog";

/* "Edit order" on the board: from the job number typed or scanned (the row of
   acts), or from the card tapped open. The order is fetched before the dialog
   opens, so a refusal - not posted here, a cancelled order - is a message, not
   an empty dialog. (client, 2026-12-27) */
patch(LabStation.prototype, {
    async editOrderByScan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.jobCode(_t("Edit order"));
        if (!code) {
            return;
        }
        if (await this.openOrderEdit({ code })) {
            this.state.typed = "";
        }
    },

    editOrderOfCard(card) {
        return this.openOrderEdit({ workorderId: card.id });
    },

    async openOrderEdit({ code = false, workorderId = false }) {
        const workcenterId = this.state.data?.workcenter?.id;
        if (!workcenterId || this.state.busy) {
            return false;
        }
        this.state.busy = -1;
        let sheet;
        try {
            sheet = await this.orm.call("lab.order.edit", "open_order", [], {
                code: code || false,
                workorder_id: workorderId || false,
                workcenter_id: workcenterId,
            });
        } catch (error) {
            this.buzz(false);
            this.notification.add(error.data?.message || error.message, { type: "danger" });
            return false;
        } finally {
            this.state.busy = 0;
        }
        this.buzz(true);
        this.dialog.add(OrderEditDialog, {
            sheet,
            workcenterId,
            onSaved: (result) => {
                this.buzz(true);
                this.notification.add(result.message, { type: "success" });
                this.load(false);
            },
        });
        return true;
    },
});
