/** @odoo-module **/

import { Component, onMounted, onWillUnmount, proxy, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { session } from "@web/session";
import { locate, positionReason } from "@lab_fieldwork/js/position";

// What an executive most often has to say about a call that found no work; a tap
// each instead of typing at the door. Optional - nothing has to be picked.
const NOTES = [
    _t("Met the doctor"),
    _t("Met the staff"),
    _t("Doctor will call"),
    _t("Call again next week"),
];
// And why the phone is far from the clinic's pin, when it is.
const REASONS = [
    _t("Met the doctor outside"),
    _t("At the doctor's other clinic"),
    _t("The clinic's pin is wrong"),
];

/**
 * "No requirement today": a call at a clinic that found no work, marked from its
 * card without opening a visit. (client, 2026-12-20)
 *
 * The sheet starts finding the phone's position the moment it opens, so by the
 * time the executive has read it the fix is there. It shows what will be recorded
 * (Routine Round -> No Requirement Today), takes an optional note, and says before
 * the tap that no case can be taken for the clinic today afterwards. Far from the
 * clinic, the server records nothing and the sheet asks why, in place.
 */
export class NoRequirementSheet extends Component {
    static template = "lab_fieldwork.NoRequirementSheet";
    props = useProps({
        clinic: t.object(),
        onClose: t.function(),
        onDone: t.function(),
    });

    setup() {
        this.orm = useService("orm");
        this.notes = NOTES;
        this.reasons = REASONS;
        this.state = proxy({
            exempt: Boolean(session.fw_location_exception),
            locating: false,
            coords: null,
            error: null,
            picked: [],
            text: "",
            far: null,          // metres, once the server said so
            reason: "",
            saving: false,
        });
        this._alive = true;
        onMounted(() => {
            if (!this.state.exempt) {
                this.findMe();
            }
            this._onKey = (ev) => {
                if (ev.key === "Escape") {
                    this.close();
                }
            };
            document.addEventListener("keydown", this._onKey);
        });
        onWillUnmount(() => {
            this._alive = false;
            document.removeEventListener("keydown", this._onKey);
        });
    }

    async findMe() {
        this.state.locating = true;
        this.state.error = null;
        const found = await locate({ purpose: "visit" });
        if (!this._alive) {
            return;
        }
        this.state.locating = false;
        this.state.coords = found.coords || null;
        this.state.error = found.coords ? null : (found.error || "timeout");
    }

    get placeLine() {
        if (this.state.exempt) {
            return { icon: "fa-check-circle", tone: "ok", text: _t("Your phone does not need to give a location.") };
        }
        if (this.state.locating) {
            return { icon: "fa-circle-o-notch fa-spin", tone: "wait", text: _t("Finding where you are…") };
        }
        if (this.state.coords) {
            const accuracy = Math.round(this.state.coords.accuracy || 0);
            return {
                icon: "fa-map-marker", tone: "ok",
                text: accuracy ? _t("Location found · within %s m", accuracy) : _t("Location found"),
            };
        }
        const [title, text] = positionReason(this.state.error);
        return { icon: "fa-exclamation-triangle", tone: "bad", text: `${title}. ${text}`, retry: true };
    }

    get ready() {
        return !this.state.saving && (this.state.exempt || Boolean(this.state.coords))
            && (this.state.far === null || this.state.reason.trim().length > 0);
    }

    isPicked(note) {
        return this.state.picked.includes(note);
    }

    toggleNote(note) {
        const at = this.state.picked.indexOf(note);
        if (at >= 0) {
            this.state.picked.splice(at, 1);
        } else {
            this.state.picked.push(note);
        }
    }

    onText(ev) {
        this.state.text = ev.target.value;
    }

    onReason(ev) {
        this.state.reason = ev.target.value;
    }

    pickReason(reason) {
        this.state.reason = this.state.reason === reason ? "" : reason;
    }

    get note() {
        return [...this.state.picked, this.state.text.trim()].filter(Boolean).join(". ");
    }

    farWords() {
        const metres = this.state.far || 0;
        return metres >= 1000
            ? _t("%s km from this clinic", (metres / 1000).toFixed(1))
            : _t("%s m from this clinic", metres);
    }

    async confirm() {
        if (!this.ready) {
            return;
        }
        this.state.saving = true;
        try {
            const coords = this.state.coords;
            const answer = await this.orm.call("lab.my.day", "mark_no_requirement", [this.props.clinic.id], {
                latitude: coords ? coords.latitude : false,
                longitude: coords ? coords.longitude : false,
                note: this.note,
                reason: this.state.far !== null ? this.state.reason.trim() : "",
            });
            if (!this._alive) {
                return;
            }
            if (answer.status === "far") {
                this.state.far = answer.metres;
                return;
            }
            await this.props.onDone(answer);
        } finally {
            if (this._alive) {
                this.state.saving = false;
            }
        }
    }

    close() {
        if (!this.state.saving) {
            this.props.onClose();
        }
    }
}
