# -*- coding: utf-8 -*-
{
    'name': 'Lab Quality Check',
    'version': '20.0.1.0.0',
    'category': 'Manufacturing/Manufacturing',
    'summary': "Scan or find a finished work and mark it Checked, or send it back with a reason",
    'description': """
Quality Check
=============
One screen for the person who checks finished work before it leaves the lab.

* Scan the job sheet or the case sticker, or type the job / order number, or a
  patient's or a clinic's name.
* The work is shown in plain words: what it is, the teeth, the shade, what the
  doctor asked for, and who made each step.
* One button marks it **Checked**. A work that is not right is **sent back** with
  a reason, to the bench it has to return to, and is checked again when it comes
  back.
* What is ready to be checked, what was sent back and what was checked today are
  listed beside it; a check made by mistake is taken back with one tap.

A check is a record of its own (who, when, the result, the reason), kept on the
job, printed as "Final Checked by" on the production report, and - when the job is
standing at its Final Check step - that step is finished under the checker's name,
so the station board and the trackers say the same thing.

The screen is an app of its own with its own access group; the people who use it
need no other manufacturing access.
""",
    'author': 'Ebin P G',
    'website': 'https://www.arabiandentallab.com',
    'depends': [
        'lab_production_sheet',   # the Final Check step, the sheet that prints who checked
    ],
    'data': [
        'security/quality_check_security.xml',
        'security/ir.access.csv',
        'data/quality_reason_data.xml',
        'views/quality_check_views.xml',
        'views/mrp_production_views.xml',
        'views/quality_check_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_quality_check/static/src/quality_desk/quality_desk.js',
            'lab_quality_check/static/src/quality_desk/quality_desk.xml',
            'lab_quality_check/static/src/quality_desk/quality_desk.scss',
        ],
    },
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
