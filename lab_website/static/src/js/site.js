/** @odoo-module */
/*
 * The public site's behaviour, as Odoo public interactions so they start and stop with
 * the page (and stay out of the way in the website editor). Nothing here is needed for
 * the page to read: every section renders complete without JavaScript, and these only
 * add the motion - what arrives as it is scrolled to, the counting numbers, the line
 * along the header that says how far down the page is, the phone's action bar tucking
 * itself away, the marquee loop, the story player, the work wall and its viewer, the
 * service panels, the case journey, the scan-to-seat steps, the marks under the rows
 * that swipe, the case slip, the services page's row of chips, the technology page's line and the
 * academy's programme picker.
 *
 * Two classes on <html>, set by the page's head before anything is drawn, say what the
 * stylesheet may hide: `o_lab_js` (the widgets are driven from here) and
 * `o_lab_motion` (things may arrive; absent for a visitor who asked for less motion).
 * This file answers with `o_lab_live`; if that never comes, the head takes both back
 * and the page stands as written.
 */
import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

const root = document.documentElement;

// The head waits for this. If the script comes very late the head has already taken
// `o_lab_js` back: the widgets get it again, but nothing that has since been shown
// goes away to arrive a second time (`o_lab_motion` stays off).
root.classList.add("o_lab_live", "o_lab_js");

const reduceMotion = () =>
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Whether things may arrive: script is here and the visitor has not asked for less. */
const motionOn = () => root.classList.contains("o_lab_motion");

const clamp = (n, low, high) => Math.min(high, Math.max(low, n));

/* Run `fn` once on the next frame however many times it is asked for before then.
   Returns the asker, with `cancel()`. For scroll, resize and pointer handlers: raw
   requestAnimationFrame, because the interaction's own helper repaints its dynamic
   content every time. */
function onNextFrame(fn) {
    let frame = 0;
    const ask = () => {
        if (!frame) {
            frame = window.requestAnimationFrame(() => {
                frame = 0;
                fn();
            });
        }
    };
    ask.cancel = () => window.cancelAnimationFrame(frame);
    return ask;
}

/*
 * The page as a whole: writes how far down the page is on the header (its red line),
 * keeps the header's foot where sticky things can read it, tucks the phone's action
 * bar away while it would be in the way, and glides to a place on the same page
 * instead of jumping to it.
 */
export class LabPage extends Interaction {
    static selector = "#wrapwrap";

    start() {
        this.header = this.el.querySelector(":scope > header");
        this.dock = this.el.querySelector(":scope > .o_lab_dock");
        this.foot = -1;
        this.size = -1;
        const measure = onNextFrame(() => this.measure());
        this.addListener(window, "scroll", measure, { passive: true });
        this.addListener(window, "resize", measure);
        if (this.header) {
            // the header changes height without the page moving, as it tightens
            this.addListener(this.header, "transitionend", measure);
        }
        this.registerCleanup(() => {
            measure.cancel();
            root.style.removeProperty("--lab-header-h");
            root.style.removeProperty("--lab-header-size");
            if (this.header) {
                this.header.style.removeProperty("--lab-progress");
            }
        });
        this.measure();

        if (this.dock) {
            this.buttonsSeen = this.dock.classList.contains("is-away");
            this.typing = false;
            // the page's own pair of buttons (the home hero): while they are in view
            // the bar would only say the same thing twice
            const buttons = this.el.querySelector(".o_lab_hero2 .o_lab_cta");
            if (buttons && "IntersectionObserver" in window) {
                const observer = new IntersectionObserver((entries) => {
                    this.buttonsSeen = entries[entries.length - 1].isIntersecting;
                    this.paintDock();
                });
                observer.observe(buttons);
                this.registerCleanup(() => observer.disconnect());
            } else {
                this.buttonsSeen = false;
            }
            // a field being typed in: the keyboard is up, and the bar would sit on it
            const isField = (el) =>
                el && el.matches && el.matches("input:not([type=checkbox]):not([type=radio]):not([type=hidden]), textarea, select");
            this.addListener(document, "focusin", (ev) => {
                this.typing = isField(ev.target);
                this.paintDock();
            });
            this.addListener(document, "focusout", () => {
                this.typing = false;
                this.paintDock();
            });
            this.paintDock();
        }

        this.addListener(this.el, "click", (ev) => this.onClick(ev));
        // A page opened at a place (/services#implants): the browser has gone there
        // on its own, measured the same short way - go again. Not on a reload or a
        // step back, where the browser puts the page where it was left.
        const [arrival] = window.performance.getEntriesByType ? window.performance.getEntriesByType("navigation") : [];
        const place = this.place(window.location.hash);
        if (place && arrival && arrival.type === "navigate") {
            this.waitForTimeout(() => this.glide(place, "auto"), 80);
        }
    }

    /* The element a `#name` points at, when it is one this page glides to: a place in
       the lab's own pages. Odoo does the same for its own anchors - the ones marked
       `data-anchor`, the header among them - and those, like every place on a page
       this module did not write (the portal, the login), are left alone. */
    place(hash) {
        let id = (hash || "").slice(1);
        try {
            id = decodeURIComponent(id);
        } catch {
            // a stray % in the address: take it as written
        }
        const target = id ? document.getElementById(id) : null;
        return target && !target.dataset.anchor && target.closest(".o_lab") ? target : null;
    }

    /* Scroll to a place, stopping clear of the header (the stylesheet's scroll margin).
       Measured on the page as it is laid out, not as it is drawn: a section still
       waiting to arrive sits a little lower than it will, and a jump measured to
       that stops short and leaves the heading under the header. */
    glide(target, behavior) {
        let top = 0;
        for (let el = target; el; el = el.offsetParent) {
            top += el.offsetTop + (el === target ? 0 : el.clientTop);
        }
        const margin = parseFloat(getComputedStyle(target).scrollMarginTop) || 0;
        window.scrollTo({ top: Math.max(0, top - margin), behavior });
    }

    measure() {
        if (!this.header) {
            return;
        }
        const room = Math.max(1, root.scrollHeight - window.innerHeight);
        this.header.style.setProperty("--lab-progress", clamp(window.scrollY / room, 0, 1).toFixed(4));
        // The header's foot while it is stuck to the window (nothing while it is part
        // of the page and scrolls away), for what sticks under it; and its height at
        // rest, for how far short of a heading a jump should stop.
        const stuck = this.header.classList.contains("o_header_affixed");
        const foot = stuck ? Math.max(0, Math.round(this.header.getBoundingClientRect().bottom)) : 0;
        if (foot !== this.foot) {
            this.foot = foot;
            root.style.setProperty("--lab-header-h", `${foot}px`);
        }
        const size = Math.round(this.header.offsetHeight);
        if (size > this.size) {
            this.size = size;
            root.style.setProperty("--lab-header-size", `${size}px`);
        }
    }

