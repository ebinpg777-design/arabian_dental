{
    'name': 'Lab Payroll',
    'version': '20.0.1.4.0',
    'summary': "The lab's payslip on its own stationery, its WPS wage register and its monthly salary sheet",
    'description': """
Lab Payroll
===========
Payroll the way the lab keeps it, on top of Payroll - India.

* **Payslip** printed on the lab's stationery: the invoice's letterhead card, the
  title in the brand red, the employee and the days of the month in cards, earnings
  beside deductions, the net pay in figures and words, the authorised signatory and
  the closing bar - one page per employee.
* **WPS wage register**: the Labour Commissionerate's sheet as the lab uploads it
  (Excel 97-2003, the 44 columns), one button on the pay run.
* **Salary sheet**: the lab's monthly workbook - permanent staff, contract staff,
  trainees and daily wages, executives' commission and the staff list - from every
  pay run of the month, one button on the pay run.
* **Payslip on WhatsApp**: a button on the payslip and on each row of the list
  sends the PDF to the employee's own WhatsApp number, and shows when it was sent
  and opened.
* Which tab and heading each salary structure's people go under is set on the
  structure (Payroll > Configuration > Salary Structures).
""",
    'category': 'Human Resources/Payroll',
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'website': 'https://www.arabiandentallab.com',
    'license': 'LGPL-3',
    # sale_custom: the letterhead, the paper format and the stylesheet of the
    # lab's invoice, which the payslip prints on.
    # lab_whatsapp: the payslip to the employee on WhatsApp.
    'depends': ['ebshel_l10n_in_hr_payroll', 'sale_custom', 'lab_whatsapp'],
    'data': [
        'report/payslip_report.xml',
        'views/views.xml',
        'views/hr_employee_views.xml',
        'views/payslip_whatsapp_views.xml',
    ],
    'assets': {
        'web.report_assets_common': [
            'lab_payroll/static/src/scss/payslip_report.scss',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
}
