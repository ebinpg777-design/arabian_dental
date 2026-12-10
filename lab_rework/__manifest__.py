# -*- coding: utf-8 -*-
{
    'name': 'Lab Rework',
    'version': '20.0.2.5.0',
    'summary': "Reworks as sale orders: tick Rework, give a reason, optionally point at the original job",
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'category': 'Manufacturing',
    'license': 'LGPL-3',
    'depends': ['lab_fieldwork', 'lab_order_control', 'lab_delivery', 'account', 'lab_masters', 'lab_workcenter_scan'],
    'data': [
        'data/ir_sequence.xml',
        'data/ir_sequence_trial.xml',
        'data/rework_reason_data.xml',
        'views/rework_views.xml',
        'views/menus.xml',
        'views/case_kind_views.xml',
        'views/kind_change_views.xml',
        'data/filter_tiles.xml',
        'security/ir.access.csv',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_rework/static/src/scss/rework_ribbon.scss',
        ],
    },
    'installable': True,
    'application': False,
}
