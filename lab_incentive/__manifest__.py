# -*- coding: utf-8 -*-
{
    'name': 'Lab Incentive',
    'version': '20.0.2.0.0',
    'summary': "Monthly executive incentives: calculate, approve, disburse (R19/R20)",
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'category': 'Sales',
    'license': 'LGPL-3',
    # lab_collections: the 'paid' basis asks its countback - payment_state never
    # reaches 'paid' on a ledger whose receipts are never reconciled.
    # lab_ceo_dashboard: the manager menus hang under its root (undeclared on 19.0,
    # where the two were always installed together).
    # account: the incentive menus hang off the Accounting menu and the access rows
    # name account.group_account_manager, so it is declared even though
    # lab_collections already brings it in.
    # lab_finance_ops: the Collected basis counts a cheque when its register says it
    # cleared (client, 2026-11-23).
    'depends': ['account', 'lab_fieldwork', 'lab_delivery', 'ebshel_dynamic_filter',
                'lab_collections', 'lab_ceo_dashboard', 'lab_finance_ops'],
    'data': [
        'security/incentive_security.xml',
        'data/ir_sequence.xml',
        'data/ir_cron.xml',
        'views/product_views.xml',
        'views/res_partner_views.xml',
        'views/incentive_rule_views.xml',
        'views/incentive_sheet_views.xml',
        'wizard/generate_sheets_views.xml',
        'views/menus.xml',
        'views/res_config_settings_views.xml',
        'report/incentive_report.xml',
        'report/incentive_report_templates.xml',
        'data/filter_tiles.xml',
        'security/ir.access.csv',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_incentive/static/src/xml/my_day_incentive.xml',
            'lab_incentive/static/src/js/slab_widget.js',
            'lab_incentive/static/src/xml/slab_widget.xml',
            'lab_incentive/static/src/scss/slab_widget.scss',
            'lab_incentive/static/src/js/collection_widget.js',
            'lab_incentive/static/src/xml/collection_widget.xml',
            'lab_incentive/static/src/js/preview_widget.js',
            'lab_incentive/static/src/xml/preview_widget.xml',
            'lab_incentive/static/src/scss/collection_widget.scss',
            'lab_incentive/static/src/js/incentive_desk.js',
            'lab_incentive/static/src/xml/incentive_desk.xml',
            'lab_incentive/static/src/scss/incentive_desk.scss',
        ],
    },
    'installable': True,
    'application': False,
}
