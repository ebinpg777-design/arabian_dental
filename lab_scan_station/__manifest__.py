# -*- coding: utf-8 -*-
{
    'name': 'Scans on the Station Board',
    'version': '20.0.1.1.0',
    'category': 'Manufacturing',
    'summary': "Where the scan is the order: the register follows its job through the benches "
               "and onto the 3D printer, and the Station Board gets a Scans desk",
    'description': """
Scans on the Station Board
==========================
For a company whose scans become orders at once (Scans > Configuration > Settings >
"The scan is the order"). The register, the order's jobs and the machines are then one
story:

* **The register follows its job.** Its status moves by itself - Sent for Printing when
  the job reaches the Printing bench, Print In Progress when it is taken or loaded on a
  machine, Printed when the step is handed on - and its form says where the job stands
  now, who has it, and which machine run it is on.
* **A Scans desk on the Station Board**, for the people who register scans: what has
  arrived and still waits to be registered (one tap: Confirm & create order), and the
  scans in the lab with their bench, technician and machine. Nothing is typed twice.
* **The scan's files at the bench.** A job that came from a scan says so on its card;
  a tap shows the download link and the files, so the designer does not ask the office.
""",
    'author': 'Ebin P G',
    'license': 'LGPL-3',
    'depends': ['lab_scan_register', 'lab_workcenter_scan', 'lab_machine_run'],
    'data': [
        'views/scan_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_scan_station/static/src/scss/scan_desk.scss',
            'lab_scan_station/static/src/js/scan_desk.js',
            'lab_scan_station/static/src/js/station_scans.js',
            'lab_scan_station/static/src/xml/scan_desk.xml',
            'lab_scan_station/static/src/xml/station_scans.xml',
        ],
    },
    'installable': True,
    'application': False,
}
