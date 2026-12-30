/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { StatusBarButtons } from "@web/views/form/status_bar_buttons/status_bar_buttons";

/**
 * Every action of a field-work form in sight on a phone.
 *
 * On a small screen Odoo keeps the first button of a form's header and folds the
 * rest into a menu behind a small triangle. On a visit that menu held Add Case,
 * Cash into My Float and Cancel - and an executive who never tapped the triangle
 * never learnt they were there. (client, 2026-12-30: "that misses the executives
 * about the buttons, so show all the buttons")
 *
 * For the forms an executive fills in on a phone nothing is folded away: the thing
 * to do next is a wide button, and every other action a labelled tile under it.
 * The desktop header, and every other form on a phone, stay as Odoo draws them.
 */
export const ALL_ACTIONS_MODELS = new Set([
    "lab.visit",
    "lab.case",
    "lab.trip",
    "lab.cash.handover",
]);

patch(StatusBarButtons.prototype, {
    get fwAllActions() {
        const model = this.env.model;
        const resModel = model && model.root && model.root.resModel;
        return Boolean(this.uiService.isSmall && resModel && ALL_ACTIONS_MODELS.has(resModel));
    },
});