    paintDock() {
        this.dock.classList.toggle("is-away", Boolean(this.buttonsSeen || this.typing));
    }

    /* A link to a place on this page glides there instead of jumping. */
    onClick(ev) {
        const link = ev.target.closest ? ev.target.closest("a[href^='#']") : null;
        if (!link || ev.defaultPrevented || ev.button || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) {
            return;
        }
        const ours = !link.dataset.bsToggle && link.closest(".o_lab, .o_lab_dock");
        const target = ours ? this.place(link.getAttribute("href")) : null;
        if (!target) {
            return;
        }
        ev.preventDefault();
        this.glide(target, reduceMotion() ? "auto" : "smooth");
        window.history.replaceState(window.history.state, "", link.getAttribute("href"));
    }
}

/*
 * What arrives as it is scrolled to: every `.o_lab_reveal` in the page, watched by one
 * observer. Things that come into view together follow one another - top to bottom,
 * left to right - unless the template already said how long each waits (`--d`).
 */
export class LabReveal extends Interaction {
    static selector = "#wrapwrap > main";

    setup() {
        const all = [...this.el.querySelectorAll(".o_lab_reveal")];
        const show = (el) => el.classList.add("is-in");
        if (!all.length) {
            return;
        }
        if (!motionOn() || !("IntersectionObserver" in window)) {
            all.forEach(show);
            return;
        }
        const staggered = [];
        const observer = new IntersectionObserver(
            (entries) => {
                const arriving = entries.filter((entry) => entry.isIntersecting);
                arriving.sort(
                    (a, b) =>
                        a.boundingClientRect.top - b.boundingClientRect.top ||
                        a.boundingClientRect.left - b.boundingClientRect.left
                );
                let turn = 0;
                for (const { target } of arriving) {
                    if (!target.style.getPropertyValue("--d")) {
                        if (turn) {
                            target.style.setProperty("--d", `${Math.min(turn, 7) * 70}ms`);
                            staggered.push(target);
                        }
                        turn++;
                    }
                    show(target);
                    observer.unobserve(target);
                }
            },
            { rootMargin: "0px 0px -8% 0px", threshold: 0.08 }
        );
        all.forEach((el) => observer.observe(el));
        this.registerCleanup(() => {
            observer.disconnect();
            all.forEach(show);
            staggered.forEach((el) => el.style.removeProperty("--d"));
        });
    }
}

/* A number counts up from zero the first time it is seen. `data-lab-decimals` keeps
   that many places (a rating), `data-lab-wait` holds the start back (the hero's
   figures, which arrive a moment after the page). The figure keeps the width of its
   last value while it counts, so nothing beside it moves. */
export class LabCounter extends Interaction {
    static selector = "[data-lab-count]";

    setup() {
        const target = parseFloat(this.el.dataset.labCount);
        if (isNaN(target)) {
            return;
        }
        this.decimals = parseInt(this.el.dataset.labDecimals) || 0;
        const done = () => {
            this.el.textContent = this.format(target);
            this.el.style.minWidth = "";
        };
        if (!motionOn() || !("IntersectionObserver" in window)) {
            done();
            return;
        }
        this.el.textContent = this.format(target);
        const width = this.el.getBoundingClientRect().width;
        if (width) {
            this.el.style.minWidth = `${Math.ceil(width)}px`;
        }
        this.el.textContent = this.format(0);
        const observer = new IntersectionObserver((entries) => {
            if (entries.some((e) => e.isIntersecting)) {
                observer.disconnect();
                const wait = parseInt(this.el.dataset.labWait) || 0;
                if (wait) {
                    this.waitForTimeout(() => this.run(target, done), wait);
                } else {
                    this.run(target, done);
                }
            }
        }, { threshold: 0.5 });
        observer.observe(this.el);
        this.registerCleanup(() => {
            observer.disconnect();
            window.cancelAnimationFrame(this.frame);
            done();
        });
    }

    format(n) {
        return n.toLocaleString("en-IN", {
            minimumFractionDigits: this.decimals,
            maximumFractionDigits: this.decimals,
        });
    }

    run(target, done) {
        const duration = 1400;
        const start = performance.now();
        const tick = () => {
            const t = Math.min(1, (performance.now() - start) / duration);
            const eased = 1 - Math.pow(1 - t, 3);
            if (t < 1) {
                this.el.textContent = this.format(target * eased);
                this.frame = window.requestAnimationFrame(tick);
            } else {
                done();
            }
        };
        this.frame = window.requestAnimationFrame(tick);
    }
}

/* The track is duplicated once so a translateX(-100%) loop has no seam. */
export class LabMarquee extends Interaction {
    static selector = ".o_lab_marquee";

    setup() {
        const track = this.el.querySelector(".o_lab_marquee_track");
        if (!track || track.dataset.labDoubled) {
            return;
        }
        track.dataset.labDoubled = "1";
        const clone = track.cloneNode(true);
        clone.setAttribute("aria-hidden", "true");
        this.insert(clone, this.el, "beforeend");
        this.registerCleanup(() => delete track.dataset.labDoubled);
    }
}

/* A horizontal rail: the arrows scroll by one card; the track itself snaps. */
export class LabRail extends Interaction {
    static selector = ".o_lab_rail";
    dynamicContent = {
        ".o_lab_rail_prev": { "t-on-click": () => this.scrollBy(-1) },
        ".o_lab_rail_next": { "t-on-click": () => this.scrollBy(1) },
    };

    scrollBy(direction) {
        const track = this.el.querySelector(".o_lab_rail_track");
        const item = track && track.querySelector(".o_lab_rail_item");
        if (!track || !item) {
            return;
        }
        const gap = parseFloat(getComputedStyle(track).columnGap || getComputedStyle(track).gap) || 16;
        track.scrollBy({ left: direction * (item.getBoundingClientRect().width + gap), behavior: "smooth" });
    }
}

/*
 * The base of every self-advancing widget here (story, journey, steps): an index, a
 * clock that moves it on, and the manners - it waits while off screen or in a hidden
 * tab, stops while the pointer or the keyboard is on it, and does not move at all for
 * a visitor who asked for less motion. `progress(t)` is called every frame with how
 * far through the current item the clock is (0 to 1); `show(i)` when the item changes.
 * Subclasses call `setupCycler` from `start()`: Odoo 20 only lets an interaction add
 * listeners once it has started.
 */
class LabCycler extends Interaction {
    count = 0;
    index = 0;
    elapsed = 0;
    held = false;       // pointer or focus on it
    stopped = false;    // the visitor pressed pause, or picked an item by hand
    visible = false;

    get interval() {
        return parseInt(this.el.dataset.interval) || 4000;
    }

