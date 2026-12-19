/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { OptionalStepsDialog } from "@lab_optional_steps/js/optional_steps_dialog";

/**
 * The Station Board asks which optional steps a job needs before it hands the job
 * on (lab.station._ask_optional). However the hand-on started - the card's button,
 * a scan, the "who did it" tiles - the server answers with the question instead
 * of moving the job, and the board shows it here.
 */
patch(LabStation.prototype, {
    async onScanResult(result, code, keepGoing) {
        if (result.action === "needs_optional") {
            this.buzz(true);
            const asked = this.askOptional(result);
            if (keepGoing) {
                // "Scan many": the camera waits for the answer, not on top of it.
                await asked;
            }
            return true;
        }
        return super.onScanResult(...arguments);
    },

    /** Settles true once answered, false when closed with nothing chosen. */
    askOptional(ask) {
        return new Promise((resolve) => {
            let settled = false;
            const settle = (value) => {
                if (!settled) {
                    settled = true;
                    resolve(value);
                }
            };
            this.dialog.add(
                OptionalStepsDialog,
                {
                    ask,
                    onChoose: async (keptIds) => {
                        const answer = await this.orm.call(
                            "lab.station", "choose_optional_and_handover",
                            [ask.job.id, keptIds, this.state.person]);
                        settle(true);
                        if (answer.action === "handed") {
                            this.state.data = answer.board;
                            this.buzz(true);
                            this.notification.add(answer.message, { type: "success" });
                        } else if (answer.action === "needs_person"
                                   || answer.action === "needs_finisher") {
                            this.state.data = answer.board;
                            this.askDoingIt(answer);
                        } else {
                            await this.askOther(answer);
                        }
                    },
                },
                {
                    onClose: () => {
                        if (!settled) {
                            this.notification.add(
                                _t("%s is still on the bench — not handed on.",
                                   this.jobLabel(ask.job)),
                                { type: "info" });
                        }
                        settle(false);
                    },
                }
            );
        });
    },
});
