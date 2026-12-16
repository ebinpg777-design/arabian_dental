/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { MachineAddDialog, RunDialog } from "@lab_machine_run/js/run_dialog";

/**
 * The machines of a bench that works in runs, across the top of its board
 * (client, 2026-12-16). A tile opens the machine: load it and start, or take
 * its run off. Scanning the machine's own label does the same.
 */
patch(LabStation.prototype, {
    get runMachines() {
        return this.state.data?.machines || [];
    },

    get runsOn() {
        return !!this.state.data?.workcenter && (this.state.data.run_mode || "none") !== "none";
    },

    /** What a machine's tile says under its name. */
    machineLine(tile) {
        if (tile.busy === "plate") {
            return tile.status;
        }
        const run = tile.run;
        if (!run) {
            return _t("Free — tap to load");
        }
        const jobs = _t("%s job(s)", run.jobs);
        if (!run.end_epoch) {
            return `${jobs} · ${_t("since %s", run.started)}`;
        }
        const left = Math.round((run.end_epoch - (this.state.data.now_epoch || 0)) / 60);
        return left >= 0
            ? `${jobs} · ${_t("off %(at)s (%(left)s)", { at: run.off_at, left: this.runSpan(left) })}`
            : `${jobs} · ${_t("ready since %s", run.off_at)}`;
    },

    runSpan(minutes) {
        const h = Math.floor(minutes / 60);
        const m = minutes % 60;
        return h ? (m ? `${h}h ${m}m` : `${h}h`) : `${m}m`;
    },

    machinePct(tile) {
        const run = tile.run;
        if (!run || !run.end_epoch) {
            return 0;
        }
        const total = Math.max(1, run.end_epoch - run.started_epoch);
        const done = (this.state.data.now_epoch || 0) - run.started_epoch;
        return Math.max(0, Math.min(100, Math.round((done / total) * 100)));
    },

    machineClass(tile) {
        const run = tile.run;
        const due = run && run.end_epoch && run.end_epoch <= (this.state.data.now_epoch || 0);
        return {
            o_mr_tile_free: !tile.busy,
            o_mr_tile_run: tile.busy === "run",
            o_mr_tile_plate: tile.busy === "plate",
            o_mr_tile_due: !!due,
            o_mr_tile_other: !!run && !run.here,
        };
    },

    async openMachine(key) {
        const wc = this.state.data.workcenter.id;
        const data = await this.orm.call("lab.station", "run_open", [key, wc]);
        const done = (result, type = "success") => {
            this.state.data = result.board;
            this.buzz(true);
            this.notification.add(result.message, { type });
        };
        this.dialog.add(RunDialog, {
            data,
            team: [...this.state.team],
            nowEpoch: this.state.data.now_epoch,
            scanCode: this.canScan ? () => scanBarcode(this.env) : undefined,
            findJob: (code) => this.orm.call("lab.station", "run_find", [code, wc]),
            onStart: async (p) => done(await this.orm.call("lab.station", "run_start", [
                p.machine_key, p.workorder_ids, p.user_ids, p.minutes, p.note, wc, this.state.person,
            ])),
            onFinish: async (runId, failed) => {
                const result = await this.orm.call("lab.station", "run_finish", [
                    runId, failed, wc, this.state.person,
                ]);
                done(result, result.bad ? "warning" : "success");
            },
            onCancelRun: async (runId) => done(await this.orm.call("lab.station", "run_cancel", [
                runId, wc, this.state.person,
            ]), "info"),
        });
    },

    addMachine() {
        const wc = this.state.data.workcenter;
        this.dialog.add(MachineAddDialog, {
            bench: wc.name,
            kind: this.state.data.run_machine_kind,
            onAdd: async (m) => {
                const result = await this.orm.call("lab.station", "machine_add", [
                    wc.id, m.name, m.kind, m.capacity, m.minutes,
                ]);
                this.state.data = result.board;
                this.notification.add(result.message, { type: "success" });
            },
        });
    },

    async onScanResult(result, code, keepGoing) {
        if (result.action === "machine") {
            this.buzz(true);
            if (keepGoing) {
                this.notification.add(_t("%s — close the camera, then open the machine.", result.message),
                                      { type: "info" });
            } else {
                await this.openMachine(result.machine_key);
            }
            return true;
        }
        return super.onScanResult(...arguments);
    },
});
