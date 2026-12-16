/** @odoo-module */
/*
 * The public site's behaviour, as Odoo public interactions so they start and stop with
 * the page (and stay out of the way in the website editor). Nothing here is needed for
 * the page to read: every section renders complete without JavaScript, and these only
 * add the motion - the reveal, the counting numbers, the marquee loop, the story
 * player, the work wall and its viewer, the service panels, the case journey, the
 * scan-to-seat steps, the Instagram embeds and the academy's programme picker.
 */
import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

const reduceMotion = () =>
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Elements fade and rise into place as they scroll into view. */
export class LabReveal extends Interaction {
    static selector = ".o_lab_reveal";

    setup() {
        if (reduceMotion() || !("IntersectionObserver" in window)) {
            this.el.classList.add("is-in");
            return;
        }
        const observer = new IntersectionObserver(
            (entries) => {
                for (const entry of entries) {
                    if (entry.isIntersecting) {
                        entry.target.classList.add("is-in");
                        observer.unobserve(entry.target);
                    }
                }
            },
            { rootMargin: "0px 0px -8% 0px", threshold: 0.08 }
        );
        observer.observe(this.el);
        this.registerCleanup(() => observer.disconnect());
    }
}

/* A number counts up from zero the first time it is seen. */
export class LabCounter extends Interaction {
    static selector = "[data-lab-count]";

    setup() {
        const target = parseFloat(this.el.dataset.labCount);
        const done = () => (this.el.textContent = this.format(target));
        if (isNaN(target)) {
            return;
        }
        if (reduceMotion() || !("IntersectionObserver" in window)) {
            done();
            return;
        }
        this.el.textContent = "0";
        const observer = new IntersectionObserver((entries) => {
            if (entries.some((e) => e.isIntersecting)) {
                observer.disconnect();
                this.run(target);
            }
        }, { threshold: 0.5 });
        observer.observe(this.el);
        this.registerCleanup(() => {
            observer.disconnect();
            done();
        });
    }

    format(n) {
        return Math.round(n).toLocaleString("en-IN");
    }

    run(target) {
        const duration = 1400;
        const start = performance.now();
        const tick = () => {
            const t = Math.min(1, (performance.now() - start) / duration);
            const eased = 1 - Math.pow(1 - t, 3);
            this.el.textContent = this.format(target * eased);
            if (t < 1 && !this.isDestroyed) {
                this.waitForAnimationFrame(tick);
            }
        };
        this.waitForAnimationFrame(tick);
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
   they are a row of open cards and this does nothing that shows. */
export class LabSvcPanels extends Interaction {
    static selector = ".o_lab_svcpanels";

    start() {
        this.panels = [...this.el.querySelectorAll(".o_lab_svcpanel")];
        for (const panel of this.panels) {
            this.addListener(panel, "pointerenter", () => this.open(panel));
            this.addListener(panel, "focus", () => this.open(panel));
        }
        this.registerCleanup(() => this.open(this.panels[0]));
    }

    open(panel) {
        this.panels.forEach((p) => p.classList.toggle("is-on", p === panel));
    }
}

/* The work wall: the chips filter the tiles; a tile opens the viewer on its photograph,
   with the arrows (and a swipe) stepping through the tiles still showing. */
export class LabWall extends Interaction {
    static selector = ".o_lab_wall";

    start() {
        this.chips = [...this.el.querySelectorAll(".o_lab_fchip")];
        this.items = [...this.el.querySelectorAll(".o_lab_wall_item")];
        this.viewer = this.el.querySelector(".o_lab_viewer");
        this.current = -1;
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
                }
            });
            let x0 = null;
            this.addListener(this.viewer, "touchstart", (ev) => (x0 = ev.touches[0].clientX), { passive: true });
            this.addListener(this.viewer, "touchend", (ev) => {
                if (x0 === null) {
                    return;
                }
                const dx = ev.changedTouches[0].clientX - x0;
                x0 = null;
                if (Math.abs(dx) > 40) {
                    this.step(dx < 0 ? 1 : -1);
                }
            });
        }
        this.registerCleanup(() => this.close());
    }

    shown() {
        return this.items.filter((i) => !i.classList.contains("is-hidden"));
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
            if (!hide && !reduceMotion()) {
                // restart the little pop for the tiles that stay or come back
                void item.offsetWidth;
                item.classList.add("is-shown");
            }
        }
    }

    open(item) {
        const list = this.shown();
        this.current = Math.max(0, list.indexOf(item));
        this.paint(list);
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

    paint(list) {
        const item = list[this.current];
        if (!item) {
            return;
        }
        this.img.src = item.getAttribute("href");
        this.img.alt = item.dataset.caption || "";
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

/* Instagram embeds go in only when the visitor scrolls near them, so nothing is
   fetched from Instagram for a visitor who never gets that far. */
export class LabReels extends Interaction {
    static selector = ".o_lab_reel";

    setup() {
        const load = () => {
            if (this.loaded || !this.el.dataset.src) {
                return;
            }
            this.loaded = true;
            const frame = document.createElement("iframe");
            frame.src = this.el.dataset.src;
            frame.title = "Instagram post from the lab";
            frame.loading = "lazy";
            frame.setAttribute("scrolling", "no");
            frame.setAttribute("allowtransparency", "true");
            frame.setAttribute("allow", "encrypted-media; picture-in-picture; clipboard-write");
            frame.addEventListener("load", () => this.el.classList.add("is-loaded"));
            this.insert(frame, this.el, "beforeend");
            this.registerCleanup(() => this.el.classList.remove("is-loaded"));
        };
        if (!("IntersectionObserver" in window)) {
            load();
            return;
        }
        const observer = new IntersectionObserver((entries) => {
            if (entries.some((e) => e.isIntersecting)) {
                observer.disconnect();
                load();
            }
        }, { rootMargin: "300px 0px" });
        observer.observe(this.el);
        this.registerCleanup(() => observer.disconnect());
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

const category = registry.category("public.interactions");
category.add("lab_website.reveal", LabReveal);
category.add("lab_website.counter", LabCounter);
category.add("lab_website.marquee", LabMarquee);
category.add("lab_website.rail", LabRail);
category.add("lab_website.story", LabStory);
category.add("lab_website.journey", LabJourney);
category.add("lab_website.steps", LabSteps);
category.add("lab_website.svc_panels", LabSvcPanels);
category.add("lab_website.wall", LabWall);
category.add("lab_website.reels", LabReels);
category.add("lab_website.programmes", LabProgrammes);
