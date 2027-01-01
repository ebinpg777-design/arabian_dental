/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUpdateProps, proxy, signal, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { locate } from "@lab_fieldwork/js/position";

/**
 * Clinic / Doctor, picked with a thumb.
 *
 * The plain field on a phone is a search dialog over every clinic on the round:
 * type, wait, scroll a list of bare names. The executive nearly always wants one
 * of a handful - the clinics they starred, the ones they took cases at this week
 * - so those come first as large rows, and typing narrows every clinic of theirs
 * by name, place or phone as it is typed. The chosen clinic is a card that says
 * where it is, so the wrong DR. ANSALA is visible before the case is saved.
 * (client, 2026-11-27: "Provide an attractive easy widget for adding Clinic/Doctor")
 *
 * The search runs on the phone (client, 2026-12-30: "some delay in typing the
 * search"). The server answered each search at once, but every answer still had
 * to travel, and on mobile data the list trailed the thumb. A person's whole book
 * is a few hundred clinics: it is fetched once, kept for the session, and every
 * key pressed is answered from it - by words in any order, by words run together
 * ("citydental"), by initials ("cd"), by place or by the digits of the phone.
 */
const ROWS_QUIET = 4;       // nothing typed: a handful, the form below stays in reach
const ROWS_TYPED = 6;       // typed: the best few
const ROWS_MORE = 12;       // each "Show more"
const FRESH_MS = 60 * 1000;             // a book this young is used as it is
const KEEP_MS = 30 * 60 * 1000;         // an older one is shown while the new one comes
const WARM_MS = 10 * 60 * 1000;         // fetched ahead of use when older than this
const ROUTE_CHIPS_MAX = 5;

// ---------------------------------------------------------------- the book
const book = { rows: null, at: 0, pending: null };

/** Lower case, accents off, anything that is not a letter or a digit is a space. */
export function clean(text) {
    return (text || "")
        .toLowerCase()
        .normalize("NFKD")
        .replace(/[\u0300-\u036f]/g, "")
        .replace(/[^\p{L}\p{N}]+/gu, " ")
        .trim();
}

/** "DR." starts half the names and says nothing: it is never a word to match. */
function words(text) {
    return clean(text).split(" ").filter((w) => w && w !== "dr");
}

function prepare(row) {
    const name = words(row.name);
    row.key = {
        name: name.join(" "),
        run: name.join(""),
        initials: name.map((w) => w[0]).join(""),
        place: clean(row.place),
        route: clean(row.route),
        digits: (row.phone || "").replace(/\D+/g, ""),
    };
    return row;
}

/** null, or how well `row` answers every word typed - lower is better. */
export function rank(row, typed) {
    const key = row.key;
    let total = 0;
    for (const word of typed) {
        let score;
        if (key.name.startsWith(word)) {
            score = 0;
        } else if ((" " + key.name).includes(" " + word)) {
            score = 1;
        } else if (key.run.startsWith(word)) {
            score = 1;
        } else if (word.length > 1 && key.initials.startsWith(word)) {
            score = 2;
        } else if (key.name.includes(word)) {
            score = 3;
        } else if ((" " + key.place).includes(" " + word)) {
            score = 4;
        } else if (/^\d{3,}$/.test(word) && key.digits.includes(word)) {
            score = 4;
        } else if (key.place.includes(word) || key.route.includes(word) || key.run.includes(word)) {
            score = 5;
        } else {
            return null;
        }
        total += score;
    }
    return total;
}

/** The book's rows that answer `query`, best first. */
export function searchBook(rows, query) {
    const typed = words(query);
    if (!typed.length) {
        return rows;
    }
    // "dr a" asks for a doctor: the DR. names lead among equals
    const doctor = /(^| )dr( |$)/.test(clean(query));
    const found = [];
    for (const row of rows) {
        const score = rank(row, typed);
        if (score !== null) {
            found.push([score, row]);
        }
    }
    const titled = (row) => (doctor && /^dr\b/i.test(row.name) ? 0 : 1);
    found.sort(
        (a, b) =>
            a[0] - b[0] ||
            titled(a[1]) - titled(b[1]) ||
            Number(b[1].starred) - Number(a[1].starred) ||
            lately(a[1]) - lately(b[1]) ||
            a[1].name.localeCompare(b[1].name)
    );
    return found.map((pair) => pair[1]);
}

