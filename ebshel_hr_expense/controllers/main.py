# Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.
import json

from odoo import http
from odoo.http import request
from odoo.http.stream import content_disposition


class ExpenseDeskController(http.Controller):

    @http.route('/ebshel_hr_expense/report.xlsx', type='http', auth='user', methods=['GET'])
    def report_xlsx(self, options='{}', **_kwargs):
        """The desk's report as a workbook, read as the user who asked."""
        try:
            parsed = json.loads(options)
        except ValueError:
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {}
        name, content = request.env['hr.expense'].desk_report_xlsx(parsed)
        return request.make_response(content, headers=[
            ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('Content-Disposition', content_disposition(name)),
            ('Content-Length', str(len(content))),
        ])
