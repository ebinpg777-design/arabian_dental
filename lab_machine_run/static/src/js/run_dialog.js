/** @odoo-module **/

import { Component, proxy, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";

/**
 * A MACHINE, on a bench that works in runs (client, 2026-12-16: "Sintering and
 * Printing ... print multiple works together").
 *
 * Free: the jobs waiting at the bench as tiles - tap them, or scan their cards
 * in - who runs it, for how long, and one button that takes them all on.
 * Running: the same tiles; tap the ones that FAILED, and one button hands every
 * other job on to its next bench.
 */

function errorText(error) {
    return error?.data?.message || error?.message || _t("That could not be saved.");
}

/* What a machine's tile says and how it looks - on the board's button and in
   the machines dialog alike. `now`: the server's clock when the board was read. */
export function runSpan(minutes) {
    const h = Math.floor(minutes / 60);
    const m = minutes % 60;
    return h ? (m ? `${h}h ${m}m` : `${h}h`) : `${m}m`;
}

export function machineDue(tile, now) {
    const run = tile.run;
    return !!(run && run.end_epoch && run.end_epoch <= (now || 0));
}

export function machineLine(tile, now) {
    if (tile.busy === "plate") {
        return tile.status;
    }
    const run = tile.run;
    if (!run) {
        return _t("Free — tap to load");
    }
    const jobs = _t("%s job(s)", run.jobs);
    // a run of the bench that shares the machine says whose it is
    const whose = run.here ? "" : ` · ${run.bench}`;
    if (!run.end_epoch) {
        return `${jobs} · ${_t("since %s", run.started)}${whose}`;
    }
    const left = Math.round((run.end_epoch - (now || 0)) / 60);
    return left >= 0
        ? `${jobs} · ${_t("off %(at)s (%(left)s)", { at: run.off_at, left: runSpan(left) })}${whose}`
        : `${jobs} · ${_t("ready since %s", run.off_at)}${whose}`;
}

export function machinePct(tile, now) {
    const run = tile.run;
    if (!run || !run.end_epoch) {
        return 0;
    }
    const total = Math.max(1, run.end_epoch - run.started_epoch);
    return Math.max(0, Math.min(100, Math.round((((now || 0) - run.started_epoch) / total) * 100)));
}

export function machineClass(tile, now) {
    const run = tile.run;
    return {
        o_mr_tile_free: !tile.busy,
        o_mr_tile_run: tile.busy === "run",
        o_mr_tile_plate: tile.busy === "plate",
        o_mr_tile_due: machineDue(tile, now),
        o_mr_tile_other: !!run && !run.can,
    };
}

/**
 * The bench's machines, behind the board's Machines button (client, 2026-12-16:
 * "Make Machines also a button near to the button Trials" - as a strip they
 * pushed the board a screen down on a phone). A tile opens the machine.
 */
export class MachinesDialog extends Component {
    static template = "lab_machine_run.MachinesDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        tiles: t.array(),
        now: t.number().optional(),
        bench: t.string(),
        canAdd: t.boolean(),
        addLabel: t.string().optional(),
        onOpen: t.function(),      // (key) => void
        onAdd: t.function(),       // () => void
    });

    line(tile) {
        return machineLine(tile, this.props.now);
    }

    pct(tile) {
        return machinePct(tile, this.props.now);
    }

    cls(tile) {
        return machineClass(tile, this.props.now);
    }

    /** What needs a hand first: ready to take off, then running, then free. */
    get tiles() {
        const rank = (tile) => (machineDue(tile, this.props.now) ? 0 : tile.busy === "run" ? 1 : tile.busy ? 3 : 2);
        return [...this.props.tiles].sort((a, b) => rank(a) - rank(b));
    }

    open(tile) {
        this.props.close();
        this.props.onOpen(tile.key);
    }

    add() {
        this.props.close();
        this.props.onAdd();
    }
}