function lately(row) {
    return row.recent < 0 ? 999 : row.recent;
}

/** The name cut into [{text, hit}] so what was typed can be shown in it. */
export function marked(name, query) {
    const lower = (name || "").toLowerCase();
    const spans = [];
    for (const word of words(query)) {
        let at = (" " + lower).indexOf(" " + word);
        if (at < 0) {
            at = lower.indexOf(word);
        }
        if (at >= 0) {
            spans.push([at, at + word.length]);
        }
    }
    if (!spans.length) {
        return [{ text: name, hit: false }];
    }
    spans.sort((a, b) => a[0] - b[0]);
    const parts = [];
    let from = 0;
    for (const [start, end] of spans) {
        if (start < from) {
            continue;
        }
        if (start > from) {
            parts.push({ text: name.slice(from, start), hit: false });
        }
        parts.push({ text: name.slice(start, end), hit: true });
        from = end;
    }
    if (from < name.length) {
        parts.push({ text: name.slice(from), hit: false });
    }
    return parts;
}

/** Metres between two positions (the short-distance formula is plenty for a town). */
function metres(lat1, lon1, lat2, lon2) {
    const rad = Math.PI / 180;
    const x = (lon2 - lon1) * rad * Math.cos(((lat1 + lat2) / 2) * rad);
    const y = (lat2 - lat1) * rad;
    return Math.sqrt(x * x + y * y) * 6371000;
}

function fetchBook(orm) {
    if (!book.pending) {
        book.pending = orm.silent
            .call("lab.case", "clinic_book", [])
            .then((data) => {
                book.rows = (data.rows || []).map(prepare);
                book.at = Date.now();
                return book.rows;
            })
            .finally(() => {
                book.pending = null;
            });
    }
    return book.pending;
}

/**
 * Fetch the book ahead of its first use - a screen that leads to a search may call
 * this. Only when there is none, or an old one: the picker itself brings a book up
 * to date while it shows the one it has.
 */
export function warmClinicBook(orm) {
    if (!book.rows || Date.now() - book.at > WARM_MS) {
        fetchBook(orm).catch(() => {});
    }
}

// ---------------------------------------------------------------- the field
export class FwClinicPicker extends Component {
    static template = "lab_fieldwork.FwClinicPicker";
    props = useProps({ ...standardFieldProps, placeholder: t.string().optional() });
    inputRef = signal.ref();

    setup() {
        this.orm = useService("orm");
        this.ui = useService("ui");
        this.state = proxy({
            open: false, query: "", filter: "all", shown: ROWS_QUIET, cursor: -1,
            loading: false, failed: false, version: 0,
            near: null, locating: false, nearError: "",
        });
        onWillStart(() => {
            // not awaited: the form is drawn at once, the rows arrive into it. A form
            // whose clinic is already chosen needs the book for the card's second
            // line only, so an older book will do and nothing is asked for.
            if (this.open || !book.rows || Date.now() - book.at > WARM_MS) {
                this.loadBook();
            }
        });
        // "New" pressed inside a form, or the next record of a list: the form keeps
        // this picker and hands it another record. It starts over for that one.
        let shown = this.props.record;
        onWillUpdateProps((next) => {
            if (next.record === shown) {
                return;
            }
            shown = next.record;
            Object.assign(this.state, { open: false, query: "", filter: "all", shown: ROWS_QUIET, cursor: -1 });
            if (!next.readonly && !next.record.data[next.name]) {
                this.loadBook();
            }
        });
        onMounted(() => {
            if (this.open && !this.ui.isSmall) {
                this.focusInput();
            }
        });
    }

    /**
     * Whether the list is showing: when "Change" was tapped, and always while no
     * clinic is chosen yet. It is read from the record each time and not remembered:
     * a picker that remembered "closed" from a saved case stayed closed, and empty,
     * on the new case opened from it. (client, 2027-01-01: "unable to select the
     * customer")
     */
    get open() {
        return !this.props.readonly && (this.state.open || !this.value);
    }

