/** @odoo-module **/

import { Component, onWillUnmount, proxy, signal, t, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

const SIZE = "lab_finished_works_read_size";
const SIZES = [0.85, 1, 1.15, 1.3, 1.5, 1.75];
const ICONS = { total: "fa-bar-chart", department: "fa-sitemap", employee: "fa-user" };

/**
 * The finished works report, read on the screen.
 *
 * The server draws the report the PDF would print as a page of its own; here it
 * stands in a frame that runs no script, with what paper cannot do around it:
 * the parts down the side to jump to, a word looked for among the works, the
 * letters larger or smaller. The same report as a file is one tap away.
 * (client, 2027-01-01: "get these reports to view without downloading to PDF or
 * Excel")
 */
export class FinishedReportViewer extends Component {
    static template = "lab_workcenter_scan.FinishedReportViewer";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        report: t.object(),     // name, title, whose, period, html, parts, works
        download: t.function(), // (format) => Promise: this report as a file
    });

    setup() {
        this.ui = useService("ui");
        this.frame = signal.ref();
        this.rail = signal.ref();
        this.state = proxy({
            size: this.rememberedSize(),
            here: this.props.report.parts[0]?.id || "",
            term: "",
            hits: 0,
            at: 0,
            making: "",
        });
        this.doc = null;
        this.rows = null;
        this.found = [];
        this.onScroll = () => {
            if (!this.frameTick) {
                this.frameTick = browser.requestAnimationFrame(() => {
                    this.frameTick = 0;
                    this.whereAmI();
                });
            }
        };
        onWillUnmount(() => {
            this.doc?.removeEventListener("scroll", this.onScroll);
            browser.cancelAnimationFrame(this.frameTick);
            this.doc = null;
        });
    }

    get parts() {
        return this.props.report.parts;
    }

    icon(part) {
        return ICONS[part.level] || "fa-file-text-o";
    }

    // ---------------------------------------------------------------- the page
    /** The report is in: its own document is what is scrolled and looked through. */
    onLoad() {
        const frame = this.frame();
        this.doc = frame && frame.contentDocument;
        if (!this.doc) {
            return;
        }
        this.applySize();
        this.doc.addEventListener("scroll", this.onScroll, { passive: true });
    }

    // ---------------------------------------------------------------- the size
    rememberedSize() {
        let kept;
        try {
            kept = Number(browser.localStorage.getItem(SIZE));
        } catch {
            kept = 0;
        }
        // a phone's page is already drawn for a phone
        return SIZES.includes(kept) ? kept : this.ui.isSmall ? 1 : 1.15;
    }

    applySize() {
        if (this.doc) {
            this.doc.documentElement.style.zoom = String(this.state.size);
        }
    }

    canSize(step) {
        return Boolean(SIZES[SIZES.indexOf(this.state.size) + step]);
    }

    resize(step) {
        const size = SIZES[SIZES.indexOf(this.state.size) + step];
        if (!size) {
            return;
        }
        this.state.size = size;
        this.applySize();
        try {
            browser.localStorage.setItem(SIZE, String(size));
        } catch {
            // a browser that keeps nothing opens at the usual size
        }
    }

    // --------------------------------------------------------------- the parts
    go(id) {
        const part = this.doc && this.doc.getElementById(id);
        if (part) {
            part.scrollIntoView({ block: "start" });
            this.state.here = id;
        }
    }

    /** The part being read is the last one whose top has gone by. */
    whereAmI() {
        if (!this.doc || this.parts.length < 2) {
            return;
        }
        let here = this.parts[0].id;
        for (const { id } of this.parts) {
            const part = this.doc.getElementById(id);
            if (part && part.getBoundingClientRect().top > 80) {
                break;
            }
            here = id;
        }
        if (here !== this.state.here) {
            this.state.here = here;
            browser.requestAnimationFrame(() => {
                const rail = this.rail();
                const on = rail && rail.querySelector(".o_fpv_here");
                if (on) {
                    on.scrollIntoView({ block: "nearest" });
                }
            });
        }
    }

    // ---------------------------------------------------------------- the find
    /** The works, with what each says: read once, when something is first looked for. */
    get works() {
        if (!this.rows && this.doc) {
            this.rows = [...this.doc.querySelectorAll(
                ".o_fwp_works tbody tr:not(.o_fwp_day):not(.o_fwp_tot)"
            )].map((el) => ({ el, text: el.textContent.toLowerCase() }));
        }
        return this.rows || [];
    }

    find(term) {
        this.state.term = term;
        for (const row of this.found) {
            row.classList.remove("o_fws_hit", "o_fws_now");
        }
        const words = term.trim().toLowerCase();
        this.found = words.length < 2 ? [] : this.works.filter((row) => row.text.includes(words)).map((row) => row.el);
        for (const row of this.found) {
            row.classList.add("o_fws_hit");
        }
        this.state.hits = this.found.length;
        this.state.at = 0;
        this.show(0);
    }

    show(at) {
        const count = this.found.length;
        if (!count) {
            return;
        }
        this.found[this.state.at]?.classList.remove("o_fws_now");
        this.state.at = ((at % count) + count) % count;
        const row = this.found[this.state.at];
        row.classList.add("o_fws_now");
        row.scrollIntoView({ block: "center" });
    }

    onFindKey(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.show(this.state.at + (ev.shiftKey ? -1 : 1));
        } else if (ev.key === "Escape" && this.state.term) {
            // the first Escape empties the box; the next one is the window's
            ev.preventDefault();
            ev.stopPropagation();
            this.find("");
        }
    }

    // ---------------------------------------------------------------- the file
    async save(format) {
        if (this.state.making) {
            return;
        }
        this.state.making = format;
        try {
            await this.props.download(format);
        } finally {
            this.state.making = "";
        }
    }
}
