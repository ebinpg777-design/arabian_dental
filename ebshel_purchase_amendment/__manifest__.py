# Part of ebshel_purchase_amendment. See LICENSE file for full copyright and licensing details.
{
    "name": "Purchase Order Amendment",
    "version": "20.0.1.0.1",
    "category": "Supply Chain/Purchase",
    "summary": "Change the products of a confirmed purchase order: swap, add or remove "
    "lines, with the open receipt kept in step and every change on record.",
    "description": """
Purchase Order Amendment
========================
Odoo fixes the product of a line once the order is confirmed. **Amend PO** opens
the order's lines in one list, where a Purchase Administrator can change the
product, quantity, unit, price and taxes, add lines and remove lines.

* The open receipt follows: the old product leaves it and the new one takes its
  place on the same receipt.
* What has been received or billed stays: such a line keeps its product, and its
  quantity cannot go below what has arrived or been billed. The rest can be
  ordered as another product on a new line.
* A line that came from a purchase request (ebshel_purchase_request) goes to zero
  instead of being deleted, so the request keeps its history.
* The reason and each change, old and new, are written on the order and on its
  open receipt, and the order shows how often it was amended.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["purchase_stock"],
    "data": [
        "security/ir.access.csv",
        "wizard/purchase_order_amend_views.xml",
        "views/purchase_order_views.xml",
    ],
    "images": ["static/description/icon.png"],
    "installable": True,
    "application": False,
}