    // ------------------------------------------------------------ data
    get value() {
        return this.props.record.data[this.props.name];
    }

    get chosenName() {
        return this.value ? this.value.display_name : "";
    }

    get rows() {
        void this.state.version;    // read: a new book or a star redraws the list
        return book.rows || [];
    }

    /** The chosen clinic's own row, for the card: where it is, its phone. */
    get chosen() {
        const id = this.value && this.value.id;
        return (id && this.rows.find((row) => row.id === id)) || null;
    }

    async loadBook(force = false) {
        const age = Date.now() - book.at;
        if (book.rows && !force && age < FRESH_MS) {
            return;
        }
        const usable = book.rows && age < KEEP_MS;
        this.state.loading = !usable;
        this.state.failed = false;
        try {
            await fetchBook(this.orm);
            this.state.version++;
        } catch {
            this.state.failed = !usable;
        } finally {
            this.state.loading = false;
        }
    }

    // ------------------------------------------------------------ the list
    get typed() {
        return this.state.query.trim();
    }

    get routes() {
        const names = [...new Set(this.rows.map((row) => row.route).filter(Boolean))].sort();
        return names.length > 1 && names.length <= ROUTE_CHIPS_MAX ? names : [];
    }

    get counts() {
        const rows = this.rows;
        return {
            all: rows.length,
            starred: rows.filter((row) => row.starred).length,
            recent: rows.filter((row) => row.recent >= 0).length,
        };
    }

    /** Every row the chips and the words leave, in the order shown. */
    get found() {
        const s = this.state;
        const near = s.filter === "near" && s.near ? `${s.near.latitude},${s.near.longitude}` : "";
        const key = [s.version, book.at, s.filter, this.typed, near].join("|");
        if (!this.memo || this.memo.key !== key) {
            this.memo = { key, rows: this.find() };
        }
        return this.memo.rows;
    }

    find() {
        const filter = this.state.filter;
        let rows = this.rows;
        if (filter === "starred") {
            rows = rows.filter((row) => row.starred);
        } else if (filter === "recent") {
            rows = rows.filter((row) => row.recent >= 0);
        } else if (filter.startsWith("route:")) {
            const route = filter.slice(6);
            rows = rows.filter((row) => row.route === route);
        }
        const near = filter === "near" ? this.state.near : null;
        if (near) {
            rows = rows.filter((row) => row.lat || row.lon);
        }
        if (this.typed) {
            rows = searchBook(rows, this.typed);
        }
        if (near) {
            const far = (row) => metres(near.latitude, near.longitude, row.lat, row.lon);
            return rows.map((row) => [far(row), row]).sort((a, b) => a[0] - b[0])
                .map(([distance, row]) => ({ ...row, distance }));
        }
        if (this.typed) {
            return rows;
        }
        if (filter === "recent") {
            return [...rows].sort((a, b) => a.recent - b.recent);
        }
        if (filter === "all") {
            // nothing typed: the starred, then the latest, then the book by name
            const first = rows.filter((row) => row.starred);
            const then = rows.filter((row) => !row.starred && row.recent >= 0)
                .sort((a, b) => a.recent - b.recent);
            const rest = rows.filter((row) => !row.starred && row.recent < 0);
            return [...first, ...then, ...rest];
        }
        return rows;
    }

    get shownRows() {
        return this.found.slice(0, this.state.shown);
    }

    get hiddenCount() {
        return Math.max(0, this.found.length - this.state.shown);
    }

    get countText() {
        const found = this.found.length;
        const all = this.rows.length;
        if (!all) {
            return "";
        }
        return found === all ? _t("%s clinics", all) : _t("%(found)s of %(all)s clinics", { found, all });
    }

    get emptyText() {
        if (this.state.loading || this.state.failed || this.found.length) {
            return "";
        }
        if (this.state.filter === "near" && this.state.nearError) {
            return this.state.nearError;
        }
        if (this.typed) {
            return _t("No clinic of yours matches “%s”.", this.typed);
        }
        if (this.state.filter === "near") {
            return _t("None of your clinics has a place on the map yet.");
        }
        if (this.state.filter === "starred") {
            return _t("No starred clinic yet. Tap the star on a clinic to keep it here.");
        }
        return _t("No clinic on your routes yet.");
    }