    setupCycler(count) {
        this.count = count;
        if (count < 2) {
            return;
        }
        this.addListener(this.el, "pointerenter", () => (this.held = true));
        this.addListener(this.el, "pointerleave", () => (this.held = false));
        this.addListener(this.el, "focusin", () => (this.held = true));
        this.addListener(this.el, "focusout", () => (this.held = false));
        if (reduceMotion()) {
            this.stopped = true;
        }
        if ("IntersectionObserver" in window) {
            const observer = new IntersectionObserver((entries) => {
                this.visible = entries.some((e) => e.isIntersecting);
            }, { threshold: 0.25 });
            observer.observe(this.el);
            this.registerCleanup(() => observer.disconnect());
        } else {
            this.visible = true;
        }
        let last = performance.now();
        let frame;
        const tick = (now) => {
            const dt = Math.min(100, now - last);
            last = now;
            if (!this.stopped && !this.held && this.visible && !document.hidden) {
                this.elapsed += dt;
                if (this.elapsed >= this.interval) {
                    this.go(this.index + 1, true);
                }
            }
            this.progress(Math.min(1, this.elapsed / this.interval));
            frame = window.requestAnimationFrame(tick);
        };
        frame = window.requestAnimationFrame(tick);
        this.registerCleanup(() => window.cancelAnimationFrame(frame));
    }

    go(i, auto = false) {
        if (!this.count) {
            return;
        }
        this.index = ((i % this.count) + this.count) % this.count;
        this.elapsed = 0;
        if (!auto) {
            this.stopped = true;
        }
        this.show(this.index);
        this.progress(0);
    }

    show() {}
    progress() {}
}

/* The story player in the home hero. */
export class LabStory extends LabCycler {
    static selector = ".o_lab_story";

    start() {
        this.frames = [...this.el.querySelectorAll(".o_lab_story_frame")];
        this.bars = [...this.el.querySelectorAll(".o_lab_story_bars > span")];
        this.pauseBtn = this.el.querySelector(".o_lab_story_pause");
        this.setupCycler(this.frames.length);
        // Tapping on, back, and the pause button keep the clock going (it is a story,
        // not a slideshow you stop by touching it), unlike the journey and the steps.
        this.addListener(this.el.querySelector(".o_lab_story_next"), "click", () => this.go(this.index + 1, true));
        this.addListener(this.el.querySelector(".o_lab_story_prev"), "click", () => this.go(this.index - 1, true));
        if (this.pauseBtn) {
            this.addListener(this.pauseBtn, "click", () => this.togglePause());
            if (this.stopped) {
                this.paintPause();
            }
        }
        // Press and hold to look closer, as on Instagram.
        this.addListener(this.el, "pointerdown", () => (this.held = true));
        this.addListener(this.el, "pointerup", () => (this.held = false));
        this.addListener(this.el, "keydown", (ev) => {
            if (ev.key === "ArrowRight") {
                this.go(this.index + 1, true);
            } else if (ev.key === "ArrowLeft") {
                this.go(this.index - 1, true);
            }
        });
        this.registerCleanup(() => this.show(0));
        this.setupDepth();
    }

    /* The deck leans a little toward the pointer: `--px` and `--py`, from -1 to 1 over
       the hero, which the stylesheet turns into a few pixels. A mouse only. */
    setupDepth() {
        const hero = this.el.closest(".o_lab_hero2");
        if (!hero || !motionOn() || !(window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches)) {
            return;
        }
        let x = 0;
        let y = 0;
        const paint = onNextFrame(() => {
            this.el.style.setProperty("--px", x.toFixed(3));
            this.el.style.setProperty("--py", y.toFixed(3));
        });
        this.addListener(hero, "pointermove", (ev) => {
            const box = hero.getBoundingClientRect();
            x = clamp(((ev.clientX - box.left) / box.width) * 2 - 1, -1, 1);
            y = clamp(((ev.clientY - box.top) / box.height) * 2 - 1, -1, 1);
            paint();
        });
        this.addListener(hero, "pointerleave", () => {
            x = 0;
            y = 0;
            paint();
        });
        this.registerCleanup(() => {
            paint.cancel();
            this.el.style.removeProperty("--px");
            this.el.style.removeProperty("--py");
        });
    }

    togglePause() {
        this.stopped = !this.stopped;
        this.paintPause();
    }

    paintPause() {
        const icon = this.pauseBtn.querySelector("i");
        icon.className = this.stopped ? "fa fa-play" : "fa fa-pause";
        this.pauseBtn.setAttribute("aria-label", this.stopped ? "Play the photographs" : "Pause the photographs");
    }

    show(i) {
        this.frames.forEach((f, k) => f.classList.toggle("is-on", k === i));
        this.bars.forEach((b, k) => {
            b.classList.toggle("is-done", k < i);
            b.firstElementChild.style.width = k < i ? "100%" : "0%";
        });
    }

    progress(t) {
        const bar = this.bars[this.index];
        if (bar) {
            bar.firstElementChild.style.width = `${t * 100}%`;
        }
    }
}

/* The five case stages: a case moves along the line on its own; tap a stage to read it. */
export class LabJourney extends LabCycler {
    static selector = ".o_lab_journey";

    start() {
        this.stops = [...this.el.querySelectorAll(".o_lab_journey_stop")];
        this.panels = [...this.el.querySelectorAll(".o_lab_journey_panel")];
        this.line = this.el.querySelector(".o_lab_journey_line");
        this.setupCycler(this.stops.length);
        this.stops.forEach((stop, k) => this.addListener(stop, "click", () => this.go(k)));
        this.addListener(this.el.querySelector(".o_lab_journey_track"), "keydown", (ev) => {
            if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
                ev.preventDefault();
                this.go(this.index + (ev.key === "ArrowRight" ? 1 : -1));
                this.stops[this.index].focus();
            }
        });
        this.show(0);
        this.registerCleanup(() => this.show(0));
    }

    show(i) {
        this.stops.forEach((s, k) => {
            s.classList.toggle("is-on", k === i);
            s.classList.toggle("is-done", k < i);
            s.setAttribute("aria-selected", k === i ? "true" : "false");
            s.tabIndex = k === i ? 0 : -1;
        });
        this.panels.forEach((p, k) => p.classList.toggle("is-on", k === i));
        if (this.line && this.count > 1) {
            this.line.style.setProperty("--p", `${(i / (this.count - 1)) * 100}%`);
        }
    }
}

/* From scan to seat: the steps on the left drive the photograph on the right. */
export class LabSteps extends LabCycler {
    static selector = ".o_lab_steps2";

