/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { LabStation } from "@lab_workcenter_scan/js/station";
import { ScanDeskDialog, ScanFilesDialog } from "@lab_scan_station/js/scan_desk";

/* The Scans desk's button on the board - only where the scan is the order and for the
   people who register scans (the server decides: `scan_desk`) - and the scan chip on a
   job that came from one. (client, 2026-12-17) */
patch(LabStation.prototype, {
    get scanDesk() {
        return this.state.data?.scan_desk || false;
    },

    openScanDesk() {
        this.dialog.add(ScanDeskDialog, {
            onChanged: () => this.load(true),
            onTrack: this.openBenchTrack ? (number) => {
                this.state.typed = number;
                this.openBenchTrack();
            } : undefined,
        });
    },

    openScanFiles(card) {
        this.dialog.add(ScanFilesDialog, { workorderId: card.id });
    },
});
