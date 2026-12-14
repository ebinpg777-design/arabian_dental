import { onWillStart } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { ListRenderer } from "@web/views/list/list_renderer";
import { listView } from "@web/views/list/list_view";

/**
 * The open-items list (Open receivable / Overdue / ageing), with a WhatsApp
 * reminder on each customer's row for whoever may send WhatsApp. The button
 * only asks the server for the message: what is owed is counted there, and
 * nothing is sent until the send dialog it opens is confirmed.
 */
export class OpenItemListRenderer extends ListRenderer {
    static groupRowTemplate = "lab_collections.OpenItemGroupRow";

    setup() {
        super.setup();
        this.actionService = useService("action");
        this.canRemind = false;
        this.reminding = false;
        onWillStart(async () => {
            this.canRemind = await user.hasGroup("epg_whatsapp.group_whatsapp_user");
        });
    }

    /** The customer a group row stands for - only a row grouped by customer has one. */
    remindPartner(group) {
        if (!this.canRemind || group.groupByField?.name !== "partner_id") {
            return false;
        }
        const value = group.value;
        const id = Array.isArray(value) ? value[0] : value?.id ?? value;
        return Number.isInteger(id) && id > 0 ? id : false;
    }

    async onRemind(group) {
        const partnerId = this.remindPartner(group);
        if (!partnerId || this.reminding) {
            return;
        }
        this.reminding = true;
        try {
            // As a button on the customer's own form would: the server's
            // answer is an action, finished and opened by the action service.
            await this.actionService.doActionButton({
                type: "object",
                name: "action_whatsapp_overdue_reminder",
                resModel: "res.partner",
                resId: partnerId,
                resIds: [partnerId],
                context: this.props.list.context,
            });
        } finally {
            this.reminding = false;
        }
    }
}

registry.category("views").add("lab_open_item_list", {
    ...listView,
    Renderer: OpenItemListRenderer,
});