export class RunDialog extends Component {
    static template = "lab_machine_run.RunDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        data: t.object(),                 // lab.station.run_open
        team: t.array().optional(),       // who the board is scanning for
        nowEpoch: t.number().optional(),
        scanCode: t.function().optional(),   // async () => code
        findJob: t.function(),            // async (code) => job
        onStart: t.function(),            // async (payload) => void
        onFinish: t.function(),           // async (runId, failed) => void
        onCancelRun: t.function(),        // async (runId) => void
    });

    setup() {
        const d = this.props.data;
        const team = (this.props.team || []).filter((id) => d.people.some((p) => p.id === id));
        this.state = proxy({
            jobs: [...d.candidates],
            picked: [],
            query: "",
            users: team.length ? team : [d.me],
            minutes: d.machine.minutes || 0,
            note: "",
            failed: [],
            reason: "",
            reasonText: "",
            busy: "",
            error: "",
            flash: "",
        });
        this.durations = [
            { m: 30, label: _t("30 min") }, { m: 60, label: _t("1 h") }, { m: 120, label: _t("2 h") },
            { m: 240, label: _t("4 h") }, { m: 480, label: _t("8 h") }, { m: 600, label: _t("10 h") },
        ];
    }

    get machine() {
        return this.props.data.machine;
    }

    get run() {
        return this.machine.run;
    }

    get mode() {
        if (this.run) {
            return "running";
        }
        return this.machine.busy ? "blocked" : "load";
    }

    get title() {
        const m = this.machine;
        return `${m.code} · ${m.name}`;
    }

    // ------------------------------------------------------------ loading
    get shown() {
        const q = this.state.query.trim().toLowerCase();
        if (!q) {
            return this.state.jobs;
        }
        return this.state.jobs.filter((j) =>
            [j.production, j.order, j.patient, j.clinic, j.product_name, j.colour]
                .some((v) => (v || "").toLowerCase().includes(q)));
    }

    isPicked(job) {
        return this.state.picked.includes(job.id);
    }

    toggle(job) {
        if (this.state.busy) {
            return;
        }
        const at = this.state.picked.indexOf(job.id);
        if (at >= 0) {
            this.state.picked.splice(at, 1);
        } else {
            this.state.picked.push(job.id);
        }
    }

    pickAll() {
        const ids = this.shown.map((j) => j.id);
        this.state.picked = [...new Set([...this.state.picked, ...ids])];
    }

    pickNone() {
        this.state.picked = [];
    }

    get pickedUnits() {
        return this.state.jobs.filter((j) => this.state.picked.includes(j.id))
            .reduce((sum, j) => sum + (j.qty || 0), 0);
    }

    get capacityPct() {
        const cap = this.machine.capacity;
        return cap ? Math.min(100, Math.round((this.pickedUnits / cap) * 100)) : 0;
    }

    get overCapacity() {
        return this.machine.capacity > 0 && this.pickedUnits > this.machine.capacity;
    }

    /** A card scanned or a number typed: tick it - fetched if it was not listed. */
    async addCode(code) {
        code = (code || "").trim();
        if (!code) {
            return;
        }
        const lower = code.toLowerCase();
        let job = this.state.jobs.find((j) =>
            (j.production || "").toLowerCase() === lower || (j.order || "").toLowerCase() === lower);
        try {
            if (!job) {
                job = await this.props.findJob(code);
                const known = this.state.jobs.find((j) => j.id === job.id);
                if (known) {
                    job = known;
                } else {
                    this.state.jobs.unshift(job);
                }
            }
            if (!this.state.picked.includes(job.id)) {
                this.state.picked.push(job.id);
            }
            this.state.error = "";
            this.state.flash = _t("%s added", job.production);
            this.state.query = "";
        } catch (error) {
            this.state.flash = "";
            this.state.error = errorText(error);
        }
    }

    onQueryKey(ev) {
        if (ev.key !== "Enter") {
            return;
        }
        ev.preventDefault();
        const shown = this.shown;
        if (shown.length === 1) {
            if (!this.isPicked(shown[0])) {
                this.toggle(shown[0]);
            }
            this.state.flash = _t("%s added", shown[0].production);
            this.state.query = "";
        } else {
            this.addCode(this.state.query);
        }
    }

    /** Card after card, until the camera is closed. */
    async scanIn() {
        if (!this.props.scanCode) {
            return;
        }
        for (;;) {
            const code = await this.props.scanCode();
            if (!code) {
                break;
            }
            await this.addCode(code);
        }
    }

    toggleUser(id) {
        if (!this.props.data.can_assign) {
            return;
        }
        const at = this.state.users.indexOf(id);
        if (at >= 0) {
            this.state.users.splice(at, 1);
        } else {
            this.state.users.push(id);
        }
    }

    setMinutes(m) {
        this.state.minutes = this.state.minutes === m ? 0 : m;
    }

    onMinutes(ev) {
        this.state.minutes = Math.max(0, parseInt(ev.target.value, 10) || 0);
    }

    get canStart() {
        return this.state.picked.length > 0 && !this.state.busy;
    }

    async act(what, call) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = what;
        this.state.error = "";
        try {
            await call();
            this.props.close();
        } catch (error) {
            this.state.error = errorText(error);
        } finally {
            this.state.busy = "";
        }
    }

    start() {
        if (this.canStart) {
            this.act("start", () => this.props.onStart({
                machine_key: this.machine.key,
                workorder_ids: [...this.state.picked],
                user_ids: [...this.state.users],
                minutes: this.state.minutes,
                note: this.state.note.trim() || false,
            }));
        }
    }

    // ------------------------------------------------------------ running
    get lines() {
        return this.props.data.lines;
    }

    get pending() {
        return this.lines.filter((j) => j.result === "pending");
    }

    isFailed(job) {
        return this.state.failed.includes(job.id);
    }

    toggleFailed(job) {
        if (this.state.busy || job.result !== "pending" || !this.run.can) {
            return;
        }
        const at = this.state.failed.indexOf(job.id);
        if (at >= 0) {
            this.state.failed.splice(at, 1);
        } else {
            this.state.failed.push(job.id);
        }
    }

    get goodCount() {
        return this.pending.length - this.state.failed.length;
    }

    get nextStation() {
        const names = [...new Set(this.pending.filter((j) => !this.isFailed(j))
            .map((j) => j.next_station || _t("finish")))];
        return names.length === 1 ? names[0] : _t("their next benches");
    }

    get clock() {
        const run = this.run;
        if (!run || !run.end_epoch) {
            return { pct: 0, text: run && run.started ? _t("Started %s", run.started) : "", over: false };
        }
        const now = this.props.nowEpoch || Math.floor(Date.now() / 1000);
        const total = Math.max(1, run.end_epoch - run.started_epoch);
        const left = Math.round((run.end_epoch - now) / 60);
        return {
            pct: Math.max(0, Math.min(100, Math.round(((now - run.started_epoch) / total) * 100))),
            over: left < 0,
            text: left >= 0
                ? _t("Started %(at)s · off at %(off)s · %(left)s left",
                     { at: run.started, off: run.off_at, left: this.span(left) })
                : _t("Started %(at)s · was due off at %(off)s · %(late)s over",
                     { at: run.started, off: run.off_at, late: this.span(-left) }),
        };
    }

    span(minutes) {
        const h = Math.floor(minutes / 60);
        const m = minutes % 60;
        return h ? (m ? `${h} h ${m} min` : `${h} h`) : `${m} min`;
    }

    finish() {
        const why = [this.state.reason, this.state.reasonText.trim()].filter(Boolean).join(" - ");
        const failed = {};
        for (const id of this.state.failed) {
            failed[id] = why;
        }
        this.act("finish", () => this.props.onFinish(this.run.id, failed));
    }

    cancelRun() {
        this.act("cancel", () => this.props.onCancelRun(this.run.id));
    }
}