    start() {
        this.tabs = [...this.el.querySelectorAll(".o_lab_step2")];
        const scope = this.el.closest("section") || document;
        this.images = [...scope.querySelectorAll(".o_lab_steps2_view img")];
        this.counter = scope.querySelector(".o_lab_steps2_count b");
        this.setupCycler(this.tabs.length);
        this.tabs.forEach((tab, k) => this.addListener(tab, "click", () => this.go(k)));
        this.registerCleanup(() => this.show(0));
    }

    show(i) {
        this.tabs.forEach((t, k) => {
            t.classList.toggle("is-on", k === i);
            t.setAttribute("aria-selected", k === i ? "true" : "false");
            const bar = t.querySelector(".o_lab_step2_bar b");
            if (bar) {
                bar.style.width = "0%";
            }
        });
        for (const img of this.images) {
            img.classList.toggle("is-on", parseInt(img.dataset.i) === i);
        }
        if (this.counter) {
            this.counter.textContent = String(i + 1).padStart(2, "0");
        }
    }

    progress(t) {
        const bar = this.tabs[this.index] && this.tabs[this.index].querySelector(".o_lab_step2_bar b");
        if (bar) {
            bar.style.width = this.stopped ? "100%" : `${t * 100}%`;
        }
    }
}

/* The service panels: the one under the pointer (or the keyboard) opens. On a phone
   they are a row of open cards and this does nothing that shows. The panels only
   glide from one width to another once a visitor has reached for one (`is-armed`):
   while the page is laid out, or the window is resized across the point where the
   row becomes cards, they take their places at once, so a closed panel is never
   caught half way with its words cut off. */
export class LabSvcPanels extends Interaction {
    static selector = ".o_lab_svcpanels";

    start() {
        this.panels = [...this.el.querySelectorAll(".o_lab_svcpanel")];
        for (const panel of this.panels) {
            this.addListener(panel, "pointerenter", () => this.open(panel));
            this.addListener(panel, "focus", () => this.open(panel));
        }
        this.addListener(window, "resize", () => this.el.classList.remove("is-armed"));
        this.registerCleanup(() => {
            this.el.classList.remove("is-armed");
            this.open(this.panels[0], false);
        });
    }

    open(panel, armed = true) {
        this.el.classList.toggle("is-armed", armed);
        this.panels.forEach((p) => p.classList.toggle("is-on", p === panel));
    }
}

/* Under a row that is swiped sideways: a short track whose red mark is as long as the
   share of the row in view, and moves with it. Not there at all where the row fits. */
export class LabScroller extends Interaction {
    static selector = ".o_lab_scroller";

    start() {
        this.mark = document.createElement("div");
        this.mark.className = "o_lab_scrollmark";
        this.mark.setAttribute("aria-hidden", "true");
        this.mark.hidden = true;
        this.thumb = document.createElement("i");
        this.mark.appendChild(this.thumb);
        this.insert(this.mark, this.el, "afterend");
        const paint = onNextFrame(() => this.paint());
        this.addListener(this.el, "scroll", paint, { passive: true });
        this.addListener(window, "resize", paint);
        this.registerCleanup(() => paint.cancel());
        this.paint();
    }

    paint() {
        const { scrollWidth, clientWidth, scrollLeft } = this.el;
        const spare = scrollWidth - clientWidth;
        this.mark.hidden = spare < 8;
        if (this.mark.hidden) {
            return;
        }
        const track = this.mark.clientWidth || 72;
        const size = Math.max(14, Math.round((track * clientWidth) / scrollWidth));
        const at = clamp(Math.abs(scrollLeft) / spare, 0, 1) * (track - size);
        this.thumb.style.width = `${size}px`;
        this.thumb.style.transform = `translateX(${at.toFixed(1)}px)`;
    }
}

/* The services page's row of chips: the chip of the service being read is the filled
   one, and the row moves to keep it in sight. (A tap on a chip is a link to a place on
   the page, which `LabPage` glides to.) */
export class LabSpy extends Interaction {
    static selector = ".o_lab_jump";

    start() {
        this.row = this.el.querySelector(".container") || this.el;
        this.links = [...this.el.querySelectorAll("a[href^='#']")];
        this.targets = this.links.map((link) => document.getElementById(decodeURIComponent(link.getAttribute("href").slice(1))));
        this.current = null;
        const look = onNextFrame(() => this.look());
        this.addListener(window, "scroll", look, { passive: true });
        this.addListener(window, "resize", look);
        this.registerCleanup(() => {
            look.cancel();
            this.mark(null);
            this.el.classList.remove("is-past");
        });
        this.look();
    }

    look() {
        // the service whose top has passed a line a little under the row of chips
        const line = this.el.getBoundingClientRect().bottom + Math.min(160, window.innerHeight * 0.25);
        let current = null;
        let last = null;
        this.targets.forEach((target, k) => {
            if (target) {
                last = target;
                if (target.getBoundingClientRect().top <= line) {
                    current = this.links[k];
                }
            }
        });
        if (current !== this.current) {
            this.mark(current);
        }
        // past the last service the row has nothing left to point at, and steps aside
        this.el.classList.toggle("is-past", Boolean(last) && last.getBoundingClientRect().bottom < this.el.getBoundingClientRect().bottom);
    }

    mark(current) {
        this.current = current;
        for (const link of this.links) {
            link.classList.toggle("is-on", link === current);
            if (link === current) {
                link.setAttribute("aria-current", "location");
            } else {
                link.removeAttribute("aria-current");
            }
        }
        if (current && this.row.scrollWidth > this.row.clientWidth) {
            const box = this.row.getBoundingClientRect();
            const chip = current.getBoundingClientRect();
            this.row.scrollTo({
                left: this.row.scrollLeft + chip.left - box.left - (box.width - chip.width) / 2,
                behavior: reduceMotion() ? "auto" : "smooth",
            });
        }
    }
}

/* The technology page's line: the red runs down it as far as the page has been read,
   and each station's mark fills as the red reaches it. Without motion the line is
   simply whole, as the stylesheet draws it. */
export class LabTimeline extends Interaction {
    static selector = ".o_lab_timeline";

    start() {
        if (!motionOn()) {
            return;
        }
        this.items = [...this.el.querySelectorAll(".o_lab_tl_item")];
        const look = onNextFrame(() => this.look());
        this.addListener(window, "scroll", look, { passive: true });
        this.addListener(window, "resize", look);
        this.registerCleanup(() => {
            look.cancel();
            this.el.style.removeProperty("--p");
            this.items.forEach((item) => item.classList.remove("is-past"));
        });
        this.look();
    }

    look() {
        const box = this.el.getBoundingClientRect();
        const line = window.innerHeight * 0.62;
        this.el.style.setProperty("--p", clamp((line - box.top) / Math.max(1, box.height), 0, 1).toFixed(4));
        for (const item of this.items) {
            const dot = item.querySelector(".o_lab_tl_dot") || item;
            const at = dot.getBoundingClientRect();
            item.classList.toggle("is-past", at.top + at.height / 2 <= line);
        }
    }
}

