/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { TrialDecideDialog, TrialSendDialog, TrialsTrayDialog } from "@lab_trial/js/trial_panels";

/**
 * Trials on the Station Board (client, 2026-12-16).
 *
 * A bench of a department that makes trials gets "Send for trial" on its jobs;
 * the header says how many of the department's trials are out, and opens them;
 * a trial's job sheet scanned when it comes back opens the doctor's-word panel.
 */
patch(LabStation.prototype, {
    get trialTypes() {
        return this.state.data?.trial_types || [];
    },

    get trialCounts() {
        return this.state.data?.trials || {};
    },

    get trialChipText() {
        const c = this.trialCounts;
        if (!c.total) {
            return _t("none out");
        }
        const bits = [];
        if (c.at_clinic) {
            bits.push(_t("%s at clinic", c.at_clinic));
        }
        if (c.ready) {
            bits.push(_t("%s to go", c.ready));
        }
        if (c.making) {
            bits.push(_t("%s in making", c.making));
        }
        return bits.join(" · ");
    },

    async sendTrial(card) {
        const wc = this.state.data.workcenter.id;
        const data = await this.orm.call("lab.station", "trial_preview", [card.id, wc]);
        this.dialog.add(TrialSendDialog, {
            data,
            onSend: async (p) => {
                const result = await this.orm.call("lab.station", "send_trial", [
                    card.id, p.type_id, p.out_after_id, p.check_ids, p.note, wc, this.state.person,
                ]);
                this.state.data = result.board;
                this.buzz(true);
                this.notification.add(result.message, { type: "success" });
            },
        });
    },

    async openTrial(trialId) {
        const wc = this.state.data.workcenter.id;
        const data = await this.orm.call("lab.station", "trial_card", [trialId, wc]);
        this.dialog.add(TrialDecideDialog, {
            data,
            onDecide: async (p) => {
                const result = await this.orm.call("lab.station", "decide_trial", [
                    p.trial_id, p.verdict, p.resume_id, p.issue_ids, p.feedback, p.via, p.photo,
                    wc, this.state.person,
                ]);
                this.state.data = result.board;
                this.buzz(true);
                this.notification.add(result.message, { type: "success" });
            },
            onUndo: async (id) => {
                const result = await this.orm.call("lab.station", "undo_trial", [
                    id, wc, this.state.person,
                ]);
                this.state.data = result.board;
                this.notification.add(result.message, { type: "info" });
            },
        });
    },

    openTrials() {
        const wc = this.state.data.workcenter.id;
        this.dialog.add(TrialsTrayDialog, {
            load: () => this.orm.call("lab.station", "trials_here", [wc]),
            onOpen: (id) => this.openTrial(id),
        });
    },

    async onScanResult(result, code, keepGoing) {
        if (result.action === "trial") {
            this.buzz(true);
            if (keepGoing) {
                // the camera is still open for the tray: say it, open it after
                this.notification.add(
                    _t("%s — open Trials to record the doctor's word.", result.message),
                    { type: "warning" }
                );
            } else {
                await this.openTrial(result.trial_id);
            }
            return true;
        }
        return super.onScanResult(...arguments);
    },
});
