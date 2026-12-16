/** @odoo-module **/

import { Component, onWillStart, proxy, usePlugin, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

/**
 * TRIALS (client, 2026-12-16): a resin, metal or bisque trial is the job in the
 * bench's hand sent to the clinic before it is finished. Two panels, used on the
 * Station Board (in a dialog) and from the order form (as an action):
 *
 *  - Send: which trial, after which step it goes out, what the doctor should
 *    check - and, in three lines, what is about to happen to the job and the case.
 *  - The doctor's word: what was said, what was not right, and the step the
 *    case's waiting final work goes on from - the department's decision.
 */

function errorText(error) {
    return error?.data?.message || error?.message || _t("That could not be saved.");
}

export class TrialSendPanel extends Component {
    static template = "lab_trial.SendPanel";
    props = useProps({
        data: t.object(),             // sale.order._lab_trial_preview
        onSend: t.function(),         // async (payload) => void
        onCancel: t.function(),
        onPickJob: t.function().optional(),
    });

    setup() {
        const data = this.props.data;
        const first = data.types.find((k) => data.wanted.includes(k.id)) || data.types[0];
        this.state = proxy({
            typeId: first ? first.id : false,
            outId: first ? first.default_out : false,
            checks: first ? [...first.checks] : [],
            note: "",
            busy: false,
            error: data.refusal || "",
        });
    }

    get type() {
        return this.props.data.types.find((k) => k.id === this.state.typeId);
    }

    get outStep() {
        return this.props.data.steps.find((s) => s.id === this.state.outId);
    }

    pickType(kind) {
        this.state.typeId = kind.id;
        this.state.outId = kind.default_out;
        this.state.checks = [...kind.checks];
    }

    pickOut(step) {
        if (step.state === "done" || step.state === "cancel") {
            return;
        }
        this.state.outId = step.id;
    }

    /** How a step reads on the ribbon once the trial goes out after the chosen one. */
    stepClass(step, index) {
        const out = this.props.data.steps.findIndex((s) => s.id === this.state.outId);
        const keep = (this.type?.keep || []).includes(step.bench);
        return {
            o_lt_step_done: step.state === "done",
            o_lt_step_cancel: step.state === "cancel",
            o_lt_step_now: step.current,
            o_lt_step_pick: step.id === this.state.outId,
            o_lt_step_off: out >= 0 && index > out && step.state !== "done"
                && step.state !== "cancel" && !keep,
            o_lt_step_keep: out >= 0 && index > out && keep,
            o_lt_step_dept: this.type && step.dept_id === this.type.dept_id,
        };
    }

    toggleCheck(id) {
        const at = this.state.checks.indexOf(id);
        if (at >= 0) {
            this.state.checks.splice(at, 1);
        } else {
            this.state.checks.push(id);
        }
    }

    isWanted(kind) {
        return this.props.data.wanted.includes(kind.id);
    }

    get canSend() {
        return !this.props.data.refusal && this.state.typeId && this.state.outId && !this.state.busy;
    }

    async send() {
        if (!this.canSend) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            await this.props.onSend({
                job_id: this.props.data.job.production_id,
                workorder_id: this.props.data.workorder_id,
                type_id: this.state.typeId,
                out_after_id: this.state.outId,
                check_ids: [...this.state.checks],
                note: this.state.note.trim() || false,
            });
        } catch (error) {
            this.state.error = errorText(error);
        } finally {
            this.state.busy = false;
        }
    }
}

export class TrialDecidePanel extends Component {
    static template = "lab_trial.DecidePanel";
    props = useProps({
        data: t.object(),             // sale.order._lab_trial_card
        onDecide: t.function(),       // async (payload) => void
        onUndo: t.function().optional(),
        onCancel: t.function(),
    });

