# -*- coding: utf-8 -*-
{
    'name': 'Lab Holiday Wish',
    'version': '20.0.1.0.0',
    'summary': "The wish of today's public holiday on My Day",
    'description': """
Lab Holiday Wish
================
The wish written on a public holiday, above the executive's My Day.

A module of its own, not a dependency of Lab Field Work: that would load the backend
theme before Lab Field Work, and the theme then replaces the part of the top bar the
phone's Home button hangs on.
""",
    'category': 'Services/Field Service',
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'license': 'OPL-1',
    'depends': ['lab_fieldwork', 'ebshel_public_holiday_wish'],
    'assets': {
        'web.assets_backend': [
            'lab_holiday_wish/static/src/my_day_wish.js',
            'lab_holiday_wish/static/src/my_day_wish.xml',
        ],
    },
    'installable': True,
    'auto_install': True,
    'application': False,
}
