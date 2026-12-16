{
    'name': 'Lab Order Form Layout',
    'version': '20.0.1.0.0',
    'summary': "The order's header in three columns, its flags as chips, what came with the case as tap answers",
    'description': """
Lab Order Form Layout
=====================
The head of the sales order, laid out to be read without scrolling (client,
2026-12-16: "re arrange these fields to 3 columns ... to avoid the large scrolling").

* **Flags as chips** in one row: Rework, Trial, Repair, 3D Model Print, Deliver to
  Patient, Deliver to Custom Address, Doctor Call Needed - a tap turns one on; what a
  flag needs (the rework's source and reason, the address, the doctor call's reason)
  opens under the row only while it is on.
* **Three columns**: the case (customer, patient, shade, material), the dates
  (priority as buttons, quotation / order date, expiry, delivery date, payment
  terms) and the people (department, salesperson, sales route, technicians).
* **What came with the case** in one wrapping row of tap answers - impression,
  tray, scanned impression, wax bite, opposing and pre cutting model - as on the
  manufacturing order.

Nothing is added or removed: the fields other modules put on the order are moved,
after all of them (hence the dependencies and the late view priority).
""",
    'category': 'Sales/Sales',
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'website': 'https://www.arabiandentallab.com',
    'license': 'LGPL-3',
    # every module that puts a field in the order's header: the layout moves them
    # after all of them have
    'depends': [
        'sale_custom', 'lab_rework', 'lab_order_control', 'lab_cost_centre', 'lab_delivery',
        'lab_fieldwork', 'lab_production_sheet', 'lab_doctor_desk',
    ],
    'data': [
        'views/sale_order_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_order_form/static/src/flag_chip.js',
            'lab_order_form/static/src/flag_chip.xml',
            'lab_order_form/static/src/order_form.scss',
        ],
    },
    'installable': True,
    'application': False,
}