    setup() {
        this.state = proxy({
            verdict: "",
            resumeId: false,
            issues: [],
            feedback: "",
            via: "back",
            photo: false,
            photoUrl: "",
            busy: false,
            error: this.props.data.refusal || "",
        });
        this.tones = { approved: "ok", changes: "fix", redo: "redo" };
        this.icons = { approved: "fa-check", changes: "fa-pencil", redo: "fa-repeat" };
        this.hints = {
            approved: _t("Go on to the next step"),
            changes: _t("Correct it, then go on"),
            redo: _t("Make it again from an earlier step"),
        };
    }

    get trial() {
        return this.props.data.trial;
    }

    get readOnly() {
        return !!this.props.data.refusal;
    }

    pickVerdict(key) {
        if (this.readOnly) {
            return;
        }
        this.state.verdict = key;
        this.state.resumeId = this.props.data.defaults[key] || this.state.resumeId;
    }

    pickResume(step) {
        if (this.readOnly || step.state === "done" || step.state === "cancel") {
            return;
        }
        this.state.resumeId = step.id;
    }

    stepClass(step, index) {
        const at = this.props.data.steps.findIndex((s) => s.id === this.state.resumeId);
        return {
            o_lt_step_done: step.state === "done",
            o_lt_step_cancel: step.state === "cancel",
            o_lt_step_pick: step.id === this.state.resumeId,
            o_lt_step_covered: at >= 0 && index < at && step.state !== "cancel",
            o_lt_step_dept: step.dept_id && step.dept === this.deptName,
        };
    }

    get deptName() {
        const out = this.props.data.steps.find((s) => s.bench === this.trial.out_after);
        return out ? out.dept : "";
    }

    get resumeStep() {
        return this.props.data.steps.find((s) => s.id === this.state.resumeId);
    }

    get coveredCount() {
        const at = this.props.data.steps.findIndex((s) => s.id === this.state.resumeId);
        return at > 0 ? this.props.data.steps.slice(0, at).filter((s) => s.state !== "cancel").length : 0;
    }

    toggleIssue(id) {
        const at = this.state.issues.indexOf(id);
        if (at >= 0) {
            this.state.issues.splice(at, 1);
        } else {
            this.state.issues.push(id);
        }
    }

    /** The trial's own checks first: they are what the doctor was asked to look at. */
    get issueChoices() {
        const asked = this.trial.check_ids || [];
        const all = this.props.data.checks;
        return [...all.filter((c) => asked.includes(c.id)), ...all.filter((c) => !asked.includes(c.id))];
    }

    onPhoto(ev) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) {
            return;
        }
        const reader = new FileReader();
        reader.onload = () => {
            const url = String(reader.result || "");
            this.state.photoUrl = url;
            this.state.photo = url.split(",")[1] || false;
        };
        reader.readAsDataURL(file);
    }

    dropPhoto() {
        this.state.photo = false;
        this.state.photoUrl = "";
    }

    get needsWords() {
        return this.state.verdict && this.state.verdict !== "approved"
            && !this.state.feedback.trim() && !this.state.issues.length;
    }

    get canSave() {
        return !this.readOnly && this.state.verdict && this.state.resumeId
            && !this.needsWords && !this.state.busy;
    }

    get saveLabel() {
        const step = this.resumeStep;
        const verdict = this.props.data.verdicts.find((v) => v.key === this.state.verdict);
        if (!verdict) {
            return _t("Choose what the doctor said");
        }
        return step
            ? _t("Save — %(verdict)s, on from %(step)s", { verdict: verdict.label.split(" - ")[0], step: step.name })
            : verdict.label;
    }

    async save() {
        if (!this.canSave) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            await this.props.onDecide({
                trial_id: this.trial.id,
                verdict: this.state.verdict,
                resume_id: this.state.resumeId,
                issue_ids: [...this.state.issues],
                feedback: this.state.feedback.trim() || false,
                via: this.state.via,
                photo: this.state.photo || false,
            });
        } catch (error) {
            this.state.error = errorText(error);
        } finally {
            this.state.busy = false;
        }
    }

    async undo() {
        if (!this.props.onUndo || this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            await this.props.onUndo(this.trial.id);
        } catch (error) {
            this.state.error = errorText(error);
        } finally {
            this.state.busy = false;
        }
    }
}

