/** @odoo-module **/

import {
    Component, markup, onMounted, onPatched, onWillStart, onWillUnmount, proxy, signal, usePlugin,
    useProps,
} from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";
import { FinishedPrintDialog } from "./finished_print_dialog";

// How the report was last read on this screen: the figures alone or every work,
// and how several people are arranged.
const REMEMBER = "lab_finished_works_view";
const ARRANGED = ["together", "department", "employee", "both"];
// Typing in the find box reads the report again once the typing stops.
const FIND_WAIT = 450;

/**
 * Finished works: the report, read on the screen.
 *
 * It began as a screen of its own for a phone - a big number, rankings, a list
 * of steps (client, 2026-12-15) - and a report that only came out as a PDF or a
 * sheet (2026-12-31). The two said the same things in two dresses. Now the
 * screen IS the report: whose, which period, the figures, the tables and the
 * works exactly as they would print, for whatever is picked at the top.
 * (client, 2027-01-01: "update the current dashboard view to the printed
 * view's preview")
 *
 * The server draws it (`board_view`) from the templates the PDF uses, with the
 * reader's rights. What stays the screen's own is the way around it: me or
 * everybody, a day, a week or a month, the days to step through, the figures
 * alone or every work, one report or a part for each department or employee -
 * and a tap on a person, a category, a day or a work in the report itself.
 *
 * The list is still there, one tap away, for whoever wants to group; PDF and
 * Excel make a file of what is being read.
 */
