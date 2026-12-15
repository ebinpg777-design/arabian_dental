/** @odoo-module **/
// Part of ebshel_time_off_calendar. See LICENSE file for full copyright and licensing details.

import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { LeaveStatsComponent } from "@hr_holidays/leave_stats/leave_stats";

// "View Overlaps" on a time off request opens the colleagues who are off in the
// same days as a Gantt chart. Odoo Community has no Gantt view, and the button
// ended in "View types not defined gantt". Without Gantt the same requests open
// as a list (and a form), sorted by their first day.
patch(LeaveStatsComponent.prototype, {
    async action_department_leaves() {
        if (registry.category("views").contains("gantt")) {
            return super.action_department_leaves(...arguments);
        }
        if (!this.state.departmentLeavesIds.length) {
            return;
        }
        return this.action.doAction({
            name: _t("Off in the Same Days"),
            type: "ir.actions.act_window",
            res_model: "hr.leave",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: [["id", "in", this.state.departmentLeavesIds]],
            context: { create: false },
            target: "current",
        });
    },
});