/* Where the wall's tiles leave cells empty. The grid places each tile in the first
   cells it fits (CSS "dense"), every tile is one row tall, and a wide one takes two
   cells side by side - so the same walk here finds the same gaps. Returns each run of
   empty neighbours in a row, as its length. */
export function wallGaps(spans, cols) {
    const rows = [];
    for (const span of spans) {
        const want = Math.min(span, cols);
        for (let r = 0, placed = false; !placed; r++) {
            const row = rows[r] || (rows[r] = new Array(cols).fill(false));
            for (let c = 0; c + want <= cols && !placed; c++) {
                if (row.slice(c, c + want).every((taken) => !taken)) {
                    row.fill(true, c, c + want);
                    placed = true;
                }
            }
        }
    }
    const gaps = [];
    for (const row of rows) {
        let run = 0;
        row.forEach((taken, c) => {
            run += taken ? 0 : 1;
            if (run && (taken || c === cols - 1)) {
                gaps.push(run);
                run = 0;
            }
        });
    }
    return gaps;
}

/* The work wall: the chips filter the tiles; a tile opens the viewer on its photograph,
   with the arrows (the keys, and a swipe) stepping through the tiles still showing -
   each photograph steps back while the next is fetched, and the keyboard stays among
   the viewer's three buttons until it is closed. The last row never ends short: the
   tile after the photographs takes the cells they leave. */
export class LabWall extends Interaction {
    static selector = ".o_lab_wall";

    start() {
        this.chips = [...this.el.querySelectorAll(".o_lab_fchip")];
        this.items = [...this.el.querySelectorAll(".o_lab_wall_item")];
        this.grid = this.el.querySelector(".o_lab_wall_grid");
        this.more = this.el.querySelector(".o_lab_wall_more");
        this.viewer = this.el.querySelector(".o_lab_viewer");
        this.current = -1;
        this.cols = 0;
        this.fill();
        this.addListener(window, "resize", () => {
            // only a change in the number of columns moves the gap
            if (this.columns() !== this.cols) {
                this.fill();
            }
        });
        for (const chip of this.chips) {
            this.addListener(chip, "click", () => this.filter(chip));
        }
        for (const item of this.items) {
            this.addListener(item, "click", (ev) => {
                if (!this.viewer || ev.ctrlKey || ev.metaKey || ev.shiftKey) {
                    return;
                }
                ev.preventDefault();
                this.open(item);
            });
        }
        if (this.viewer) {
            this.img = this.viewer.querySelector(".o_lab_viewer_img");
            this.fig = this.viewer.querySelector(".o_lab_viewer_fig");
            this.turn = 0;
            this.addListener(this.viewer.querySelector(".o_lab_viewer_close"), "click", () => this.close());
            this.addListener(this.viewer.querySelector(".o_lab_viewer_prev"), "click", () => this.step(-1));
            this.addListener(this.viewer.querySelector(".o_lab_viewer_next"), "click", () => this.step(1));
            this.addListener(this.viewer, "click", (ev) => {
                if (ev.target === this.viewer) {
                    this.close();
                }
            });
            this.addListener(document, "keydown", (ev) => {
                if (this.viewer.hidden) {
                    return;
                }
                if (ev.key === "Escape") {
                    this.close();
                } else if (ev.key === "ArrowRight") {
                    this.step(1);
                } else if (ev.key === "ArrowLeft") {
                    this.step(-1);
                } else if (ev.key === "Tab") {
                    // the page behind is out of reach while the viewer is open
                    const buttons = [...this.viewer.querySelectorAll("button")];
                    const at = buttons.indexOf(document.activeElement);
                    const next = at < 0 ? 0 : (at + (ev.shiftKey ? -1 : 1) + buttons.length) % buttons.length;
                    ev.preventDefault();
                    buttons[next].focus();
                }
            });
            // a swipe sideways steps; one that is mostly up or down is a scroll, not a step
            let from = null;
            this.addListener(this.viewer, "touchstart", (ev) => {
                from = ev.touches.length === 1 ? { x: ev.touches[0].clientX, y: ev.touches[0].clientY } : null;
            }, { passive: true });
            this.addListener(this.viewer, "touchend", (ev) => {
                if (!from) {
                    return;
                }
                const dx = ev.changedTouches[0].clientX - from.x;
                const dy = ev.changedTouches[0].clientY - from.y;
                from = null;
                if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.5) {
                    this.step(dx < 0 ? 1 : -1);
                }
            });
        }
        this.registerCleanup(() => this.close());
    }

    shown() {
        return this.items.filter((i) => !i.classList.contains("is-hidden"));
    }

    columns() {
        const tracks = this.grid ? getComputedStyle(this.grid).gridTemplateColumns : "";
        return tracks && tracks !== "none" ? tracks.trim().split(/\s+/).length : 0;
    }

    /* Size the closing tile to the cells the photographs leave, or hide it where they
       leave none. Wide tiles can leave gaps in two places; one tile cannot close both,
       so the wall then shows every photograph at one size, which leaves one gap. */
    fill() {
        if (!this.grid || !this.more) {
            return;
        }
        this.cols = this.columns();
        if (!this.cols) {
            return;
        }
        const shown = this.shown();
        const wide = (i) => (i.classList.contains("o_lab_wall_wide") ? 2 : 1);
        let gaps = wallGaps(shown.map(wide), this.cols);
        const plain = gaps.length > 1;
        if (plain) {
            gaps = wallGaps(shown.map(() => 1), this.cols);
        }
        this.grid.classList.toggle("is-plain", plain);
        this.more.hidden = !shown.length || !gaps.length;
        this.more.style.gridColumn = gaps.length ? `span ${gaps[0]}` : "";
        this.more.classList.toggle("is-wide", gaps.length > 0 && gaps[0] > 1);
    }

    filter(chip) {
        const cat = chip.dataset.cat || "";
        for (const c of this.chips) {
            c.classList.toggle("active", c === chip);
            c.setAttribute("aria-pressed", c === chip ? "true" : "false");
        }
        for (const item of this.items) {
            const hide = Boolean(cat) && item.dataset.cat !== cat;
            item.classList.toggle("is-hidden", hide);
            item.classList.remove("is-shown");
            item.classList.add("is-in");    // sorted by hand: none is left waiting to arrive
            if (!hide && !reduceMotion()) {
                // restart the little pop for the tiles that stay or come back
                void item.offsetWidth;
                item.classList.add("is-shown");
            }
        }
        this.fill();
    }

    open(item) {
        const list = this.shown();
        this.current = Math.max(0, list.indexOf(item));
        this.paint(list, true);
        this.viewer.hidden = false;
        document.body.classList.add("o_lab_noscroll");
        this.lastFocus = document.activeElement;
        this.viewer.querySelector(".o_lab_viewer_close").focus();
    }

    close() {
        if (!this.viewer || this.viewer.hidden) {
            return;
        }
        this.viewer.hidden = true;
        this.turn++;
        document.body.classList.remove("o_lab_noscroll");
        if (this.lastFocus && this.lastFocus.focus) {
            this.lastFocus.focus();
        }
    }

    step(direction) {
        const list = this.shown();
        if (!list.length) {
            return;
        }
        this.current = (this.current + direction + list.length) % list.length;
        this.paint(list);
    }

    /* Put the current photograph in the viewer. The one before steps back at once and
       the new one takes its place when it has been fetched (and, when stepping, not
       before the old one has had a moment to go) - never a photograph under the
       wrong words, never a jump from one to the next. */
    paint(list, opening = false) {
        const item = list[this.current];
        if (!item) {
            return;
        }
        const src = item.getAttribute("href");
        const turn = ++this.turn;
        const pending = { fetched: false, waited: opening || reduceMotion() };
        const swap = () => {
            if (turn !== this.turn || this.isDestroyed || !pending.fetched || !pending.waited) {
                return;
            }
            this.img.src = src;
            this.img.alt = item.dataset.caption || "";
            this.fig.classList.remove("is-loading");
        };
        this.fig.classList.add("is-loading");
        const probe = new Image();
        probe.onload = probe.onerror = () => {
            pending.fetched = true;
            swap();
        };
        probe.src = src;
        if (!pending.waited) {
            this.waitForTimeout(() => {
                pending.waited = true;
                swap();
            }, 160);
        }
        this.viewer.querySelector(".o_lab_viewer_cap").textContent = item.dataset.caption || "";
        this.viewer.querySelector(".o_lab_viewer_label").textContent = item.dataset.label || "";
        this.viewer.querySelector(".o_lab_viewer_n").textContent = `${this.current + 1} / ${list.length}`;
        // fetch the neighbours so stepping through is instant
        for (const d of [-1, 1]) {
            const next = list[(this.current + d + list.length) % list.length];
            if (next) {
                new Image().src = next.getAttribute("href");
            }
        }
    }
}

