/** @odoo-module **/

import { Component, onWillStart, proxy, usePlugin, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { downloadFile } from "@web/core/network/download";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

// A card on a phone shows this many rows before "Show all".
const SHORT_CATEGS = 6;
const SHORT_PEOPLE = 8;

const RING_R = 34;
const RING_LEN = 2 * Math.PI * RING_R;

/**
 * Finished works, as a technician reads them: on a phone, once a day.
 *
 * The list this stands in front of answers an office question - who finished
 * how much this month - and on a phone it is sixty folded headings. What a
 * technician wants in the evening is smaller: what did I finish today, is that
 * my target, how does it sit beside my other days, and which jobs were they.
 * So: one big number, a ring for the target, a strip of days to step through,
 * the split by category, and the works themselves. A lead or the office reads
 * the same screen for a bench or for everybody, with the people ranked.
 * (client, 2026-12-15: "the technicians need to see it in mobile. also they
 * need to check daily. Provide advanced widgets and UIs")
 *
 * The list is still there, one tap away, for whoever wants to group and export.
 */
export class LabFinishedWorks extends Component {
    static template = "lab_workcenter_scan.FinishedWorks";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = usePlugin(ActionPlugin);
        this.state = proxy({
            data: null,
            loading: true,
            busy: false,
            // what is being read: a day, a week or a month; whose; which category
            day: null,
            span: "day",
            who: null,
            categ: false,
            // typed over the works on screen: a patient, an order, a product
            query: "",
            // the long cards, opened whole
            allCategs: false,
            allPeople: false,
            // the file being made, "pdf" or "xlsx": one at a time
            exporting: false,
        });
        this.seq = 0;
        onWillStart(() => this.load());
    }

    async load() {
        const seq = ++this.seq;
        this.state.busy = true;
        try {
            const data = await this.orm.call("lab.finished.work", "board", [], {
                day: this.state.day,
                span: this.state.span,
                who: this.state.who,
                categ_id: this.state.categ,
            });
            // an answer for a day the reader has already left is not shown
            if (seq !== this.seq) {
                return;
            }
            this.state.data = data;
            this.state.day = data.day;
            this.state.span = data.span;
            this.state.who = data.who;
            this.state.categ = data.categ_id;
        } finally {
            if (seq === this.seq) {
                this.state.busy = false;
                this.state.loading = false;
            }
        }
    }

    // ------------------------------------------------------------ the period
    get spans() {
        return [
            { key: "day", label: _t("Day") },
            { key: "week", label: _t("Week") },
            { key: "month", label: _t("Month") },
        ];
    }

    setSpan(span) {
        if (span !== this.state.span) {
            this.state.span = span;
            this.state.categ = false;
            this.load();
        }
    }

    /** A server day moved by so many days, as a server day. */
    shift(iso, days) {
        const [y, m, d] = iso.split("-").map(Number);
        const when = new Date(Date.UTC(y, m - 1, d + days));
        return when.toISOString().slice(0, 10);
    }

    /** The period before or after the one on screen. */
    step(way) {
        const data = this.state.data;
        this.state.day = way < 0 ? this.shift(data.start, -1) : this.shift(data.end, 1);
        this.load();
    }

    get atToday() {
        const data = this.state.data;
        return data.start <= data.today && data.today <= data.end;
    }

    goToday() {
        this.state.day = this.state.data.today;
        this.load();
    }

    pickDay(iso) {
        if (!iso || iso > this.state.data.today) {
            return;
        }
        this.state.day = iso;
        this.state.span = "day";
        this.load();
    }

    // ------------------------------------------------------------------ whose
    /** What "everybody I may see" is called for this reader. */
    get allLabel() {
        return this.state.data.bound ? _t("My bench") : _t("Everyone");
    }

    setWho(who) {
        if (who !== this.state.who) {
            this.state.who = who;
            this.state.categ = false;
            this.load();
        }
    }

    pickCateg(id) {
        this.state.categ = this.state.categ === id ? false : id;
        this.load();
    }

    // -------------------------------------------------------------- the figures
    /**
     * The period it is held up against, as one line: "3 more than yesterday
     * by this time". The server picks what that is and names it.
     */
    get delta() {
        const data = this.state.data;
        const diff = data.kpi.units - data.kpi.before.units;
        const than = data.kpi.before.label;
        if (!data.kpi.units && !data.kpi.before.units) {
            return null;
        }
        if (!diff) {
            return { way: "same", text: _t("the same as %s", than) };
        }
        return {
            way: diff > 0 ? "up" : "down",
            text: diff > 0
                ? _t("%(n)s more than %(than)s", { n: diff, than })
                : _t("%(n)s fewer than %(than)s", { n: -diff, than }),
        };
    }

    get ring() {
        const target = this.state.data.day_target;
        if (!target) {
            return null;
        }
        return {
            r: RING_R,
            len: RING_LEN,
            gap: RING_LEN * (1 - target.pct / 100),
        };
    }

    /** The tallest day on the strip: what a full bar stands for. */
    get stripTop() {
        return Math.max(1, ...this.state.data.strip.map((d) => d.units));
    }

    barHeight(day) {
        if (!day.units) {
            return 0;
        }
        return Math.max(6, Math.round((day.units * 100) / this.stripTop));
    }

    /**
     * A month of bars has no room for thirty numbers under them: the first,
     * every fifth and today are written, and the ones touching today are not.
     */
    quietDay(day) {
        const strip = this.state.data.strip;
        if (strip.length <= 16 || day.today) {
            return false;
        }
        const today = strip.find((d) => d.today);
        if (today && Math.abs(today.dom - day.dom) <= 1) {
            return true;
        }
        return !(day.dom === 1 || day.dom % 5 === 0);
    }

    get stripTitle() {
        const data = this.state.data;
        if (data.span === "day") {
            return _t("Last %s days", data.strip.length);
        }
        return data.span === "week" ? _t("This week, day by day") : _t("This month, day by day");
    }

    share(row) {
        const total = this.state.data.kpi.units || 1;
        return Math.max(2, Math.round((row.units * 100) / total));
    }

    /** What a row's works were counted from, for who wonders: said on hover. */
    stepsTitle(row) {
        if (!row.steps || row.steps <= row.works) {
            return "";
        }
        return _t("%(works)s works in %(steps)s steps", { works: row.works, steps: row.steps });
    }

    /** Against the busiest person, so the first bar is full. */
    peopleShare(row) {
        const top = Math.max(1, ...this.state.data.people.map((p) => p.units));
        return Math.max(2, Math.round((row.units * 100) / top));
    }

    /** The first few categories - and always the one being filtered by. */
    get categories() {
        const all = this.state.data.categories;
        if (this.state.allCategs || all.length <= SHORT_CATEGS) {
            return all;
        }
        const picked = this.state.data.categ_id;
        return all.filter((c, i) => i < SHORT_CATEGS || c.id === picked);
    }

    toggleCategs() {
        this.state.allCategs = !this.state.allCategs;
    }

    /** The first few people by units - and always the reader, with their place. */
    get people() {
        const all = this.state.data.people.map((p, i) => ({ ...p, rank: i + 1 }));
        if (this.state.allPeople || all.length <= SHORT_PEOPLE) {
            return all;
        }
        const me = this.state.data.me.id;
        return all.filter((p, i) => i < SHORT_PEOPLE || p.id === me);
    }

    togglePeople() {
        this.state.allPeople = !this.state.allPeople;
    }

    hueOf(id) {
        return ((Number(id) || 0) * 47) % 360;
    }

    initials(name) {
        return (name || "")
            .split(/\s+/)
            .filter(Boolean)
            .slice(0, 2)
            .map((w) => w[0].toUpperCase())
            .join("");
    }

    // ---------------------------------------------------------------- the works
    get rows() {
        const rows = this.state.data.rows;
        const text = this.state.query.trim().toLowerCase();
        if (!text) {
            return rows;
        }
        return rows.filter((r) =>
            [r.patient, r.order, r.job, r.product, r.clinic, r.technician, r.bench]
                .some((v) => (v || "").toLowerCase().includes(text))
        );
    }

    /**
     * The steps under the day they were finished on, newest day first. A day's
     * figures count a job once, the way the numbers above do: three steps of
     * one crown are one work and its units once.
     */
    get groups() {
        const groups = [];
        let last = null;
        for (const row of this.rows) {
            if (!last || last.day !== row.day) {
                last = { day: row.day, label: row.day_label, rows: [], units: 0, works: 0, jobs: new Set() };
                groups.push(last);
            }
            last.rows.push(row);
            if (!last.jobs.has(row.job_id)) {
                last.jobs.add(row.job_id);
                last.works += 1;
                last.units += row.units;
            }
        }
        return groups;
    }

    get showsPeople() {
        return this.state.data.who === "all";
    }

    roleLabel(role) {
        return { together: _t("Worked with"), finisher: _t("Finished it") }[role] || "";
    }

    openRow(row) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "lab.finished.work",
            res_id: row.id,
            views: [[false, "form"]],
        });
    }

    /** The list, for grouping and exporting: the office's way in. */
    openList() {
        this.action.doAction("lab_workcenter_scan.action_finished_work");
    }

    /**
     * What is on the screen, as a file: the same person, period and category,
     * and the words typed over the list. The server reads it again with the
     * reader's own rights and sends the file back whole; a failure is said by
     * the usual error window, and the buttons come back either way.
     * (client, 2026-12-31: "needs to export report to PDF and excel")
     */
    async exportAs(format) {
        if (this.state.exporting) {
            return;
        }
        this.state.exporting = format;
        try {
            const file = await this.orm.call("lab.finished.work", "board_export", [format], {
                day: this.state.day,
                span: this.state.span,
                who: this.state.who,
                categ_id: this.state.categ,
                query: this.state.query,
            });
            const bytes = Uint8Array.from(atob(file.data), (c) => c.charCodeAt(0));
            downloadFile(new Blob([bytes], { type: file.mimetype }), file.name, file.mimetype);
        } finally {
            this.state.exporting = false;
        }
    }
}

registry.category("actions").add("lab_finished_works", LabFinishedWorks);
