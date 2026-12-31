/** @odoo-module **/

import { Component, onWillStart, proxy, useProps, t } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";

/**
 * A column of the board as a list to tick jobs in.
 *
 * The board shows forty cards, three lines each: right for reading a bench,
 * slow for choosing twenty jobs out of it. Here a job is one line and the whole
 * line is the tick; the list can be searched, narrowed to the late or urgent
 * ones, and put into groups - by appliance, doctor, next step - each ticked in
 * one tap. Ticks stay while the search changes, so jobs can be gathered from
 * several. What is done to them is the board's own: this only chooses.
 * (client, 2026-12-31: "open a pop up which makes easier to select the works")
 */
export class PickJobsDialog extends Component {
    static template = "lab_workcenter_scan.PickJobsDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        column: t.string(),       // 'arr' or 'work'
        station: t.string(),
        picked: t.array(),        // ids already ticked on the board
        look: t.string(),         // the board's "Show only", or ""
        read: t.function(),       // async () => {cards, total, most}
        act: t.function(),        // (what, cards, after(idsLeft)) => void
        looksLike: t.function(),
        flagOf: t.function(),
        units: t.function(),
        teamLine: t.function(),
    });

    setup() {
        this.state = proxy({
            cards: [],
            total: 0,
            most: 80,
            term: "",
            look: this.props.look,
            by: "",
            picked: [...this.props.picked],
            busy: false,
        });
        this.from = null; // the last tick, for Shift
        onWillStart(() => this.load());
    }

    async load() {
        this.state.busy = true;
        try {
            const answer = await this.props.read();
            this.state.cards = answer.cards;
            this.state.total = answer.total;
            this.state.most = answer.most;
            const here = new Set(answer.cards.map((c) => c.id));
            this.state.picked = this.state.picked.filter((id) => here.has(id));
        } finally {
            this.state.busy = false;
        }
    }

    get isArrived() {
        return this.props.column === "arr";
    }

    get title() {
        return this.isArrived
            ? _t("Select arrived jobs — %s", this.props.station)
            : _t("Select jobs on the bench — %s", this.props.station);
    }

    // ------------------------------------------------------------ what is shown
    get looks() {
        const rows = [
            ["late", _t("Late")],
            ["today", _t("Due today")],
            ["urgent", _t("Urgent")],
            ["pending", _t("Pending")],
            ["call", _t("Call doctor")],
            ["amend", _t("Amendment")],
            ["again", _t("Again")],
        ].map(([key, label]) => ({
            key,
            label,
            count: this.state.cards.filter((c) => this.props.looksLike(c, key)).length,
        }));
        rows.push({ key: "picked", label: _t("Selected"), count: this.state.picked.length });
        return rows.filter((row) => row.count || row.key === this.state.look);
    }

    toggleLook(key) {
        this.state.look = this.state.look === key ? "" : key;
    }

    get shown() {
        const look = this.state.look;
        const words = this.state.term.trim().toLowerCase().split(/\s+/).filter(Boolean);
        return this.state.cards.filter((c) => {
            if (look === "picked" ? !this.isOn(c) : look && !this.props.looksLike(c, look)) {
                return false;
            }
            if (!words.length) {
                return true;
            }
            const text = [c.patient, c.production, c.order, c.product_name, c.clinic,
                c.colour, c.bench_user, c.next_station].join(" ").toLowerCase();
            return words.every((word) => text.includes(word));
        });
    }

    get groupings() {
        const rows = [
            ["", _t("No groups")],
            ["product_name", _t("Appliance")],
            ["clinic", _t("Doctor")],
            ["due", _t("Due day")],
            ["bench_user", _t("Technician")],
        ];
        if (!this.isArrived) {
            rows.push(["next_station", _t("Next step")]);
        }
        return rows.map(([key, label]) => ({ key, label }));
    }

    /** The shown jobs under their headings, in the order the list has them. */
    get groups() {
        const by = this.state.by;
        const shown = this.shown;
        if (!by) {
            return [{ key: "all", label: "", cards: shown }];
        }
        const groups = new Map();
        for (const card of shown) {
            const value = card[by] || "";
            if (!groups.has(value)) {
                groups.set(value, []);
            }
            groups.get(value).push(card);
        }
        const rows = [...groups.entries()].map(([value, cards]) => ({
            key: `g_${value}`,
            value,
            label: !value ? _t("Not set")
                : by === "due" ? value.split("-").reverse().join("/") : value,
            cards,
        }));
        // days run forward, everything else largest first; the unnamed come last
        return rows.sort((a, b) =>
            !a.value - !b.value ||
            (by === "due" ? a.value.localeCompare(b.value) : b.cards.length - a.cards.length));
    }

    spec(card) {
        return [card.ul, card.colour, card.qty > 1 ? `×${this.props.units(card.qty)}` : ""]
            .filter(Boolean).join(" · ");
    }

    // ----------------------------------------------------------------- ticking
    isOn(card) {
        return this.state.picked.includes(card.id);
    }

    tickState(cards) {
        const n = cards.filter((c) => this.isOn(c)).length;
        return !n ? "none" : n === cards.length ? "all" : "some";
    }

    tickIcon(state) {
        return {
            none: "fa fa-square-o",
            some: "fa fa-minus-square o_sb_list_tick_on",
            all: "fa fa-check-square o_sb_list_tick_on",
        }[state];
    }

    tap(card, ev) {
        // Shift reads the list as it is drawn, groups and all
        const drawn = this.groups.flatMap((g) => g.cards);
        const a = drawn.findIndex((c) => c.id === this.from);
        const b = drawn.findIndex((c) => c.id === card.id);
        if (ev && ev.shiftKey && a >= 0 && a !== b) {
            this.add(drawn.slice(Math.min(a, b), Math.max(a, b) + 1));
        } else if (this.isOn(card)) {
            this.state.picked = this.state.picked.filter((id) => id !== card.id);
        } else {
            this.add([card]);
        }
        this.from = card.id;
    }

    add(cards) {
        const ids = cards.map((c) => c.id).filter((id) => !this.state.picked.includes(id));
        this.state.picked = [...this.state.picked, ...ids];
    }

    /** All of these, or - all ticked already - none of them. */
    tapAll(cards) {
        if (this.tickState(cards) === "all") {
            const off = new Set(cards.map((c) => c.id));
            this.state.picked = this.state.picked.filter((id) => !off.has(id));
        } else {
            this.add(cards);
        }
    }

    clear() {
        this.state.picked = [];
        this.from = null;
        if (this.state.look === "picked") {
            this.state.look = "";
        }
    }

    /** A number typed or scanned: Enter ticks the one job it leaves. */
    onKey(ev) {
        if (ev.key !== "Enter") {
            return;
        }
        ev.preventDefault();
        const shown = this.shown;
        if (this.state.term.trim() && shown.length === 1) {
            this.add(shown);
            this.state.term = "";
        }
    }

    // ------------------------------------------------------------------- doing
    get pickedCards() {
        return this.state.cards.filter((c) => this.isOn(c));
    }

    get hidden() {
        const shown = new Set(this.shown.map((c) => c.id));
        return this.pickedCards.filter((c) => !shown.has(c.id)).length;
    }

    get tooMany() {
        return this.state.picked.length > this.state.most;
    }

    get cannot() {
        return !this.state.picked.length || this.tooMany || this.state.busy;
    }

    act(what) {
        if (this.cannot) {
            return;
        }
        return this.props.act(what, this.pickedCards, (left) => this.after(left));
    }

    /** They went: show what is left, with the ones that did not go still ticked. */
    async after(left) {
        this.state.picked = [...left];
        this.state.look = "";
        await this.load();
        if (!this.state.cards.length) {
            this.props.close();
        }
    }
}