/* The academy's programme picker: a tab shows its programme; "Enquire about this
   programme" picks it in the enquiry form and takes the visitor there. */
export class LabProgrammes extends Interaction {
    static selector = ".o_lab_prog";

    start() {
        this.tabs = [...this.el.querySelectorAll(".o_lab_prog_tab")];
        this.cards = [...this.el.querySelectorAll(".o_lab_prog_card")];
        this.tabs.forEach((tab, k) => this.addListener(tab, "click", () => this.show(k)));
        this.addListener(this.el.querySelector(".o_lab_prog_list"), "keydown", (ev) => {
            const keys = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
            if (!(ev.key in keys)) {
                return;
            }
            ev.preventDefault();
            const current = this.tabs.findIndex((t) => t.classList.contains("is-on"));
            const next = (current + keys[ev.key] + this.tabs.length) % this.tabs.length;
            this.show(next);
            this.tabs[next].focus();
        });
        for (const btn of this.el.querySelectorAll(".o_lab_prog_ask")) {
            this.addListener(btn, "click", () => this.ask(btn.dataset.course));
        }
        this.show(0);
        this.registerCleanup(() => this.show(0));
    }

    show(k) {
        this.tabs.forEach((t, i) => {
            t.classList.toggle("is-on", i === k);
            t.setAttribute("aria-selected", i === k ? "true" : "false");
            t.tabIndex = i === k ? 0 : -1;
        });
        this.cards.forEach((c, i) => c.classList.toggle("is-on", i === k));
    }

    ask(course) {
        const select = document.querySelector("#lab_academy_form_choice");
        if (select && course) {
            const option = [...select.options].find((o) => o.value === course);
            if (option) {
                select.value = option.value;
                select.dispatchEvent(new Event("change", { bubbles: true }));
            }
        }
        const target = document.getElementById("enquire");
        if (target) {
            target.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "start" });
        }
        const name = document.getElementById("lab_academy_form_name");
        if (name) {
            this.waitForTimeout(() => name.focus({ preventScroll: true }), 500);
        }
    }
}

/*
 * Who to ring. The rows are links and stand without this; here they are searched,
 * shown a group at a time, tied to the picture of the towns, and copied. The line at
 * the top says whether the office is open at this moment, by the clock in Kerala.
 */
export class LabConnect extends Interaction {
    static selector = ".o_lab_connect";

    start() {
        this.rows = [...this.el.querySelectorAll(".o_lab_num")];
        this.groups = [...this.el.querySelectorAll(".o_lab_finder_group")];
        this.chips = [...this.el.querySelectorAll(".o_lab_finder_chips button")];
        this.pins = [...this.el.querySelectorAll(".o_lab_pin, .o_lab_finder_map line")];
        this.input = this.el.querySelector(".o_lab_finder_find input");
        this.none = this.el.querySelector(".o_lab_finder_none");
        this.pick = this.el.querySelector(".o_lab_finder_pick");
        this.hint = this.pick.innerHTML;
        this.group = "";

        this.addListener(this.input, "input", () => this.filter());
        for (const chip of this.chips) {
            this.addListener(chip, "click", () => {
                this.group = chip.dataset.group;
                this.filter();
            });
        }
        for (const row of this.rows) {
            this.addListener(row, "pointerenter", () => this.light(row.dataset.key));
            this.addListener(row, "focusin", () => this.light(row.dataset.key));
        }
        const map = this.el.querySelector(".o_lab_finder_map");
        // the towns near the lab lie close together: a tap goes to the nearest one,
        // however thick the finger
        const nearest = (ev) => {
            let best = null;
            let far = 60;
            for (const pin of map.querySelectorAll(".o_lab_pin:not(.is-off)")) {
                const box = pin.querySelector("i").getBoundingClientRect();
                const d = Math.hypot(ev.clientX - box.left - box.width / 2, ev.clientY - box.top - box.height / 2);
                if (d < far) {
                    far = d;
                    best = pin;
                }
            }
            return best;
        };
        this.addListener(map, "pointermove", (ev) => {
            const pin = ev.pointerType === "mouse" && nearest(ev);
            if (pin) {
                this.light(pin.dataset.key);
            }
        });
        this.addListener(map, "click", (ev) => {
            const pin = nearest(ev);
            if (pin) {
                this.light(pin.dataset.key);
            }
        });
        for (const button of this.el.querySelectorAll(".o_lab_num_c")) {
            this.addListener(button, "click", () => this.copy(button));
        }
        this.sayOpen();
        const clock = setInterval(() => this.sayOpen(), 60000);
        this.registerCleanup(() => {
            clearInterval(clock);
            this.input.value = "";
            this.group = "";
            this.filter();
            this.light("");
        });
    }