/* ------------------------------------------------------------ dialogs (board) */

export class TrialSendDialog extends Component {
    static template = "lab_trial.SendDialog";
    static components = { Dialog, TrialSendPanel };
    props = useProps({ close: t.function(), data: t.object(), onSend: t.function() });

    async send(payload) {
        await this.props.onSend(payload);
        this.props.close();
    }
}

export class TrialDecideDialog extends Component {
    static template = "lab_trial.DecideDialog";
    static components = { Dialog, TrialDecidePanel };
    props = useProps({
        close: t.function(), data: t.object(), onDecide: t.function(),
        onUndo: t.function().optional(),
    });

    async decide(payload) {
        await this.props.onDecide(payload);
        this.props.close();
    }

    async undo(trialId) {
        await this.props.onUndo(trialId);
        this.props.close();
    }
}

/** The department's trials, from the header chip: what is out, for how long. */
export class TrialsTrayDialog extends Component {
    static template = "lab_trial.TrayDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        load: t.function(),            // async () => lab.station.trials_here
        onOpen: t.function(),          // (trialId) => void
    });

    setup() {
        this.state = proxy({ data: null, error: "", showDecided: false });
        onWillStart(async () => {
            try {
                this.state.data = await this.props.load();
            } catch (error) {
                this.state.error = errorText(error);
            }
        });
        this.stages = [
            { key: "at_clinic", label: _t("At the clinic"), icon: "fa-hospital-o" },
            { key: "ready", label: _t("Ready to go"), icon: "fa-truck" },
            { key: "making", label: _t("Being made"), icon: "fa-wrench" },
        ];
    }

    rowsOf(key) {
        return (this.state.data?.open || []).filter((r) => r.state === key);
    }

    open(row) {
        this.props.close();
        this.props.onOpen(row.id);
    }
}

/* ------------------------------------------------------------ actions (forms) */

class TrialSendAction extends Component {
    static template = "lab_trial.SendAction";
    static components = { TrialSendPanel };
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = usePlugin(ActionPlugin);
        this.notification = usePlugin(NotificationPlugin);
        this.params = this.props.action?.params || {};
        this.state = proxy({ data: null, error: "", key: 1 });
        onWillStart(() => this.load());
    }

    async load(jobId) {
        try {
            this.state.data = await this.orm.call("sale.order", "lab_trial_office_preview",
                [this.params.order_id, jobId || false]);
            this.state.key++;
        } catch (error) {
            this.state.error = errorText(error);
        }
    }

    async send(payload) {
        const result = await this.orm.call("sale.order", "lab_trial_office_send", [
            payload.job_id, payload.type_id, payload.out_after_id, payload.check_ids, payload.note,
        ]);
        this.notification.add(result.message, { type: "success" });
        await this.action.doAction({ type: "ir.actions.act_window_close" });
    }

    close() {
        this.action.doAction({ type: "ir.actions.act_window_close" });
    }
}

class TrialDecideAction extends Component {
    static template = "lab_trial.DecideAction";
    static components = { TrialDecidePanel };
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = usePlugin(ActionPlugin);
        this.notification = usePlugin(NotificationPlugin);
        this.params = this.props.action?.params || {};
        this.state = proxy({ data: null, error: "" });
        onWillStart(async () => {
            try {
                this.state.data = await this.orm.call("sale.order", "lab_trial_office_card",
                    [this.params.trial_id]);
            } catch (error) {
                this.state.error = errorText(error);
            }
        });
    }

    async decide(p) {
        const result = await this.orm.call("sale.order", "lab_trial_office_decide", [
            p.trial_id, p.verdict, p.resume_id, p.issue_ids, p.feedback, p.via, p.photo,
        ]);
        this.notification.add(result.message, { type: "success" });
        await this.action.doAction({ type: "ir.actions.act_window_close" });
    }

    close() {
        this.action.doAction({ type: "ir.actions.act_window_close" });
    }
}

registry.category("actions").add("lab_trial_send", TrialSendAction);
registry.category("actions").add("lab_trial_decide", TrialDecideAction);
