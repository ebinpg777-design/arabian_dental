/** @odoo-module **/

import { Component, onWillDestroy, onWillStart, onWillUnmount, proxy, usePlugin, signal, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { registry } from "@web/core/registry";
import { browser } from "@web/core/browser/browser";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { isBarcodeScannerSupported } from "@web/core/barcode/barcode_video_scanner";
import { isMobileOS } from "@web/core/browser/feature_detection";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { DoingItDialog } from "@lab_workcenter_scan/js/doing_it_dialog";
import { PickJobsDialog } from "@lab_workcenter_scan/js/pick_jobs_dialog";
import { WhereDialog } from "@lab_workcenter_scan/js/where_dialog";
import { CancelDialog } from "@lab_workcenter_scan/js/cancel_dialog";
import { AmendmentDialog } from "@lab_workcenter_scan/js/amendment_dialog";
import { JobCodeDialog } from "@lab_workcenter_scan/js/job_code_dialog";
import { PendingDialog } from "@lab_workcenter_scan/js/pending_dialog";
import { ReassignDialog } from "@lab_workcenter_scan/js/reassign_dialog";
import { FindDialog } from "@lab_workcenter_scan/js/find_dialog";
import { ChangeDialog } from "@lab_workcenter_scan/js/change_dialog";
import { RestartDialog } from "@lab_workcenter_scan/js/restart_dialog";
import { TargetsDialog } from "@lab_workcenter_scan/js/targets_dialog";
import { StationPickDialog } from "@lab_workcenter_scan/js/station_pick_dialog";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

const REFRESH_MS = 60000;
// A bench longer than this keeps the names with nothing in hand behind
// "+N more": a phone has room for few, a desk for one row of them.
const SHORT_BENCH_ON_A_PHONE = 4;
const SHORT_BENCH_ON_A_DESK = 8;

/**
 * The board on the bench.
 *
 * Three lists and two buttons. A department head runs this on a tablet with gloves on
 * while doing something else, so every control is thumb-sized and every card says what
 * the job is in the lab's own words — patient, arch, colour — not a manufacturing
 * reference.
 *
 * It refreshes itself, because the whole point is that work ARRIVES from elsewhere: a
 * board that only updates when somebody reloads it is a board that misses the job
 * somebody just sent you.
 */
export class LabStation extends Component {
    static template = "lab_workcenter_scan.Station";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = usePlugin(ActionPlugin);
        this.notification = usePlugin(NotificationPlugin);
        this.dialog = useService("dialog");
        this.state = proxy({
            data: null,
            loading: true,
            busy: 0,
            seen: "",
            // Whose bench the lead is looking at: a user id, "none" for work nobody has
            // been given yet, or false for the whole station.
            person: false,
            // Jobs ticked to be moved together, and the column they were ticked
            // in: 'arr' (taken, or given out) or 'work' (handed on). One column
            // at a time - what is done to the ticked ones depends on where they
            // stand. (client, 2026-12-31)
            picked: [],
            pickKey: null,
            // The ticked jobs are being moved: the dock waits.
            bulkBusy: false,
            // A job number typed instead of scanned: a torn label, a card left at the
            // other bench, a laptop with no camera. Same rule as a scan.
            typed: "",
            // A day other than today being read in the finished column.
            doneBusy: false,
            // What the bench is looking for, and how the queue is ordered.
            // Both go to the server: a column holds forty cards and the queue
            // behind them can be nine hundred deep, so searching the page
            // would find almost nothing. (client, 2026-09-10)
            query: "",
            sort: "oldest",
            // Who the lead is scanning FOR: the people working the tray in hand.
            // Chosen once, and every card of the tray after it goes to them
            // instead of asking card by card. (client, 2026-11-25)
            //
            // FOR THE TRAY ONLY, AND ONLY WHILE THE BOARD IS OPEN. It used to be
            // kept on the phone for the whole day: a person chosen for one tray
            // came back after the app was cleared and took the single jobs
            // scanned later, without anybody being asked. Now only Scan many (or
            // a desk's hand scanner) uses it, a single scan ends it, and closing
            // the app forgets it. (client, 2026-12-26)
            team: [],
            // The board is being read again while it stays on screen.
            refreshing: false,
            // "Show only" - late, urgent, pending... - over the cards on screen.
            look: null,
            // Columns folded away on this device: a head who never reads
            // "Passed on" gives its width to the queue. (client, 2026-12-14)
            folded: this.recallFolds(),
            // A long bench shows its first names and a "+N more" - opened once,
            // it stays open on this device.
            allNames: this.recallNames(),
            // The one card opened to show the rest of what it knows.
            open: null,
            // HOW THE JOBS ARE DRAWN: "rows" - three tight lines each, twice as
            // many on a screen - or the "tiles" the board had. Kept on this
            // device. (client, 2026-12-31: "tile size causes large scrolls")
            view: this.recallView(),
            // The day row, the names and the acts put away, so the columns have
            // the screen. Kept on this device.
            tall: this.recallTall(),
            // One column given the whole width while its jobs are gone through;
            // the others stand as strips beside it. Not kept: it is for the
            // job in hand.
            focus: null,
        });
        // Where the last tick was made: Shift and a second tick take every job
        // between the two.
        this.pickFrom = null;
        this.typedRef = signal.ref();
        this.findRef = signal.ref();
        this.rootRef = signal.ref();
        this.colRefs = {
            arr: signal.ref(), work: signal.ref(), wait: signal.ref(), done: signal.ref(),
        };
        this.findTimer = null;
        // The bench the tray people were chosen at: another bench forgets them.
        this.teamBench = false;
        this.forgetSavedTeams();
        this.loadSeq = 0;
        onWillStart(() => this.load());
        // A DESK HAS A KEYBOARD, AND OFTEN A HAND SCANNER THAT TYPES. Either one
        // should reach the job box without it being clicked first: a number typed
        // at the board, with nothing else in focus, is a job number.
        // (client, 2026-12-14)
        this.onKey = (ev) => {
            // Escape lets go of the ticked jobs - unless a dialog is open, whose
            // own Escape it is.
            if (ev.key === "Escape" && this.state.picked.length && !this.state.bulkBusy
                    && !document.querySelector(".modal, .o_command_palette")) {
                this.clearPicks();
                return;
            }
            if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey
                    || !ev.key || ev.key.length !== 1 || !/[a-z0-9]/i.test(ev.key)) {
                return;
            }
            const at = ev.target;
            if (at && (at.isContentEditable
                    || ["INPUT", "TEXTAREA", "SELECT"].includes(at.tagName))) {
                return;
            }
            // a dialog is asking something: the key is its answer, not a job
            if (document.querySelector(".modal, .o_command_palette")) {
                return;
            }
            const box = this.typedRef();
            if (box && !box.disabled) {
                box.focus();
            }
        };
        document.addEventListener("keydown", this.onKey);
        // Polling only while the screen is actually being looked at. This board lives on
        // a phone in an apron pocket; refreshing every few seconds behind a locked
        // screen spends battery and mobile data on a page nobody can see. Coming back
        // to the tab refreshes at once, so it is never stale when it matters.
        this.tick = () => {
            // Not once the board is closed (see `stop` below).
            if (this.closed) {
                return;
            }
            // Not while another day is on screen: the poll would replace it with
            // today's every few seconds. (client, 2026-09-09)
            // Nor while the bench is searching, which a refresh would wipe.
            if (!document.hidden && !this.state.query
                    && (this.state.data?.done_is_today ?? true)) {
                // A background refresh of a board that has just been closed has
                // nothing to report: that one error is dropped, every other one
                // still surfaces.
                this.load(true).catch((error) => {
                    if (!(this.closed || /Component is destroyed/.test(error?.message || ""))) {
                        throw error;
                    }
                });
            }
        };
        this.timer = setInterval(this.tick, REFRESH_MS);
        document.addEventListener("visibilitychange", this.tick);
        // Stopped on EVERY way out. Unmount alone missed a board closed before it
        // had finished appearing - back pressed, the station changed, the page
        // reloaded while it loaded: its five-second refresh kept firing and asked
        // the server on behalf of a screen that no longer existed, which Odoo shows
        // as "Component is destroyed". (client, 2026-12-17)
        const stop = () => {
            this.closed = true;
            clearTimeout(this.findTimer);
            clearInterval(this.timer);
            document.removeEventListener("visibilitychange", this.tick);
            document.removeEventListener("keydown", this.onKey);
        };
        onWillUnmount(stop);
        onWillDestroy(stop);
    }

    async load(quiet, workcenterId) {
        if (this.closed) {
            return;
        }
        // A slow connection must not let auto-refreshes stack up behind each other.
        // Only the quiet ones yield: a refresh the user actually asked for must never
        // be silently dropped because a background poll happened to be in flight.
        if (this.inFlight && quiet) {
            return;
        }
        this.inFlight = true;
        // THE BOARD STAYS ON SCREEN WHILE IT IS READ AGAIN. It used to be taken
        // away for a spinner on every search, sort and name tapped - which also
        // threw the cursor out of the Find box in the middle of a word. Only the
        // very first read, with nothing to show yet, is a spinner.
        // (client, 2026-12-14)
        if (!this.state.data) {
            this.state.loading = true;
        } else if (!quiet) {
            this.state.refreshing = true;
        }
        // The last question asked is the one whose answer is shown: a slow
        // answer to "ab" must not land on top of the answer to "abc".
        const ticket = ++this.loadSeq;
        const id = workcenterId ?? (this.state.data?.workcenter?.id || false);
        let data;
        try {
            data = await this.orm.call("lab.station", "get_station", [
                id,
                this.state.person,
                (this.state.data && this.state.data.done_day) || false,
                this.state.query,
                this.state.sort,
            ]);
        } catch (error) {
            // the board was closed while this was on its way: nothing to show it on
            if (this.closed) {
                return;
            }
            throw error;
        } finally {
            if (ticket === this.loadSeq) {
                this.inFlight = false;
                this.state.refreshing = false;
            }
        }
        if (ticket !== this.loadSeq || this.closed) {
            return;
        }
        this.state.data = data;
        this.keepPicks();
        this.recallTeam();
        this.state.loading = false;
        this.state.seen = new Date().toLocaleTimeString([], {
            hour: "2-digit",
            minute: "2-digit",
        });
    }

    get canScan() {
        return isBarcodeScannerSupported();
    }

    /** Read the board again now, where it stands. */
    refresh() {
        return this.load(false);
    }

    // ------------------------------------------------------------ the columns
    /** The four columns as the phone's jump row names them, with their piles. */
    get columns() {
        const data = this.state.data;
        if (!data || !data.workcenter) {
            return [];
        }
        const columns = [
            { key: "arr", short: _t("Arrived"), count: data.totals.incoming },
            { key: "work", short: _t("On bench"), count: data.totals.working },
        ];
        if (data.awaiting.length) {
            columns.push({ key: "wait", short: _t("Waiting"), count: data.totals.awaiting });
        }
        columns.push({ key: "done", short: _t("Passed on"), count: data.done_total });
        return columns;
    }

    /** How the whole board stands: read by the stylesheet. */
    get boardClass() {
        return {
            o_sb_refreshing: this.state.refreshing,
            o_sb_dense: this.state.view === "rows",
            o_sb_tall: this.state.tall,
            o_sb_picking: this.pickedCards.length > 0,
        };
    }

    get viewKey() {
        return `lab_station_view_${user.userId}`;
    }

    recallView() {
        try {
            return browser.localStorage.getItem(this.viewKey) === "tiles" ? "tiles" : "rows";
        } catch {
            return "rows";
        }
    }

    setView(view) {
        this.state.view = view === "tiles" ? "tiles" : "rows";
        try {
            browser.localStorage.setItem(this.viewKey, this.state.view);
        } catch {
            // storage refused (a private window): it lasts until the page closes
        }
    }

    get tallKey() {
        return `lab_station_tall_${user.userId}`;
    }

    recallTall() {
        try {
            return browser.localStorage.getItem(this.tallKey) === "1";
        } catch {
            return false;
        }
    }

    toggleTall() {
        this.state.tall = !this.state.tall;
        try {
            browser.localStorage.setItem(this.tallKey, this.state.tall ? "1" : "0");
        } catch {
            // storage refused (a private window): it lasts until the page closes
        }
    }

    get foldKey() {
        return `lab_station_fold_${user.userId}`;
    }

    recallFolds() {
        try {
            const kept = JSON.parse(browser.localStorage.getItem(this.foldKey) || "{}");
            return kept && typeof kept === "object" ? kept : {};
        } catch {
            return {};
        }
    }

    isFolded(key) {
        const focus = this.focusKey;
        return focus ? key !== focus : Boolean(this.state.folded[key]);
    }

    /** How many jobs a column stands for, the page of it or not. */
    colTotal(key) {
        const data = this.state.data;
        if (!data || !data.workcenter) {
            return 0;
        }
        switch (key) {
            case "arr": return data.totals.incoming;
            case "work": return data.totals.working;
            case "wait": return data.awaiting.length ? data.totals.awaiting : 0;
            case "done": return data.done_total;
        }
        return 0;
    }

    /**
     * The column that has the whole board, if one does. A column emptied while
     * it had it - every job in it taken - gives the board back by itself, so
     * the jobs are seen where they went.
     */
    get focusKey() {
        const key = this.state.focus;
        return key && this.colTotal(key) ? key : null;
    }

    /** Give one column the whole width, or give the width back. */
    focusCol(key) {
        this.state.focus = this.focusKey === key ? null : key;
    }

    /**
     * The button beside a column's count. Where its jobs can be ticked it opens
     * them as a list made for ticking; a column that is only read is given the
     * whole board, as before.
     * (client, 2026-12-31: "open a pop up which makes easier to select the works")
     */
    growCol(key) {
        if (this.focusKey === key || !this.canPick(key)) {
            this.focusCol(key);
            return;
        }
        this.openPickList(key);
    }

    growTitle(key) {
        if (this.focusKey === key) {
            return _t("Back to all the columns");
        }
        return this.canPick(key)
            ? _t("Open the list to select jobs")
            : _t("Give this column the whole board");
    }

    openPickList(key) {
        if (this.state.bulkBusy) {
            return;
        }
        const data = this.state.data;
        // the jobs already ticked in this column come along
        const picked = this.state.pickKey === key ? this.pickedCards.map((c) => c.id) : [];
        this.clearPicks();
        this.dialog.add(PickJobsDialog, {
            column: key,
            station: data.workcenter.name,
            picked,
            look: this.state.look || "",
            looksLike: (card, look) => this.looksLike(card, look),
            flagOf: (card) => this.flagOf(card),
            units: (qty) => this.units(qty),
            teamLine: (card) => this.teamLine(card),
            read: () => this.orm.call("lab.station", "pick_list", [
                data.workcenter.id, key, this.state.person, this.state.query || "", data.sort]),
            act: (what, cards, after) => {
                const from = { cards, after };
                return what === "take" ? this.takePicked(from)
                    : what === "give" ? this.assignPicked(from)
                    : this.handPicked(from);
            },
        });
    }

    toggleFold(key, folded = !this.isFolded(key)) {
        this.state.folded = { ...this.state.folded, [key]: folded };
        try {
            browser.localStorage.setItem(this.foldKey, JSON.stringify(this.state.folded));
        } catch {
            // storage refused (a private window): the fold lasts until the page closes
        }
    }

    /** A column's header was tapped: fold it or open it. One holding nothing
     *  is already drawn as a strip and has nothing to fold - and folding it
     *  by a stray tap would keep it shut when a job arrived. */
    headTap(key, total) {
        // While one column has the board, a tap on another's strip moves the
        // board to it, and a tap on its own header gives the board back.
        const focus = this.focusKey;
        if (focus) {
            this.state.focus = key === focus || !total ? null : key;
            return;
        }
        if (total) {
            this.toggleFold(key);
        }
    }

    /** Folded by hand, or holding nothing - an empty column gives its width away. */
    colClass(key, total) {
        return {
            o_sb_col_folded: this.isFolded(key),
            o_sb_col_empty: !total,
            o_sb_col_wide: this.focusKey === key,
        };
    }

    /** A phone shows one column at a time: go to this one, open. */
    jumpTo(key) {
        if (this.focusKey && this.focusKey !== key) {
            this.state.focus = null;
        }
        if (this.isFolded(key)) {
            this.toggleFold(key, false);
        }
        const column = this.colRefs[key]();
        if (column) {
            column.scrollIntoView({ behavior: "smooth", block: "start" });
        }
    }

    // ------------------------------------------------------------- "show only"
    /**
     * What needs looking at among the cards on screen, each a tap: the late
     * ones, today's, the urgent ones, the ones on hold. Only the ones that
     * exist are offered, so a quiet bench has no row of zeroes.
     */
    get looks() {
        const data = this.state.data;
        if (!data || !data.workcenter) {
            return [];
        }
        const cards = [...data.incoming, ...data.working];
        const rows = [
            { key: "late", icon: "fa-flag-checkered", label: _t("Late"),
              title: _t("Past the day they were due out") },
            { key: "today", icon: "fa-calendar-check-o", label: _t("Due today"),
              title: _t("Due out today") },
            { key: "urgent", icon: "fa-bolt", label: _t("Urgent"),
              title: _t("Marked urgent on the order") },
            { key: "pending", icon: "fa-pause", label: _t("Pending"),
              title: _t("Cannot go on for now") },
            { key: "call", icon: "fa-phone", label: _t("Call doctor"),
              title: _t("The doctor has to be called first") },
            { key: "amend", icon: "fa-pencil-square-o", label: _t("Amendment"),
              title: _t("Waiting on a change to the order") },
            { key: "again", icon: "fa-refresh", label: _t("Again"),
              title: _t("Being made again") },
        ];
        for (const row of rows) {
            row.count = cards.filter((c) => this.looksLike(c, row.key)).length;
        }
        return rows.filter((row) => row.count || row.key === this.state.look);
    }

    looksLike(card, key) {
        switch (key) {
            case "late": return card.due_state === "overdue";
            case "today": return card.due_state === "today";
            case "urgent": return Boolean(card.urgent);
            case "pending": return Boolean(card.pending);
            case "call": return Boolean(card.call_doctor);
            case "amend": return Boolean(card.amendment);
            case "again": return card.redo_count > 0;
        }
        return true;
    }

    toggleLook(key) {
        this.state.look = this.state.look === key ? null : key;
    }

    /** A working column's cards, narrowed to what is being looked for. */
    shown(key) {
        const data = this.state.data;
        const cards = key === "arr" ? data.incoming : data.working;
        const look = this.state.look;
        return look ? cards.filter((c) => this.looksLike(c, look)) : cards;
    }

    /** The pile, and how much of it the look leaves: "3 / 12". */
    countLabel(key) {
        const totals = this.state.data.totals;
        const total = key === "arr" ? totals.incoming : totals.working;
        return this.state.look ? `${this.shown(key).length} / ${total}` : `${total}`;
    }

    /** How a card looks before it is read: late, due today, urgent, on hold. */
    cardClass(card) {
        return {
            o_sb_card_picked: this.isPicked(card),
            o_sb_card_late: card.due_state === "overdue",
            o_sb_card_today: card.due_state === "today",
            o_sb_card_urgent: Boolean(card.urgent),
            o_sb_card_pending: Boolean(card.pending),
            o_sb_card_open: this.state.open === card.id,
        };
    }

    /**
     * The one thing a card says about time before it is opened: late or due
     * where the lab has promised a day, how long it has stood otherwise. The
     * rest is a tap away. (client, 2026-12-15: "simpler, bigger text")
     */
    flagOf(card) {
        if (card.due_label) {
            return {
                kind: card.due_state || "ok",
                icon: "fa-flag-checkered",
                label: card.due_label,
                title: _t("Due out %s", this.dayText(card.due)),
            };
        }
        const here = card.here_days ?? null;
        const lab = card.case_days ?? null;
        if (here === null && lab === null) {
            return null;
        }
        return {
            kind: card.stale ? "stale" : "age",
            icon: "fa-clock-o",
            label: here !== null ? _t("%sd here", here) : _t("%sd in lab", lab),
            title: here !== null
                ? _t("At this bench %s day(s)", here)
                : _t("In the lab %s day(s)", lab),
        };
    }

    /** A server day ("2026-12-08") the way the lab writes one. */
    dayText(iso) {
        const [y, m, d] = (iso || "").split("-");
        return d ? `${d}/${m}/${y}` : "";
    }

    /** Open a card to the rest of what it knows, or close it again. */
    toggleCard(card) {
        this.state.open = this.state.open === card.id ? null : card.id;
    }

    /**
     * A card was tapped. While jobs are being ticked in its column the tap
     * ticks it - going down a column with a thumb, the whole card is the
     * target and the little square need not be hit. Otherwise it opens.
     */
    cardTap(card, ev) {
        const key = this.kindOf(card);
        if (this.pickedCards.length && this.state.pickKey === key && this.canPick(key)) {
            this.togglePick(card, ev);
            return;
        }
        this.toggleCard(card);
    }

    /** A colour of their own for each person, the same one every day. */
    hueOf(id) {
        return ((Number(id) || 0) * 47) % 360;
    }

    /** The step's name says something only where it is not the bench's own. */
    showsOperation(card) {
        const bench = (this.state.data?.workcenter?.name || "").trim().toLowerCase();
        const step = (card.operation || "").trim().toLowerCase();
        return Boolean(step) && step !== bench;
    }

    units(qty) {
        return Number.isInteger(qty) ? qty : Math.round(qty * 100) / 100;
    }

    /** The people a job can actually be given to — the strip also carries the
     *  "not given out" pile, which is a filter and not a person. */
    get benchPeople() {
        return (this.state.data?.bench_people || []).filter((p) => p.id !== "none");
    }

    /** The names kept behind "+N more": on a long bench, whoever has nothing
     *  in hand and finished nothing on the day shown. A bench of twenty was
     *  three rows of names on a desk and ten on a phone before any work, most
     *  of them a name and two zeroes; slid sideways instead, the row hid the
     *  buttons at its end. Kept by what they carry and not by where they
     *  fall in the list, so nobody with work is ever behind the button - and
     *  the one being looked at never is. Opened, it stays open on this
     *  device. (client, 2026-12-14; redrawn 2026-12-15) */
    get farNames() {
        const people = this.benchPeople;
        const phone = browser.matchMedia("(max-width: 599.98px)").matches;
        if (people.length <= (phone ? SHORT_BENCH_ON_A_PHONE : SHORT_BENCH_ON_A_DESK)) {
            return new Set();
        }
        return new Set(
            people.filter((p) => !p.load && !p.done_count && p.id !== this.state.person)
                .map((p) => p.id)
        );
    }

    get namesKey() {
        return `lab_station_names_${user.userId}`;
    }

    recallNames() {
        try {
            return browser.localStorage.getItem(this.namesKey) === "1";
        } catch {
            return false;
        }
    }

    toggleNames() {
        this.state.allNames = !this.state.allNames;
        try {
            browser.localStorage.setItem(this.namesKey, this.state.allNames ? "1" : "0");
        } catch {
            // storage refused (a private window): it lasts until the page closes
        }
    }

    // ------------------------------------------------------- who the scans go to
    /**
     * The tray people this phone used to keep for the day, thrown away. Nothing
     * reads them any more, and a phone that still holds this morning's choice
     * should not hold it at all. (client, 2026-12-26)
     */
    forgetSavedTeams() {
        try {
            const storage = browser.localStorage;
            for (let i = storage.length - 1; i >= 0; i--) {
                const key = storage.key(i);
                if (key && (key.startsWith("lab_station_team_") || key === "lab_station_keep")) {
                    storage.removeItem(key);
                }
            }
        } catch {
            // storage refused (a private window): there was nothing kept in it
        }
    }

    /**
     * The tray people, checked whenever the board is read: only at the bench they
     * were chosen at, only a lead's, and only those still posted to it.
     */
    recallTeam() {
        const data = this.state.data;
        let ids = this.state.team;
        if (!data?.can_assign || (data.workcenter?.id || false) !== this.teamBench) {
            ids = [];
        }
        const here = new Set(this.benchPeople.map((p) => p.id));
        ids = ids.filter((id) => here.has(id));
        if (ids.join() !== this.state.team.join()) {
            this.state.team = ids;
        }
    }

    setTeam(ids) {
        this.state.team = [...ids];
        this.teamBench = this.state.data?.workcenter?.id || false;
    }

    /**
     * A single scan: it names its own job, so the tray in hand is over. Said once,
     * so the strip going away is never a surprise. (client, 2026-12-26: "the scan
     * tray technician can be cleared in single scanning")
     */
    endTray() {
        if (!this.state.team.length) {
            return;
        }
        const who = this.teamPeople.map((p) => p.name).join(", ");
        this.setTeam([]);
        this.notification.add(
            _t("Stopped scanning for %s: a single scan asks who did the job.", who),
            { type: "info" }
        );
    }

    /**
     * Whether a number typed into the box is part of a tray. At a desk it is: the
     * hand scanner types every card of the tray there. On a phone it is a single
     * job keyed in by hand, and a tray is Scan many.
     */
    get typedIsTray() {
        return !isMobileOS();
    }

    /** The people being scanned for, as the strip shows them. */
    get teamPeople() {
        return this.state.team
            .map((id) => this.benchPeople.find((p) => p.id === id))
            .filter(Boolean);
    }

    initials(name) {
        return (name || "")
            .split(/\s+/)
            .filter(Boolean)
            .slice(0, 2)
            .map((w) => w[0].toUpperCase())
            .join("");
    }

    /** Everybody on a card, by first name: three people fit where one full name did. */
    teamLine(card) {
        const team = card.bench_team || [];
        if (team.length < 2) {
            return card.bench_user || "";
        }
        return team.map((p) => p.name.split(/\s+/)[0]).join(", ");
    }

    teamTitle(card) {
        return (card.bench_team || []).map((p) => p.name).join(", ");
    }

    /** Choose, change or stop who the scans go to. */
    chooseTeam() {
        const data = this.state.data;
        if (!data || !data.can_assign) {
            return;
        }
        this.dialog.add(DoingItDialog, {
            people: this.benchPeople,
            canAssign: true,
            stage: "team",
            teams: data.recent_teams || [],
            preset: [...this.state.team],
            onPick: async (userIds) => {
                this.setTeam(userIds);
                const who = this.teamPeople.map((p) => p.name).join(", ");
                this.notification.add(
                    this.typedIsTray
                        ? _t("Scanning for %s. A single camera scan still asks who.", who)
                        : _t("Scan many now goes to %s. A single scan still asks who.", who),
                    { type: "success" }
                );
            },
        });
    }

    stopTeam() {
        this.setTeam([]);
        this.notification.add(_t("Scans will ask who is doing each job again."), {
            type: "info",
        });
    }

    /**
     * Scan a job card. One scan, and the server decides what it means from the job's
     * state — accept it, hand it on, or say where it actually is.
     *
     * The camera needs HTTPS, so there is always a typed fallback: a shop floor cannot
     * be told the feature needs a different browser, and the code is printed under the
     * QR for exactly this.
     */
    async scanJob(keepGoing = false) {
        // A bench clearing a tray scans twenty cards in a row. Re-opening the camera,
        // waiting for focus and finding the code again between each one is most of the
        // time the job takes, so "Scan many" keeps going until the operator cancels.
        // (client, 2026-08-26)
        do {
            let code = null;
            if (this.canScan) {
                try {
                    code = await scanBarcode(this.env);
                } catch {
                    code = null;
                }
            }
            if (!code) {
                // No camera (plain http on the phone, a laptop without one): the typed
                // field is the way in. Never window.prompt — Android in-app browsers
                // and installed PWAs suppress it, so the person sees nothing at all.
                this.typedRef()?.focus();
                return;
            }
            // One card, not a tray: whoever the tray was for does not get it.
            if (!keepGoing) {
                this.endTray();
            }
            if (!(await this.submitCode(code, keepGoing))) {
                continue;
            }
        } while (keepGoing);
    }

    /** A job number typed into the field: exactly what a scan of it would do. */
    async typeJob() {
        const code = (this.state.typed || "").trim();
        if (!code || this.state.busy) {
            return;
        }
        const tray = this.typedIsTray;
        if (!tray) {
            this.endTray();
        }
        this.state.busy = -1;
        try {
            if (await this.submitCode(code, false, false, tray)) {
                this.state.typed = "";
            }
        } finally {
            this.state.busy = 0;
        }
    }

    onTypedKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.typeJob();
        }
    }

    /**
     * One code to the server; the job's state decides whether that is an accept, a
     * hand-over, or "it is somewhere else". Returns false when the code was refused
     * and the caller was in a run — so one bad card does not end the run.
     */
    /**
     * A yes/no the caller can await.
     *
     * ConfirmationDialog answers through callbacks, and "Scan many" would run
     * straight on to the next card while the question was still on screen. This
     * turns it into one promise that settles however the dialog closes - the
     * button, Escape, or the backdrop. (client, 2026-09-09)
     */
    askConfirm(props) {
        return new Promise((resolve) => {
            let answered = false;
            const settle = (value) => {
                if (!answered) {
                    answered = true;
                    resolve(value);
                }
            };
            this.dialog.add(
                ConfirmationDialog,
                { ...props, confirm: () => settle(true), cancel: () => settle(false) },
                { onClose: () => settle(false) }
            );
        });
    }

    /**
     * Look at what this bench passed on, on another day.
     *
     * Only the finished column moves: stepping back through last week must not
     * re-read the queues the bench is standing in front of, and must not leave a
     * head looking at Tuesday's arrivals believing they are this morning's.
     * Forward stops at today - tomorrow has passed nothing on. (client, 2026-09-09)
     */
    /**
     * Find a job anywhere at this bench. Typed, not scanned: the number on a
     * torn card, or the patient a doctor is asking about on the telephone.
     * Debounced, because it is a query over the whole queue and a bench types
     * with gloves on. (client, 2026-09-10)
     */
    findJobs(text) {
        this.state.query = text;
        clearTimeout(this.findTimer);
        this.findTimer = setTimeout(() => this.load(false), 350);
    }

    /** Oldest first, urgent first, newest first - over the whole queue. */
    sortQueue(key) {
        if (this.state.sort === key) {
            return;
        }
        this.state.sort = key;
        this.load(false);
    }

    /** How many jobs the search found, across every column of this bench. */
    get matchTotal() {
        const t = this.state.data && this.state.data.totals;
        if (!t) {
            return 0;
        }
        return (t.incoming || 0) + (t.working || 0) + (t.awaiting || 0);
    }

    get sortLabel() {
        const rows = (this.state.data && this.state.data.sorts) || [];
        const row = rows.find((s) => s.key === (this.state.data.sort || "oldest"));
        return (row ? row.label : "Oldest first").toLowerCase();
    }

    async showDone(day) {
        const data = this.state.data;
        if (!data || this.state.doneBusy) {
            return;
        }
        if (day > data.today) {
            day = data.today;
        }
        this.state.doneBusy = true;
        try {
            const answer = await this.orm.call("lab.station", "done_on", [
                data.workcenter.id, day, this.state.person, this.state.query]);
            Object.assign(this.state.data, {
                done_today: answer.rows,
                bench_people: answer.bench_people,
                bench_day: answer.bench_day,
                stations: answer.stations || this.state.data.stations,
                done_day: answer.done_day,
                done_is_today: answer.done_is_today,
                done_total: answer.done_total,
            });
        } finally {
            this.state.doneBusy = false;
        }
    }

    /** One day back or forward on the finished column. */
    stepDone(days) {
        const day = this.state.data && this.state.data.done_day;
        if (!day) {
            return;
        }
        const [y, m, d] = day.split("-").map((n) => +n);
        const moved = new Date(y, m - 1, d + days);
        const pad = (n) => String(n).padStart(2, "0");
        this.showDone(
            `${moved.getFullYear()}-${pad(moved.getMonth() + 1)}-${pad(moved.getDate())}`
        );
    }

    /** The day this column is showing, read out rather than left as an ISO date. */
    get doneLabel() {
        const data = this.state.data;
        if (!data || !data.done_day) {
            return "";
        }
        if (data.done_is_today) {
            return _t("today");
        }
        const [y, m, d] = data.done_day.split("-").map((n) => +n);
        return new Date(y, m - 1, d).toLocaleDateString(undefined, {
            weekday: "short", day: "numeric", month: "short",
        });
    }

    /**
     * Where is this job? Read, and nothing else.
     *
     * The board could already answer this, but only by refusing a scan - you had
     * to try to DO something to be told the job was elsewhere. A head with a
     * doctor on the phone wants the answer on its own. Typed number if there is
     * one, the camera otherwise. (client, 2026-09-09)
     */
    async findJob() {
        if (this.state.busy) {
            return;
        }
        let code = (this.state.typed || "").trim();
        if (!code && this.canScan) {
            try {
                code = await scanBarcode(this.env);
            } catch {
                code = null;
            }
        }
        // Searched the way Track Order searches - part of the number, the patient
        // or the doctor - rather than demanding one exact code. Whatever was typed
        // or scanned starts the search; the dialog narrows it as it is typed.
        // (client, 2026-09-14)
        this.state.typed = "";
        this.dialog.add(FindDialog, {
            term: code || "",
            workcenterId: this.state.data.workcenter.id,
            open: (id) => this.openWorkorder({ id }),
        });
    }

    /**
     * Scan a job card to start that case again. The scan only FINDS the job —
     * the same guarded dialog then asks why, exactly as the card's own button
     * does, because this is the one act on the board that cannot be undone and
     * a mis-scan must not be able to commit it. (client, 2026-09-12)
     */
    async restartByScan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.jobCode(_t("Start again"));
        if (!code) {
            return;
        }
        this.state.busy = -1;
        let found;
        try {
            found = await this.orm.call("lab.station", "scan_to_restart", [
                code,
                this.state.data.workcenter.id,
                this.state.person,
            ]);
        } catch (error) {
            this.buzz(false);
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        } finally {
            this.state.busy = 0;
        }
        this.buzz(true);
        this.state.typed = "";
        this.askRestart(found.job);
    }

    /**
     * Scan a job card to correct the wrong name or a double scan. The scan only
     * FINDS the job; the dialog changes nothing until it is confirmed, and will
     * not confirm until something has actually been changed.
     * (client, 2026-09-12)
     */
    async changeByScan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.jobCode(_t("Correction"));
        if (!code) {
            return;
        }
        this.state.busy = -1;
        let found;
        try {
            found = await this.orm.call("lab.station", "scan_to_change", [
                code,
                this.state.data.workcenter.id,
                this.state.person,
            ]);
        } catch (error) {
            this.buzz(false);
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        } finally {
            this.state.busy = 0;
        }
        this.buzz(true);
        this.state.typed = "";
        this.dialog.add(ChangeDialog, {
            job: found.job,
            people: found.people || [],
            status: found.status,
            wantsFinisher: !!found.wants_finisher,
            benchUserId: found.bench_user_id,
            helperIds: found.helper_ids || [],
            finisherUserId: found.finisher_user_id,
            canAssign: !!found.can_assign,
            finished: !!found.finished,
            finishedAt: found.finished_at || "",
            onConfirm: async ({ benchUserId, helperIds, finisherUserId, status }) => {
                const result = await this.orm.call("lab.station", "apply_change", [
                    found.job.id,
                    benchUserId,
                    finisherUserId,
                    status,
                    this.state.person,
                    helperIds,
                ]);
                this.state.data = result.board;
                this.buzz(true);
                this.notification.add(result.message, { type: "success" });
            },
        });
    }

    /**
     * Scan a job card to cancel its step at this bench: work that does not belong
     * here. The scan only FINDS the job; the dialog asks why before anything is
     * cancelled. (client, 2026-09-14)
     */
    async cancelByScan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.jobCode(_t("Cancel a step"));
        if (!code) {
            return;
        }
        this.state.busy = -1;
        let found;
        try {
            found = await this.orm.call("lab.station", "scan_to_cancel", [
                code,
                this.state.data.workcenter.id,
                this.state.person,
            ]);
        } catch (error) {
            this.buzz(false);
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        } finally {
            this.state.busy = 0;
        }
        this.buzz(true);
        this.state.typed = "";
        this.dialog.add(CancelDialog, {
            job: found.job,
            onConfirm: async (reason) => {
                const result = await this.orm.call("lab.station", "cancel_step", [
                    found.job.id,
                    reason,
                    this.state.person,
                ]);
                this.state.data = result.board;
                this.buzz(true);
                this.notification.add(result.message, { type: "warning" });
            },
        });
    }

    /**
     * Scan a job card to mark its case as waiting on an amendment, or to say the
     * amendment is done. The scan only FINDS the case; the dialog asks what the
     * amendment is. Any job of the lab, not only one at this bench: the call
     * that brings an amendment often comes after the job has moved on.
     * (client, 2026-11-26)
     */
    async amendByScan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.jobCode(_t("Amendment"));
        if (!code) {
            return;
        }
        this.state.busy = -1;
        let found;
        try {
            found = await this.orm.call("lab.station", "scan_to_amend", [
                code,
                this.state.data.workcenter.id,
                this.state.person,
            ]);
        } catch (error) {
            this.buzz(false);
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        } finally {
            this.state.busy = 0;
        }
        this.buzz(true);
        this.state.typed = "";
        this.showAmendment(found);
    }

    /** The AMENDMENT badge on a card, tapped: what is waiting, and Done. */
    async openAmendment(card) {
        let found;
        try {
            found = await this.orm.call("lab.station", "amendment_of_job", [
                card.id,
                this.state.data.workcenter.id,
            ]);
        } catch (error) {
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        }
        this.showAmendment(found);
    }

    showAmendment(found) {
        const after = (result, type) => {
            this.state.data = result.board;
            this.buzz(true);
            this.notification.add(result.message, { type });
        };
        this.dialog.add(AmendmentDialog, {
            job: found,
            onMark: async (note) => {
                after(
                    await this.orm.call("lab.station", "mark_amendment", [
                        found.order_id,
                        note,
                        this.state.data.workcenter.id,
                        this.state.person,
                    ]),
                    "warning"
                );
            },
            onDone: async () => {
                after(
                    await this.orm.call("lab.station", "amendment_done", [
                        found.order_id,
                        this.state.data.workcenter.id,
                        this.state.person,
                    ]),
                    "success"
                );
            },
        });
    }

    /**
     * Which job? The number typed in the box if there is one; otherwise a small
     * dialog that takes the number OR opens the camera. Pressing Correction used
     * to go straight to the camera on a phone, and a card whose label would not
     * read left no way to say which job was meant - the number had to be typed
     * in the box BEFORE the button, which nobody guessed. Resolves with the code,
     * or with nothing when the question is closed. (client, 2026-11-26: "Correct
     * button also able to enter number along scanning")
     */
    jobCode(title) {
        const typed = (this.state.typed || "").trim();
        if (typed) {
            return Promise.resolve(typed);
        }
        return new Promise((resolve) => {
            let scanning = false;
            let settled = false;
            const done = (value) => {
                if (!settled) {
                    settled = true;
                    resolve(value || null);
                }
            };
            this.dialog.add(
                JobCodeDialog,
                {
                    title,
                    canScan: this.canScan,
                    onCode: (code) => done(code),
                    onScan: async () => {
                        scanning = true;
                        try {
                            done(await scanBarcode(this.env));
                        } catch {
                            done(null);
                        }
                    },
                },
                { onClose: () => !scanning && done(null) }
            );
        });
    }

    /**
     * Scan a job card to mark the job pending - it cannot go on for now - or to
     * say work on it goes on. Any open job of the lab. (client, 2026-11-26)
     */
    async pendByScan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.jobCode(_t("Pending"));
        if (!code) {
            return;
        }
        this.state.busy = -1;
        let found;
        try {
            found = await this.orm.call("lab.station", "scan_to_pend", [
                code,
                this.state.data.workcenter.id,
                this.state.person,
            ]);
        } catch (error) {
            this.buzz(false);
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        } finally {
            this.state.busy = 0;
        }
        this.buzz(true);
        this.state.typed = "";
        this.showPending(found);
    }

    /** The pause button or the PENDING badge on a card. */
    async openPending(card) {
        let found;
        try {
            found = await this.orm.call("lab.station", "pending_of_job", [
                card.id,
                this.state.data.workcenter.id,
            ]);
        } catch (error) {
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        }
        this.showPending(found);
    }

    showPending(found) {
        const after = (result, type) => {
            this.state.data = result.board;
            this.buzz(true);
            this.notification.add(result.message, { type });
        };
        this.dialog.add(PendingDialog, {
            job: found,
            onMark: async (reason) => {
                after(
                    await this.orm.call("lab.station", "mark_pending", [
                        found.production_id,
                        reason,
                        this.state.data.workcenter.id,
                        this.state.person,
                    ]),
                    "warning"
                );
            },
            onResume: async () => {
                after(
                    await this.orm.call("lab.station", "resume_pending", [
                        found.production_id,
                        this.state.data.workcenter.id,
                        this.state.person,
                    ]),
                    "success"
                );
            },
        });
    }

    /**
     * Scan a job card to pass the job to somebody else at this bench. The scan
     * only FINDS it; the dialog asks to whom and why. (client, 2026-11-26)
     */
    async reassignByScan() {
        if (this.state.busy) {
            return;
        }
        const code = await this.jobCode(_t("Reassign"));
        if (!code) {
            return;
        }
        this.state.busy = -1;
        let found;
        try {
            found = await this.orm.call("lab.station", "scan_to_reassign", [
                code,
                this.state.data.workcenter.id,
                this.state.person,
            ]);
        } catch (error) {
            this.buzz(false);
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return;
        } finally {
            this.state.busy = 0;
        }
        this.buzz(true);
        this.state.typed = "";
        this.reassignJob(found.job);
    }

    /** The lead passes a job somebody has to somebody else, keeping both names. */
    reassignJob(card) {
        this.dialog.add(ReassignDialog, {
            job: card,
            people: this.benchPeople,
            onConfirm: async (userIds, reason, note) => {
                const result = await this.orm.call("lab.station", "reassign", [
                    card.id,
                    userIds,
                    reason,
                    note,
                    this.state.person,
                ]);
                this.state.data = result.board;
                this.buzz(true);
                this.notification.add(result.message, { type: "success" });
            },
        });
    }

    /**
     * `tray`: this card is one of a tray - Scan many, or a desk's hand scanner -
     * so it goes to the people the tray is for. A single scan never does.
     */
    async submitCode(code, keepGoing, confirmed = false, tray = keepGoing) {
        let result;
        try {
            result = await this.orm.call("lab.station", "scan", [
                code,
                this.state.data.workcenter.id,
                this.state.person,
                confirmed,
                // who this scan is for, where the lead has said so for the tray
                tray && this.state.team.length ? [...this.state.team] : false,
            ]);
        } catch (error) {
            this.buzz(false);
            if (!keepGoing) {
                throw error;
            }
            this.notification.add(error.data?.message || error.message, {
                type: "danger",
            });
            return false;
        }
        this.state.data = result.board;
        if (result.action === "confirm") {
            // Nothing has been written yet: this is the scan read back as a
            // question. The buzz still fires - the card WAS read, and on a loud
            // floor that is the half the operator was waiting for.
            this.buzz(true);
            const ok = await this.askConfirm({
                title: _t("Confirm this scan"),
                body: result.message,
                confirmLabel: result.intent === "accept"
                    ? _t("Accept it")
                    : _t("Finish and hand on"),
                cancelLabel: _t("Not this one"),
            });
            if (!ok) {
                this.notification.add(_t("Scan cancelled — nothing changed."), {
                    type: "info",
                });
                return true;
            }
            return await this.submitCode(result.code || code, keepGoing, true, tray);
        }
        if (result.action === "needs_finisher" || result.action === "needs_person") {
            // Not a refusal: a question. The scan found the job; the popup finishes
            // it - and at a finishing bench asks the second name the same way.
            this.buzz(true);
            const asked = this.askDoingIt(result, tray);
            if (keepGoing) {
                // "Scan many": the camera waits for the answer, not on top of it -
                // the answer may be the people the rest of the tray goes to.
                await asked;
            }
            return true;
        }
        // What another module's scan means: a trial waiting for the doctor's
        // word opens its own panel (lab_trial).
        if (await this.onScanResult(result, code, keepGoing)) {
            return true;
        }
        this.buzz(result.action !== "elsewhere");
        this.notification.add(result.message, {
            type: result.action === "elsewhere" ? "warning" : "success",
        });
        return true;
    }

    /** A scan answer this board does not know itself: true when it was handled. */
    async onScanResult(result, code, keepGoing) {
        return false;
    }

    /**
     * A question another module asks before a job moves - the server answered a
     * hand-on with one instead of moving it (lab_optional_steps: which optional
     * steps the job needs next). The board under it is shown first, then the
     * question. True when it was asked, and the caller stops there.
     */
    async askOther(result) {
        if (!result || !result.action || !result.board
                || ["handed", "accepted", "elsewhere", "undone"].includes(result.action)) {
            return false;
        }
        this.state.data = result.board;
        return await this.onScanResult(result, null, false);
    }

    /**
     * Confirmation you can feel. A workshop is loud and the phone is usually in a
     * pocket or a stand by the time the notification appears, so a scan that only
     * reports itself on screen is a scan people repeat.
     */
    buzz(good) {
        try {
            navigator.vibrate?.(good ? 60 : [40, 60, 40]);
        } catch {
            // A browser without the vibration API is not a reason to lose the scan.
        }
    }

    /**
     * Start the whole case again. Opens the guarded dialog — the tap itself changes
     * nothing, which is the point: this is the one act on the board that cannot be
     * undone. (client, 2026-08-29)
     */
    askRestart(card) {
        this.dialog.add(RestartDialog, {
            job: card,
            reasons: this.state.data.redo_reasons || [],
            onConfirm: async (reasonId, note) => {
                const result = await this.orm.call("lab.station", "restart", [
                    card.id,
                    reasonId,
                    note || false,
                    this.state.person,
                ]);
                this.state.data = result.board;
                this.buzz(true);
                this.notification.add(result.message, { type: "warning", sticky: !!result.remake });
            },
        });
    }

    /** Give a job to somebody at this bench. */
    async assign(card, ev) {
        const userId = parseInt(ev.target.value, 10) || false;
        this.state.data = await this.orm.call("lab.station", "assign", [
            card.id,
            userId,
            this.state.person,
        ]);
    }

    /**
     * Look at one person's bench — or at the pile nobody has been given yet, which is
     * the one a lead actually opens this board to empty.
     */
    async showPerson(person) {
        const next = this.state.person === person.id ? false : person.id;
        this.state.person = next;
        this.clearPicks();
        await this.load(false);
    }

    /**
     * The bench's targets for the day being looked at, set where the day is
     * read. The dialog edits this bench's own numbers; the board comes back
     * re-read so the chips and the bench line show them at once. (client, 2026-09-10)
     */
    setTargets() {
        const data = this.state.data;
        if (!data || !data.workcenter || !data.can_set_targets) {
            return;
        }
        this.dialog.add(TargetsDialog, {
            people: this.benchPeople,
            dayLabel: this.doneLabel,
            station: data.workcenter.name,
            onSave: async (values) => {
                this.state.data = await this.orm.call("lab.station", "set_targets", [
                    data.workcenter.id,
                    data.done_day,
                    values,
                    this.state.person,
                ]);
                this.notification.add(_t("Targets set for %s.", this.doneLabel), {
                    type: "success",
                });
            },
        });
    }

    // ------------------------------------------------- several jobs at once
    // Jobs are ticked - one, a run of them (Shift and a second tick), or the
    // whole column from its header - and one thing is done to all of them from
    // the dock at the foot: taken onto the bench under a name, given out, or
    // handed on. A tray of thirty was thirty cards opened one after the other.
    // (client, 2026-12-31: "able to select all or multiple work to take and
    // assign to a person or pass to next stage")

    /** Which working column a card stands in. */
    kindOf(card) {
        return this.state.data.incoming.some((c) => c.id === card.id) ? "arr" : "work";
    }

    /**
     * Whether this column's jobs can be ticked. What has arrived is the
     * lead's to take or give out; what is on the bench anybody who hands a
     * job on may hand on together - the server still asks of each job what
     * it asks of one.
     */
    canPick(key) {
        const data = this.state.data;
        if (!data || !data.workcenter) {
            return false;
        }
        return key === "arr"
            ? Boolean(data.can_assign && this.benchPeople.length)
            : key === "work";
    }

    isPicked(card) {
        return this.state.picked.includes(card.id);
    }

    /**
     * The ticked jobs that can be seen: in the column they were ticked in,
     * and not narrowed away by "Show only". Nothing is ever done to a job
     * the screen is not showing.
     */
    get pickedCards() {
        const key = this.state.pickKey;
        if (!key || !this.state.picked.length || !this.state.data?.workcenter) {
            return [];
        }
        return this.shown(key).filter((c) => this.state.picked.includes(c.id));
    }

    /** The board was read again: let go of ticks on jobs that have left. */
    keepPicks() {
        if (!this.state.picked.length) {
            return;
        }
        const key = this.state.pickKey;
        const data = this.state.data;
        const cards = !data?.workcenter ? [] : key === "arr" ? data.incoming : data.working;
        const here = new Set(cards.map((c) => c.id));
        const kept = this.state.picked.filter((id) => here.has(id));
        if (kept.length !== this.state.picked.length) {
            this.state.picked = kept;
        }
        if (!kept.length) {
            this.state.pickKey = null;
            this.pickFrom = null;
        }
    }

    clearPicks() {
        this.state.picked = [];
        this.state.pickKey = null;
        this.pickFrom = null;
    }

    togglePick(card, ev) {
        const key = this.kindOf(card);
        if (!this.canPick(key) || this.state.bulkBusy) {
            return;
        }
        // ticks belong to one column: the first in another starts again there
        let picked = this.state.pickKey === key ? [...this.state.picked] : [];
        const cards = this.shown(key);
        const from = this.state.pickKey === key ? this.pickFrom : null;
        const a = from ? cards.findIndex((c) => c.id === from) : -1;
        const b = cards.findIndex((c) => c.id === card.id);
        if (ev && ev.shiftKey && a >= 0 && b >= 0 && a !== b) {
            // Shift: every job from the last tick to this one
            for (const c of cards.slice(Math.min(a, b), Math.max(a, b) + 1)) {
                if (!picked.includes(c.id)) {
                    picked.push(c.id);
                }
            }
        } else if (picked.includes(card.id)) {
            picked = picked.filter((id) => id !== card.id);
        } else {
            picked.push(card.id);
        }
        this.state.picked = picked;
        this.state.pickKey = picked.length ? key : null;
        this.pickFrom = picked.length ? card.id : null;
    }

    /** How much of a column is ticked: "none", "some" or "all" of what is shown. */
    pickState(key) {
        const cards = this.shown(key);
        if (this.state.pickKey !== key || !cards.length) {
            return "none";
        }
        const n = this.pickedCards.length;
        return !n ? "none" : n === cards.length ? "all" : "some";
    }

    /** The header's tick: every job the column shows - or, all ticked, none. */
    pickAll(key) {
        if (!this.canPick(key) || this.state.bulkBusy) {
            return;
        }
        if (this.pickState(key) === "all") {
            this.clearPicks();
            return;
        }
        this.state.picked = this.shown(key).map((c) => c.id);
        this.state.pickKey = this.state.picked.length ? key : null;
        this.pickFrom = null;
    }

    /**
     * What came of moving the ticked jobs: the board as it now stands, how
     * many went, and - said until it is read - which did not and why. Those
     * still standing in the column stay ticked, so they can be found.
     */
    afterMany(answer, done, after) {
        this.state.data = answer.board;
        const left = answer.left || [];
        if (after) {
            // ticked in the list: it keeps the ones that did not go
            after(left.map((l) => l.id));
        }
        const stay = new Set(left.map((l) => l.id));
        this.state.picked = this.state.picked.filter((id) => stay.has(id));
        this.keepPicks();
        if (answer.done) {
            this.buzz(true);
            this.notification.add(done, { type: "success" });
        }
        if (left.length) {
            // by reason: twenty held jobs are one line, not twenty
            const why = new Map();
            for (const row of left) {
                why.set(row.why, [...(why.get(row.why) || []), row.job]);
            }
            const lines = [...why.entries()].map(([reason, jobs]) => {
                const named = jobs.slice(0, 6).join(", ");
                const more = jobs.length > 6 ? _t(" and %s more", jobs.length - 6) : "";
                return `${named}${more}: ${reason}`;
            });
            this.buzz(false);
            // (one that has left the column - taken by somebody's scan in the
            // meantime - is no longer there to stay ticked)
            this.notification.add(lines.join("  ·  "), {
                title: this.state.picked.length || after
                    ? _t("%s job(s) did not go and are still ticked", left.length)
                    : _t("%s job(s) did not go", left.length),
                type: "warning",
                sticky: true,
            });
        }
    }

    /**
     * The jobs ticked under Arrived, taken onto the bench together under a
     * name: accepted, the clock started, the technician on them. The lead's
     * act - a technician takes a job by scanning it.
     */
    takePicked(from) {
        const ids = (from ? from.cards : this.pickedCards).map((c) => c.id);
        if (!ids.length || this.state.bulkBusy || (!from && this.state.pickKey !== "arr")) {
            return;
        }
        const count = ids.length;
        this.dialog.add(DoingItDialog, {
            people: this.benchPeople,
            canAssign: !!this.state.data.can_assign,
            stage: "bulk",
            count,
            teams: this.state.data.recent_teams || [],
            preset: [],
            heading: _t("Take %s job(s) onto the bench for…", count),
            hint: _t("Tap the technician. The jobs go on the bench under their name "
                     + "and the work starts."),
            confirm: (who) => _t("Take %(count)s job(s) for %(who)s", { count, who }),
            onPick: async (userIds) => {
                this.state.bulkBusy = true;
                try {
                    const answer = await this.orm.call("lab.station", "take_many", [
                        ids, userIds, this.state.person]);
                    this.afterMany(answer, _t("%(count)s job(s) on the bench for %(who)s.", {
                        count: answer.done,
                        who: this.namesOf(userIds),
                    }), from?.after);
                } finally {
                    this.state.bulkBusy = false;
                }
            },
        });
    }

    /**
     * The jobs ticked under Arrived given out together - to one person or to
     * the people working them together - without starting them. The same
     * question the scan asks, so a lead learns it once. (client, 2026-11-25)
     */
    assignPicked(from) {
        const picked = (from ? from.cards : this.pickedCards).map((c) => c.id);
        if (!picked.length || this.state.bulkBusy || (!from && this.state.pickKey !== "arr")) {
            return;
        }
        this.dialog.add(DoingItDialog, {
            people: this.benchPeople,
            canAssign: !!this.state.data.can_assign,
            stage: "bulk",
            count: picked.length,
            teams: this.state.data.recent_teams || [],
            preset: [...this.state.team],
            onPick: async (userIds) => {
                this.state.data = await this.orm.call("lab.station", "assign", [
                    picked,
                    userIds,
                    this.state.person,
                ]);
                this.clearPicks();
                from?.after([]);
                this.buzz(true);
                this.notification.add(
                    _t("%(count)s job(s) given to %(who)s.", {
                        count: picked.length,
                        who: this.namesOf(userIds),
                    }),
                    { type: "success" }
                );
            },
        });
    }

    /** Where the ticked jobs go next, counted: "Finishing 8 · Polishing 4". */
    goTo(cards) {
        const where = new Map();
        for (const card of cards) {
            const next = card.next_station || _t("the last step");
            where.set(next, (where.get(next) || 0) + 1);
        }
        return [...where.entries()].map(([name, n]) => `${name} ${n}`).join("  ·  ");
    }

    /**
     * The jobs ticked on the bench, each handed on to its own next step.
     * Asked first, with where they go: thirty jobs leaving the bench on one
     * stray tap is thirty Undo's.
     */
    async handPicked(from) {
        const cards = from ? from.cards : this.pickedCards;
        const ids = cards.map((c) => c.id);
        if (!ids.length || this.state.bulkBusy || (!from && this.state.pickKey !== "work")) {
            return;
        }
        const sure = await this.askConfirm({
            title: _t("Hand on %s job(s)?", ids.length),
            body: _t("Each goes on to its own next step: %s.", this.goTo(cards)),
            confirmLabel: _t("Hand on %s", ids.length),
            cancelLabel: _t("Not yet"),
        });
        if (sure) {
            await this.handMany(ids, false, false, from?.after);
        }
    }

    /**
     * Hand these on. The two questions one hand-over asks - whose work it
     * was, and at a bench that records it who finished it - come back ONCE for
     * all of them, and nothing has moved until both are answered.
     */
    async handMany(ids, team, finisher, after) {
        if (this.state.bulkBusy) {
            return;
        }
        this.state.bulkBusy = true;
        let answer;
        try {
            answer = await this.orm.call("lab.station", "handover_many", [
                ids, team || false, finisher || false, this.state.person]);
        } finally {
            this.state.bulkBusy = false;
        }
        if (answer.action === "needs_person" || answer.action === "needs_finisher") {
            const isFinisher = answer.action === "needs_finisher";
            this.dialog.add(DoingItDialog, {
                people: answer.people || [],
                canAssign: !!answer.can_assign,
                message: answer.message,
                stage: isFinisher ? "finisher" : "handover",
                teams: answer.teams || [],
                preset: [],
                heading: isFinisher ? _t("Who finished these?") : _t("Who did these?"),
                hint: isFinisher
                    ? _t("Tap the finishing technician — one tap names them on all of "
                         + "these and hands them on.")
                    : _t("Tap the technician who did the work — one tap names them on "
                         + "all of these and hands them on."),
                confirm: (who) => _t("%s — hand them on", who),
                onPick: async (userIds) => {
                    if (isFinisher) {
                        await this.handMany(ids, team, userIds[0], after);
                    } else {
                        await this.handMany(ids, userIds, finisher, after);
                    }
                },
            });
            return;
        }
        this.afterMany(answer, _t("%s job(s) handed on.", answer.done), after);
    }

    /**
     * A waiting job given to somebody before it is started. Nothing happens to
     * the job but the name: no acceptance, no clock. The scan that starts it
     * later finds it named and asks nobody. (client, 2026-12-16: "make some works
     * assigned to a technician that doesn't mean starting the work ... if the work
     * assigned then no need to ask technician name when doing scan to start work")
     */
    giveJob(card) {
        const given = (card.bench_team || []).map((p) => p.id);
        const job = card.production || card.name;
        this.dialog.add(DoingItDialog, {
            job: card,
            people: this.benchPeople,
            canAssign: !!this.state.data.can_assign,
            stage: "give",
            teams: this.state.data.recent_teams || [],
            preset: given,
            canClear: given.length > 0,
            onPick: async (userIds) => {
                this.state.data = await this.orm.call("lab.station", "assign", [
                    card.id,
                    userIds,
                    this.state.person,
                ]);
                this.buzz(true);
                this.notification.add(
                    userIds.length
                        ? _t("%(job)s given to %(who)s. Not started: scanning it starts it.", {
                              job,
                              who: this.namesOf(userIds),
                          })
                        : _t("%s is nobody's again: the scan will ask who.", job),
                    { type: userIds.length ? "success" : "info" }
                );
            },
        });
    }

    /** The names behind a list of ids, as a sentence wants them. */
    namesOf(userIds) {
        return userIds
            .map((id) => this.benchPeople.find((p) => p.id === id))
            .filter(Boolean)
            .map((p) => p.name)
            .join(", ") || _t("somebody");
    }

    async goToStation(stationId) {
        this.state.person = false;
        this.clearPicks();
        this.state.open = null;
        // the board given to one column was this bench's, not the next one's
        this.state.focus = null;
        await this.load(false, stationId || false);
        // A bench picked from far down the list of them opened its board
        // scrolled that far down too: the page is the same element.
        const page = this.rootRef();
        if (page) {
            page.scrollTop = 0;
        }
    }

    /** Ask which bench this is, in the floor's own language. (client, 2026-09-10) */
    openStationPicker() {
        const data = this.state.data;
        if (!data) {
            return;
        }
        this.dialog.add(StationPickDialog, {
            stations: data.stations,
            currentId: (data.workcenter && data.workcenter.id) || false,
            dayLabel: this.doneLabel,
            onPick: (stationId) => this.goToStation(stationId),
        });
    }

    /** The bench's own colour, the same hue the picker gives it. */
    get stationHue() {
        const id = this.state.data?.workcenter?.id || 0;
        return (id * 47) % 360;
    }

    stationInitials(name) {
        return (name || "")
            .split(/[\s/]+/)
            .filter(Boolean)
            .slice(0, 2)
            .map((w) => w[0].toUpperCase())
            .join("");
    }

    /**
     * What a job is CALLED in a message. The bench works by the number printed on the
     * job card, so every confirmation leads with it — a toast that said "VED (SCAN)
     * accepted" named a patient the reader cannot look up, while the number they had
     * just scanned went unmentioned. The sales order follows it, because that is the
     * reference the office and the doctor use for the same case. (client, 2026-08-29)
     */
    jobLabel(card) {
        const mo = card.production || card.name;
        return card.order ? `${mo} · ${card.order}` : mo;
    }

    // No `accept(card)` here any more: the card's Accept button is gone, and a
    // method with no caller is one somebody later assumes is wired to something.
    // Taking a job is a scan; `lab.station.accept` still exists server-side for
    // that path and for the tests. (client, 2026-09-12)
    async handover(card) {
        const where = card.next_station || _t("the next step");
        const label = this.jobLabel(card);
        if (!card.bench_user_id) {
            // Straight to the question — no round trip to be told what we can see.
            this.askDoingIt({
                job: card,
                people: (this.state.data.bench_people || []).filter((p) => p.id !== "none"),
                can_assign: !!this.state.data.can_assign,
                teams: this.state.data.recent_teams || [],
            });
            return;
        }
        await this.run(card, "handover",
                       _t("%(job)s handed on to %(where)s.", { job: label, where }));
    }

    /**
     * The "who did this?" popup. Picking a tile assigns the job and hands it on in
     * one server call, and the board is whatever comes back.
     *
     * `tray`: asked for a card of a tray (Scan many, a desk's hand scanner), and
     * only then is the answer offered as the people the rest of the tray goes to.
     * Asked for one job, it names that job and nothing else: an answer kept from a
     * single scan is how one person's name went on jobs nobody asked about.
     * (client, 2026-12-26)
     *
     * Settles once the popup is closed and any second question it led to (the
     * finisher) is answered too, so a run of scans can wait for it.
     */
    askDoingIt(ask, tray = false) {
        const job = ask.job;
        const handsOn = ask.stage !== "accepted";
        const isFinisher = ask.stage === "finisher";
        // The finisher's question, when this answer leads to one.
        let next = null;
        return new Promise((resolve) => {
            this.dialog.add(
                DoingItDialog,
                {
                    job,
                    people: ask.people || [],
                    canAssign: !!ask.can_assign,
                    message: ask.message,
                    stage: ask.stage || "handover",
                    teams: ask.teams || this.state.data?.recent_teams || [],
                    // A card of the tray has the tray's people ticked. A single
                    // job has nobody ticked: in "Working together" a tap ADDS a
                    // name, so a tray person ticked in advance stayed on a job
                    // somebody else did. (client, 2026-12-26)
                    preset: tray && !isFinisher ? [...this.state.team] : [],
                    // Naming who did it is the lead's call, so keeping the answer
                    // is too - and only for the tray.
                    canKeep: tray && !isFinisher && !!this.state.data?.can_assign,
                    onPick: async (userIds, keep) => {
                        const method = isFinisher
                            ? "assign_finisher_and_handover"
                            : handsOn
                            ? "assign_and_handover"
                            : "assign";
                        // One finisher; the work before it may have been several
                        // people's.
                        const who = isFinisher ? userIds[0] : userIds;
                        const answer = await this.orm.call("lab.station", method, [
                            job.id, who, this.state.person]);
                        if (keep && tray && !isFinisher) {
                            this.setTeam(userIds);
                        }
                        if (answer && answer.action === "needs_finisher") {
                            this.state.data = answer.board;
                            next = this.askDoingIt(answer, tray);
                            return;
                        }
                        if (await this.askOther(answer)) {
                            return;
                        }
                        const board = answer && answer.board ? answer.board : answer;
                        this.state.data = board;
                        this.buzz(true);
                        const name = this.namesOf(userIds);
                        const label = this.jobLabel(job);
                        this.notification.add(
                            isFinisher
                                ? _t("%(job)s: finished by %(who)s — handed on to %(next)s.", {
                                      job: label, who: name,
                                      next: job.next_station || _t("the last step"),
                                  })
                                : handsOn
                                ? _t("%(job)s: %(who)s — handed on to %(next)s.", {
                                      job: label, who: name,
                                      next: job.next_station || _t("the last step"),
                                  })
                                : _t("%(job)s: %(who)s.", { job: label, who: name }),
                            { type: "success" }
                        );
                    },
                },
                // However it closes - a tile, "Not now", Escape: a promise
                // resolved with another settles when that one does.
                { onClose: () => resolve(next) }
            );
        });
    }

    async undoScan(card) {
        if (this.state.busy) {
            return;
        }
        const label = this.jobLabel(card);
        const handed = !!card.handed_over_at;
        const question = handed
            ? _t("%(job)s was handed on. Take that back and put it on this bench again?",
                 { job: label })
            : _t("%(job)s was accepted here. Take that back and leave it waiting to be taken?",
                 { job: label });
        this.dialog.add(ConfirmationDialog, {
            title: _t("Undo that scan?"),
            body: question,
            confirmLabel: _t("Undo the scan"),
            cancelLabel: _t("Leave it"),
            confirm: async () => {
                this.state.busy = card.id;
                try {
                    const result = await this.orm.call("lab.station", "undo_scan", [
                        card.id, this.state.person]);
                    this.state.data = result.board;
                    this.buzz(true);
                    this.notification.add(result.message, { type: "success" });
                } finally {
                    this.state.busy = 0;
                }
            },
        });
    }

    async run(card, method, message) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = card.id;
        try {
            const result = await this.orm.call("lab.station", method, [card.id]);
            if (result.action === "needs_person" || result.action === "needs_finisher") {
                this.state.data = result.board;
                this.askDoingIt(result);
                return;
            }
            if (await this.askOther(result)) {
                return;
            }
            this.state.data = result.board || result;
            this.notification.add(message, { type: "success" });
        } finally {
            this.state.busy = 0;
        }
    }

    /** Send a job somewhere other than the next step — a rework, or a broken machine. */
    async sendElsewhere(card) {
        let code = null;
        if (this.canScan) {
            try {
                code = await scanBarcode(this.env);
            } catch {
                code = null;
            }
        }
        if (!code) {
            code = window.prompt(_t("Station code (printed under the QR):"));
        }
        if (!code) {
            return;
        }
        const result = await this.orm.call("lab.station", "move_by_scan", [
            card.id,
            code,
        ]);
        this.state.data = result.board;
        this.notification.add(result.message, {
            type: result.moved ? "success" : "info",
        });
    }

    openWorkorder(card) {
        // A job sent on stands at another bench now: this reader may see that
        // it waits there, not open that bench's own form.
        if (card.can_open === false) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "mrp.workorder",
            res_id: card.id,
            views: [[false, "form"]],
        });
    }
}

registry.category("actions").add("lab_station", LabStation);
