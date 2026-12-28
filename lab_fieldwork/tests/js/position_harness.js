// The position helper (static/src/js/position.js) run in Node with a fake clock and a
// fake phone - the way tests/test_position_js.py runs it. It answers one question:
// how long does a visit button wait for a position, and whose position does it take?
//
//     node position_harness.js <path to position.js>
//
// Exit 0 when every scenario ends as it should; the scenarios are at the bottom.
const fs = require("fs");
const vm = require("vm");
let src = fs.readFileSync(process.argv[2], "utf8");
src = src.replace(/^import .*$/gm, "").replace(/^export /gm, "");
src += "\n;globalThis.__position = { locate, offerPosition };";

function world({ placeCheck = true, permission = "granted" } = {}) {
    const clock = { now: Date.UTC(2026, 11, 28, 6, 0, 0) };
    const timers = [];
    class FakeDate extends Date {
        constructor(...a) { if (a.length) { super(...a); } else { super(clock.now); } }
        static now() { return clock.now; }
    }
    const phone = { asks: [] };
    const ctx = {
        Date: FakeDate, Math, JSON, Number, Promise, Array, Object, String, Boolean, Infinity, console,
        setTimeout: (fn, ms) => { timers.push({ fn, due: clock.now + ms }); return timers.length; },
        clearTimeout: (id) => { if (timers[id - 1]) { timers[id - 1].dead = true; } },
        window: { isSecureContext: true },
        navigator: {
            permissions: { query: async () => ({ state: permission }) },
            geolocation: {
                getCurrentPosition: (ok, bad, options) => { phone.asks.push({ ok, bad, options }); },
            },
        },
        session: { fw_place_check: placeCheck },
    };
    ctx.globalThis = ctx;
    vm.createContext(ctx);
    vm.runInContext(src, ctx);
    const settle = () => new Promise((resolve) => setImmediate(resolve));
    const api = {
        clock, phone, position: ctx.__position,
        /** Ask, and note when the answer comes. */
        async ask(purpose) {
            const asked = { at: clock.now, done: false, result: null, waited: null };
            ctx.__position.locate(purpose ? { purpose } : undefined).then((result) => {
                asked.done = true; asked.result = result; asked.waited = (clock.now - asked.at) / 1000;
            });
            await settle();
            return asked;
        },
        /** Let `seconds` pass: timers fire on time, promises settle after each. */
        async pass(seconds) {
            const end = clock.now + seconds * 1000;
            for (;;) {
                const next = timers.filter((t) => !t.dead && !t.ran && t.due <= end).sort((a, b) => a.due - b.due)[0];
                if (!next) { break; }
                clock.now = Math.max(clock.now, next.due); next.ran = true; next.fn();
                await settle();
            }
            clock.now = end;
            await settle();
        },
        /** The recorder holds this fix, taken `ageS` seconds ago. */
        hold(ageS, extra = {}) {
            const fix = { latitude: 11.25, longitude: 76.25, accuracy_m: 12, at: clock.now - ageS * 1000, ...extra };
            ctx.__position.offerPosition(() => ({ ...fix }));
        },
        /** The hardware answers: `kind` is "gps" or "network". */
        async answer(kind, accuracy = 10, lat = 11.5, lon = 76.5) {
            const wanted = kind === "gps";
            for (const ask of phone.asks.filter((a) => Boolean(a.options.enableHighAccuracy) === wanted && !a.answered)) {
                ask.answered = true;
                ask.ok({ coords: { latitude: lat, longitude: lon, accuracy }, timestamp: clock.now });
            }
            await settle();
        },
    };
    return api;
}