export class LabFinishedWorks extends Component {
    static template = "lab_workcenter_scan.FinishedWorks";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.action = usePlugin(ActionPlugin);
        const last = this.remembered();
        this.state = proxy({
            data: null,
            loading: true,
            busy: false,
            // what is being read: a day, a week or a month; whose; which category
            day: null,
            span: "day",
            who: null,
            categ: false,
            // typed to find a patient, an order or a product: the report is then of those
            query: "",
            // how it is laid out
            detail: last.detail ?? true,
            by: ARRANGED.includes(last.by) ? last.by : "together",
            // the part the reader jumped to last
            part: "",
        });
        // the report as the server drew it: kept beside the state, so a render
        // that changes nothing in it leaves it where it is
        this.report = "";
        this.seq = 0;
        this.findTimer = null;
        // The choices stay at the top of a desk while the report goes by under
        // them: the report's own sticky headings need to know how tall they are.
        this.optsRef = signal.ref();
        this.sizer = null;
        // another report has been read: once it is drawn, it is shown from its top
        this.fresh = false;
        onWillStart(() => this.load());
        onPatched(() => {
            if (this.fresh) {
                this.fresh = false;
                this.showFromTop();
            }
        });
        onMounted(() => {
            const opts = this.optsRef();
            if (opts && window.ResizeObserver) {
                // written on the next frame: a style changed inside the observer's
                // own turn can make the browser report a loop
                this.sizer = new ResizeObserver(() => browser.requestAnimationFrame(() => {
                    opts.parentElement?.style.setProperty("--fw-opts-h", `${opts.offsetHeight}px`);
                }));
                this.sizer.observe(opts);
            }
        });
        onWillUnmount(() => {
            browser.clearTimeout(this.findTimer);
            this.sizer?.disconnect();
        });
    }

    remembered() {
        try {
            return JSON.parse(browser.localStorage.getItem(REMEMBER)) || {};
        } catch {
            return {};
        }
    }

    remember() {
        try {
            browser.localStorage.setItem(
                REMEMBER, JSON.stringify({ detail: this.state.detail, by: this.state.by }));
        } catch {
            // a browser that keeps nothing opens on the usual layout next time
        }
    }

    async load() {
        const seq = ++this.seq;
        this.state.busy = true;
        try {
            const data = await this.orm.call("lab.finished.work", "board_view", [], {
                day: this.state.day,
                span: this.state.span,
                who: this.state.who,
                categ_id: this.state.categ,
                query: this.state.query.trim(),
                options: { detail: this.state.detail, by: this.state.by },
            });
            // an answer for a day the reader has already left is not shown
            if (seq !== this.seq) {
                return;
            }
            // drawn by the server's own templates, which escape every name in it
            this.report = markup(data.html);
            delete data.html;
            this.state.data = data;
            this.state.day = data.day;
            this.state.span = data.span;
            this.state.who = data.who;
            this.state.categ = data.categ_id;
            this.state.part = "";
            this.fresh = true;
        } finally {
            if (seq === this.seq) {
                this.state.busy = false;
                this.state.loading = false;
            }
        }
    }

    /**
     * A report read from halfway down the one before it - a name tapped in a
     * table, a day in a month - would open in the middle of its own works. It is
     * brought back to its heading; a reader still at the top is left there.
     */
    showFromTop() {
        const opts = this.optsRef();
        const sheet = opts && opts.parentElement;
        const board = sheet && sheet.parentElement;
        if (board && board.scrollTop > sheet.offsetTop) {
            board.scrollTop = sheet.offsetTop;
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

    // ------------------------------------------------------- how it is laid out
    setDetail(detail) {
        if (detail !== this.state.detail) {
            this.state.detail = detail;
            this.remember();
            this.load();
        }
    }

    /** One report, or a part for each department or employee: as the Print window names them. */
    get arrangements() {
        return [
            { key: "together", icon: "fa-file-text-o", label: _t("All together") },
            { key: "department", icon: "fa-sitemap", label: _t("Department wise") },
            { key: "employee", icon: "fa-user", label: _t("Each employee") },
            { key: "both", icon: "fa-users", label: _t("Department, then employees") },
        ];
    }

    setBy(by) {
        if (by !== this.state.by) {
            this.state.by = by;
            this.remember();
            this.load();
        }
    }

    /** The part picked from the list of them is brought to the top. */
    goPart(id) {
        this.state.part = id;
        const part = id && document.getElementById(id);
        if (part) {
            part.scrollIntoView({ behavior: "smooth", block: "start" });
        }
    }

    partLabel(part) {
        const units = part.units === 1 ? _t("1 unit") : _t("%s units", part.units);
        return `${part.inner ? "\u2003" : ""}${part.label} \u00b7 ${units}`;
    }

    // ---------------------------------------------------------------- finding
    onFind(ev) {
        this.state.query = ev.target.value;
        browser.clearTimeout(this.findTimer);
        this.findTimer = browser.setTimeout(() => this.load(), FIND_WAIT);
    }

    clearFind() {
        browser.clearTimeout(this.findTimer);
        if (this.state.query) {
            this.state.query = "";
            this.load();
        }
    }

    // ------------------------------------------------------------- the strip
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

    // ------------------------------------------------------- inside the report
    /**
     * The report is the server's page, so it has no handlers of its own: a row
     * that can be read further says so in an attribute, and the tap is caught
     * here. A technician is read alone, a category leaves only its works, a day
     * is read by itself, a work opens its last step.
     */
    onReportTap(ev) {
        const row = ev.target.closest("[data-fw-who], [data-fw-categ], [data-fw-day], [data-fw-row]");
        // somebody marking a name to copy it is not asking for anything
        if (!row || String(window.getSelection() || "")) {
            return;
        }
        const { fwWho, fwCateg, fwDay, fwRow } = row.dataset;
        if (fwWho) {
            this.setWho(Number(fwWho));
        } else if (fwCateg) {
            this.pickCateg(Number(fwCateg));
        } else if (fwDay) {
            this.pickDay(fwDay);
        } else if (fwRow) {
            this.openRow(Number(fwRow));
        }
    }

    onReportKey(ev) {
        if (ev.key === "Enter") {
            this.onReportTap(ev);
        }
    }

    openRow(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "lab.finished.work",
            res_id: id,
            views: [[false, "form"]],
        });
    }

    /** The list, for grouping and exporting: the office's way in. */
    openList() {
        this.action.doAction("lab_workcenter_scan.action_finished_work");
    }

    /**
     * What is on the screen, as a file - after asking how, starting from how the
     * screen has it: figures or every work, together or by department or
     * employee. (client, 2026-12-31)
     */
    exportAs(format) {
        const { day, span, who, categ, query, detail, by, data } = this.state;
        this.dialog.add(FinishedPrintDialog, {
            format,
            whose: this.allLabel,
            asked: { day, span, who, me: data.me.id, categ_id: categ, query: query.trim() },
            shown: { detail, by },
        });
    }
}

registry.category("actions").add("lab_finished_works", LabFinishedWorks);
