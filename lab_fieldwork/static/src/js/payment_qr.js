/** @odoo-module **/

import { Component, onWillStart, proxy, t, useProps } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { formatMonetary } from "@web/views/fields/formatters";

/**
 * Pay by UPI: the lab's QR, big, for the doctor to scan off the executive's phone.
 * (client, 2026-12-14)
 *
 * The QR is the one printed on the invoices. With the lab's UPI ID known the
 * phone draws one with the amount in it instead, so the doctor only confirms.
 * Nothing is recorded here: the payment is still entered as UPI in Cash in or on
 * the visit.
 */
export class PaymentQrDialog extends Component {
    static template = "lab_fieldwork.PaymentQrDialog";
    static components = { Dialog };
    props = useProps({
        close: t.function(),
        amount: t.number().optional(),
        reference: t.string().optional(),
    });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({
            loading: true,
            qr: null,
            amount: this.props.amount > 0 ? String(Math.round(this.props.amount * 100) / 100) : "",
        });
        onWillStart(async () => {
            try {
                this.state.qr = await this.orm.call("res.company", "fw_payment_qr", []);
            } finally {
                this.state.loading = false;
            }
        });
    }

    get amount() {
        const value = parseFloat(String(this.state.amount).replace(/[^0-9.]/g, ""));
        return Number.isFinite(value) && value > 0 ? Math.round(value * 100) / 100 : 0;
    }

    get upiId() {
        return (this.state.qr && this.state.qr.upi_id) || "";
    }

    /** The UPI link the QR holds: payee, and the amount when there is one. */
    get upiLink() {
        const qr = this.state.qr;
        const parts = [
            `pa=${encodeURIComponent(this.upiId).replace(/%40/g, "@")}`,
            `pn=${encodeURIComponent(qr.payee || "")}`,
            `cu=${encodeURIComponent(qr.currency || "INR")}`,
        ];
        if (this.amount) {
            parts.push(`am=${this.amount.toFixed(2)}`);
        }
        const note = (this.props.reference || "").slice(0, 50);
        if (note) {
            parts.push(`tn=${encodeURIComponent(note)}`);
        }
        return "upi://pay?" + parts.join("&");
    }

    /** With the UPI ID: drawn here, the amount in it. Else the stored picture. */
    get src() {
        const qr = this.state.qr;
        if (!qr) {
            return "";
        }
        if (this.upiId && (this.amount || !qr.image)) {
            return `/report/barcode/?barcode_type=QR&width=600&height=600&quiet=1&barLevel=M&value=${encodeURIComponent(this.upiLink)}`;
        }
        return qr.image || "";
    }

    /** True when the doctor still has to type the amount in their app. */
    get typesAmount() {
        return !!this.amount && !(this.upiId && this.src.startsWith("/report/barcode"));
    }

    money(value) {
        return formatMonetary(value, { currencyId: this.state.qr && this.state.qr.currency_id });
    }

    onAmount(ev) {
        this.state.amount = ev.target.value;
    }

    get title() {
        return _t("Pay by UPI");
    }
}
