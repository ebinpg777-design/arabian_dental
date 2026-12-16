/** @odoo-module **/
// Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.

import { Component, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatFloat, formatMonetary } from "@web/views/fields/formatters";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { PayGridDialog } from "@ebshel_hr_payroll/grid/pay_grid";

/** Shared by the widgets: the record's currency, and figures as people write them. */
class PayrollField extends Component {
    props = useProps({ ...standardFieldProps });

    get data() {
        return this.props.record.data[this.props.name] || {};
    }

    get currencyId() {
        const currency = this.props.record.data.currency_id;
        return currency?.id ?? currency;
    }

    money(value) {
        return formatMonetary(value || 0, { currencyId: this.currencyId });
    }

    number(value) {
        return formatFloat(value || 0, { digits: [16, 2], trailingZeros: false });
    }
}

/** The payslip as the employee reads it: earnings beside deductions, the net pay. */
export class PayslipStatement extends PayrollField {
    static template = "ebshel_hr_payroll.PayslipStatement";
}

/** A full month of the employee's salary, beside the amounts being typed. */
export class SalaryPreview extends PayrollField {
    static template = "ebshel_hr_payroll.SalaryPreview";
}

/** How much of an advance or a loan is recovered, month by month. */
export class LoanSchedule extends PayrollField {
    static template = "ebshel_hr_payroll.LoanSchedule";
}

/**
 * The pay sheet of a pay run: one slim row per employee, the loss of pay days
 * typed in place, the lines of a payslip shown on a click, the change from the
 * last payslip beside the net pay.
 */
export class PaySheet extends PayrollField {
    static template = "ebshel_hr_payroll.PaySheet";

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.state = proxy({ search: "", onlyIssues: false, open: {}, allOpen: false, busy: false });
    }

    /** Every earning and deduction of every payslip, typed in place. */
    async openGrid() {
        if (this.props.record.isDirty) {
            await this.props.record.save();
        }
        this.dialog.add(PayGridDialog, { runId: this.props.record.resId },
                        { onClose: () => this.props.record.load() });
    }

    get rows() {
        const term = this.state.search.trim().toLowerCase();
        return (this.data.rows || []).filter((row) => {
            if (this.state.onlyIssues && !row.issue) {
                return false;
            }
            if (!term) {
                return true;
            }
            return `${row.employee} ${row.department} ${row.job}`.toLowerCase().includes(term);
        });
    }

    isOpen(row) {
        return this.state.allOpen || Boolean(this.state.open[row.id]);
    }

    toggle(row) {
        if (this.state.allOpen) {
            this.state.allOpen = false;
            this.state.open = {};
            return;
        }
        this.state.open = { ...this.state.open, [row.id]: !this.state.open[row.id] };
    }

    toggleAll() {
        this.state.allOpen = !this.state.allOpen;
        this.state.open = {};
    }

    change(row) {
        if (!row.previous || Math.abs(row.net - row.previous) < 0.5) {
            return "";
        }
        const difference = row.net - row.previous;
        return (difference > 0 ? "+" : "−") + this.money(Math.abs(difference));
    }

    async openSlip(row) {
        if (this.props.record.isDirty) {
            await this.props.record.save();
        }
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "hr.payslip",
            res_id: row.id,
            views: [[false, "form"]],
        });
    }

    async setLeave(row, ev) {
        const days = parseFloat(ev.target.value);
        if (Number.isNaN(days) || days < 0) {
            ev.target.value = row.leave;
            return;
        }
        this.state.busy = true;
        try {
            if (this.props.record.isDirty) {
                await this.props.record.save();
            }
            await this.orm.call("hr.payslip.run", "set_leave", [[this.props.record.resId], row.id, days]);
            await this.props.record.load();
        } finally {
            this.state.busy = false;
        }
    }

    async setLop(row, ev) {
        const days = parseFloat(ev.target.value);
        if (Number.isNaN(days) || days < 0) {
            ev.target.value = row.lop;
            return;
        }
        this.state.busy = true;
        try {
            if (this.props.record.isDirty) {
                await this.props.record.save();
            }
            await this.orm.call("hr.payslip.run", "set_lop", [[this.props.record.resId], row.id, days]);
            await this.props.record.load();
            this.notification.add(_t("%(name)s computed again.", { name: row.employee }), { type: "success" });
        } finally {
            this.state.busy = false;
        }
    }
}

const fields = registry.category("fields");
fields.add("payslip_statement", { component: PayslipStatement, supportedTypes: ["json"] });
fields.add("salary_preview", { component: SalaryPreview, supportedTypes: ["json"] });
fields.add("loan_schedule", { component: LoanSchedule, supportedTypes: ["json"] });
fields.add("pay_sheet", {
    component: PaySheet,
    supportedTypes: ["json"],
    fieldDependencies: [{ name: "currency_id", type: "many2one" }],
});
