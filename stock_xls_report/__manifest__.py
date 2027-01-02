# -*- coding: utf-8 -*-
{
    'name': 'Stock Movement Summary',
    'version': '20.0.2.0.0',
    'category': 'Inventory',
    'summary': 'Opening, movements and closing stock on screen, by quantity or value, with the transfers between locations',
    'description': """
Stock Movement Summary
======================
A live page in Inventory > Reporting. For any period it shows, per product and
category, Opening + Purchase + Production + Transfers in - Transfers out - Used
- Issued to production - Sale +/- Adjustments = Closing, by value or quantity.

* Transfers: every route between two locations with its value, the products on
  it and the movements behind it.
* Locations: the same figures, one row per location.
* Every figure opens the movements it is made of, and their documents.
* What is on the screen exports to Excel.

Odoo puts no value on a move between two internal locations, so every figure is
valued the same way: quantity x the product's present cost. That keeps opening
plus movements equal to closing.
""",
    'author': 'Ebin P G',
    'depends': ['stock', 'mrp'],
    'data': [
        'views/stock_movement_summary_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'stock_xls_report/static/src/stock_movement_summary.js',
            'stock_xls_report/static/src/stock_movement_summary.xml',
            'stock_xls_report/static/src/stock_movement_summary.scss',
        ],
    },
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
