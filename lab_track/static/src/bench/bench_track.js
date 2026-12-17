/** @odoo-module **/

import { Component, onWillStart, onWillUnmount, proxy, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

/**
 * Track Order at the bench (client, 2026-12-17).
 *
 * Phone and tablet first: one column, big rows, nothing to hover. Type or scan the
 * order or job number (or the patient), tap the case, and read who did each step and
 * where it stands now. It only reads: there is no link anywhere in it, so nothing
 * here opens a form, a list or another record - and the server sends only the plain
 * values drawn here (lab.track.bench_track).
 */
export class BenchTrackDialog extends Component {
    static template = "lab_track.BenchTrackDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        term: t.string().optional(),
    });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({
            term: this.props.term || "",
            rows: [],
            searched: false,
            busy: false,
            work: null,        // the case being read
            loading: false,
            openJobs: {},      // job name -> folded or not
        });
        this.timer = null;
        this.token = 0;
        onWillStart(async () => {
            await this.search();
            // the number typed on the board is usually exact: go straight to it
            if (this.state.rows.length === 1) {
                await this.open(this.state.rows[0]);
            }
        });
        onWillUnmount(() => clearTimeout(this.timer));
    }

    onInput(ev) {
        this.state.term = ev.target.value;
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.search(), 300);
    }

    onKey(ev) {
        if (ev.key === "Enter") {
            clearTimeout(this.timer);
            this.search().then(() => this.state.rows.length === 1 && this.open(this.state.rows[0]));
        }
    }

    async search() {
        const term = this.state.term.trim();
        if (term.length < 2) {
            this.state.rows = [];
            this.state.searched = false;
            return;
        }
        const token = ++this.token;
        this.state.busy = true;
        try {
            const rows = await this.orm.call("lab.track", "bench_search", [term]);
            if (token === this.token) {
                this.state.rows = rows;
                this.state.searched = true;
            }
        } finally {
            if (token === this.token) {
                this.state.busy = false;
            }
        }
    }

    async open(row) {
        this.state.loading = true;
        try {
            const work = await this.orm.call("lab.track", "bench_track", [row.key]);
            this.state.work = work.found ? work : null;
            const open = {};
            for (const job of (work.jobs || [])) {
                // the jobs still in the lab open; finished ones fold
                open[job.name] = !["done", "cancel"].includes(job.state);
            }
            if (work.jobs && work.jobs.length === 1) {
                open[work.jobs[0].name] = true;
            }
            this.state.openJobs = open;
        } finally {
            this.state.loading = false;
        }
    }

    async refresh() {
        if (this.state.work) {
            await this.open({ key: this.state.work.order.key });
        }
    }

    back() {
        this.state.work = null;
    }

    toggle(job) {
        this.state.openJobs[job.name] = !this.state.openJobs[job.name];
    }

    stepClass(step) {
        if (step.state === "done") {
            return "o_btk_done";
        }
        if (step.state === "cancel") {
            return "o_btk_cancel";
        }
        return step.current ? (step.state === "progress" ? "o_btk_now o_btk_working" : "o_btk_now") : "o_btk_todo";
    }

    stepIcon(step) {
        if (step.state === "done") {
            return "fa-check";
        }
        if (step.state === "cancel") {
            return "fa-times";
        }
        if (step.current) {
            return step.state === "progress" ? "fa-cog" : "fa-hourglass-half";
        }
        return "fa-circle-o";
    }

    /* Odoo calls a step that waits for an earlier one "Blocked", which reads as a
       fault at the bench: a later step is simply later. */
    stateText(step) {
        if (step.state === "done" || step.state === "progress" || step.state === "cancel" || step.current) {
            return step.state === "cancel" ? "Skipped" : step.state_label;
        }
        return "Later";
    }

        when(step) {
        if (step.state === "done") {
            return step.finished ? `Done ${step.finished}` : "Done";
        }
        if (step.state === "progress") {
            return step.started ? `Started ${step.started}` : "On the bench";
        }
        return step.current ? "Waiting here" : "";
    }
}
