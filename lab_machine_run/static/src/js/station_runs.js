/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { MachineAddDialog, MachinesDialog, RunDialog, machineDue } from "@lab_machine_run/js/run_dialog";

/**
 * The machines of a bench that works in runs, behind a Machines button beside
 * Trials (client, 2026-12-16). A tile opens the machine: load it and start, or
 * take its run off. Scanning the machine's own label does the same.
 */
patch(LabStation.prototype, {
    get runMachines() {
        return this.state.data?.machines || [];
    },

    get runsOn() {
        return !!this.state.data?.workcenter && (this.state.data.run_mode || "none") !== "none";
    },

    /** How the machines stand, for the button: what is running, what is ready. */
    get runCounts() {
        const now = this.state.data?.now_epoch || 0;
        const tiles = this.runMachines;
        return {
            total: tiles.length,
            running: tiles.filter((m) => m.busy === "run").length,
            due: tiles.filter((m) => machineDue(m, now) && m.run.here).length,
            free: tiles.filter((m) => !m.busy).length,
        };
    },

    get runChipText() {
        const c = this.runCounts;
        if (!c.total) {
            return _t("none yet");
        }
        if (c.due) {
            return _t("%s ready to take off", c.due);
        }
        return c.running ? _t("%(run)s running · %(free)s free", { run: c.running, free: c.free })
            : _t("%s free", c.free);
    },

    /** The machines, in one dialog: a tile opens the machine. */
    openMachines() {
        const data = this.state.data;
        this.dialog.add(MachinesDialog, {
            tiles: this.runMachines,
            now: data.now_epoch,
            bench: data.workcenter.name,
            canAdd: data.run_mode === "machine" && !!data.can_assign,
            addLabel: data.run_machine_label || "",
            onOpen: (key) => this.openMachine(key),
            onAdd: () => this.addMachine(),
        });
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
