/** @odoo-module **/

import { proxy } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { LabMyDay } from "@lab_fieldwork/js/my_day";
import { FieldExpenseSheet } from "@lab_field_expense/js/field_expense";

LabMyDay.components = { ...LabMyDay.components, FieldExpenseSheet };

patch(LabMyDay.prototype, {
    setup() {
        super.setup();
        this.expenseBook = useService("lab_field_expenses");
        this.expenses = proxy({ open: false });
    },

    openFieldSheet() {
        this.action.doAction("lab_field_expense.action_field_sheet");
    },
});
