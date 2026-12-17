/** @odoo-module **/

import { Component, onWillStart, proxy, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

/**
 * The Scans desk on the Station Board (client, 2026-12-17), for the people who register
 * scans, where the scan is the order.
 *
 * "To register": what has arrived - by e-mail from a scanner cloud, or typed - and is
 * not an order yet. One tap confirms a complete one and makes its order; an incomplete
 * one says what it lacks and opens to be filled in. "In the lab": the registered scans,
 * each with the bench its job stands at, who has it, and the machine it is printing on.
 */
export class ScanDeskDialog extends Component {
    static template = "lab_scan_station.ScanDeskDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        onTrack: t.function().optional(),     // (orderNumber) => the board's own tracker
        onChanged: t.function().optional(),   // the board refreshes its count
    });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = proxy({ tab: "todo", todo: [], lab: [], busy: true, working: null, formViewId: false, term: "" });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.busy = true;
        try {
            const data = await this.orm.call("lab.station", "scan_desk", []);
            this.state.todo = data.todo;
            this.state.lab = data.lab;
            this.state.formViewId = data.form_view_id;
            if (!data.todo.length && data.lab.length && this.state.tab === "todo" && !this.loadedOnce) {
                this.state.tab = "lab";
            }
            this.loadedOnce = true;
        } finally {
            this.state.busy = false;
        }
        this.props.onChanged?.();
    }

    get labRows() {
        const term = this.state.term.trim().toLowerCase();
        if (!term) {
            return this.state.lab;
        }
        return this.state.lab.filter((r) =>
            [r.name, r.patient, r.clinic, r.where, r.machine].join(" ").toLowerCase().includes(term));
    }

    /** The register's own form, small, over the desk; the desk is read again when it closes. */
    openForm(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: id ? "Scan" : "New scan",
            res_model: "lab.scan",
            res_id: id || false,
            views: [[this.state.formViewId, "form"]],
            target: "new",
        }, { onClose: () => this.load() });
    }

    async confirm(row) {
        if (this.state.working) {
            return;
        }
        this.state.working = row.id;
        try {
            const res = await this.orm.call("lab.station", "scan_desk_confirm", [row.id]);
            this.notification.add(
                res.confirmed ? res.message : `${res.message} The order waits as a quotation.`,
                { type: "success" });
            await this.load();
            this.state.tab = "lab";
        } finally {
            this.state.working = null;
        }
    }

    track(row) {
        this.props.onTrack?.(row.name);
    }

    stateClass(row) {
        return {
            confirmed: "o_ss_st_wait", printing: "o_ss_st_arrived", in_progress: "o_ss_st_run", printed: "o_ss_st_done",
        }[row.state] || "";
    }
}

/** A job's scan, at the bench: where its files are. Read-only; the links carry their own keys. */
export class ScanFilesDialog extends Component {
    static template = "lab_scan_station.ScanFilesDialog";
    static components = { Dialog };
    props = useProps({ close: t.function(), workorderId: t.number() });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ data: null });
        onWillStart(async () => {
            this.state.data = await this.orm.call("lab.station", "scan_files", [this.props.workorderId]);
        });
    }
}
