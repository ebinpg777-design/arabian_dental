# -*- coding: utf-8 -*-
{
    'name': 'Lab Festival Wish',
    'version': '20.0.1.1.0',
    'summary': "The wish of today's festival on My Day and the Station Board",
    'description': """
Lab Festival Wish
=================
The festival wish of the day, in the corner of the executive's My Day and of the
production's Station Board.

A module of its own, not a dependency of Lab Field Work: that would load the backend
theme before Lab Field Work, and the theme then replaces the part of the top bar the
phone's Home button hangs on.
""",
    'category': 'Services/Field Service',
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'license': 'OPL-1',
    'depends': ['lab_fieldwork', 'lab_workcenter_scan', 'ebshel_festival_wish'],
    'assets': {
        'web.assets_backend': [
            'lab_festival_wish/static/src/my_day_wish.js',
            'lab_festival_wish/static/src/my_day_wish.xml',
            'lab_festival_wish/static/src/station_wish.js',
            'lab_festival_wish/static/src/station_wish.xml',
        ],
    },
    'installable': True,
    'auto_install': True,
    'application': False,
}
