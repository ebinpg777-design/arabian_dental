/** @odoo-module **/

import { Component, onMounted, onWillUnmount, proxy, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";

/**
 * "What does this job need next?" (client, 2026-12-19: "Printing, Model Creation
 * and Milling are optional. So the technician can specify the operation after
 * finishing the operation after designing ... provide a proper solution that it
 * never miss a operation").
 *
 * Asked when a bench hands a job on and optional steps come next. The job's road
 * is drawn top to bottom: the step finishing now, each optional step as a tile,
 * and the step it reaches after them. Every tile starts NEEDED - nothing is left
 * out unless a person takes it out - and one tap on a tile changes it. The button
 * always names where the job goes, so the answer is read back before it is given.
 * A keyboard bench presses 1, 2, 3 for the tiles and Enter to hand on.
 */
export class OptionalStepsDialog extends Component {
    static template = "lab_optional_steps.OptionalStepsDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        ask: t.object(),        // lab.station._ask_optional
        onChoose: t.function(), // async (keptIds) => void
    });

    setup() {
        this.state = proxy({
            needed: Object.fromEntries(this.props.ask.steps.map((s) => [s.id, !!s.needed])),
            busy: false,
            error: "",
        });
        this.onKey = (ev) => {
            if (this.state.busy || ev.ctrlKey || ev.metaKey || ev.altKey) {
                return;
            }
            const n = parseInt(ev.key, 10);
            if (n >= 1 && n <= this.steps.length) {
                ev.preventDefault();
                this.toggle(this.steps[n - 1]);
            } else if (ev.key === "Enter") {
                ev.preventDefault();
                this.confirm();
            }
        };
        onMounted(() => document.addEventListener("keydown", this.onKey));
        onWillUnmount(() => document.removeEventListener("keydown", this.onKey));
    }

    get job() {
        return this.props.ask.job || {};
    }

    get steps() {
        return this.props.ask.steps || [];
    }

    get kept() {
        return this.steps.filter((s) => this.state.needed[s.id]);
    }

    get skipped() {
        return this.steps.filter((s) => !this.state.needed[s.id]);
    }

    get then() {
        return this.props.ask.then || _t("the end of the job");
    }

    /** Where the job goes the moment the button is pressed. */
    get goesTo() {
        return this.kept.length ? this.kept[0].name : this.then;
    }

    get allNeeded() {
        return !this.skipped.length;
    }

    get noneNeeded() {
        return !this.kept.length;
    }

    get buttonLabel() {
        return _t("Hand on to %s", this.goesTo);
    }

    isNeeded(step) {
        return !!this.state.needed[step.id];
    }

    toggle(step) {
        if (this.state.busy) {
            return;
        }
        this.state.needed[step.id] = !this.state.needed[step.id];
        this.state.error = "";
    }

    setAll(value) {
        if (this.state.busy) {
            return;
        }
        for (const step of this.steps) {
            this.state.needed[step.id] = value;
        }
        this.state.error = "";
    }

    async confirm() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            await this.props.onChoose(this.kept.map((s) => s.id));
            this.props.close();
        } catch (error) {
            this.state.error = error?.data?.message || error?.message
                || _t("That could not be saved.");
        } finally {
            this.state.busy = false;
        }
    }
}
