# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models

# The pictures a category can carry on the desk (Font Awesome 4, as Odoo ships it).
EXPENSE_ICONS = [
    ('fa-file-text-o', 'Bill'),
    ('fa-cutlery', 'Food'),
    ('fa-coffee', 'Tea and refreshments'),
    ('fa-car', 'Car'),
    ('fa-motorcycle', 'Two-wheeler'),
    ('fa-tint', 'Fuel'),
    ('fa-bus', 'Bus'),
    ('fa-train', 'Train'),
    ('fa-plane', 'Flight'),
    ('fa-taxi', 'Taxi'),
    ('fa-road', 'Toll and parking'),
    ('fa-bed', 'Stay'),
    ('fa-phone', 'Phone'),
    ('fa-wifi', 'Internet'),
    ('fa-truck', 'Courier and freight'),
    ('fa-pencil', 'Stationery'),
    ('fa-print', 'Printing'),
    ('fa-wrench', 'Repairs'),
    ('fa-medkit', 'Medical'),
    ('fa-gift', 'Gifts'),
    ('fa-users', 'Staff welfare'),
    ('fa-graduation-cap', 'Training'),
    ('fa-shopping-basket', 'Purchases'),
    ('fa-bolt', 'Electricity'),
    ('fa-home', 'Rent'),
]

# What a category is called says what it is, most of the time.
ICON_WORDS = [
    ('fa-tint', ('fuel', 'petrol', 'diesel', 'cng')),
    ('fa-car', ('mileage', 'kilomet', 'vehicle', 'car ')),
    ('fa-motorcycle', ('bike', 'two wheeler', 'two-wheeler', 'scooter')),
    ('fa-taxi', ('taxi', 'cab', 'auto')),
    ('fa-bus', ('bus',)),
    ('fa-train', ('train', 'rail', 'metro')),
    ('fa-road', ('toll', 'parking')),
    ('fa-bed', ('hotel', 'accommodation', 'lodg', 'stay', 'room')),
    ('fa-plane', ('flight', 'air', 'travel', 'ticket', 'trip')),
    ('fa-coffee', ('tea', 'coffee', 'refresh', 'snack')),
    ('fa-cutlery', ('meal', 'food', 'lunch', 'dinner', 'breakfast', 'restaurant')),
    ('fa-wifi', ('internet', 'broadband', 'wifi', 'data')),
    ('fa-phone', ('phone', 'mobile', 'recharge', 'communication', 'telephone')),
    ('fa-truck', ('courier', 'freight', 'parcel', 'post', 'delivery', 'transport')),
    ('fa-print', ('print', 'photocopy', 'xerox')),
    ('fa-pencil', ('stationery', 'stationary', 'office suppl')),
    ('fa-wrench', ('repair', 'maintenance', 'service')),
    ('fa-medkit', ('medical', 'medicine', 'hospital')),
    ('fa-gift', ('gift',)),
    ('fa-users', ('welfare', 'staff', 'team')),
    ('fa-graduation-cap', ('training', 'course', 'seminar', 'conference')),
    ('fa-bolt', ('electric', 'power')),
    ('fa-home', ('rent',)),
    ('fa-shopping-basket', ('purchase', 'material', 'consumable', 'grocery')),
]


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    expense_desk_icon = fields.Selection(
        EXPENSE_ICONS, string='Picture on the Expense Desk',
        help="The picture this category carries on the Expense Desk. Leave empty and "
             "one is chosen from the category's name.")

    def _expense_desk_icon(self):
        """The picture of this category: the one chosen, else one its name suggests."""
        self.ensure_one()
        if self.expense_desk_icon:
            return self.expense_desk_icon
        name = ' %s ' % (self.name or '').lower()
        for icon, words in ICON_WORDS:
            if any(word in name for word in words):
                return icon
        return 'fa-file-text-o'
