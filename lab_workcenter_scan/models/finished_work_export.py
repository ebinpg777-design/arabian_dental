# -*- coding: utf-8 -*-
"""Finished works, on paper and in a sheet.

The day screen is read on a phone and forgotten; what a lead hands to the
office at the end of a month, or a technician asks to be shown, is a page.
(client, 2026-12-31: "needs to export report to PDF and excel")

Both files are of what the screen they were asked from is showing - the same
person or everybody, the same day, week or month, the category picked and the
words typed in the search - and are read with the same rights as the screen,
so a bench user's file holds what their screen holds and no more.

WHAT IS LISTED. The screen lists steps, the newest two hundred. A file lists
all of them, and before them the WORKS: each job once a day, with its units
once and the steps it was given that day beside it - the rows the big number
is the sum of, so a page can be added up by hand and come to the figure at
its top.
"""
import base64
import io
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# A PDF is for reading: past this many works it carries the figures and says
# where the list is. A sheet has no such trouble.
PDF_WORKS = 1500
# More steps than this is not a report of a period, it is the table.
EXPORT_STEPS = 100000

PDF_HANDOFF = 'lab_finished_works_report'

STEP_FIELDS = [
    'finished_at', 'finished_on', 'patient', 'product_id', 'categ_id', 'operation',
    'workcenter_id', 'job_units', 'sale_id', 'production_id', 'partner_id', 'shade',
    'arch', 'role', 'technician_id',
]


