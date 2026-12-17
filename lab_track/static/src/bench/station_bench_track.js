/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { BenchTrackDialog } from "@lab_track/bench/bench_track";

/* The board's "Track order" opens the bench tracker, with the number already typed on
   the board - not the office's tracking screen. (client, 2026-12-17) */
patch(LabStation.prototype, {
    openBenchTrack() {
        this.dialog.add(BenchTrackDialog, { term: (this.state.typed || "").trim() });
    },
});
