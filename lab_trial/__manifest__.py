# -*- coding: utf-8 -*-
{
    'name': 'Lab Trials',
    'version': '20.0.1.1.0',
    'summary': "Resin, metal and bisque trials: sent from the bench, answered at the scan of the real work",
    'description': """
A trial is the work in hand sent to the clinic before it is finished - a resin
copy of the design, the metal coping, the ceramic at bisque. The bench that
holds the job sends it: the job and its job sheet become a Trial order (TR)
and the case gets a fresh job of its own that waits, off every bench, for the
doctor's word. The bench that next scans the real work is asked what the doctor
said, in one tap: the case's job goes on, and the trial is closed - never
billed, with no step left waiting and no material taken out of stock for it.
""",
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'category': 'Manufacturing',
    'license': 'LGPL-3',
    'depends': ['lab_rework', 'lab_workcenter_scan', 'lab_delivery', 'lab_masters',
                'lab_order_control', 'lab_whatsapp', 'hr'],
    'data': [
        'security/ir.access.csv',
        'data/trial_data.xml',
        'data/trial_cron.xml',
        'views/trial_type_views.xml',
        'views/sale_order_views.xml',
        'views/lab_delivery_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_trial/static/src/scss/trial.scss',
            'lab_trial/static/src/js/trial_panels.js',
            'lab_trial/static/src/js/station_trial.js',
            'lab_trial/static/src/js/trial_journey.js',
            'lab_trial/static/src/xml/trial_panels.xml',
            'lab_trial/static/src/xml/station_trial.xml',
            'lab_trial/static/src/xml/trial_journey.xml',
        ],
    },
    'installable': True,
    'application': False,
}
