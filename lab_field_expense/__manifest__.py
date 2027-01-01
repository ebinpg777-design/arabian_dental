# -*- coding: utf-8 -*-
{
    'name': 'Lab Field Expenses',
    'version': '20.0.1.3.0',
    'summary': "An expense from My Day in three taps: what it was, how much, a photo of the bill",
    'description': """
The field executives' expenses, on the screen they already work from
(client, 2026-12-31: "provide an option in field executives widget to enter the
expenses ... utmost user friendly and easiness of adding expenses").

* **Add**: what it was for as big buttons, the amount on large keys that also add up
  (50+70), a photo of the bill, and the clinic of the moment as a tap. What a person
  claims again and again is offered whole: one tap adds it.
* **Kept on the phone** until the server has it: an expense entered without signal is
  sent by itself when the signal is back, and never twice.
* **My list**: what was entered, day by day, and where each stands. Until the night an
  expense can be changed or removed; then it goes to the office by itself.

* **My Report**: the collection and expense sheet, one line a day - cash, cheque,
  transfer, kilometres and what they pay, food, other - to read and to print. The
  executive says for each day whether the kilometres are the Travel's or the GPS's;
  the Travel claim follows, until it is approved.

Everything lands in Odoo's own Expenses, through its own rules, and is approved on the
Expense Desk like anybody else's. Kilometres stay where they are: on the Travel claim.

Which buttons there are: Expenses, Configuration, Categories - "On the field sheet".
""",
    'category': 'Services/Field Service',
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'license': 'OPL-1',
    'depends': ['lab_fieldwork', 'ebshel_hr_expense'],
    'data': [
        'report/field_sheet_report.xml',
        'views/field_sheet_views.xml',
        'data/categories.xml',
        'data/cron.xml',
        'views/category_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'lab_field_expense/static/src/scss/field_expense.scss',
            'lab_field_expense/static/src/js/outbox.js',
            'lab_field_expense/static/src/js/field_expense.js',
            'lab_field_expense/static/src/xml/field_expense.xml',
            'lab_field_expense/static/src/js/my_day_expense.js',
            'lab_field_expense/static/src/xml/my_day_expense.xml',
            'lab_field_expense/static/src/scss/field_sheet.scss',
            'lab_field_expense/static/src/js/field_sheet.js',
            'lab_field_expense/static/src/xml/field_sheet.xml',
        ],
    },
    'post_init_hook': '_post_init',
    'installable': True,
    'auto_install': True,
    'application': False,
}
