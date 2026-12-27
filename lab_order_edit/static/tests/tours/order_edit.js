/** @odoo-module **/

import { registry } from "@web/core/registry";

/**
 * Edit an order from the board, as a technician does: the job number typed,
 * Edit order, the patient corrected, an item added with its teeth from the
 * chart (the jaw and the quantity follow the teeth), reviewed, saved.
 */
registry.category("web_tour.tours").add("lab_order_edit_tour", {
    steps: () => [
        { content: "the job number, keyed in", trigger: ".o_sb_type_in", run: "edit OETOUR-1" },
        { content: "Edit order", trigger: ".o_sb_act_edit:enabled", run: "click" },
        { content: "the right case", trigger: ".o_oe_dlg .o_oe_so:contains('OETOUR-1')" },
        { trigger: ".o_oe_dlg .o_oe_review:disabled:contains('No changes yet')" },
        { content: "the patient's name corrected", trigger: ".o_oe_patient", run: "edit Tour Patient B" },
        { content: "an item more", trigger: ".o_oe_add", run: "click" },
        { trigger: ".o_oe_search_in", run: "edit OET Zirc" },
        {
            content: "the zirconia crown",
            trigger: ".o_oe_shelf .o_oe_prod:contains('OET Zirconia Crown')",
            run: "click",
        },
        { trigger: ".o_oe_prod_added:contains('OET Zirconia Crown')" },
        { content: "back to the order", trigger: ".o_oe_added_done:contains('1 added')", run: "click" },
        { content: "its teeth", trigger: ".o_oe_item_new .o_oe_pick_teeth", run: "click" },
        { trigger: ".o_oe_teeth .o_fdi_arch_lower .o_fdi_tooth:contains('36')", run: "click" },
        { trigger: ".o_oe_teeth .o_fdi_arch_lower .o_fdi_tooth:contains('37')", run: "click" },
        { trigger: ".o_oe_teeth .o_fdi_count:contains('2 teeth')" },
        { trigger: ".o_oe_teeth_done", run: "click" },
        {
            content: "the jaw and the quantity followed the teeth",
            trigger: ".o_oe_item_new:has(.o_oe_jaw_b.o_oe_on:contains('Lower')):has(.o_oe_pick_teeth:contains('36, 37'))",
            run: () => {
                const qty = document.querySelector(".o_oe_item_new .o_oe_qty_n");
                if (qty.value !== "2") {
                    throw new Error(`the quantity is ${qty.value}, not 2`);
                }
            },
        },
        { content: "review", trigger: ".o_oe_review:enabled:contains('Review changes (2)')", run: "click" },
        { trigger: ".o_oe_step_add:contains('OET Zirconia Crown')" },
        { trigger: ".o_oe_step_head:contains('Tour Patient B')" },
        { content: "save", trigger: ".o_oe_save:enabled", run: "click" },
        { content: "saved", trigger: ".o_notification_content:contains('OETOUR-1 saved')" },
    ],
});
