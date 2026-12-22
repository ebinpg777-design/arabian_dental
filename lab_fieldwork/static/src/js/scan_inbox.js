/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, proxy, signal, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

/**
 * Orders the lab made for my routes, dealt as a deck to acknowledge.
 * (client, 2026-12-22)
 *
 * A doctor's scan is registered at the lab, straight from the Station Board: the
 * order is real and already being made, and the executive on that doctor's route
 * never saw it. My Day says how many are waiting; this sheet deals them one card
 * at a time - who it is for, what is to be made and on which teeth, what was asked
 * specially, when it is due. Swipe the card right (or tap Acknowledge) and the lab
 * sees who knows; swipe left (or tap Later) and it goes to the back of the deck.
 *
 * One card at a time on purpose: the point of acknowledging is having read it.
 * Nothing here opens a form or shows a price.
 */

export const SCAN_ORDER_EVENT = "lab_fieldwork.scan_order";

// The mouth as the dentist looks at it: the patient's right on the left.
const UPPER = [18, 17, 16, 15, 14, 13, 12, 11, 21, 22, 23, 24, 25, 26, 27, 28];
const LOWER = [48, 47, 46, 45, 44, 43, 42, 41, 31, 32, 33, 34, 35, 36, 37, 38];
// How far a card is dragged before letting go counts, and how long it takes to leave.
const SWIPE_PX = 90;
const FLY_MS = 230;
// "Acknowledge all" asks for a second tap, and forgets the first after this long.
const ARM_MS = 4000;
// The order form writes the jaw as a letter; a card has room for the word.
const JAW_WORDS = { U: _t("Upper"), L: _t("Lower"), UL: _t("Upper + Lower") };

/** "just now", "25 min ago", "3 h ago", "2 days ago" - from the phone's own clock. */
export function agoWords(thenMs, nowMs) {
    if (!thenMs) {
        return "";
    }
    const minutes = Math.max(0, Math.round((nowMs - thenMs) / 60000));
    if (minutes < 1) {
        return _t("just now");
    }
    if (minutes < 60) {
        return _t("%s min ago", minutes);
    }
    const hours = Math.round(minutes / 60);
    if (hours < 24) {
        return _t("%s h ago", hours);
    }
    const days = Math.round(hours / 24);
    return days === 1 ? _t("yesterday") : _t("%s days ago", days);
}

export class ScanInboxSheet extends Component {
    static template = "lab_fieldwork.ScanInboxSheet";
    props = useProps({
        onClose: t.function(),
        // the notice on My Day follows the deck: ({ count, names }) => void
        onCount: t.function(),
        // the clinic's other orders, on the Route Orders screen: (row) => void
        onTrack: t.function(),
    });

    setup() {
        this.orm = useService("orm");
        this.bus = useService("bus_service");
        this.state = proxy({
            loading: true,
            rows: [],            // still to acknowledge; rows[0] is the card on top
            done: [],            // acknowledged today, newest first
            more: false,         // the server holds more than one sitting's worth
            dealt: 0,            // how many this sitting started with (plus arrivals)
            settled: 0,          // acknowledged this sitting
            fly: "",             // "" | "right" | "left": the top card on its way out
            drag: 0,             // px the top card is being dragged sideways
            dragging: false,
            busy: false,
            armed: false,        // "Acknowledge all" tapped once
            showDone: false,
            now: Date.now(),
        });
        this._alive = true;
        this._touch = null;
        this.sheet = signal.ref();
        onWillStart(() => this.load());
        onMounted(() => {
            // The keys belong to the deck from here: Enter left on the notice's own
            // button would only press that button again.
            this.sheet()?.focus({ preventScroll: true });
            // Said once the deck is on the screen, never while it is still being
            // read: telling My Day earlier redraws My Day, which starts this sheet
            // again, which reads again - without end.
            this.tell();
            this._onKey = (ev) => this.onKey(ev);
            document.addEventListener("keydown", this._onKey);
            this._clock = setInterval(() => {
                this.state.now = Date.now();
            }, 30000);
            // an order made while the deck is open joins the back of it
            this._unsubscribe = this.bus.subscribe(SCAN_ORDER_EVENT, () => this.takeArrivals());
        });
        onWillUnmount(() => {
            this._alive = false;
            document.removeEventListener("keydown", this._onKey);
            clearInterval(this._clock);
            clearTimeout(this._armTimer);
            if (this._unsubscribe) {
                this._unsubscribe();
            }
        });
    }

    // ------------------------------------------------------------------ reading
    async load() {
        const inbox = await this.orm.call("lab.order.inbox", "get_inbox", []);
        const s = this.state;
        s.rows = inbox.rows;
        s.done = inbox.done;
        s.more = inbox.more;
        s.dealt = inbox.rows.length;
        s.settled = 0;
        s.loading = false;
    }

