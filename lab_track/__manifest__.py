# -*- coding: utf-8 -*-
{
    'name': 'Lab Track a Work',
    'version': '20.0.1.8.1',
    'summary': "Find a case by number, name, teeth, bench or due date, and see everything about it on one screen (R18)",
    'description': """
Track a Work
============
One search box and one screen. Type a sale order, delivery, rework, invoice or patient
name and get the whole journey at once — verification, doctor calls, every
manufacturing order and its work orders, delivery with its outcome, invoices, reworks.

Built because the alternative is six screens and a dozen clicks: a manager on the phone
to a doctor cannot navigate a menu tree while being asked "where is my case".

Find the case when nobody is holding its number: words, a tooth chart, stage, due
date, bench, technician, route and product category narrow one list of orders, and the
quick tiles answer the daily questions (overdue, due today, urgent, pending, ready).

No new application — it lives under Management.
    """,
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'category': 'Sales',
    'license': 'LGPL-3',
    # lab_rework is the most downstream module and pulls in delivery, order control,
    # fieldwork and account with it — everything this screen has to read.
    # lab_workcenter_scan for the read-only Track Order on the Station Board.
    # lab_fieldwork (already under lab_rework) named for what the search borrows from
    # it: Route Orders' row and stage rule, and the reader's own watch list.
    'depends': ['lab_rework', 'lab_workcenter_scan', 'lab_fieldwork'],
    'data': [
        'views/track_views.xml',
        'security/ir.access.csv',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_track/static/src/js/track.js',
            'lab_track/static/src/xml/track.xml',
            'lab_track/static/src/scss/track.scss',
            'lab_track/static/src/xml/station_track.xml',
            'lab_track/static/src/bench/bench_track.js',
            'lab_track/static/src/bench/bench_track.xml',
            'lab_track/static/src/bench/bench_track.scss',
            'lab_track/static/src/bench/station_bench_track.js',
        ],
    },
    'installable': True,
    'application': True,
}