    filter() {
        const words = this.input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
        const shown = new Set();
        for (const group of this.groups) {
            const here = !this.group || group.dataset.group === this.group;
            let any = false;
            for (const row of group.querySelectorAll(".o_lab_num")) {
                const on = here && words.every((w) => row.dataset.words.includes(w));
                row.hidden = !on;
                any = any || on;
                if (on) {
                    shown.add(row.dataset.key);
                }
            }
            group.hidden = !any;
        }
        this.none.hidden = shown.size > 0;
        for (const chip of this.chips) {
            const on = chip.dataset.group === this.group;
            chip.classList.toggle("is-on", on);
            chip.setAttribute("aria-pressed", on ? "true" : "false");
        }
        this.pins.forEach((pin) => pin.classList.toggle("is-off", !shown.has(pin.dataset.key)));
        this.light(shown.size === 1 ? [...shown][0] : "");
    }

    /* One town (or department) picked out: its row, its pin, and its number written
       large under the picture, where a thumb can ring it. */
    light(key) {
        if (key === this.lit) {
            return;
        }
        this.lit = key;
        this.rows.forEach((row) => row.classList.toggle("is-lit", row.dataset.key === key));
        this.pins.forEach((pin) => pin.classList.toggle("is-lit", pin.dataset.key === key));
        const row = key && this.rows.find((r) => r.dataset.key === key);
        if (!row) {
            this.pick.innerHTML = this.hint;
            return;
        }
        const link = document.createElement("a");
        link.href = row.querySelector("a").getAttribute("href");
        const name = document.createElement("strong");
        name.textContent = row.querySelector("strong").textContent;
        const number = document.createElement("span");
        number.textContent = row.querySelector(".o_lab_num_n").textContent;
        const icon = document.createElement("i");
        icon.className = "fa fa-phone";
        icon.setAttribute("aria-hidden", "true");
        link.append(name, number, icon);
        this.pick.replaceChildren(link);
    }

    async copy(button) {
        const icon = button.querySelector("i");
        try {
            await this.waitFor(navigator.clipboard.writeText(button.dataset.copy));
        } catch {
            return; // the browser keeps its clipboard to itself: the number is there to read
        }
        icon.className = "fa fa-check";
        button.classList.add("is-done");
        this.waitForTimeout(() => {
            icon.className = "fa fa-clone";
            button.classList.remove("is-done");
        }, 1600);
    }

    sayOpen() {
        const label = this.el.querySelector(".o_lab_open");
        // Kerala keeps one time all year, five and a half hours ahead
        const there = new Date(Date.now() + 330 * 60000);
        const day = there.getUTCDay();
        const hour = there.getUTCHours();
        const open = day !== 0 && hour >= 9 && hour < 18;
        label.classList.toggle("is-open", open);
        label.classList.toggle("is-shut", !open);
        const opens = (day === 6 && hour >= 18) || day === 0 ? "Monday" : hour >= 18 ? "tomorrow" : "today";
        label.querySelector("span").textContent = open
            ? "Open now, until 6 PM"
            : `Closed now, opens ${opens} at 9 AM`;
    }
}

/*
 * The case slip. Three steps - the work, the teeth, the details - and a slip that is
 * written as they are tapped. Nothing is stored or sent from here: the slip becomes the
 * text of a WhatsApp message the visitor sends, or is copied.
 */
export class LabSlip extends Interaction {
    static selector = ".o_lab_slip";

    start() {
        const all = (selector) => [...this.el.querySelectorAll(selector)];
        this.tabs = all(".o_lab_slip_tab");
        this.steps = all(".o_lab_slip_step");
        this.teeth = all(".o_lab_tooth");
        this.jaws = all(".o_lab_mouth_jaw");
        this.fields = all("[data-field]");
        this.more = all(".o_lab_slip_more");
        this.back = this.el.querySelector(".o_lab_slip_back");
        this.next = this.el.querySelector(".o_lab_slip_next");
        this.go = this.el.querySelector(".o_lab_slip_go");
        this.plain = this.go.getAttribute("href");
        this.reset();

        for (const tab of this.tabs) {
            this.addListener(tab, "click", () => this.show(parseInt(tab.dataset.step)));
        }
        this.addListener(this.back, "click", () => this.show(this.step - 1, true));
        this.addListener(this.next, "click", () => this.show(this.step + 1, true));
        for (const row of all("[data-pick]")) {
            for (const chip of row.querySelectorAll("button")) {
                this.addListener(chip, "click", () => this.pick(row.dataset.pick, chip));
            }
        }
        for (const tooth of this.teeth) {
            this.addListener(tooth, "click", () => this.tap(tooth));
        }
        for (const jaw of this.jaws) {
            this.addListener(jaw, "click", () => this.arch(jaw.dataset.jaw));
        }
        for (const field of this.fields) {
            this.addListener(field, "input", () => this.paint());
        }
        this.addListener(this.el.querySelector(".o_lab_slip_clear"), "click", () => {
            this.reset();
            this.show(0);
        });
        this.copier = this.el.querySelector(".o_lab_slip_copy");
        this.addListener(this.copier, "click", () => this.copy());
        this.registerCleanup(() => {
            this.reset();
            this.show(0);
        });
        this.show(0);

        // the slip has its own way to the lab's WhatsApp: while it is being filled in,
        // the buttons that float over the page keep off it
        if ("IntersectionObserver" in window) {
            const observer = new IntersectionObserver((entries) => {
                root.classList.toggle("o_lab_slip_near", entries[entries.length - 1].isIntersecting);
            }, { rootMargin: "-45% 0px -45% 0px" });
            observer.observe(this.el);
            this.registerCleanup(() => {
                observer.disconnect();
                root.classList.remove("o_lab_slip_near");
            });
        }
    }

    reset() {
        this.chosen = { work: null, option: null, shade: null, way: null };
        this.picked = new Set();
        for (const field of this.fields) {
            field.value = "";
        }
        this.paint();
    }

    get whole() {
        return Boolean(this.chosen.work && this.chosen.work.dataset.whole);
    }

    get shaded() {
        return !this.chosen.work || Boolean(this.chosen.work.dataset.shade);
    }

