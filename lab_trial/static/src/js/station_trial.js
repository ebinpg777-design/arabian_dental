/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { TrialDecideDialog, TrialSendDialog, TrialsTrayDialog } from "@lab_trial/js/trial_panels";

/**
 * Trials on the Station Board (client, 2026-12-16).
 *
 * A bench of a department that makes trials gets "Send for trial" on its jobs;
 * the header says how many of the department's trials are out, and opens them.
 * Work that waits for a trial is scanned like any other: the board asks what
 * the doctor said, in one tap, and sends the same scan again (client,
 * 2027-01-01: "when scanning the real work then ask to mark the doctor's
 * feedback of the trial ... make it simple to the technicians").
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
        await this.askTrialWord(data, null, false);
    },

    /**
     * The doctor's word on a trial. `code`: the scan that asked for it - sent
     * again once the word is in and the work goes on from this bench, so the
     * work in hand is taken here without a second scan. Work sent back for
     * changes or a redo is another bench's to take, and is not. Resolves when
     * the panel has closed and that scan has been answered.
     */
    askTrialWord(data, code, keepGoing) {
        const wc = this.state.data.workcenter.id;
        return new Promise((resolve) => {
            let decided = false;
            // the work goes on from this bench: the scan that asked is sent again
            let goesOnHere = false;
            const props = {
                data,
                onDecide: async (p) => {
                    const result = await this.orm.call("lab.station", "decide_trial", [
                        p.trial_id, p.verdict, p.resume_id, p.issue_ids, p.feedback, "back", false,
                        wc, this.state.person,
                    ]);
                    decided = true;
                    goesOnHere = !!result.rescan;
                    this.state.data = result.board;
                    this.buzz(true);
                    this.notification.add(result.message, { type: "success" });
                },
            };
            if (!code) {
                // opened from the department's own list, not asked by a scan
                props.onUndo = async (id) => {
                    const result = await this.orm.call("lab.station", "undo_trial", [
                        id, wc, this.state.person,
                    ]);
                    this.state.data = result.board;
                    this.notification.add(result.message, { type: "info" });
                };
            }
            this.dialog.add(TrialDecideDialog, props, {
                // Not async: the dialog service waits for what this returns before
                // it takes the panel away, and the panel must not stand there
                // "saving" while the scan after it is answered.
                onClose: () => {
                    if (!(decided && goesOnHere && code)) {
                        resolve(decided);
                        return;
                    }
                    setTimeout(async () => {
                        try {
                            await this.submitCode(code, keepGoing);
                        } catch (error) {
                            // the word is recorded; only the scan after it was refused
                            this.notification.add(error.data?.message || error.message, {
                                type: "warning",
                            });
                        }
                        resolve(decided);
                    }, 0);
                },
            });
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
            const asked = this.askTrialWord(result.card, result.code || code, keepGoing);
            if (keepGoing) {
                // "Scan many": the camera waits for the answer, not on top of it
                await asked;
            }
            return true;
        }
        return super.onScanResult(...arguments);
    },
});
