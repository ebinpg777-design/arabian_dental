/** @odoo-module **/

import { LabStation } from "@lab_workcenter_scan/js/station";
import { FestivalWishes } from "@ebshel_festival_wish/festival_wishes";

LabStation.components = { ...LabStation.components, FestivalWishes };
