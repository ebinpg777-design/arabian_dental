# -*- coding: utf-8 -*-
"""Finished works, on paper and in a sheet.

The day screen is read on a phone and forgotten; what a lead hands to the
office at the end of a month, or a technician asks to be shown, is a page.
(client, 2026-12-31: "needs to export report to PDF and excel")

Both files start from what the screen they were asked from is showing - the
same person or everybody, the same day, week or month, the category picked and
the words typed in the search - and are read with the same rights as the
screen, so a bench user's file holds what their screen holds and no more.

HOW IT IS LAID OUT is asked before it is made: the figures alone or every work
under them; in one piece, by department, or each employee on a page of their
own; whose; of which dates. (client, 2026-12-31: "should be given option needs
detailed or not ... print department wise, each employee in a page") Every part
is built by the same method as the whole, from the rows it is about, so a part
always adds up by itself.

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
PDF_WORKS = 6000
# The day screen is the same report, read on a phone: it lists this many works
# at a time and says how many more there are.
SCREEN_WORKS = 400
# Chosen dates: a year is a report, more is the table.
EXPORT_DAYS = 366
# More steps than this is not a report of a period, it is the table.
EXPORT_STEPS = 100000

PDF_HANDOFF = 'lab_finished_works_report'

# What the reader can choose, and what a file is when nothing was chosen.
EXPORT_ARRANGE = ('together', 'department', 'employee', 'both')
EXPORT_FLAGS = {
    'detail': True,   # every work, or the figures alone
    'cover': True,    # the totals first, where the report is in parts
    'pages': True,    # each part on a page of its own
    'days': True,     # day by day, where there is more than one
    'splits': True,   # by product category and work centre
    'steps': True,    # the sheet of every step (Excel)
    'sign': False,    # lines to sign on
}

STEP_FIELDS = [
    'finished_at', 'finished_on', 'patient', 'product_id', 'categ_id', 'operation',
    'workcenter_id', 'job_units', 'sale_id', 'production_id', 'partner_id', 'shade',
    'arch', 'role', 'technician_id',
]


class LabFinishedWork(models.Model):
    _inherit = 'lab.finished.work'

    @api.model
    def board_export(self, fmt, day=None, span='day', who=None, categ_id=None, query='', options=None):
        """The screen as a file -> {'name', 'mimetype', 'data' (base64)}."""
        if fmt not in ('pdf', 'xlsx'):
            raise UserError(_("A finished works report is a PDF or an Excel sheet."))
        report = self._export_data(day, span, who, categ_id, query, options)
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

    @api.model
    def board_view(self, day=None, span='day', who=None, categ_id=None, query='', options=None):
        """The day screen: what is being read, and the report of it as it would be
        printed -> the screen's frame (see `_board_frame`) with 'html', the
        report's 'parts' to jump to, and how it is laid out.

        The screen used to be cards of its own - a big number, rankings, a list of
        steps - and the report something else that came out of a printer. Now the
        screen is the report: the same parts the PDF prints, drawn by the same
        templates from the same rows with the reader's rights, so what is read is
        what would print. (client, 2027-01-01: "update the current dashboard view
        to the printed view's preview")

        `options` takes what the screen lets be chosen - the figures alone or every
        work ('detail'), and how several people are arranged ('by'). The rest is
        the screen's own: the totals first, the parts one under another, no lines
        to sign on."""
        options = options if isinstance(options, dict) else {}
        chosen = {
            'detail': bool(options.get('detail', True)),
            'by': options.get('by'),
            'cover': True, 'pages': False, 'days': True, 'splits': True,
            'steps': False, 'sign': False,
        }
        scope = self._board_scope(day, span, who, categ_id)
        data = self._board_frame(scope)
        report = self._export_data(data['day'], data['span'], data['who'],
                                   data['categ_id'], query, chosen)
        if not scope['person']:
            # a lead looking for somebody who is missing from the list must be able
            # to tell "nothing finished yet" from "not on my team" (client, 2026-12-17)
            listed = {row['id'] for row in report['people']}
            report['people'] += sorted(
                ({'id': user.id, 'name': user.name or '', 'works': 0, 'units': 0, 'steps': 0}
                 for user in self._board_team() if user.id not in listed),
                key=lambda row: row['name'])

        # The parts, each with a name to jump to; and the works, so many at a time:
        # the first part takes what it needs, the next what is left.
        parts, left = [], SCREEN_WORKS
        for part in report['sheets'][0]:
            part['anchor'] = 'fwp-%d' % len(parts)
            if part['listing']:
                keep = min(len(part['works']), left)
                left -= keep
                if keep < len(part['works']):
                    part['cut'] = len(part['works']) - keep
                    groups = []
                    for group in part['groups']:
                        if keep <= 0:
                            break
                        groups.append(dict(group, rows=group['rows'][:keep]))
                        keep -= len(group['rows'])
                    part['groups'] = groups
            whole = part is report
            parts.append({
                'id': part['anchor'],
                # the first of several is the whole of them
                'label': _("Totals") if whole and report['sections'] else part['whose'],
                'level': 'total' if whole else part['level'],
                'inner': report['by'] == 'both' and part['level'] == 'employee' and not whole,
                'units': part['kpi']['units'],
                'works': part['kpi']['works'],
            })
        values = self._export_values(report)
        values.update(screen=True, list_works=True)
        html = self.env['ir.qweb']._render('lab_workcenter_scan.report_finished_works_board', values)
        data.update({
            'html': str(html),
            'parts': parts,
            'detail': chosen['detail'],
            'by': report['by'],
            # one person's report has nothing to arrange
            'several': not scope['person'],
            'kpi': report['kpi'],
            'category': report['category'],
            'query': report['query'],
            'title': report['title'],
            'file': report['file'],
        })
        return data

    @api.model
    def _export_values(self, report):
        """What the report's templates are drawn from, on paper and on the screen."""
        return {
            'doc_ids': [],
            'doc_model': 'lab.finished.work',
            'docs': self.env['lab.finished.work'],
            'company': self.env.company,
            'report': report,
            'list_works': report['pdf_listed'] <= PDF_WORKS,
            'pdf_works': PDF_WORKS,
            # paper has no rows to tap and never cuts a list short
            'screen': False,
            'screen_works': SCREEN_WORKS,
        }

    @api.model
    def export_plan(self, day=None, span='day', who=None, categ_id=None, query='', options=None):
        """What there is to print, for the window that asks how: the period, and
        everybody with work in it under their department, with their figures."""
        asked = self._export_scope(day, span, who, categ_id, query, options)
        if asked['query']:
            rows = self._export_steps(asked)
            people = self._export_split(rows, 'technician_id', 'technician')
            total = self._export_figures(rows)
        else:
            people = self._board_split(asked['domain'], 'technician_id')
            total = self._board_total(asked['domain'])
        homes = self._export_departments([person['id'] for person in people])
        departments = {}
        for person in people:
            home = homes[person['id']]
            person['department_id'] = home['id']
            line = departments.setdefault(home['id'], dict(home, people=0, works=0))
            line['people'] += 1
            line['works'] += person['works']
        return {
            'period': asked['period'],
            'range': asked['range'],
            'start': fields.Date.to_string(asked['start']),
            'end': fields.Date.to_string(asked['upto']),
            'today': fields.Date.to_string(asked['today']),
            'category': asked['category'].name or '',
            'query': asked['query'],
            'total': total,
            'people': people,
            'departments': sorted(departments.values(), key=self._export_department_order),
            'most': PDF_WORKS,
        }

    # ------------------------------------------------------------------
    # What was asked for.
    # ------------------------------------------------------------------
    @api.model
    def _export_options(self, options=None):
        """The choices as the browser sent them: read, never trusted."""
        options = options if isinstance(options, dict) else {}
        chosen = {name: bool(options.get(name, usual)) for name, usual in EXPORT_FLAGS.items()}
        by = options.get('by')
        chosen['by'] = by if by in EXPORT_ARRANGE else 'together'
        people = options.get('people')
        chosen['people'] = [int(one) for one in people if str(one).isdigit()] \
            if isinstance(people, (list, tuple)) else []
        for name in ('start', 'end'):
            try:
                chosen[name] = fields.Date.to_date(options.get(name) or None)
            except (TypeError, ValueError):
                chosen[name] = None
        return chosen

    @api.model
    def _export_scope(self, day=None, span='day', who=None, categ_id=None, query='', options=None):
        """Which rows, and what the period is called."""
        options = self._export_options(options)
        # people picked by name replace the screen's "me" or "everyone"
        scope = self._board_scope(day, span, 'all' if options['people'] else who, categ_id)
        span, start, end, today = scope['span'], scope['start'], scope['end'], scope['today']
        if options['start'] and options['end']:
            start, end = sorted((options['start'], options['end']))
            start, end = min(start, today), min(end, today)
            if (end - start).days >= EXPORT_DAYS:
                raise UserError(_("Choose %s days or fewer.", EXPORT_DAYS))
            span = 'day' if start == end else 'range'
        person = scope['person']
        whose = scope['whose']
        if options['people']:
            whose = [('technician_id', 'in', options['people'])]
            if len(options['people']) == 1:
                person = self.env['res.users'].browse(options['people']).exists()
        # a month that is not over is said to be so, with the day it is read up to
        upto = min(end, today)
        if span == 'day':
            kind, period, dates = _("Daily report"), start.strftime('%a %d %b %Y'), ''
        elif span == 'week':
            kind = _("Weekly report")
            period = '%s - %s' % (start.strftime('%d %b %Y'), end.strftime('%d %b %Y'))
            dates = _("Week %(week)s, Monday to Sunday", week=start.isocalendar()[1])
        elif span == 'month':
            kind, period = _("Monthly report"), start.strftime('%B %Y')
            dates = _("%(start)s to %(end)s", start=start.strftime('%a %d %b %Y'),
                      end=upto.strftime('%a %d %b %Y'))
            if upto < end:
                dates = _("%s (month to date)", dates)
        else:
            kind = _("Report of chosen dates")
            period = '%s - %s' % (start.strftime('%d %b %Y'), end.strftime('%d %b %Y'))
            dates = _("%s days", (end - start).days + 1)
        category = self.env['product.category'].sudo().browse(scope['categ_id']).exists()
        domain = [('finished_on', '>=', start), ('finished_on', '<=', end)] + whose
        if category:
            domain.append(('categ_id', '=', category.id))
        return {
            'options': options, 'today': today, 'span': span, 'start': start, 'end': end,
            'upto': upto, 'person': person, 'domain': domain, 'category': category,
            'query': (query or '').strip() if isinstance(query, str) else '',
            'kind': kind, 'period': period, 'range': dates,
        }

    @api.model
    def _export_steps(self, asked):
        """Every step asked for, oldest first, less what the words typed leave out."""
        if self.search_count(asked['domain']) > EXPORT_STEPS:
            raise UserError(_(
                "That is more than %s finished steps. Pick a shorter period.", EXPORT_STEPS))
        steps = self.search_fetch(asked['domain'], STEP_FIELDS, order='finished_at, id')
        text = asked['query'].lower()
        return [row for row in self._export_rows(steps)
                if not text or any(text in (row[key] or '').lower() for key in (
                    'patient', 'order', 'job', 'product', 'clinic', 'technician', 'bench'))]

    @api.model
    def _export_departments(self, user_ids):
        """{user id: {'id', 'name'}}: the department their employee record is in."""
        homes = {}
        for employee in self.env['hr.employee'].sudo().with_context(active_test=False).search(
                [('user_id', 'in', list(user_ids))], order='active desc, id'):
            if employee.department_id:
                homes.setdefault(employee.user_id.id, {
                    'id': employee.department_id.id, 'name': employee.department_id.name})
        nowhere = {'id': 0, 'name': _("No department")}
        return {user_id: homes.get(user_id, nowhere) for user_id in user_ids}

    @api.model
    def _export_department_order(self, department):
        return (not department['id'], (department['name'] or '').lower())

    # ------------------------------------------------------------------
    # What both files say.
    # ------------------------------------------------------------------
    @api.model
    def _export_data(self, day=None, span='day', who=None, categ_id=None, query='', options=None):
        """The whole report, and under 'sections' its parts: each of them the same
        kind of thing as the whole, about fewer rows."""
        asked = self._export_scope(day, span, who, categ_id, query, options)
        options, person = asked['options'], asked['person']
        rows = self._export_steps(asked)
        homes = self._export_departments({row['technician_id'] for row in rows})
        for row in rows:
            row['department_id'] = homes[row['technician_id']]['id']
            row['department'] = homes[row['technician_id']]['name']

        # THE HEADING. What the report is, and then - each said on its own, under
        # its own label - whose it is and of when. (client, 2026-12-31: "use a good
        # report heading ... specify the technician name and period separately")
        if person:
            whole = self._export_section(asked, rows, 'employee', person.sudo().name, person=person)
        else:
            whose = _("My bench") if self.env.user.has_group(
                'lab_workcenter_scan.group_workcenter_bound') else _("Everyone")
            if options['people']:
                named = {row['department_id']: row['department'] for row in rows}
                whose = next(iter(named.values())) if len(named) == 1 else _("Chosen technicians")
            whole = self._export_section(asked, rows, 'together', whose)

        # THE PARTS. One person's report has none.
        sections = []
        by = 'together' if person or not rows else options['by']
        if by != 'together':
            whole['listing'] = False
            of_department, of_person = {}, {}
            for row in rows:
                of_department.setdefault(row['department_id'], []).append(row)
                of_person.setdefault(row['technician_id'], []).append(row)

            def employee(person_id):
                own = of_person[person_id]
                return self._export_section(
                    asked, own, 'employee', own[0]['technician'],
                    person=self.env['res.users'].browse(person_id), home=own[0]['department'])

            names = {person_id: own[0]['technician'].lower() for person_id, own in of_person.items()}
            if by == 'employee':
                sections = [employee(one) for one in sorted(of_person, key=names.get)]
            else:
                for department in sorted(({'id': key, 'name': own[0]['department']}
                                          for key, own in of_department.items()),
                                         key=self._export_department_order):
                    own = of_department[department['id']]
                    part = self._export_section(asked, own, 'department', department['name'])
                    part['listing'] = part['listing'] and by == 'department'
                    sections.append(part)
                    if by == 'both':
                        sections += [employee(one) for one in sorted(
                            {row['technician_id'] for row in own}, key=names.get)]

        # Which goes on which page: a part each, or one after the other.
        parts = ([whole] if options['cover'] or not sections else []) + sections
        sheets = [[part] for part in parts] if options['pages'] else [parts]
        for sheet in sheets:
            for number, part in enumerate(sheet):
                part['compact'] = number > 0
        name = _("%(title)s - %(whose)s - %(period)s", title=whole['title'],
                 whose=whole['whose'], period=asked['period'])
        whole.update({
            'options': options,
            'by': by,
            'sections': sections,
            'sheets': sheets,
            'pdf_listed': sum(len(part['works']) for part in parts if part['listing']),
            'steps': rows,
            'file': re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', name).strip(),
        })
        return whole

    @api.model
    def _export_figures(self, rows):
        """Works, units and steps of these rows, by the screen's own rule: a job
        counts once a day, its units with it, whoever and however many worked on it."""
        jobs = {(row['day'], row['job_id']): row['units'] for row in rows}
        return {'works': len(jobs), 'units': sum(jobs.values()), 'steps': len(rows)}

    @api.model
    def _export_split(self, rows, key, name):
        """The figures of the rows under each `key`, biggest first."""
        parts = {}
        for row in rows:
            if row[key] or key == 'department_id':
                parts.setdefault(row[key], []).append(row)
        split = [dict(self._export_figures(own), id=value, name=own[0][name])
                 for value, own in parts.items()]
        split.sort(key=lambda r: (-r['units'], -r['works'], r['name']))
        return split

    @api.model
    def _export_section(self, asked, rows, level, whose, person=False, home=''):
        """One report about `rows`: its heading, its figures and its works."""
        Station = self.env['lab.station']
        options, span = asked['options'], asked['span']
        title, whose_label = {
            'employee': (_("Technician Work Report"), _("Technician")),
            'department': (_("Department Work Report"), _("Department")),
            'together': (_("Production Work Report"), _("Technicians")),
        }[level]
        kpi = self._export_figures(rows)
        by_day = {}
        for row in rows:
            by_day.setdefault(row['day'], []).append(row)
        days = []
        for when in sorted(by_day):
            date = fields.Date.to_date(when)
            days.append(dict(self._export_figures(by_day[when]), day=date,
                             label=date.strftime('%a %d %b')))
        stats = False
        if span != 'day' and days:
            stats = {
                'days': len(days),
                'avg_units': round(kpi['units'] / len(days), 1),
                'best': max(days, key=lambda d: (d['units'], d['works'])),
            }
        target = False
        # a target counts the whole day's jobs: beside a filtered list it would mislead
        if person and span == 'day' and not asked['category'] and not asked['query'] \
                and self._board_sees_target_of(person):
            target = self._board_target(asked['start'], person)

        works = self._export_works(rows)
        groups = []
        for number, work in enumerate(works, start=1):
            work['no'] = number
            if not groups or groups[-1]['day'] != work['day']:
                groups.append({'day': work['day'], 'label': work['day_label'],
                               'long': fields.Date.to_date(work['day']).strftime('%A %d %B %Y'),
                               'units': 0, 'works': 0, 'rows': []})
            group = groups[-1]
            group['rows'].append(work)
            group['units'] += work['units']
            group['works'] += 1

        people = [] if person else self._export_split(rows, 'technician_id', 'technician')
        benches = self._export_split(rows, 'bench', 'bench')
        # under the name: where they worked, or how many of them there are
        if person:
            at = [bench['name'] for bench in benches]
            whose_note = ', '.join(at[:3])
            if len(at) > 3:
                whose_note = _("%(benches)s + %(more)s more", benches=whose_note, more=len(at) - 3)
            if home:
                whose_note = '%s: %s' % (home, whose_note) if whose_note else home
        else:
            whose_note = _("%s technicians", len(people)) if len(people) != 1 else _("1 technician")
            if not people:
                whose_note = ''
        homes = {row['department_id'] for row in rows}
        return {
            'level': level,
            'title': title,
            'kind': asked['kind'],
            'whose_label': whose_label,
            'whose': whose,
            'whose_note': whose_note,
            'everyone': not person,
            'span': span,
            'period': asked['period'],
            'range': asked['range'],
            'printed': Station._lab_time(fields.Datetime.now()).strftime('%d %b %Y %H:%M'),
            'printed_by': self.env.user.name,
            'kpi': kpi,
            'stats': stats,
            'target': target,
            'days': days if span != 'day' else [],
            'day_scale': max([d['units'] for d in days] or [0]),
            'people': people,
            # one department is not a split
            'departments': self._export_split(rows, 'department_id', 'department')
            if level == 'together' and len(homes) > 1 else [],
            'categories': self._export_split(rows, 'categ_id', 'categ'),
            'benches': benches,
            'category': asked['category'].name or '',
            'query': asked['query'],
            'works': works,
            'groups': groups,
            'listed': kpi,
            'listing': options['detail'],
            'show_days': options['days'],
            'show_splits': options['splits'],
            'sign': options['sign'],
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
            # what a tap on the work opens: the last step it was given that day
            work['row_id'] = row['id']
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
            'title': book.add_format(dict(base, font_size=16, bold=True, font_color='#1F3A44')),
            'kind': book.add_format(dict(base, font_size=9, bold=True, font_color='#5B6770')),
            'name': book.add_format(dict(base, font_size=13, bold=True)),
            'sub': book.add_format(dict(base, font_color='#555555')),
            'h': book.add_format(dict(base, bold=True, font_size=12)),
            'head': book.add_format(dict(base, bold=True, bg_color='#E8F1F2', border=1,
                                         border_color='#C9D3D6')),
            'head_n': book.add_format(dict(base, bold=True, bg_color='#E8F1F2', border=1,
                                           border_color='#C9D3D6', align='right')),
            'text': book.add_format(base),
            'wrap': book.add_format(dict(base, text_wrap=True)),
            'num': book.add_format(dict(base, num_format='#,##0')),
            'count': book.add_format(dict(base, num_format='#,##0', align='left')),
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
        taken = {_("Summary").lower(), _("Steps").lower(), _("Units by day").lower(), 'history'}

        def sheet_name(name):
            """Excel takes 31 letters, none of []:*?/\\, and no name twice."""
            name = re.sub(r"[\[\]:*?/\\]+", ' ', name or '').strip(" '")[:31].strip() or _("No name")
            free, number = name, 1
            while free.lower() in taken:
                number += 1
                free = '%s (%s)' % (name[:26].strip(), number)
            taken.add(free.lower())
            return free

        if report['days'] and len(report['people']) > 1 and report['options']['days']:
            self._xlsx_by_day(book.add_worksheet(_("Units by day")), report, f)
        if report['options']['detail']:
            for part in [report] + report['sections']:
                if part['listing']:
                    self._xlsx_works(book.add_worksheet(sheet_name(
                        part['whose'] if part is not report else _("Works"))), part, f)
            if report['options']['steps']:
                self._xlsx_steps(book.add_worksheet(_("Steps")), report, f)
        book.close()
        return buffer.getvalue()

    @api.model
    def _xlsx_heading(self, sheet, report, f, what=''):
        """What every sheet opens with: what the report is, then whose it is and of
        when, each on a line of its own beside its label -> the next free line."""
        sheet.write(0, 0, report['kind'].upper(), f['kind'])
        sheet.write(1, 0, '%s: %s' % (report['title'], what) if what else report['title'], f['title'])
        sheet.write(2, 0, report['whose_label'], f['label'])
        sheet.write(2, 1, report['whose'], f['name'])
        sheet.write(3, 0, _("Period"), f['label'])
        sheet.write(3, 1, report['period'], f['name'])
        return 4

    @api.model
    def _xlsx_summary(self, sheet, report, f):
        sheet.set_column(0, 0, 34)
        sheet.set_column(1, 3, 12)
        line = self._xlsx_heading(sheet, report, f)
        if report['range']:
            sheet.write(line, 1, report['range'], f['sub'])
            line += 1
        if report['everyone']:
            sheet.write(line, 0, _("Technicians with work"), f['label'])
            sheet.write_number(line, 1, len(report['people']), f['count'])
            line += 1
        elif report['whose_note']:
            sheet.write(line, 0, _("Work centres"), f['label'])
            sheet.write(line, 1, report['whose_note'], f['text'])
            line += 1
        sheet.write(line, 0, _("Company"), f['label'])
        sheet.write(line, 1, self.env.company.name, f['text'])
        line += 1
        sheet.write(line, 0, _("Exported"), f['label'])
        sheet.write(line, 1, _("%(when)s by %(who)s", when=report['printed'],
                               who=report['printed_by']), f['text'])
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

        if report['show_days']:
            table(_("Day by day"), _("Day"), report['days'], lambda row: row['day'], dates=True)
        table(_("By department"), _("Department"), report['departments'], lambda row: row['name'],
              _("A work several departments had a step of is under each of them, and once in the total."))
        table(_("By technician"), _("Technician"), report['people'], lambda row: row['name'],
              _("A work several technicians had a step of is under each of them, and once in the total."))
        if report['show_splits']:
            table(_("By product category"), _("Product category"), report['categories'],
                  lambda row: row['name'])
            table(_("By work centre"), _("Work centre"), report['benches'], lambda row: row['name'],
                  _("A work is counted at every work centre it passed."))

    @api.model
    def _xlsx_by_day(self, sheet, report, f):
        """Everybody against the days, in units: who was at it when, at a glance."""
        days = [day['day'] for day in report['days']]
        units = {}
        for row in {(row['technician_id'], row['day'], row['job_id']): row
                    for row in report['steps']}.values():
            key = (row['technician_id'], fields.Date.to_date(row['day']))
            units[key] = units.get(key, 0) + row['units']
        homes = {row['technician_id']: row['department'] for row in report['steps']}
        head = self._xlsx_heading(sheet, report, f, _("Units by day")) + 1
        sheet.set_column(0, 0, 28)
        sheet.set_column(1, 1, 18)
        sheet.set_column(2, len(days) + 2, 7)
        sheet.write(head, 0, _("Technician"), f['head'])
        sheet.write(head, 1, _("Department"), f['head'])
        for col, day in enumerate(days, start=2):
            sheet.write(head, col, day.strftime('%d %b'), f['head_n'])
        sheet.write(head, len(days) + 2, _("Total"), f['head_n'])
        line = head + 1
        for person in sorted(report['people'], key=lambda p: (homes[p['id']], p['name'])):
            sheet.write(line, 0, person['name'], f['text'])
            sheet.write(line, 1, homes[person['id']], f['text'])
            for col, day in enumerate(days, start=2):
                if units.get((person['id'], day)):
                    sheet.write_number(line, col, units[person['id'], day], f['num'])
            sheet.write_number(line, len(days) + 2, person['units'], f['total_n'])
            line += 1
        sheet.autofilter(head, 0, line - 1, 1)
        sheet.freeze_panes(head + 1, 1)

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
            sheet, f, columns, report['works'], report, _("Works"),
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
            sheet, f, columns, report['steps'], report, _("Steps"),
            self._xlsx_filter_line(report)
            or _("Every finished step. A job's units are on each of its steps here: add up the Works sheet, not this one."))

    @api.model
    def _xlsx_table(self, sheet, f, columns, rows, report, what, note, totals=()):
        """A table under the report's heading, with a header that stays and can be
        filtered. The totals follow the filter (SUBTOTAL), and are written with
        their value so a phone that does not recalculate still shows them."""
        head = self._xlsx_heading(sheet, report, f, what)
        sheet.write(head, 0, note, f['note'])
        head += 2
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


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    @api.model
    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        """This report's pages have a light layout of their own (see the template)."""
        if self._get_report(report_ref).report_name == 'lab_workcenter_scan.report_finished_works':
            self = self.with_context(lab_finished_works_layout=True)
        return super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids)

    def _get_layout(self):
        if self.env.context.get('lab_finished_works_layout'):
            return self.env.ref('lab_workcenter_scan.report_finished_works_layout')
        return super()._get_layout()

    def _build_wkhtmltopdf_args(self, *args, **kwargs):
        """No script draws anything on these pages, and the wait for one is taken
        again for every part: seventy employees would be seventy waits."""
        command = super()._build_wkhtmltopdf_args(*args, **kwargs)
        if self.env.context.get('lab_finished_works_layout') and '--javascript-delay' in command:
            command[command.index('--javascript-delay') + 1] = '10'
        return command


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
                asked.get('categ_id'), asked.get('query'))
        return self.env['lab.finished.work']._export_values(report)
