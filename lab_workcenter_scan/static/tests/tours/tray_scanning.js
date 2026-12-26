/** @odoo-module **/

import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { user } from "@web/core/user";

const BOARD = "/odoo/action-lab_workcenter_scan.action_station_board";

async function idOf(model, name) {
    const ids = await rpc(`/web/dataset/call_kw/${model}/search`, {
        model,
        method: "search",
        args: [[["name", "=", name]]],
        kwargs: { limit: 1 },
    });
    return ids[0];
}

function noTray() {
    if (document.querySelector(".o_sb_team")) {
        throw new Error("the board is still scanning for somebody");
    }
}

/**
 * The tray person is for the tray. The floor's report (2026-12-26): a person
 * chosen for one tray came back after the app was cleared, the "Keep" tick was
 * on by itself, and single jobs scanned later went to that person without
 * anybody being asked. This drives the board the way the bench does.
 */
registry.category("web_tour.tours").add("lab_tray_scanning", {
    steps: () => [
        {
            content: "the phone still holds a tray person from this morning, and a ticked Keep",
            trigger: ".o_sb_type_in",
            run: async () => {
                const bench = await idOf("mrp.workcenter", "Tray Bench");
                const asha = await idOf("res.users", "Tray Asha");
                const now = new Date();
                const day = `${now.getFullYear()}-${now.getMonth() + 1}-${now.getDate()}`;
                localStorage.setItem(`lab_station_team_${user.userId}_${bench}`,
                                     JSON.stringify({ day, ids: [asha] }));
                localStorage.setItem("lab_station_keep", "1");
            },
        },
        {
            content: "the app is opened again",
            trigger: ".o_sb_type_in",
            run: `goToUrl ${BOARD}`,
            expectUnloadPage: true,
        },
        {
            content: "nobody is being scanned for, and the phone has forgotten them",
            trigger: ".o_sb_scan_tray",
            run: () => {
                noTray();
                for (let i = 0; i < localStorage.length; i++) {
                    const key = localStorage.key(i);
                    if (key.startsWith("lab_station_team_") || key === "lab_station_keep") {
                        throw new Error(`${key} is still kept on the phone`);
                    }
                }
            },
        },
        // A desk: the hand scanner types the first card of the tray.
        { content: "the first card of the tray", trigger: ".o_sb_type_in", run: "edit TRAYTEST-A" },
        { trigger: ".o_sb_type_go:enabled", run: "click" },
        {
            content: "it asks who, and Keep is offered unticked",
            trigger: ".o_st_doing_dlg .o_st_keep input:not(:checked)",
            run: "click",
        },
        { trigger: ".o_st_doing_dlg .o_st_keep input:checked" },
        {
            content: "Binu is doing the tray",
            trigger: ".o_st_doing_dlg .o_st_tile:contains('Tray Binu')",
            run: "click",
        },
        {
            content: "the strip says who the tray goes to",
            trigger: ".o_sb_team .o_sb_mate_n:contains('Tray Binu')",
        },
        { content: "the next card of the tray", trigger: ".o_sb_type_in", run: "edit TRAYTEST-B" },
        { trigger: ".o_sb_type_go:enabled", run: "click" },
        {
            content: "it goes to Binu without asking",
            trigger: ".o_notification_content:contains('TRAYTEST-B'):contains('Tray Binu')",
            run: () => {
                if (document.querySelector(".o_st_doing_dlg")) {
                    throw new Error("a card of the tray asked who");
                }
            },
        },
        {
            content: "now a phone, where a number keyed in by hand is one job",
            trigger: ".o_sb_type_in",
            run: () => {
                Object.defineProperty(navigator, "userAgent", {
                    get: () => "Mozilla/5.0 (Linux; Android 14; K) Mobile Safari/537.36",
                    configurable: true,
                });
            },
        },
        { content: "a single job", trigger: ".o_sb_type_in", run: "edit TRAYTEST-C" },
        { trigger: ".o_sb_type_go:enabled", run: "click" },
        {
            content: "the tray is over, and the single job asks who - with no Keep",
            trigger: ".o_st_doing_dlg:not(:has(.o_st_keep)) .o_st_tile:contains('Tray Asha')",
            run: (helpers) => {
                noTray();
                return helpers.click();
            },
        },
        {
            content: "Asha has it, and the board asks again for the next one",
            trigger: ".o_notification_content:contains('TRAYTEST-C'):contains('Tray Asha')",
            run: noTray,
        },
    ],
});
