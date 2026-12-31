/** @odoo-module **/

import { proxy } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { RPCError } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { session } from "@web/session";

/**
 * Expenses on their way to the server.
 *
 * An expense is written on the phone first and sent from there, so that entering one
 * never waits for the signal. Each carries a token of its own: one whose answer was
 * lost is sent again and is still one expense. It lives in the web client, not in the
 * sheet, so what was entered at a clinic without signal goes when the signal is back,
 * whatever screen is open by then.
 */

const RETRY_MIN = 15000;
const RETRY_MAX = 10 * 60000;
// A request the signal swallowed is given up after this and tried again.
const SEND_MS = 60000;
const STORE = "waiting";

function openStore(name) {
    return new Promise((resolve, reject) => {
        const request = indexedDB.open(name, 1);
        request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "token" });
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
    });
}

function inStore(db, mode, act) {
    return new Promise((resolve, reject) => {
        const transaction = db.transaction(STORE, mode);
        const request = act(transaction.objectStore(STORE));
        transaction.oncomplete = () => resolve(request.result);
        transaction.onerror = transaction.onabort = () => reject(transaction.error);
    });
}

function newToken() {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    return [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

export class FieldExpenses {
    constructor(orm) {
        this.orm = orm;
        this.key = `lab_field_expense.${session.db}.${user.userId}`;
        this.state = proxy({
            // what the server last said: kept, so the sheet opens without signal
            sheet: this.read("sheet"),
            waiting: [],        // entered and not yet with the server, newest first
            sending: "",        // the token on its way now
            offline: false,     // the last try did not get through
            kept: true,         // the phone can keep them when the app is closed
        });
        // An amount half typed when the sheet was closed is there when it opens again.
        this.form = null;
        this.delay = RETRY_MIN;
        this.ready = this.start();
    }

    read(name) {
        try {
            return JSON.parse(localStorage.getItem(`${this.key}.${name}`));
        } catch {
            return null;
        }
    }

    write(name, value) {
        try {
            localStorage.setItem(`${this.key}.${name}`, JSON.stringify(value));
        } catch {
            // full or refused: it is only a copy
        }
    }

    async start() {
        try {
            this.db = await openStore(this.key);
            const rows = await inStore(this.db, "readonly", (store) => store.getAll());
            this.state.waiting = rows.sort((a, b) => b.at - a.at);
        } catch {
            this.db = null;
            this.state.kept = false;
        }
        window.addEventListener("online", () => this.flush());
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") {
                this.flush();
            }
        });
        this.flush();
    }

    async keep(entry) {
        if (this.db) {
            try {
                await inStore(this.db, "readwrite", (store) => store.put(entry));
            } catch {
                this.state.kept = false;
            }
        }
    }

    async forget(token) {
        this.state.waiting = this.state.waiting.filter((entry) => entry.token !== token);
        if (this.db) {
            try {
                await inStore(this.db, "readwrite", (store) => store.delete(token));
            } catch {
                // sent again at the worst, and recognised by its token
            }
        }
    }

    take(sheet) {
        this.state.sheet = sheet;
        this.write("sheet", sheet);
    }

    /** One expense, new or corrected while still on the phone -> its token. */
    async add(values, token) {
        await this.ready;
        const old = this.state.waiting.find((entry) => entry.token === token);
        const entry = { ...values, token: token || newToken(), at: old ? old.at : Date.now(), error: "" };
        await this.keep(entry);
        this.state.waiting = [entry, ...this.state.waiting.filter((row) => row.token !== entry.token)]
            .sort((a, b) => b.at - a.at);
        this.flush();
        return entry.token;
    }

    /** Take back one just added, wherever it has got to. */
    async undo(token) {
        if (this.state.sending === token) {
            await this.running;
        }
        const row = this.rowOf(token);
        if (row) {
            this.take(await this.orm.call("lab.field.expense", "remove", [row.id]));
        }
        await this.forget(token);
    }

    rowOf(token) {
        for (const day of (this.state.sheet && this.state.sheet.days) || []) {
            const row = day.rows.find((one) => one.token === token);
            if (row) {
                return row;
            }
        }
        return null;
    }

    /** Send what waits, oldest first, one at a time. */
    flush() {
        if (!this.running) {
            this.running = this.sendAll().finally(() => {
                this.running = null;
            });
        }
        return this.running;
    }

    async sendAll() {
        clearTimeout(this.timer);
        for (;;) {
            const entry = [...this.state.waiting].reverse().find((row) => !row.error);
            if (!entry) {
                this.state.offline = false;
                this.delay = RETRY_MIN;
                return;
            }
            this.state.sending = entry.token;
            try {
                const sheet = await this.send(entry);
                this.take(sheet);
                this.state.offline = false;
                this.delay = RETRY_MIN;
                await this.forget(entry.token);
            } catch (error) {
                const said = this.refusal(error);
                if (said) {
                    // the server read it and said no: it waits for its owner
                    const refused = { ...entry, error: said };
                    this.state.waiting = this.state.waiting.map(
                        (row) => (row.token === entry.token ? refused : row));
                    await this.keep(refused);
                    continue;
                }
                this.state.offline = true;
                this.timer = setTimeout(() => this.flush(), this.delay);
                this.delay = Math.min(this.delay * 2, RETRY_MAX);
                return;
            } finally {
                this.state.sending = "";
            }
        }
    }

    send(entry) {
        const { token, product_id, amount, date, note, place, bill } = entry;
        const sent = this.orm.silent.call("lab.field.expense", "save", [
            { token, product_id, amount, date, note, place, receipt: bill || false }]);
        let timer;
        const late = new Promise((resolve, reject) => {
            timer = setTimeout(() => reject(new Error("late")), SEND_MS);
        });
        return Promise.race([sent, late]).finally(() => clearTimeout(timer));
    }

    /** What the server refused, in its own words; nothing for a fault of the way. */
    refusal(error) {
        const name = (error instanceof RPCError && error.exceptionName) || "";
        if (/^odoo\.exceptions\.(UserError|ValidationError|AccessError|MissingError)$/.test(name)) {
            return (error.data && error.data.message) || _t("The office's system did not take it.");
        }
        return "";
    }

    /** The sheet as it stands on the server; quietly the kept copy without signal. */
    async refresh() {
        await this.ready;
        try {
            this.take(await this.orm.silent.call("lab.field.expense", "sheet", []));
            this.state.offline = false;
        } catch (error) {
            if (error instanceof RPCError) {
                throw error;
            }
            this.state.offline = true;
        }
    }
}

registry.category("services").add("lab_field_expenses", {
    dependencies: ["orm"],
    start(env, { orm }) {
        return new FieldExpenses(orm);
    },
});
