# -*- coding: utf-8 -*-
{
    'name': 'Lab Optional Steps',
    'version': '20.0.1.0.0',
    'summary': "Optional steps (Milling, Model Creation, Printing): the bench before says which the job needs",
    'description': """
Some steps are not needed by every job: after Designing a case may be milled,
printed, both, or neither. A work centre marked Optional Step is one of them.

When a bench hands a job on and optional steps come next, the Station Board asks
"What does this job need next?" before the job moves: each optional step is a
tile, ticked by default, and the button says where the job goes. A step left out
is closed as Skipped - with who and when - and the job goes on to the step after
it; nothing waits for it. The question comes again at every optional step that
still has optional steps after it, so a choice can be changed on the way, and the
office can bring a skipped step back from the manufacturing order while the job
has not gone past it. Start again brings every skipped step back.

Nothing is ever skipped without a person choosing it: a job finished some other
way keeps every step.
""",
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'category': 'Manufacturing',
    'license': 'LGPL-3',
    'depends': ['lab_workcenter_scan', 'lab_masters'],
    'data': [
        'views/mrp_workcenter_views.xml',
        'views/mrp_production_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_optional_steps/static/src/scss/optional_steps.scss',
            'lab_optional_steps/static/src/js/optional_steps_dialog.js',
            'lab_optional_steps/static/src/js/station_optional.js',
            'lab_optional_steps/static/src/xml/optional_steps_dialog.xml',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
}
