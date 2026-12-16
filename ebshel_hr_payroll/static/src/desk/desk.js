/** @odoo-module **/
// Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.

import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatCurrency } from "@web/core/currency";
import { user } from "@web/core/user";

/**
 * The Payroll desk: the month in front, its pay run in three steps (prepare,
 * check and confirm, pay), what waits for approval, and the months before.
 * An employee without payroll rights sees their own payslips and requests.
 */
export class PayrollDesk extends Component {
    static template = "ebshel_hr_payroll.Desk";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = proxy({ data: null, busy: false, month: null, fileBusy: false });
        onWillStart(() => this.load());
    }

    async load(month = this.state.month) {
        this.state.data = await this.orm.call("hr.payslip.run", "get_desk", [month || false]);
        this.state.month = this.state.data.month;
    }

    get data() {
        return this.state.data;
    }

    get runs() {
        return this.data.runs;
    }

    get step() {
        // the step of the run that is furthest behind
        const steps = this.runs.map((run) => {
            if (!run.slips) {
                return 1;
            }
            if (run.state === "draft") {
                return 2;
            }
            return run.state === "done" ? 3 : 4;
        });
        return steps.length ? Math.min(...steps) : 1;
    }

    money(value) {
        return formatCurrency(value || 0, user.activeCompany?.currency_id || undefined, {
            digits: [16, this.data.currency.digits],
        });
    }

    shortMoney(value) {
        const symbol = this.data.currency.symbol;
        const amount = Math.round(value || 0).toLocaleString();
        return this.data.currency.position === "after" ? `${amount} ${symbol}` : `${symbol} ${amount}`;
    }

    async go(month) {
        await this.load(month);
    }

    async start() {
        this.state.busy = true;
        try {
            const runId = await this.orm.call("hr.payslip.run", "desk_start", [this.state.month]);
            this.notification.add(_t("Payslips prepared. Check them, then confirm."), { type: "success" });
            await this.openRun(runId);
        } finally {
            this.state.busy = false;
        }
    }

    /** One of the month's files, made on the spot and handed to the browser. */
    async download(file) {
        this.state.fileBusy = file.code;
        try {
            const action = await this.orm.call("hr.payslip.run", "desk_download", [
                this.state.month,
                file.code,
            ]);
            await this.action.doAction(action);
        } finally {
            this.state.fileBusy = false;
        }
    }

    openRun(id) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "hr.payslip.run",
            res_id: id,
            views: [[false, "form"]],
        }, { onClose: () => this.load() });
    }

    openSlip(id) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "hr.payslip",
            res_id: id,
            views: [[false, "form"]],
        });
    }

    openLoan(id) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "hr.loan",
            res_id: id,
            views: [[false, "form"]],
        }, { onClose: () => this.load() });
    }

    newRequest(kind) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "hr.loan",
            views: [[false, "form"]],
            target: "new",
            context: { default_kind: kind, default_repay: kind === "loan" ? "emi" : "full",
                       default_instalments: kind === "loan" ? 6 : 1 },
        }, { onClose: () => this.load() });
    }

    openAction(xmlId, extra = {}) {
        return this.action.doAction(xmlId, { additionalContext: extra, onClose: () => this.load() });
    }

    openEmployeesWithout() {
        return this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Employees without a salary structure"),
            res_model: "hr.employee",
            views: [[false, "list"], [false, "form"]],
            domain: [["payroll_structure_id", "=", false]],
        });
    }

    kindLabel(kind) {
        return kind === "loan" ? _t("Loan") : _t("Advance");
    }

    stateLabel(state) {
        return {
            draft: _t("In preparation"), done: _t("Confirmed"), paid: _t("Paid"),
            submitted: _t("Waiting"), approved: _t("To pay out"), running: _t("Recovering"),
        }[state] || state;
    }
}

registry.category("actions").add("ebshel_hr_payroll.desk", PayrollDesk);
