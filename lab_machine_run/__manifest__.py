# -*- coding: utf-8 -*-
{
    'name': 'Lab Machine Runs',
    'version': '20.0.1.1.0',
    'summary': "Printing and Sintering on the Station Board: many jobs on one machine, started and taken off together",
    'description': """
A 3D printer or a sintering furnace takes many jobs at once. On the benches
that work that way the Station Board shows the machines; a machine is loaded
with the jobs waiting at the bench - tapped or scanned in - and started, which
takes every job on in one go. Taking the run off hands every job on to its next
bench; a piece that failed goes back to waiting, to run again.

The 3D printers are the Scans app's own: a printer busy with a bench run takes
no scan plate, and the other way round. Sintering furnaces and other bench
machines have a list of their own.
""",
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'category': 'Manufacturing',
    'license': 'LGPL-3',
    'depends': ['lab_workcenter_scan', 'lab_scan_register', 'lab_masters'],
    'data': [
        'security/ir.access.csv',
        'data/sequence.xml',
        'views/machine_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_machine_run/static/src/scss/machine_run.scss',
            'lab_machine_run/static/src/js/run_dialog.js',
            'lab_machine_run/static/src/js/station_runs.js',
            'lab_machine_run/static/src/xml/run_dialog.xml',
            'lab_machine_run/static/src/xml/station_runs.xml',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
}