    nameParts(row) {
        return marked(row.name, this.typed);
    }

    distanceText(row) {
        const m = row.distance;
        if (m === undefined || m === null) {
            return "";
        }
        return m < 1000 ? _t("%s m", Math.round(m / 10) * 10) : _t("%s km", (m / 1000).toFixed(1));
    }

    todayText(row) {
        return { done: _t("Visited today"), open: _t("At the clinic now"), planned: _t("Planned today") }[row.today] || "";
    }

    // ------------------------------------------------------------ typing
    resetList() {
        this.state.shown = this.typed ? ROWS_TYPED : ROWS_QUIET;
        this.state.cursor = this.typed ? 0 : -1;
    }

    onInput(ev) {
        this.state.query = ev.target.value;
        this.resetList();
        // a clinic added a minute ago is not in an older book: look again, once
        if (this.typed && !this.found.length && Date.now() - book.at > 20000 && !book.pending) {
            this.loadBook(true);
        }
    }

    onKeydown(ev) {
        const rows = this.shownRows;
        if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
            ev.preventDefault();
            const step = ev.key === "ArrowDown" ? 1 : -1;
            const next = this.state.cursor + step;
            this.state.cursor = Math.max(0, Math.min(rows.length - 1, next));
        } else if (ev.key === "Enter") {
            ev.preventDefault();
            ev.stopPropagation();
            const row = rows[Math.max(0, this.state.cursor)];
            if (row && (this.typed || this.state.cursor >= 0)) {
                this.pick(row);
            }
        } else if (ev.key === "Escape" && this.value) {
            ev.stopPropagation();
            this.closePicker();
        }
    }

    clearQuery() {
        this.state.query = "";
        this.resetList();
        this.focusInput();
    }

    showMore() {
        this.state.shown += ROWS_MORE;
    }

    focusInput() {
        const input = this.inputRef();
        if (input) {
            input.focus();
        }
    }

    // ------------------------------------------------------------ chips
    async setFilter(filter) {
        this.state.filter = filter;
        this.resetList();
        if (filter === "near") {
            await this.findMe();
        }
    }

    /** Where the phone is, for "Near me". Asked for only when the chip is tapped. */
    async findMe() {
        if (this.state.locating) {
            return;
        }
        this.state.locating = true;
        this.state.nearError = "";
        try {
            const found = await locate({ purpose: "mark" });
            if (found && found.coords) {
                this.state.near = {
                    latitude: found.coords.latitude,
                    longitude: found.coords.longitude,
                };
            } else {
                this.state.near = null;
                this.state.nearError = _t("The phone could not give its position. Type the clinic's name instead.");
            }
        } finally {
            this.state.locating = false;
        }
    }

    // ------------------------------------------------------------ choosing
    openPicker() {
        if (this.props.readonly) {
            return;
        }
        this.state.open = true;
        this.resetList();
        this.loadBook();
        setTimeout(() => this.focusInput());
    }

    closePicker() {
        if (this.value) {
            this.state.open = false;
            this.state.query = "";
        }
    }

    async pick(row) {
        this.state.open = false;
        this.state.query = "";
        await this.props.record.update({
            [this.props.name]: { id: row.id, display_name: row.name },
        });
    }

    async toggleStar(row, ev) {
        ev.stopPropagation();
        const starred = await this.orm.call("lab.clinic.favourite", "toggle", [row.id]);
        const own = this.rows.find((r) => r.id === row.id);
        if (own) {
            own.starred = starred;
        }
        this.state.version++;
    }
}

export const fwClinicPicker = {
    component: FwClinicPicker,
    displayName: _t("Clinic picker"),
    supportedTypes: ["many2one"],
    extractProps: ({ placeholder }) => ({ placeholder: placeholder || undefined }),
};
registry.category("fields").add("fw_clinic", fwClinicPicker);
