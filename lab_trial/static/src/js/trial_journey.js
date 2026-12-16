/** @odoo-module **/

import { Component, usePlugin, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

/**
 * The case's trials as one line on the order: each trial where it stands and
 * what the doctor said, the trials still wanted, then the final work.
 * On a trial order the same line, with this trial picked out.
 */
export class TrialJourney extends Component {
    static template = "lab_trial.Journey";
    props = useProps(standardWidgetProps);

    setup() {
        this.action = usePlugin(ActionPlugin);
    }

    get data() {
        return this.props.record.data.trial_journey || null;
    }

    nodeLine(step) {
        if (step.planned) {
            return "Wanted";
        }
        if (step.verdict) {
            return step.verdict_label.split(" - ")[0];
        }
        return step.days ? `${step.state_label} · ${step.days} d` : step.state_label;
    }

    open(id) {
        if (!id || id === this.props.record.resId) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window", res_model: "sale.order", res_id: id,
            views: [[false, "form"]],
        });
    }
}

registry.category("view_widgets").add("lab_trial_journey", {
    component: TrialJourney,
    fieldDependencies: [{ name: "trial_journey", type: "json" }],
});