let failed = 0;
function check(name, ok, detail) {
    if (!ok) { failed += 1; }
    console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : " - " + detail}`);
}

(async () => {
    // --- the recorder's fix, taken with no wait and without asking the phone
    let w = world();
    w.hold(5);
    let a = await w.ask();
    check("a fresh fix in hand is taken at once",
        a.done && a.result.coords && a.result.coords.latitude === 11.25 && a.result.inHand && a.waited === 0 && w.phone.asks.length === 0,
        JSON.stringify([a, w.phone.asks.length]));

    w = world();
    w.hold(45);
    a = await w.ask();
    check("checked place: a fix of 45 s is too old, the phone is asked", !a.done && w.phone.asks.length === 2, JSON.stringify([a, w.phone.asks.length]));
    await w.pass(1);
    await w.answer("gps");
    check("... and its GPS answer is taken", a.done && a.result.coords.latitude === 11.5 && a.waited === 1, JSON.stringify(a));

    w = world();
    w.hold(45, { resting: true });
    a = await w.ask();
    check("checked place: the app at rest holds where the phone still is", a.done && a.result.inHand && w.phone.asks.length === 0, JSON.stringify(a));

    w = world({ placeCheck: false });
    w.hold(45);
    a = await w.ask();
    check("place not checked: a fix of 45 s will do", a.done && a.result.inHand && w.phone.asks.length === 0, JSON.stringify(a));

    w = world({ placeCheck: false });
    w.hold(200);
    a = await w.ask();
    check("place not checked: a fix of 200 s will not", !a.done && w.phone.asks.length === 2, JSON.stringify(a));

    w = world({ placeCheck: false });
    w.hold(20, { accuracy_m: 400 });
    a = await w.ask();
    check("a vague fix in hand is not taken", !a.done && w.phone.asks.length === 2, JSON.stringify(a));

    w = world();
    w.hold(5, { stale: true });
    a = await w.ask();
    check("a fix from before the page slept is not taken", !a.done && w.phone.asks.length === 2, JSON.stringify(a));

    w = world();
    w.hold(5, { at: 0 });
    a = await w.ask();
    check("a fix with no time on it is not taken", !a.done && w.phone.asks.length === 2, JSON.stringify(a));

    w = world({ placeCheck: false });
    w.hold(-600);
    a = await w.ask();
    check("a fix ten minutes ahead of the phone's clock is not taken", !a.done && w.phone.asks.length === 2, JSON.stringify(a));

    w = world();
    w.position.offerPosition(() => { throw new Error("bridge gone"); });
    a = await w.ask();
    check("a recorder that cannot answer is passed over", !a.done && w.phone.asks.length === 2, JSON.stringify(a));

    w = world({ permission: "denied" });
    w.hold(5);
    a = await w.ask();
    check("the app's fix is taken though the page itself may not ask", a.done && a.result.inHand, JSON.stringify(a));

    w = world({ permission: "denied" });
    a = await w.ask();
    check("with nothing in hand a blocked page says so", a.done && a.result.error === "denied", JSON.stringify(a));

    // --- nothing in hand: how long the phone is waited for
    w = world();
    a = await w.ask();
    await w.pass(1);
    await w.answer("network", 400);
    await w.pass(9);
    check("checked place: a vague network position is not taken while GPS may still come", !a.done, JSON.stringify(a));
    await w.pass(5);
    check("... until the 15 s are up", a.done && a.result.coords.accuracy === 400 && a.waited === 15, JSON.stringify(a));

    w = world();
    a = await w.ask();
    await w.pass(1);
    await w.answer("network", 60);
    await w.pass(6.5);
    check("checked place: a precise network position waits 8 s for GPS", !a.done, JSON.stringify(a));
    await w.pass(0.5);
    check("... and is then taken", a.done && a.waited === 8, JSON.stringify(a));

    w = world({ placeCheck: false });
    a = await w.ask();
    await w.pass(1);
    await w.answer("network", 400);
    await w.pass(1);
    check("place not checked: GPS is given a moment", !a.done, JSON.stringify(a));
    await w.pass(0.5);
    check("... and then any position will do (2.5 s, not 15)", a.done && a.result.coords.accuracy === 400 && a.waited === 2.5, JSON.stringify(a));

    w = world({ placeCheck: false });
    a = await w.ask();
    await w.pass(0.4);
    await w.answer("gps");
    check("place not checked: a GPS answer is taken the moment it comes", a.done && a.waited === 0.4, JSON.stringify(a));

    w = world({ placeCheck: false });
    a = await w.ask();
    await w.pass(3);
    await w.answer("network", 900);
    check("place not checked: a late network position is taken as it arrives", a.done && a.waited === 3, JSON.stringify(a));

    // --- the day's own rule is untouched by the setting
    w = world({ placeCheck: false });
    a = await w.ask("day");
    await w.pass(0.2);
    await w.answer("network", 900);
    check("starting the day still takes the first position that arrives", a.done && a.waited === 0.2, JSON.stringify(a));

    w = world();
    w.hold(240);
    a = await w.ask("day");
    check("starting the day takes a fix of four minutes in hand", a.done && a.result.inHand, JSON.stringify(a));

    process.exit(failed ? 1 : 0);
})();
