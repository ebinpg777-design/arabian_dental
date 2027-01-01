/** @odoo-module **/

import { Component, onWillStart, proxy, t, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { downloadFile } from "@web/core/network/download";
import { useService } from "@web/core/utils/hooks";
import { FinishedReportViewer } from "./finished_report_viewer";

const REMEMBER = "lab_finished_works_print";
const FLAGS = ["detail", "cover", "pages", "days", "splits", "steps", "sign"];

// How much of a page things take, measured on printed reports: near enough to
// tell five pages from fifty before the paper is used.
const ROWS_A_PAGE = 25;
const ROWS_FIRST = { plain: 24, figures: 12 };

/**
 * How the finished works are to be printed.
 *
 * Asked before the file is made: the figures alone or every work, in one piece
 * or a page for each department or employee, whose, and of which dates. Beside
 * the choices stands the report they make - its first page and the list of its
 * pages - so nobody has to print sixty sheets to find out what they asked for.
 * It opens on what the screen is showing and on the choices made last time.
 * (client, 2026-12-31: "should be given option needs detailed or not ... print
 * department wise, all employees each employee in a page and more options")
 *
 * What comes out is a PDF, an Excel sheet - or the report itself on the screen,
 * with nothing to download: this window stays under it, so the choices can be
 * changed and the report read again. (client, 2027-01-01: "get these reports to
 * view without downloading to PDF or Excel")
 */
export class FinishedPrintDialog extends Component {
    static template = "lab_workcenter_scan.FinishedPrintDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        format: t.string(),   // 'pdf', 'xlsx', or 'screen' to read it here
        asked: t.object(),    // what the screen shows: day, span, who, categ_id, query
        whose: t.string(),    // what the screen calls everybody the reader may see
    });

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        const last = this.remembered();
        this.state = proxy({
            format: this.props.format,
            detail: last.detail ?? true,
            by: last.by || "together",
            cover: last.cover ?? true,
            pages: last.pages ?? true,
            days: last.days ?? true,
            splits: last.splits ?? true,
            steps: last.steps ?? true,
            sign: last.sign ?? false,
            categ_id: this.props.asked.categ_id,
            query: this.props.asked.query,
            // dates of the reader's own, instead of the screen's
            own: false,
            start: "",
            end: "",
            plan: null,
            // whose: everybody there is, or these - who stay the ones asked for
            // when other dates bring other people
            only: null,
            term: "",
            busy: true,
            making: false,
            error: "",
        });
        this.seq = 0;
        onWillStart(() => this.load(true));
    }

    remembered() {
        try {
            return JSON.parse(browser.localStorage.getItem(REMEMBER)) || {};
        } catch {
            return {};
        }
    }

    get asked() {
        const { day, span } = this.props.asked;
        return { day, span, categ_id: this.state.categ_id, query: this.state.query };
    }

    get dates() {
        return this.state.own ? { start: this.state.start, end: this.state.end } : {};
    }

    /** Everybody the reader may see is read, whoever the screen is on: that
     *  person is ticked, and the others are a tap away. */
    async load(first = false) {
        const seq = ++this.seq;
        this.state.busy = true;
        this.state.error = "";
        try {
            const plan = await this.orm.call("lab.finished.work", "export_plan", [], {
                ...this.asked, who: "all", options: this.dates,
            });
            if (seq !== this.seq) {
                return;
            }
            this.state.plan = plan;
            if (first) {
                this.state.start = plan.start;
                this.state.end = plan.end;
                const { who, me } = this.props.asked;
                const one = who === "all" ? 0 : who === "me" ? me : who;
                this.state.only = one ? [one] : null;
            }
        } catch (error) {
            if (seq === this.seq) {
                this.state.error = error?.data?.message || _t("The works could not be read. Try again.");
            }
        } finally {
            if (seq === this.seq) {
                this.state.busy = false;
            }
        }
    }

    // ---------------------------------------------------------------- choices
    get arrangements() {
        return [
            { key: "together", icon: "fa-file-text-o", label: _t("All together"),
              about: _t("One report") },
            { key: "department", icon: "fa-sitemap", label: _t("Department wise"),
              about: _t("A report for each department") },
            { key: "employee", icon: "fa-user", label: _t("Each employee"),
              about: _t("A report for each person") },
            { key: "both", icon: "fa-users", label: _t("Department, then employees"),
              about: _t("Its totals, then each person in it") },
        ];
    }

    /** The parts to leave in or out: only those that change what was asked for. */
    get parts() {
        const pdf = this.state.format === "pdf";
        const screen = this.state.format === "screen";
        const several = this.by !== "together";
        return [
            pdf && several && ["pages", _t("Each on a new page")],
            pdf && several && ["cover", _t("Totals page first")],
            screen && several && ["pages", _t("Each on a sheet of its own")],
            screen && several && ["cover", _t("Totals first")],
            this.manyDays && ["days", _t("Day by day")],
            ["splits", _t("Categories and work centres")],
            pdf && ["sign", _t("Signature lines")],
            !pdf && this.state.detail && ["steps", _t("Sheet of every step")],
        ].filter(Boolean).map(([key, label]) => ({ key, label }));
    }

    get manyDays() {
        const plan = this.state.plan;
        return Boolean(plan && plan.start !== plan.end);
    }

    /** One person's report has nothing to arrange. */
    get by() {
        return this.chosen.length > 1 ? this.state.by : "together";
    }

    toggle(key) {
        this.state[key] = !this.state[key];
    }

    setOwn(own) {
        if (own !== this.state.own) {
            this.state.own = own;
            this.load();
        }
    }

    setDate(which, ev) {
        this.state[which] = ev.target.value;
        if (this.state.start && this.state.end) {
            this.load();
        }
    }

    dropFilter() {
        this.state.categ_id = false;
        this.state.query = "";
        this.load();
    }

    // ------------------------------------------------------------------ whose
    get chosen() {
        return this.state.plan ? this.state.plan.people.filter((p) => this.isOn(p)) : [];
    }

    /** The departments with the people found in them. */
    get teams() {
        const plan = this.state.plan;
        const term = this.state.term.trim().toLowerCase();
        return plan.departments.map((d) => ({
            ...d,
            members: plan.people
                .filter((p) => p.department_id === d.id &&
                    (!term || `${p.name} ${d.name}`.toLowerCase().includes(term)))
                .sort((a, b) => a.name.localeCompare(b.name)),
        })).filter((d) => d.members.length);
    }

    isOn(person) {
        return !this.state.only || this.state.only.includes(person.id);
    }

    tickState(people) {
        const n = people.filter((p) => this.isOn(p)).length;
        return !n ? "none" : n === people.length ? "all" : "some";
    }

    tickIcon(state) {
        return {
            none: "fa fa-square-o",
            some: "fa fa-minus-square o_fpd_ticked",
            all: "fa fa-check-square o_fpd_ticked",
        }[state];
    }

    tapPeople(people) {
        const all = this.state.plan.people;
        const on = new Set(this.chosen.map((p) => p.id));
        const drop = this.tickState(people) === "all";
        for (const { id } of people) {
            on[drop ? "delete" : "add"](id);
        }
        this.state.only = on.size === all.length ? null : [...on];
    }

    // -------------------------------------------------------------- what comes
    /** The report's parts in the order they are printed, with their pages. */
    get outline() {
        const plan = this.state.plan;
        const chosen = this.chosen;
        const { detail, days, splits, cover, pages } = this.state;
        const sum = (people) => people.reduce((n, p) => n + p.works, 0);
        // a job through several hands is one work: never more than the period had
        const works = (people) => Math.min(sum(people), plan.total.works);
        const figures = splits || (days && this.manyDays);
        const size = (people, listed) => {
            if (!detail || !listed) {
                return people.length > 40 && figures ? 2 : 1;
            }
            // where several people are read every step is a line under its work
            const steps = people.reduce((n, p) => n + p.steps, 0);
            const room = this.by === "both" || this.by === "employee" || people.length === 1
                ? ROWS_A_PAGE : ROWS_A_PAGE / Math.max(1, steps / works(people) / 1.7);
            const rest = works(people) - (figures ? ROWS_FIRST.figures : ROWS_FIRST.plain);
            return 1 + Math.max(0, Math.ceil(rest / room));
        };
        const person = (p) => ({
            key: `p${p.id}`, icon: "fa-user", label: p.name, works: p.works, pages: size([p], true), inner: this.by === "both",
        });
        const byName = [...chosen].sort((a, b) => a.name.localeCompare(b.name));
        const parts = [];
        if (this.by === "together") {
            parts.push({
                key: "all", icon: "fa-file-text-o", works: works(chosen), pages: size(chosen, true),
                label: this.wholeName,
            });
        } else {
            if (cover) {
                parts.push({ key: "all", icon: "fa-bar-chart", label: _t("Totals"),
                             works: works(chosen), pages: size(chosen, false) });
            }
            if (this.by === "employee") {
                parts.push(...byName.map(person));
            } else {
                for (const d of plan.departments) {
                    const own = byName.filter((p) => p.department_id === d.id);
                    if (own.length) {
                        parts.push({ key: `d${d.id}`, icon: "fa-sitemap", label: d.name,
                                     works: works(own), pages: size(own, this.by === "department") });
                        if (this.by === "both") {
                            parts.push(...own.map(person));
                        }
                    }
                }
            }
        }
        const total = parts.reduce((n, p) => n + p.pages, 0);
        return {
            parts,
            // parts one after the other share pages: about two thirds of them
            pages: pages || parts.length === 1 ? total : Math.max(1, Math.round(total * 0.65)),
            listed: detail ? parts.filter((p) => p.key[0] === "p" || this.by === "together" ||
                (this.by === "department" && p.key[0] === "d")).reduce((n, p) => n + p.works, 0) : 0,
        };
    }

    /** What the report is called, as the server will head it. */
    get wholeName() {
        const chosen = this.chosen;
        if (chosen.length === 1) {
            return chosen[0].name;
        }
        if (chosen.length === this.state.plan.people.length) {
            return this.props.whose;
        }
        const homes = new Set(chosen.map((p) => p.department_id));
        return homes.size === 1
            ? this.state.plan.departments.find((d) => homes.has(d.id)).name
            : _t("Chosen technicians");
    }

    get wholeTitle() {
        return this.chosen.length === 1 ? _t("Technician Work Report") : _t("Production Work Report");
    }

    /** A sheet holds any number of works; a page, on paper or here, is for reading. */
    get tooMany() {
        return this.state.format !== "xlsx" && this.state.plan && this.outline.listed > this.state.plan.most;
    }

    get cannot() {
        return this.state.busy || this.state.making || !this.chosen.length || this.tooMany;
    }

    /** What was chosen, as the server reads it. */
    chosenFor(format) {
        const chosen = this.chosen;
        const options = { by: this.by, ...this.dates };
        for (const flag of FLAGS) {
            options[flag] = this.state[flag];
        }
        if (format === "screen") {
            // nobody signs a screen
            options.sign = false;
        }
        if (chosen.length < this.state.plan.people.length) {
            options.people = chosen.map((p) => p.id);
        }
        return { ...this.asked, who: chosen.length === 1 ? chosen[0].id : "all", options };
    }

    /** The file, made on the server from what the reader may read. */
    async download(format, asked) {
        const file = await this.orm.call("lab.finished.work", "board_export", [format], asked);
        const bytes = Uint8Array.from(atob(file.data), (c) => c.charCodeAt(0));
        downloadFile(new Blob([bytes], { type: file.mimetype }), file.name, file.mimetype);
    }

    /** The file - or the report itself, over this window, which stays to be changed. */
    async make() {
        if (this.cannot) {
            return;
        }
        const format = this.state.format;
        const asked = this.chosenFor(format);
        this.state.making = true;
        try {
            if (format === "screen") {
                const report = await this.orm.call("lab.finished.work", "board_report", [], asked);
                // a file asked for from the report is the report being read, not
                // what this window was changed to since
                const files = { pdf: this.chosenFor("pdf"), xlsx: this.chosenFor("xlsx") };
                this.remember();
                this.dialog.add(FinishedReportViewer, {
                    report,
                    download: (kind) => this.download(kind, files[kind]),
                });
            } else {
                await this.download(format, asked);
                this.remember();
                this.props.close();
            }
        } finally {
            this.state.making = false;
        }
    }

    remember() {
        const keep = { by: this.state.by };
        for (const flag of FLAGS) {
            keep[flag] = this.state[flag];
        }
        try {
            browser.localStorage.setItem(REMEMBER, JSON.stringify(keep));
        } catch {
            // a browser that keeps nothing asks again next time
        }
    }
}
