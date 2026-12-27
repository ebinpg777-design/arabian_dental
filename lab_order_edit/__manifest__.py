# -*- coding: utf-8 -*-
{
    'name': 'Lab Order Edit — Change an Order at the Bench',
    'version': '20.0.1.0.0',
    'category': 'Manufacturing/Manufacturing',
    'summary': 'Technicians change a sales order from the Station Board: add items, '
               'jaw, teeth, quantity, shade, patient and special instructions',
    'description': """
Edit an Order at the Bench
==========================
The technician holding the case often learns what the order does not say: a third
tooth prepared, another shade on the box, a due date the doctor gave on the phone.
The Station Board's **Edit order** button (and the same button on every card) opens
the order as the Scans desk shows a new scan - patient, items with jaw, teeth,
quantity, shade and a remark, the order's shade and due date, and *Anything
special*.

* No Sales rights are given: the order is read and written by the board, for a
  person posted to the bench, and only these fields. No prices are shown.
* What a change does is said before it is saved: a new item starts a new job, a
  changed product or quantity reaches the running job through the order's
  amendment (the steps already done are kept), a removed item stops its job.
* A finished job's item cannot be changed. Every save is written on the order.
* The doctor is not sent "Case Registered" again when the order is confirmed
  again after a change.
""",
    'author': 'Ebin P G',
    'website': 'https://www.arabiandentallab.com',
    'license': 'LGPL-3',
    'depends': ['lab_workcenter_scan', 'lab_order_control', 'lab_whatsapp'],
    'data': [],
    'assets': {
        'web.assets_backend': [
            'lab_order_edit/static/src/scss/order_edit.scss',
            'lab_order_edit/static/src/js/order_edit_dialog.js',
            'lab_order_edit/static/src/js/station_order_edit.js',
            'lab_order_edit/static/src/xml/order_edit_dialog.xml',
            'lab_order_edit/static/src/xml/station_order_edit.xml',
        ],
        'web.assets_tests': [
            'lab_order_edit/static/tests/tours/order_edit.js',
        ],
    },
    'installable': True,
    'application': False,
}
