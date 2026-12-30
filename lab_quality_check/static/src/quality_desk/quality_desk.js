/**
 * Quality Check: scan or find a finished work, see it, mark it Checked.
 *
 * For the person at the checking table, with the work in one hand (client,
 * 2026-12-30). So: one box that is ready the moment the screen opens and after
 * every check, the camera one tap away, the work said in plain words, one big
 * green button, and a way back for the tap made on the wrong work. A work that is
 * not right is sent back with a reason picked from a few large buttons, without
 * leaving the screen. Every refusal is a sentence on the screen, never a dialog.
 */
import { Component, onMounted, onWillStart, proxy, signal, useProps } from "@odoo/owl";
import { BarcodeDialog } from "@web/core/barcode/barcode_dialog";
import { isBarcodeScannerSupported } from "@web/core/barcode/barcode_video_scanner";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const DESK = "lab.quality.desk";
const NO_LIST = { count: 0, rows: [] };
const NO_DAY = { mine: { passed: 0, failed: 0 }, all: { passed: 0, failed: 0 }, rows: [] };

export class LabQualityDesk extends Component {
    static template = "lab_quality_check.QualityDesk";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.inputRef = signal.ref();
        this.state = proxy({
            query: "", busy: false, jobs: [], choices: [], more: 0, message: null,
            waiting: NO_LIST, sentBack: NO_LIST, today: NO_DAY, reasons: [], who: "",
            reject: null, tab: "waiting", canScan: isBarcodeScannerSupported(),
        });
        onWillStart(() => this.boot());
        onMounted(() => this.focusInput());
    }

    // ------------------------------------------------------------ small helpers
    focusInput() {
        setTimeout(() => {
            const el = this.inputRef();
            if (el) {
                el.focus();
                el.select();
            }
        }, 60);
    }

    say(tone, text) {
        this.state.message = text ? { tone, text } : null;
    }

    takeLists(res) {
        if (!res) {
            return;
        }
        // only a real list is taken: the side panel reads `rows` off each of them
        const isList = (list) => list && Array.isArray(list.rows);
        if (isList(res.waiting)) {
            this.state.waiting = res.waiting;
        }
        if (isList(res.sent_back)) {
            this.state.sentBack = res.sent_back;
        }
        if (isList(res.today)) {
            this.state.today = res.today;
        }
    }

    /** The works on the screen still to be marked. */
    get unchecked() {
        return this.state.jobs.filter((job) => job.can_check && job.quality.state !== "passed");
    }

    /** The benches that have something to say: finished, or with a name on them. */
    madeSteps(job) {
        return job.steps.filter((step) => step.done || step.people);
    }

    /** The benches a work can be sent back to: the ones with a person behind them. */
    backSteps(job) {
        return job.steps.filter((step) => step.people);
    }

    /** The benches that never scanned the work out, as a few names and a count. */
    openHint(job) {
        const names = job.open_steps;
        if (names.length <= 4) {
            return names.join(", ");
        }
        return _t("%(names)s and %(count)s more", { names: names.slice(0, 4).join(", "), count: names.length - 4 });
    }

    /** Put fresh cards in place of the ones on the screen, keeping their order. */
    takeCards(cards) {
        if (!cards || !cards.length) {
            return;
        }
        const fresh = new Map(cards.map((card) => [card.id, card]));
        const shown = this.state.jobs.map((job) => fresh.get(job.id) || job);
        const known = new Set(shown.map((job) => job.id));
        this.state.jobs = [...shown, ...cards.filter((card) => !known.has(card.id))];
    }

    // ------------------------------------------------------------ loading
    async boot() {
        try {
            const res = await this.orm.call(DESK, "boot", []);
            this.state.reasons = res.reasons || [];
            this.state.who = res.who || "";
            this.takeLists(res);
        } catch {
            // the lists are a help, not the job: the box still works without them
        }
    }

    async refreshLists() {
        try {
            this.takeLists(await this.orm.call(DESK, "lists", []));
        } catch {
            // as above
        }
    }

    // ------------------------------------------------------------ finding
    onInput(ev) {
        this.state.query = ev.target.value;
    }

    onKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.find();
        }
    }

    async find(code) {
        const query = (code || this.state.query || "").trim();
        if (this.state.busy) {
            return;
        }
        if (!query) {
            this.say("info", _t("Scan the job sheet or the sticker, or type the number first."));
            this.focusInput();
            return;
        }
        this.state.busy = true;
        this.state.reject = null;
        this.say(null);
        try {
            const res = await this.orm.call(DESK, "find", [query]);
            this.state.jobs = res.jobs || [];
            this.state.choices = res.choices || [];
            this.state.more = res.more || 0;
            if (this.state.jobs.length) {
                this.state.query = "";
            } else if (this.state.choices.length) {
                this.say("info", _t("Several works match “%s”. Tap the right one.", query));
            } else {
                this.say("danger", _t("Nothing found for “%s”. Check the number and try again.", query));
            }
            this.focusInput();
        } finally {
            this.state.busy = false;
        }
    }

    /**
     * The camera. The stock dialog, opened by hand: its promise helper never settles
     * when the dialog is closed without a read, which would leave this button dead.
     */
    scanOnce() {
        return new Promise((resolve) => {
            this.dialog.add(
                BarcodeDialog,
                {
                    facingMode: "environment",
                    onResult: (code) => resolve(code),
                    onError: () => resolve(null),
                },
                // the dialog closes BEFORE it hands the code over, so the "nothing
                // read" answer waits a tick or it would win
                { onClose: () => setTimeout(() => resolve(null), 0) }
            );
        });
    }

    async scan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.scanOnce();
        if (code) {
            await this.find(code);
        } else {
            this.focusInput();
        }
    }

    async openJob(id) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.reject = null;
        this.say(null);
        try {
            const res = await this.orm.call(DESK, "open_jobs", [[id]]);
            this.state.jobs = res.jobs || [];
            this.state.choices = [];
            this.state.more = 0;
            this.state.query = "";
            const top = document.querySelector(".o_lab_qc_scroll");
            if (top) {
                top.scrollTo({ top: 0, behavior: "smooth" });
            }
        } finally {
            this.state.busy = false;
        }
    }

    clear() {
        this.state.jobs = [];
        this.state.choices = [];
        this.state.more = 0;
        this.state.query = "";
        this.state.reject = null;
        this.say(null);
        this.focusInput();
    }

    // ------------------------------------------------------------ checking
    async check(ids) {
        if (this.state.busy || !ids.length) {
            return;
        }
        this.state.busy = true;
        this.state.reject = null;
        this.say(null);
        try {
            const res = await this.orm.call(DESK, "check", [ids]);
            this.takeCards(res.jobs);
            this.takeLists(res);
            const problems = (res.problems || []).join(" ");
            if (res.done && res.done.length) {
                const names = res.done.join(", ");
                this.say(problems ? "info" : "success",
                    [_t("%s checked. Scan the next one.", names), problems].filter(Boolean).join(" "));
            } else if (problems) {
                this.say("info", problems);
            }
            this.refreshLists();
            this.focusInput();
        } finally {
            this.state.busy = false;
        }
    }

    checkOne(job) {
        return this.check([job.id]);
    }

    checkAll() {
        return this.check(this.unchecked.map((job) => job.id));
    }

    async undo(jobId) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.say(null);
        try {
            const res = await this.orm.call(DESK, "undo", [jobId]);
            this.takeCards(res.jobs);
            this.takeLists(res);
            if (res.error) {
                this.say("danger", res.error);
            } else {
                this.say("info", _t("The check on %s is taken back.", res.undone));
            }
            this.refreshLists();
            this.focusInput();
        } finally {
            this.state.busy = false;
        }
    }

    // ------------------------------------------------------------ sending back
    startReject(job) {
        this.state.reject = { jobId: job.id, reasonId: null, stepId: null, note: "" };
        this.say(null);
    }

    cancelReject() {
        this.state.reject = null;
        this.focusInput();
    }

    pickReason(id) {
        this.state.reject.reasonId = this.state.reject.reasonId === id ? null : id;
    }

    pickStep(id) {
        this.state.reject.stepId = this.state.reject.stepId === id ? null : id;
    }

    onRejectNote(ev) {
        this.state.reject.note = ev.target.value;
    }

    async sendBack() {
        const reject = this.state.reject;
        if (!reject || this.state.busy) {
            return;
        }
        if (!reject.reasonId && !(reject.note || "").trim()) {
            this.say("danger", _t("Say what is wrong: pick a reason or write a note."));
            return;
        }
        this.state.busy = true;
        this.say(null);
        try {
            const res = await this.orm.call(
                DESK, "reject", [reject.jobId, reject.reasonId, reject.note, reject.stepId]);
            this.takeCards(res.jobs);
            this.takeLists(res);
            if (res.error) {
                this.say("danger", res.error);
                return;
            }
            this.state.reject = null;
            this.say("warning", _t("%s is sent back. Scan the next one.", res.returned));
            this.refreshLists();
            this.focusInput();
        } finally {
            this.state.busy = false;
        }
    }

    // ------------------------------------------------------------ the lists
    setTab(tab) {
        this.state.tab = tab;
    }

    async refresh() {
        this.state.busy = true;
        try {
            await this.refreshLists();
        } finally {
            this.state.busy = false;
        }
    }

    openChecks() {
        this.action.doAction("lab_quality_check.action_quality_checks");
    }

    openFullJob(job) {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: "mrp.production", res_id: job.id,
            views: [[false, "form"]], target: "current",
        });
    }
}

registry.category("actions").add("lab_quality_desk", LabQualityDesk);
