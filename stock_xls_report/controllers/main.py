# -*- coding: utf-8 -*-
import io
import json

import xlsxwriter

from odoo import http
from odoo.http import request
from odoo.http.stream import content_disposition


class StockMovementSummaryController(http.Controller):

    @http.route('/stock_movement_summary/xlsx', type='http', auth='user', methods=['POST'])
    def xlsx(self, data, **kwargs):
        """The tables as they stand on the page, as a workbook."""
        request.env['stock.movement.summary']._check_reader()
        book = json.loads(data)
        stream = io.BytesIO()
        workbook = xlsxwriter.Workbook(stream, {'in_memory': True})
        number = '#,##0.00;[Red]-#,##0.00;-'
        quantity = '#,##0.###;[Red]-#,##0.###;-'
        title = workbook.add_format({'bold': True, 'font_size': 14})
        note = workbook.add_format({'font_color': '#555555'})
        head = workbook.add_format({'bold': True, 'bg_color': '#E9EDF1', 'border': 1, 'border_color': '#C9D0D7',
                                    'text_wrap': True, 'valign': 'vcenter'})
        cells = {}
        for level, look in {'': {}, 'group': {'bold': True, 'bg_color': '#F5F7F9'},
                            'total': {'bold': True, 'top': 1, 'bottom': 6}}.items():
            cells[level] = (
                workbook.add_format(look),
                workbook.add_format({**look, 'num_format': number}),
                workbook.add_format({**look, 'num_format': quantity}),
            )
        for page in book['sheets']:
            sheet = workbook.add_worksheet(str(page['name'])[:31])
            sheet.write_string(0, 0, str(book['title']), title)
            for index, line in enumerate(book.get('notes', [])):
                sheet.write_string(1 + index, 0, str(line), note)
            top = 2 + len(book.get('notes', []))
            for col, column in enumerate(page['columns']):
                sheet.write_string(top, col, str(column['label']), head)
                sheet.set_column(col, col, column.get('width', 14))
            for index, row in enumerate(page['rows'], start=top + 1):
                text, money, units = cells[row.get('level', '')]
                for col, value in enumerate(row['cells']):
                    # write_string keeps a name that starts with "=" a name
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        sheet.write_number(index, col, value, units if page['columns'][col].get('quantity') else money)
                    else:
                        sheet.write_string(index, col, str(value or ''), text)
            sheet.freeze_panes(top + 1, page.get('freeze', 2))
            sheet.set_landscape()
            sheet.fit_to_pages(1, 0)
            sheet.repeat_rows(top)
        workbook.close()
        return request.make_response(stream.getvalue(), headers=[
            ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('Content-Disposition', content_disposition('%s.xlsx' % str(book['title']))),
        ])