    show(step, move = false) {
        this.step = clamp(step, 0, this.steps.length - 1);
        this.steps.forEach((el, k) => el.classList.toggle("is-on", k === this.step));
        this.tabs.forEach((tab, k) => {
            tab.classList.toggle("is-on", k === this.step);
            if (k === this.step) {
                tab.setAttribute("aria-current", "step");
            } else {
                tab.removeAttribute("aria-current");
            }
        });
        this.back.hidden = this.step === 0;
        this.next.hidden = this.step === this.steps.length - 1;
        this.next.firstChild.textContent = this.step === 0 ? "Next: the teeth" : "Next: the details";
        if (move) {
            // the steps differ in height: keep the head of the one that opens in sight
            const top = this.tabs[0].getBoundingClientRect().top;
            const clear = parseFloat(root.style.getPropertyValue("--lab-header-h")) || 64;
            if (top < clear) {
                window.scrollBy({ top: top - clear - 20, behavior: reduceMotion() ? "auto" : "smooth" });
            }
            this.tabs[this.step].focus({ preventScroll: true });
        }
    }

    pick(what, chip) {
        const same = this.chosen[what] === chip;
        this.chosen[what] = same ? null : chip;
        if (what === "work") {
            this.chosen.option = null;
            if (!this.shaded) {
                this.chosen.shade = null;
            }
            if (this.whole) {
                // single teeth mean nothing here: what was tapped stands for its arch
                for (const jaw of ["upper", "lower"]) {
                    const mine = this.of(jaw);
                    if (mine.some((n) => this.picked.has(n))) {
                        mine.forEach((n) => this.picked.add(n));
                    }
                }
            }
        }
        this.paint();
    }

    of(jaw) {
        return this.teeth.filter((t) => t.dataset.jaw === jaw).map((t) => t.dataset.n);
    }

    full(jaw) {
        return this.of(jaw).every((n) => this.picked.has(n));
    }

    tap(tooth) {
        if (this.whole) {
            this.arch(tooth.dataset.jaw);
            return;
        }
        const n = tooth.dataset.n;
        if (!this.picked.delete(n)) {
            this.picked.add(n);
        }
        this.paint();
    }

    arch(jaw) {
        const full = this.full(jaw);
        this.of(jaw).forEach((n) => (full ? this.picked.delete(n) : this.picked.add(n)));
        this.paint();
    }

    /* The teeth in words: a full arch by its name, the rest by number, in the order
       they stand in the mouth. */
    words() {
        const said = [];
        for (const jaw of ["upper", "lower"]) {
            if (this.full(jaw)) {
                said.push(jaw === "upper" ? "Upper arch" : "Lower arch");
            } else {
                said.push(...this.of(jaw).filter((n) => this.picked.has(n)));
            }
        }
        return said.join(", ");
    }

    field(name) {
        return this.fields.find((f) => f.dataset.field === name).value.trim();
    }

    rows() {
        const { work, option, shade, way } = this.chosen;
        const text = (chip) => (chip ? chip.textContent.trim() : "");
        const more = work && this.more.find((m) => m.dataset.for === work.dataset.key);
        const due = this.field("due");
        return [
            ["work", "Work", text(work)],
            ["teeth", "Teeth", this.words()],
            ["option", more ? more.dataset.asks : "Material", text(option), !work || Boolean(more)],
            ["shade", "Shade", text(shade), this.shaded],
            ["way", "Reaches you by", text(way)],
            ["due", "Needed by", due && new Date(`${due}T00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }), Boolean(due)],
            ["clinic", "Clinic", this.field("clinic"), Boolean(this.field("clinic"))],
            ["note", "Note", this.field("note"), Boolean(this.field("note"))],
        ];
    }

    message(rows) {
        return ["Hello, I have a case for the lab.", "", ...rows.filter((r) => r[2]).map((r) => `${r[1]}: ${r[2]}`)].join("\n");
    }

    paint() {
        const press = (el, on) => {
            el.classList.toggle("is-on", on);
            el.setAttribute("aria-pressed", on ? "true" : "false");
        };
        for (const row of this.el.querySelectorAll("[data-pick]")) {
            row.querySelectorAll("button").forEach((chip) => press(chip, this.chosen[row.dataset.pick] === chip));
        }
        this.teeth.forEach((tooth) => press(tooth, this.picked.has(tooth.dataset.n)));
        this.jaws.forEach((jaw) => press(jaw, this.full(jaw.dataset.jaw)));
        const { work } = this.chosen;
        this.more.forEach((m) => (m.hidden = !work || m.dataset.for !== work.dataset.key));
        this.el.querySelector(".o_lab_slip_shade").hidden = !this.shaded;

        const many = this.picked.size;
        this.el.querySelector(".o_lab_mouth_n").textContent =
            this.whole ? (many ? this.words() : "Tap an arch")
            : many ? `${many} ${many === 1 ? "tooth" : "teeth"}` : "Tap the teeth";

        const rows = this.rows();
        for (const [name, label, value, here = true] of rows) {
            const row = this.el.querySelector(`[data-row="${name}"]`);
            row.hidden = !here;
            row.classList.toggle("is-set", Boolean(value));
            row.querySelector("dt").textContent = label;
            row.querySelector("dd").textContent = value || "\u2014";
        }
        const any = rows.some((r) => r[2]);
        this.el.querySelector(".o_lab_slip_clear").hidden = !any;
        this.text = this.message(rows);
        this.go.setAttribute("href", any
            ? `https://wa.me/${this.el.dataset.wa}?text=${encodeURIComponent(this.text)}`
            : this.plain);
        const done = [Boolean(work), many > 0, Boolean(this.chosen.shade || this.chosen.way)];
        this.tabs.forEach((tab, k) => tab.classList.toggle("is-done", done[k]));

        const send = this.el.querySelector(".o_lab_slip_send");
        const list = work && work.dataset.send ? work.dataset.send.split("|") : [];
        send.hidden = !list.length;
        send.querySelector("ul").replaceChildren(...list.map((line) => {
            const li = document.createElement("li");
            li.textContent = line;
            return li;
        }));
    }

    async copy() {
        const label = this.copier.querySelector("span");
        const was = "Copy the slip";
        try {
            await this.waitFor(navigator.clipboard.writeText(this.text));
            label.textContent = "Copied";
        } catch {
            label.textContent = "Copying is blocked here";
        }
        this.waitForTimeout(() => (label.textContent = was), 1800);
    }
}

const category = registry.category("public.interactions");
category.add("lab_website.slip", LabSlip);
category.add("lab_website.connect", LabConnect);
category.add("lab_website.page", LabPage);
category.add("lab_website.reveal", LabReveal);
category.add("lab_website.counter", LabCounter);
category.add("lab_website.marquee", LabMarquee);
category.add("lab_website.rail", LabRail);
category.add("lab_website.story", LabStory);
category.add("lab_website.journey", LabJourney);
category.add("lab_website.steps", LabSteps);
category.add("lab_website.svc_panels", LabSvcPanels);
category.add("lab_website.scroller", LabScroller);
category.add("lab_website.spy", LabSpy);
category.add("lab_website.timeline", LabTimeline);
category.add("lab_website.wall", LabWall);
category.add("lab_website.programmes", LabProgrammes);
