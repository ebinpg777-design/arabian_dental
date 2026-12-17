/** @odoo-module **/

/**
 * The public site as an app: the service worker at the root scope, so the site's own
 * "No connection" page shows offline and a phone that installs the site (from the
 * browser's own menu) opens it full screen.
 *
 * There is NO install button, link or banner on the website: the lab asked for none
 * (2026-12-17). Until then a menu entry, a footer entry and a bottom bar offered it.
 */

// ---------------------------------------------------------------- diagnostics
// Silent in production. Turned on by Odoo's own debug mode or ?pwa-debug=1, so
// a phone that will not install can be questioned without a console full of
// noise for everybody else. (spec §14)
const DEBUG = (() => {
    try {
        const search = new URLSearchParams(window.location.search);
        if (search.has("pwa-debug")) {
            return true;
        }
        return Boolean(window.odoo && window.odoo.debug);
    } catch {
        return false;
    }
})();

function log(...args) {
    if (DEBUG) {
        console.info("[lab_pwa]", ...args);
    }
}

// ------------------------------------------------------------------- context
function standalone() {
    return (
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true
    );
}

// ----------------------------------------------------------------------- boot
function start() {
    // Module level, not an Odoo service: the services registry is a back-office
    // construct and a public page does not reliably start it, so a worker
    // registered from there never registers at all.
    if (!("serviceWorker" in window.navigator)) {
        log("no service worker support");
        return;
    }

    const register = () => {
        window.navigator.serviceWorker
            .register("/service-worker.js", { scope: "/" })
            .then((reg) => log("service worker registered, scope", reg.scope))
            .catch((error) => log("service worker failed", error));
    };
    if (document.readyState === "complete") {
        register();
    } else {
        window.addEventListener("load", register);
    }

    if (standalone()) {
        log("running installed");
        return;
    }
    // No install offer of our own, and Chrome's mini-infobar is kept from popping up
    // over the page. The browser's own "Install" menu still works for anyone who
    // looks for it.
    window.addEventListener("beforeinstallprompt", (ev) => {
        ev.preventDefault();
        log("install offer withheld");
    });
    log("ready");
}

start();