    /** Orders made since the deck was dealt: added behind the cards already here. */
    async takeArrivals() {
        const inbox = await this.orm.silent.call("lab.order.inbox", "get_inbox", []);
        if (!this._alive) {
            return;
        }
        const s = this.state;
        const have = new Set([...s.rows.map((row) => row.id), ...s.done.map((row) => row.id)]);
        const fresh = inbox.rows.filter((row) => !have.has(row.id));
        if (fresh.length) {
            s.rows.push(...fresh);
            s.dealt += fresh.length;
            this.tell();
        }
    }

    /** What My Day's notice should now say. */
    tell(summary) {
        this.props.onCount(summary || {
            count: this.state.rows.length,
            names: this.state.rows.slice(0, 3).map((row) => row.name),
        });
    }

    close() {
        this.props.onClose();
    }

    // ------------------------------------------------------------------ the card
    get top() {
        return this.state.rows[0] || null;
    }

    get next() {
        return this.state.rows[1] || null;
    }

    /** One bar a card of this sitting, filled as they are acknowledged. */
    get bars() {
        const total = Math.min(this.state.dealt, 24);
        const filled = Math.min(this.state.settled, total);
        return Array.from({ length: total }, (_unused, index) => index < filled);
    }

    get position() {
        return _t("%(at)s of %(total)s", {
            at: Math.min(this.state.settled + 1, this.state.dealt), total: this.state.dealt });
    }

    ago(row) {
        return agoWords(row.made_ms, this.state.now);
    }

    dueWords(row) {
        if (!row.due) {
            return "";
        }
        const days = row.due_days;
        if (days < 0) {
            return days === -1 ? _t("1 day late") : _t("%s days late", -days);
        }
        if (days === 0) {
            return _t("today");
        }
        return days === 1 ? _t("tomorrow") : _t("in %s days", days);
    }

    dueClass(row) {
        if (row.due_days < 0) {
            return "o_fw_si_due_late";
        }
        return row.due_days <= 1 ? "o_fw_si_due_soon" : "";
    }

    /** "Upper · 11, 21 · x2 · A2" under an item's name. */
    itemBits(item) {
        const bits = [];
        if (item.jaw) {
            bits.push(JAW_WORDS[item.jaw] || item.jaw);
        }
        if (item.teeth.length) {
            bits.push(item.teeth.join(", "));
        }
        if (item.qty && item.qty !== 1) {
            bits.push(`× ${item.qty}`);
        }
        if (item.shade) {
            bits.push(_t("shade %s", item.shade));
        }
        return bits;
    }

    /** The order's teeth on a small mouth: both arches, the asked teeth filled. */
    mouth(row) {
        const asked = new Set();
        for (const item of row.items) {
            for (const tooth of item.teeth) {
                asked.add(Number(tooth));
            }
        }
        if (!asked.size) {
            return null;
        }
        const arch = (teeth) => teeth.map((number) => ({ number, on: asked.has(number) }));
        return { upper: arch(UPPER), lower: arch(LOWER), count: asked.size };
    }

    arrived(row) {
        const how = row.channel || row.source;
        return how ? _t("Came by %s", how) : "";
    }

    get topStyle() {
        const s = this.state;
        if (s.fly || !s.drag) {
            return "";
        }
        return `transform: translateX(${s.drag}px) rotate(${(s.drag / 28).toFixed(2)}deg);`;
    }

    get topClass() {
        const s = this.state;
        return {
            o_fw_si_card_drag: s.dragging,
            o_fw_si_card_right: s.fly === "right",
            o_fw_si_card_left: s.fly === "left",
        };
    }

    /** How strongly the stamp under the finger shows: 0..1 each way. */
    get stampYes() {
        return Math.max(0, Math.min(this.state.drag / SWIPE_PX, 1)).toFixed(2);
    }

    get stampLater() {
        return Math.max(0, Math.min(-this.state.drag / SWIPE_PX, 1)).toFixed(2);
    }

    // ------------------------------------------------------------------ swiping
    onDown(ev) {
        if (this.state.fly || this.state.busy || (ev.pointerType === "mouse" && ev.button !== 0)
            || ev.target.closest("a, button")) {
            return;
        }
        this._touch = { x: ev.clientX, y: ev.clientY, id: ev.pointerId, way: "" };
    }