/** A machine added from the board: its name is enough to start using it. */
export class MachineAddDialog extends Component {
    static template = "lab_machine_run.MachineAddDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(), bench: t.string(), onAdd: t.function(),
        kind: t.string().optional(),     // what this bench's machines are
    });

    setup() {
        this.state = proxy({
            name: "", kind: this.props.kind || "other", capacity: 0, minutes: 0, busy: false, error: "",
        });
        this.kinds = [
            { key: "sinter_zr", label: _t("Zirconia sintering furnace") },
            { key: "sinter_metal", label: _t("Metal sintering furnace") },
            { key: "metal_print", label: _t("Metal printer") },
            { key: "mill", label: _t("Milling machine") },
            { key: "cast", label: _t("Casting machine") },
            { key: "other", label: _t("Other") },
        ];
        this.durations = [
            { m: 60, label: _t("1 h") }, { m: 120, label: _t("2 h") }, { m: 240, label: _t("4 h") },
            { m: 480, label: _t("8 h") }, { m: 600, label: _t("10 h") },
        ];
    }

    onNumber(field, ev) {
        this.state[field] = Math.max(0, parseInt(ev.target.value, 10) || 0);
    }

    async add() {
        if (!this.state.name.trim() || this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            await this.props.onAdd({ ...this.state, name: this.state.name.trim() });
            this.props.close();
        } catch (error) {
            this.state.error = errorText(error);
        } finally {
            this.state.busy = false;
        }
    }
}