class LabFinishedWork(models.Model):
    _inherit = 'lab.finished.work'

    @api.model
    def board_export(self, fmt, day=None, span='day', who=None, categ_id=None, query=''):
        """The screen as a file -> {'name', 'mimetype', 'data' (base64)}."""
        if fmt not in ('pdf', 'xlsx'):
            raise UserError(_("A finished works report is a PDF or an Excel sheet."))
        report = self._export_data(day, span, who, categ_id, query)
        if fmt == 'xlsx':
            content = self._export_xlsx(report)
            mimetype = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        else:
            content = self._export_pdf(report, {
                'day': day, 'span': span, 'who': who, 'categ_id': categ_id, 'query': query})
            mimetype = 'application/pdf'
        return {
            'name': '%s.%s' % (report['file'], fmt),
            'mimetype': mimetype,
            'data': base64.b64encode(content).decode(),
        }

    # ------------------------------------------------------------------
    # What both files say.
    # ------------------------------------------------------------------
    @api.model
    def _export_data(self, day=None, span='day', who=None, categ_id=None, query=''):
        scope = self._board_scope(day, span, who, categ_id)
        span, start, end = scope['span'], scope['start'], scope['end']
        person, domain = scope['person'], scope['domain']
        Station = self.env['lab.station']

        bound = self.env.user.has_group('lab_workcenter_scan.group_workcenter_bound')
        whose = person.sudo().name if person else (_("My bench") if bound else _("Everyone"))
        if span == 'day':
            period = start.strftime('%a %d %b %Y')
        elif span == 'week':
            period = '%s - %s' % (start.strftime('%d %b %Y'), end.strftime('%d %b %Y'))
        else:
            period = start.strftime('%B %Y')

        kpi = self._board_total(domain)
        by_day = self._board_figures(domain, 'finished_on')
        days = [dict(by_day[when], day=when, label=when.strftime('%a %d %b'))
                for when in sorted(when for when in by_day if when)]
        stats = False
        if span != 'day' and days:
            best = max(days, key=lambda d: (d['units'], d['works']))
            stats = {
                'days': len(days),
                'avg_units': round(kpi['units'] / len(days), 1),
                'best': best,
            }
        target = False
        if person and span == 'day' and self._board_sees_target_of(person):
            target = self._board_target(scope['day'], person)

        # The list: the category picked on the screen and the words typed over it.
        category = self.env['product.category'].sudo().browse(scope['categ_id']).exists()
        listed = domain + ([('categ_id', '=', category.id)] if category else [])
        if self.search_count(listed) > EXPORT_STEPS:
            raise UserError(_(
                "That is more than %s finished steps. Pick a shorter period.", EXPORT_STEPS))
        steps = self.search_fetch(listed, STEP_FIELDS, order='finished_at, id')
        text = (query or '').strip().lower()
        rows = [row for row in self._export_rows(steps)
                if not text or any(text in (row[key] or '').lower() for key in (
                    'patient', 'order', 'job', 'product', 'clinic', 'technician', 'bench'))]
        works = self._export_works(rows)

        groups = []
        for work in works:
            if not groups or groups[-1]['day'] != work['day']:
                groups.append({'day': work['day'], 'label': work['day_label'],
                               'units': 0, 'works': 0, 'rows': []})
            group = groups[-1]
            group['rows'].append(work)
            group['units'] += work['units']
            group['works'] += 1

        name = _("Finished works - %(whose)s - %(period)s", whose=whose, period=period)
        return {
            'whose': whose,
            'everyone': not person,
            'span': span,
            'period': period,
            'range': '' if span == 'day' else '%s - %s' % (
                start.strftime('%a %d %b %Y'), end.strftime('%a %d %b %Y')),
            'printed': Station._lab_time(fields.Datetime.now()).strftime('%d %b %Y %H:%M'),
            'printed_by': self.env.user.name,
            'kpi': kpi,
            'stats': stats,
            'target': target,
            'days': days if span != 'day' else [],
            'people': [] if person else self._board_split(domain, 'technician_id'),
            'categories': self._board_split(domain, 'categ_id'),
            'benches': self._board_split(domain, 'workcenter_id'),
            'category': category.name or '',
            'query': (query or '').strip(),
            'steps': rows,
            'works': works,
            'groups': groups,
            'listed': {'units': sum(work['units'] for work in works),
                       'works': len(works), 'steps': len(rows)},
            'file': re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', name).strip(),
        }

    @api.model
    def _export_rows(self, steps):
        """The steps as the screen's rows are, oldest first. Names are read once
        for the lot: a month of the whole lab is thousands of rows, and a row
        that went back for its own order's name would take the afternoon."""
        wide = steps.sudo()
        for records in (wide.sale_id, wide.production_id, wide.partner_id, wide.categ_id,
                        wide.workcenter_id):
            records.fetch(['name'])
        wide.product_id.fetch(['product_tmpl_id'])
        wide.product_id.product_tmpl_id.fetch(['name'])
        wide.technician_id.fetch(['partner_id'])
        wide.technician_id.partner_id.fetch(['name'])
        return [self._board_row(step) for step in wide]

    @api.model
    def _export_works(self, rows):
        """Each job once a day, in the order the day let go of it: its units once,
        and the steps it was given that day - by whom, where several people are read."""
        works, index = [], {}
        for row in rows:
            key = (row['day'], row['job_id'])
            work = index.get(key)
            if work is None:
                work = index[key] = {
                    name: row[name] for name in (
                        'day', 'day_label', 'patient', 'clinic', 'order', 'job', 'product',
                        'categ', 'shade', 'units')}
                work.update(steps=0, first=row['time'], last=row['time'],
                            arches=[], benches=[], people=[], trail=[])
                works.append(work)
            work['steps'] += 1
            work['last'] = row['time']
            for name, value in (('arches', row['arch']), ('benches', row['bench']),
                                ('people', row['technician'])):
                if value and value not in work[name]:
                    work[name].append(value)
            if (row['bench'], row['technician']) not in work['trail']:
                work['trail'].append((row['bench'], row['technician']))
        for work in works:
            work['arch'] = ' + '.join(work['arches'])
        # the time beside a work is its last step's, so that is what a day is read down by
        works.sort(key=lambda work: (work['day'], work['last']))
        return works

    # ------------------------------------------------------------------
    # The PDF.
    # ------------------------------------------------------------------
    @api.model
    def _export_pdf(self, report, asked):
        """The report is handed to the template through the transaction, not through
        the report's `data`: that travels in a URL when the report is asked for by
        its address, and what is printed must be what was read here, with the
        reader's rights - never a table somebody typed into an address bar."""
        self.env.cr.cache[PDF_HANDOFF] = report
        try:
            content, _type = self.env['ir.actions.report']._render_qweb_pdf(
                'lab_workcenter_scan.action_report_finished_works', [], data=dict(asked))
        finally:
            self.env.cr.cache.pop(PDF_HANDOFF, None)
        return content

    # ------------------------------------------------------------------
    # The sheet.
    # ------------------------------------------------------------------
    @api.model
    def _export_xlsx(self, report):
        import xlsxwriter  # bundled with Odoo's requirements

        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True})
        base = {'font_name': 'Calibri', 'font_size': 11, 'valign': 'top'}
        f = {
            'title': book.add_format(dict(base, font_size=15, bold=True)),
            'sub': book.add_format(dict(base, font_color='#555555')),
            'h': book.add_format(dict(base, bold=True, font_size=12)),
            'head': book.add_format(dict(base, bold=True, bg_color='#E8F1F2', border=1,
                                         border_color='#C9D3D6')),
            'head_n': book.add_format(dict(base, bold=True, bg_color='#E8F1F2', border=1,
                                           border_color='#C9D3D6', align='right')),
            'text': book.add_format(base),
            'wrap': book.add_format(dict(base, text_wrap=True)),
            'num': book.add_format(dict(base, num_format='#,##0')),
            'dec': book.add_format(dict(base, num_format='#,##0.0')),
            'date': book.add_format(dict(base, num_format='ddd dd mmm yyyy', align='left')),
            'label': book.add_format(dict(base, font_color='#555555')),
            'big': book.add_format(dict(base, bold=True, font_size=14, num_format='#,##0',
                                        align='left')),
            'total': book.add_format(dict(base, bold=True, bg_color='#F2F2F2', top=1)),
            'total_n': book.add_format(dict(base, bold=True, bg_color='#F2F2F2', top=1,
                                            num_format='#,##0')),
            'note': book.add_format(dict(base, italic=True, font_color='#666666')),
        }
        self._xlsx_summary(book.add_worksheet(_("Summary")), report, f)
        self._xlsx_works(book.add_worksheet(_("Works")), report, f)
        self._xlsx_steps(book.add_worksheet(_("Steps")), report, f)
        book.close()
        return buffer.getvalue()

    @api.model
    def _xlsx_summary(self, sheet, report, f):
        sheet.set_column(0, 0, 34)
        sheet.set_column(1, 3, 12)
        sheet.write(0, 0, _("Finished works"), f['title'])
        sheet.write(1, 0, '%s · %s' % (report['whose'], report['period']), f['h'])
        line = 2
        if report['range']:
            sheet.write(line, 0, report['range'], f['sub'])
            line += 1
        sheet.write(line, 0, _("%(company)s · exported %(when)s by %(who)s",
                               company=self.env.company.name, when=report['printed'],
                               who=report['printed_by']), f['sub'])
        line += 2

        kpi, stats = report['kpi'], report['stats']
        figures = [(_("Units"), kpi['units'], 'big'), (_("Works finished"), kpi['works'], 'big'),
                   (_("Steps"), kpi['steps'], 'big')]
        if stats:
            figures += [(_("Days worked"), stats['days'], 'num'),
                        (_("Units a day"), stats['avg_units'], 'dec'),
                        (_("Best day"), _("%(day)s: %(units)s units", day=stats['best']['label'],
                                          units=stats['best']['units']), 'text')]
        if report['target']:
            figures.append((_("Day target"), _("%(done)s of %(target)s jobs",
                                               done=report['target']['done'],
                                               target=report['target']['target']), 'text'))
        for label, value, style in figures:
            sheet.write(line, 0, label, f['label'])
            sheet.write(line, 1, value, f[style])
            line += 1
        line += 1

        # worded here: a nested function has no `self` for the language to be read from
        counted = (_("Units"), _("Works"), _("Steps"))

        def table(title, first, rows, name, note='', dates=False):
            nonlocal line
            if not rows:
                return
            sheet.write(line, 0, title, f['h'])
            line += 1
            sheet.write(line, 0, first, f['head'])
            for col, label in enumerate(counted, start=1):
                sheet.write(line, col, label, f['head_n'])
            line += 1
            for row in rows:
                sheet.write(line, 0, name(row), f['date'] if dates else f['text'])
                sheet.write_number(line, 1, row['units'], f['num'])
                sheet.write_number(line, 2, row['works'], f['num'])
                sheet.write_number(line, 3, row['steps'], f['num'])
                line += 1
            if note:
                sheet.write(line, 0, note, f['note'])
                line += 1
            line += 1

        table(_("Day by day"), _("Day"), report['days'], lambda row: row['day'], dates=True)
        table(_("By technician"), _("Technician"), report['people'], lambda row: row['name'],
              _("A work several technicians had a step of is under each of them, and once in the total."))
        table(_("By product category"), _("Product category"), report['categories'],
              lambda row: row['name'])
        table(_("By work centre"), _("Work centre"), report['benches'], lambda row: row['name'],
              _("A work is counted at every work centre it passed."))

    @api.model
    def _xlsx_filter_line(self, report):
        said = []
        if report['category']:
            said.append(_("category %s", report['category']))
        if report['query']:
            said.append(_("matching “%s”", report['query']))
        return _("Only: %s", ', '.join(said)) if said else ''

    @api.model
    def _xlsx_works(self, sheet, report, f):
        everyone = report['everyone']
        columns = [
            (_("Day"), 16, 'date', lambda w: fields.Date.to_date(w['day'])),
            (_("Last step at"), 11, 'text', lambda w: w['last']),
            (_("Patient"), 24, 'text', lambda w: w['patient']),
            (_("Clinic"), 26, 'text', lambda w: w['clinic']),
            (_("Order"), 11, 'text', lambda w: w['order']),
            (_("Job"), 11, 'text', lambda w: w['job']),
            (_("Product"), 36, 'text', lambda w: w['product']),
            (_("Category"), 18, 'text', lambda w: w['categ']),
            (_("Jaw"), 13, 'text', lambda w: w['arch']),
            (_("Shade"), 9, 'text', lambda w: w['shade']),
            (_("Units"), 8, 'num', lambda w: w['units']),
            (_("Steps"), 8, 'num', lambda w: w['steps']),
            (_("Work centres"), 34, 'text', lambda w: ', '.join(w['benches'])),
        ]
        if everyone:
            columns.append((_("Technicians"), 34, 'text', lambda w: ', '.join(w['people'])))
        self._xlsx_table(
            sheet, f, columns, report['works'],
            _("Works: %(whose)s, %(period)s", whose=report['whose'], period=report['period']),
            self._xlsx_filter_line(report)
            or _("Each job once a day, with its units once: the rows the units and works are counted from."),
            totals={_("Units"), _("Steps")})

    @api.model
    def _xlsx_steps(self, sheet, report, f):
        roles = dict(self._fields['role'].selection)
        columns = [
            (_("Day"), 16, 'date', lambda r: fields.Date.to_date(r['day'])),
            (_("Time"), 8, 'text', lambda r: r['time']),
            (_("Technician"), 24, 'text', lambda r: r['technician']),
            (_("As"), 12, 'text', lambda r: roles.get(r['role'], '')),
            (_("Work centre"), 22, 'text', lambda r: r['bench']),
            (_("Operation"), 22, 'text', lambda r: r['operation']),
            (_("Patient"), 24, 'text', lambda r: r['patient']),
            (_("Clinic"), 26, 'text', lambda r: r['clinic']),
            (_("Order"), 11, 'text', lambda r: r['order']),
            (_("Job"), 11, 'text', lambda r: r['job']),
            (_("Product"), 36, 'text', lambda r: r['product']),
            (_("Category"), 18, 'text', lambda r: r['categ']),
            (_("Jaw"), 9, 'text', lambda r: r['arch']),
            (_("Shade"), 9, 'text', lambda r: r['shade']),
            (_("Job units"), 10, 'num', lambda r: r['units']),
        ]
        self._xlsx_table(
            sheet, f, columns, report['steps'],
            _("Finished steps: %(whose)s, %(period)s", whose=report['whose'], period=report['period']),
            self._xlsx_filter_line(report)
            or _("Every finished step. A job's units are on each of its steps here: add up the Works sheet, not this one."))

    @api.model
    def _xlsx_table(self, sheet, f, columns, rows, title, note, totals=()):
        """A titled table with a header that stays and can be filtered. The totals
        follow the filter (SUBTOTAL), and are written with their value so a phone
        that does not recalculate still shows them."""
        sheet.write(0, 0, title, f['h'])
        sheet.write(1, 0, note, f['note'])
        head = 3
        for col, (label, width, style, _get) in enumerate(columns):
            sheet.set_column(col, col, width)
            sheet.write(head, col, label, f['head_n'] if style == 'num' else f['head'])
        line = head + 1
        for row in rows:
            for col, (_label, _width, style, get) in enumerate(columns):
                value = get(row)
                if style == 'date' and value:
                    sheet.write_datetime(line, col, value, f['date'])
                elif style == 'num':
                    sheet.write_number(line, col, value or 0, f['num'])
                else:
                    sheet.write(line, col, value or '', f['text'])
            line += 1
        last = line - 1
        if rows:
            sheet.autofilter(head, 0, last, len(columns) - 1)
        sheet.freeze_panes(head + 1, 0)
        if rows and totals:
            from xlsxwriter.utility import xl_rowcol_to_cell
            for col, (label, _width, _style, get) in enumerate(columns):
                if col == 0:
                    sheet.write(line, col, _("Total (%s rows)", len(rows)), f['total'])
                elif label in totals:
                    sheet.write_formula(
                        line, col, '=SUBTOTAL(109,%s:%s)' % (
                            xl_rowcol_to_cell(head + 1, col), xl_rowcol_to_cell(last, col)),
                        f['total_n'], sum(get(row) or 0 for row in rows))
                else:
                    sheet.write(line, col, '', f['total'])


class ReportFinishedWorks(models.AbstractModel):
    _name = 'report.lab_workcenter_scan.report_finished_works'
    _description = 'Finished Works Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        report = self.env.cr.cache.get(PDF_HANDOFF)
        if not report:
            # asked for by its address: read here, from what the address says, like the screen
            asked = data or {}
            report = self.env['lab.finished.work']._export_data(
                asked.get('day'), asked.get('span') or 'day', asked.get('who'),
                asked.get('categ_id'), asked.get('query') if isinstance(asked.get('query'), str) else '')
        return {
            'doc_ids': [],
            'doc_model': 'lab.finished.work',
            'docs': self.env['lab.finished.work'],
            'company': self.env.company,
            'report': report,
            'list_works': len(report['works']) <= PDF_WORKS,
            'pdf_works': PDF_WORKS,
        }
