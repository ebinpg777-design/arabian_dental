# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    fw_expense = fields.Boolean(
        "On the Field Sheet",
        help="A button for this category on the expense sheet of the field executives.")
    fw_expense_label = fields.Char(
        "Name on the Button", translate=True,
        help="A short name for the button. Empty: the category's own name.")
    fw_expense_sequence = fields.Integer("Place on the Field Sheet", default=60)