    onMove(ev) {
        const touch = this._touch;
        if (!touch || ev.pointerId !== touch.id) {
            return;
        }
        const dx = ev.clientX - touch.x;
        const dy = ev.clientY - touch.y;
        if (!touch.way) {
            if (Math.abs(dx) < 8 && Math.abs(dy) < 8) {
                return;
            }
            // up and down is the card's own scroll; only a sideways pull moves it
            touch.way = Math.abs(dx) > Math.abs(dy) * 1.2 ? "x" : "y";
            if (touch.way === "x") {
                ev.currentTarget.setPointerCapture?.(touch.id);
                this.state.dragging = true;
            }
        }
        if (touch.way === "x") {
            this.state.drag = Math.round(dx);
        }
    }

    onUp(ev) {
        const touch = this._touch;
        if (!touch || ev.pointerId !== touch.id) {
            return;
        }
        this._touch = null;
        const pulled = this.state.drag;
        this.state.dragging = false;
        if (touch.way !== "x") {
            return;
        }
        if (pulled >= SWIPE_PX) {
            this.acknowledge();
        } else if (pulled <= -SWIPE_PX) {
            this.later();
        } else {
            this.state.drag = 0;
        }
    }

    onCancel() {
        this._touch = null;
        this.state.dragging = false;
        this.state.drag = 0;
    }

    onKey(ev) {
        if (ev.key === "Escape") {
            this.close();
        } else if (ev.key === "Enter" && this.top && !ev.target.closest("a, button")) {
            this.acknowledge();
        } else if (ev.key === "ArrowRight" && this.top) {
            this.later();
        }
    }

    /** The top card leaves the way it was sent; resolves once it is off the screen. */
    fly(way) {
        this.state.fly = way;
        return new Promise((resolve) => setTimeout(() => {
            this.state.fly = "";
            this.state.drag = 0;
            resolve();
        }, FLY_MS));
    }

    // ------------------------------------------------------------------ answering
    async acknowledge() {
        const row = this.top;
        const s = this.state;
        if (!row || s.busy || s.fly) {
            return;
        }
        s.busy = true;
        this.disarm();
        await this.fly("right");
        // off the deck at once: the server's answer only confirms it
        s.rows.shift();
        s.settled++;
        try {
            const answer = await this.orm.call("lab.order.inbox", "acknowledge", [[row.id]]);
            const mine = answer.done.find((entry) => entry.id === row.id);
            if (mine) {
                s.done.unshift(mine);
            }
            this.tell();
        } catch (error) {
            // not saved (no signal, most often): the card comes back to the top
            s.rows.unshift(row);
            s.settled--;
            this.tell();
            throw error;
        } finally {
            s.busy = false;
        }
    }

    /** Not now: to the back of the deck, and the next card comes up. */
    async later() {
        const s = this.state;
        if (!this.top || s.busy || s.fly) {
            return;
        }
        this.disarm();
        if (s.rows.length < 2) {
            s.drag = 0;
            return;
        }
        await this.fly("left");
        s.rows.push(s.rows.shift());
    }

    /** Every card still in the deck - asked for twice, so never by a slip. */
    async acknowledgeAll() {
        const s = this.state;
        if (s.busy || !s.rows.length) {
            return;
        }
        if (!s.armed) {
            s.armed = true;
            clearTimeout(this._armTimer);
            this._armTimer = setTimeout(() => this.disarm(), ARM_MS);
            return;
        }
        this.disarm();
        s.busy = true;
        try {
            const ids = s.rows.map((row) => row.id);
            const answer = await this.orm.call("lab.order.inbox", "acknowledge", [ids]);
            const settled = new Set(answer.done.map((entry) => entry.id));
            s.settled += s.rows.length;
            s.rows = [];
            s.done.unshift(...answer.done.filter((entry) => settled.has(entry.id)));
            this.tell(answer.count ? undefined : { count: 0, names: [] });
            if (answer.count) {
                // more were waiting than one sitting deals: the next lot
                await this.load();
                this.tell();
            }
        } finally {
            s.busy = false;
        }
    }

    disarm() {
        clearTimeout(this._armTimer);
        this.state.armed = false;
    }

    /** Tapped by mistake: the order waits for the route again and its card is back. */
    async undo(entry) {
        const s = this.state;
        if (s.busy) {
            return;
        }
        s.busy = true;
        try {
            const answer = await this.orm.call("lab.order.inbox", "undo", [entry.id]);
            s.done = s.done.filter((row) => row.id !== entry.id);
            if (answer.rows.length) {
                s.rows.unshift(...answer.rows);
                s.settled = Math.max(0, s.settled - 1);
                s.dealt = Math.max(s.dealt, s.settled + s.rows.length);
            }
            this.tell();
        } finally {
            s.busy = false;
        }
    }

    toggleDone() {
        this.state.showDone = !this.state.showDone;
    }

    track(row) {
        this.props.onTrack(row);
    }
}
