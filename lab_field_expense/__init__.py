from . import models


def _post_init(env):
    """The stock expense categories an executive meets, under the names they use."""
    for xmlid, label, sequence in (
            ('hr_expense.expense_product_meal', 'Food & Tea', 10),
            ('hr_expense.expense_product_communication', 'Phone', 50),
            ('hr_expense.product_product_no_cost', 'Other', 90)):
        product = env.ref(xmlid, raise_if_not_found=False)
        if product:
            product.write({'fw_expense': True, 'fw_expense_label': label, 'fw_expense_sequence': sequence})
