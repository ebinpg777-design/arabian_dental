# -*- coding: utf-8 -*-
"""Finished works: what each technician has passed on, by product category.

One row per finished step PER PERSON on it. The station board writes who did a
step and when it left the bench (`handed_over_at`); a step worked together is
under every name on it, and a polisher who finished somebody else's step has it
under theirs too - the floor's credit rule everywhere else (station chips,
Production Reports, Technician Day). The same person named twice on one step
(technician and finisher) is one row, not two.

The category is the product's own category (ZIRCONIA, METAL CERAMIC, ...): the
job's product is what the case was sold as, so it is what the lab counts work
by. (client, 2026-12-14: "technicians can able to see the list of finished
works of each technicians. also able to categorise it based on the category of
product")
"""
import calendar
from datetime import timedelta

from odoo import _, api, fields, models, tools

# The step a row stands for is `id // ROW_ID_STEP`, the person `id % ROW_ID_STEP`:
# a stable id, so a row opened from the list is the row that was clicked.
ROW_ID_STEP = 10_000_000

# The day screen: how many works it lists, and how many days its strip draws.
BOARD_ROWS = 200
BOARD_STRIP_DAYS = 14
BOARD_PEOPLE = 60


class LabFinishedWork(models.Model):
    _name = 'lab.finished.work'
    _description = 'Finished Work'
    _auto = False
    _order = 'finished_at desc, id desc'
    _rec_name = 'operation'

    technician_id = fields.Many2one('res.users', 'Technician', readonly=True)
    role = fields.Selection(
        [('technician', 'Did it'), ('together', 'Worked with'),
         ('finisher', 'Finished it')],
        string='As', readonly=True,
        help="Did it: the step's technician. Worked with: one of the people the "
             "step was worked together with. Finished it: finished somebody "
             "else's step at a bench that records who finished it.")
    workorder_id = fields.Many2one('mrp.workorder', 'Step', readonly=True)
    operation = fields.Char('Operation', readonly=True)
    workcenter_id = fields.Many2one('mrp.workcenter', 'Work Centre', readonly=True)
    arch = fields.Selection([('upper', 'Upper'), ('lower', 'Lower')], 'Arch',
                            readonly=True)
    production_id = fields.Many2one('mrp.production', 'Job', readonly=True)
    product_id = fields.Many2one('product.product', 'Product', readonly=True)
    categ_id = fields.Many2one('product.category', 'Product Category', readonly=True)
    sale_id = fields.Many2one('sale.order', 'Case', readonly=True)
    partner_id = fields.Many2one('res.partner', 'Clinic', readonly=True)
    patient = fields.Char('Patient', readonly=True)
    company_id = fields.Many2one('res.company', 'Company', readonly=True)
    units = fields.Float(
        'Units', readonly=True, aggregator='sum', digits=(16, 0),
        help="The job's quantity: the units of the case this step was part of.")
    works = fields.Integer(
        'Works', readonly=True, aggregator='sum',
        help="Always 1: summed, it counts the finished works in any grouping.")
    # What a bench recognises a job by, beside the patient: read on the form.
    shade = fields.Char('Shade', readonly=True)
    taken_at = fields.Datetime(
        'Taken', readonly=True,
        help="When the step was taken on at the bench.")
    finished_at = fields.Datetime('Finished', readonly=True)
    # The lab's day, not UTC's: a step handed on at 11 at night here is that
    # day's work, and the day filters and the "Day" grouping read this.
    finished_on = fields.Date('Finished On', readonly=True)
    # The rest of the job, on the form of any one step of it: who did what
    # before and after. Read as the person looking, so a bench user is shown
    # the steps the list would show them and no more.
    job_work_ids = fields.Many2many(
        'lab.finished.work', string="This Job's Finished Steps",
        compute='_compute_job_work_ids')

    @api.depends('production_id')
    def _compute_job_work_ids(self):
        jobs = self.production_id
        by_job = {}
        if jobs:
            for row in self.search([('production_id', 'in', jobs.ids)],
                                   order='finished_at, id'):
                by_job.setdefault(row.production_id.id, []).append(row.id)
        for work in self:
            work.job_work_ids = [(6, 0, by_job.get(work.production_id.id, []))]

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT
                    wo.id::bigint * {ROW_ID_STEP} + p.person    AS id,
                    p.person                                   AS technician_id,
                    p.role                                     AS role,
                    wo.id                                      AS workorder_id,
                    wo.name                                    AS operation,
                    wo.workcenter_id                           AS workcenter_id,
                    wo.arch                                    AS arch,
                    wo.production_id                           AS production_id,
                    mo.product_id                              AS product_id,
                    pt.categ_id                                AS categ_id,
                    mo.sale_id                                 AS sale_id,
                    so.partner_id                              AS partner_id,
                    so.patient                                 AS patient,
                    mo.company_id                              AS company_id,
                    mo.product_qty                             AS units,
                    1                                          AS works,
                    NULLIF(TRIM(mo.color_scheme), '')          AS shade,
                    wo.accepted_at                             AS taken_at,
                    wo.handed_over_at                          AS finished_at,
                    (wo.handed_over_at AT TIME ZONE 'UTC' AT TIME ZONE
                        COALESCE(NULLIF(cp.tz, ''), 'Asia/Kolkata'))::date
                                                               AS finished_on
                FROM mrp_workorder wo
                JOIN mrp_production mo ON mo.id = wo.production_id
                JOIN product_product pp ON pp.id = mo.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                JOIN res_company co ON co.id = mo.company_id
                JOIN res_partner cp ON cp.id = co.partner_id
                LEFT JOIN sale_order so ON so.id = mo.sale_id
                CROSS JOIN LATERAL (
                    SELECT DISTINCT ON (x.person) x.person, x.role
                      FROM (
                            SELECT wo.bench_user_id, 'technician', 1
                            UNION ALL
                            SELECT h.user_id, 'together', 2
                              FROM mrp_workorder_bench_helper_rel h
                             WHERE h.workorder_id = wo.id
                            UNION ALL
                            SELECT wo.finisher_user_id, 'finisher', 3
                           ) AS x(person, role, rank)
                     WHERE x.person IS NOT NULL
                     ORDER BY x.person, x.rank
                ) AS p
                WHERE wo.handed_over_at IS NOT NULL
            )
        """)

    # ------------------------------------------------------------------
    # THE DAY SCREEN. (client, 2026-12-15: "the technicians need to see it in
    # mobile. also they need to check daily. Provide advanced widgets and UIs")
    #
    # The list answers an office question - who finished how much this month.
    # A technician asks a smaller one, every evening, on a phone: what did I
    # finish today, is that my target, and how does it sit beside my other
    # days. So this is one read that answers it whole: the figures for the
    # period, the same figures for the period before, a strip of days, the
    # split by category and bench, the people where more than one is being
    # looked at, and the works themselves.
    #
    # Everything is read as the person looking, so a bench user is shown what
    # the list would show them and no more.
    # ------------------------------------------------------------------
    @api.model
    def board(self, day=None, span='day', who=None, categ_id=None):
        Station = self.env['lab.station']
        today = Station._lab_today()
        # What the browser sent is read, never trusted: a day that is no day
        # is today, a person or category that is no number is nobody's.
        try:
            day = min(fields.Date.to_date(day) or today, today)
        except (TypeError, ValueError):
            day = today
        if span not in ('day', 'week', 'month'):
            span = 'day'
        if who not in ('me', 'all', None, False, ''):
            who = int(who) if str(who).isdigit() else None
        categ_id = int(categ_id) if categ_id and str(categ_id).isdigit() else False
        start, end = self._board_span(day, span)

        uid = self.env.uid
        # Whose work: "me", everybody the viewer may see ("all"), or one person.
        if who in (None, False, ''):
            # Somebody with work of their own lands on it; an office user, who
            # has none, lands on everybody's.
            mine = self.search_count([('technician_id', '=', uid)], limit=1)
            who = 'me' if mine else 'all'
        person = False
        if who == 'me':
            person = self.env.user
        elif who != 'all':
            person = self.env['res.users'].browse(who).exists()
            if not person:
                who, person = 'me', self.env.user
        whose = [('technician_id', '=', person.id)] if person else []
        period = [('finished_on', '>=', start), ('finished_on', '<=', end)]
        domain = period + whose

        def total(dom):
            works, units = self._read_group(
                dom, aggregates=['works:sum', 'units:sum'])[0]
            return {'works': works or 0, 'units': int(units or 0)}

        kpi = total(domain)
        before, than = self._board_before(start, end, span, today, whose)
        kpi['before'] = dict(total(before + whose), label=than)

        def split(field, limit=None):
            rows = [
                {'id': record.id, 'name': record.sudo().display_name or '',
                 'works': works or 0, 'units': int(units or 0)}
                for record, works, units in self._read_group(
                    domain, groupby=[field],
                    aggregates=['works:sum', 'units:sum'])
                if record
            ]
            rows.sort(key=lambda r: (-r['units'], -r['works'], r['name']))
            return rows[:limit] if limit else rows

        listed = domain + ([('categ_id', '=', categ_id)] if categ_id else [])
        works = self.search(listed, limit=BOARD_ROWS, order='finished_at desc, id desc')
        data = {
            'today': fields.Date.to_string(today),
            'day': fields.Date.to_string(day),
            'span': span,
            'start': fields.Date.to_string(start),
            'end': fields.Date.to_string(end),
            'label': self._board_label(start, end, span, today),
            'who': who if who in ('me', 'all') else person.id,
            'person': {'id': person.id, 'name': person.sudo().name} if person else False,
            'me': {'id': uid, 'name': self.env.user.name},
            # what "all" means to this viewer, for the switch's own label
            'bound': self.env.user.has_group('lab_workcenter_scan.group_workcenter_bound'),
            'kpi': kpi,
            'strip': self._board_strip(day, span, start, end, today, whose),
            'categories': split('categ_id'),
            'benches': split('workcenter_id'),
            # ranked only where more than one person is being read
            'people': [] if person else self._board_with_team(split('technician_id', BOARD_PEOPLE)),
            'categ_id': categ_id,
            'rows': [self._board_row(work) for work in works.sudo()],
            'row_total': self.search_count(listed) if len(works) == BOARD_ROWS else len(works),
            'day_target': False,
            'month': False,
        }
        if person:
            if span == 'day' and self._board_sees_target_of(person):
                data['day_target'] = self._board_target(day, person)
            data['month'] = self._board_month(day, today, person)
        return data

    @api.model
    def _board_team(self):
        """A bench user's team: everybody posted at the benches they lead - or, for
        somebody who leads none, at the benches they are posted to. Nobody for the
        office, whose "everyone" is the whole floor."""
        user = self.env.user
        Users = self.env['res.users'].sudo()
        if self.env.su or not user.has_group('lab_workcenter_scan.group_workcenter_bound'):
            return Users
        benches = self.env['mrp.workcenter'].sudo().search(
            ['|', ('head_user_ids', 'in', user.id), ('users', 'in', user.id)])
        led = benches.filtered(lambda b: user in b.head_user_ids)
        mine = led or benches
        return (mine.users | mine.head_user_ids).filtered(lambda u: u.active and not u.share)

    @api.model
    def _board_with_team(self, rows):
        """The ranking names the whole team, not only who has finished something:
        a lead looking for a technician who is missing from the list could not tell
        "nothing finished yet" from "not on my team". (client, 2026-12-17)"""
        listed = {row['id'] for row in rows}
        rest = [{'id': u.id, 'name': u.name or '', 'works': 0, 'units': 0}
                for u in self._board_team() if u.id not in listed]
        rest.sort(key=lambda r: r['name'])
        return rows + rest

    @api.model
    def _board_sees_target_of(self, person):
        """A target is the person's own, their lead's and the office's to read.

        Targets are kept behind `sudo` for the boards that draw them, so the
        asking is done here: a technician picking a colleague from the ranking
        is shown that colleague's finished works - the list shows them those -
        and not the number they were asked for.
        """
        user = self.env.user
        if person == user or self.env.su or user.has_group(
                'lab_workcenter_scan.group_production_manager'):
            return True
        return bool(self.env['mrp.workcenter'].sudo().search_count(
            [('head_user_ids', 'in', user.id), ('users', 'in', person.id)], limit=1))

    @api.model
    def _board_span(self, day, span):
        if span == 'week':
            start = day - timedelta(days=day.weekday())
            return start, start + timedelta(days=6)
        if span == 'month':
            last = calendar.monthrange(day.year, day.month)[1]
            return day.replace(day=1), day.replace(day=last)
        return day, day

    @api.model
    def _board_before(self, start, end, span, today, whose):
        """What a period is held up against -> (domain, what to call it).

        Like against like, or the line under the number is noise:
          * a day against the last day anything was finished - a Monday
            against Saturday, not against a Sunday nobody worked;
          * TODAY against that day by this time of it, so ten in the morning
            is not read as "fewer than yesterday" all morning;
          * a week or month still running against the same days of the one
            before, not against the whole of it.
        """
        if span == 'day':
            last = self.search(
                whose + [('finished_on', '<', start),
                         ('finished_on', '>=', start - timedelta(days=7))],
                order='finished_on desc', limit=1)
            prev = last.finished_on or start - timedelta(days=1)
            domain = [('finished_on', '=', prev)]
            name = prev.strftime('%a %d %b')
            if start == today:
                domain.append(('finished_at', '<=', fields.Datetime.now() - (today - prev)))
                if prev == today - timedelta(days=1):
                    return domain, _("this time yesterday")
                return domain, _("this time on %s", name)
            return domain, name
        first, last = self._board_span(start - timedelta(days=1), span)
        running = start <= today < end
        if running:
            last = min(last, first + (today - start))
        domain = [('finished_on', '>=', first), ('finished_on', '<=', last)]
        if span == 'week':
            return domain, _("the same days last week") if running else _("the week before")
        return domain, _("the same days last month") if running else _("the month before")

    @api.model
    def _board_label(self, start, end, span, today):
        if span == 'day':
            if start == today:
                return _("Today")
            if start == today - timedelta(days=1):
                return _("Yesterday")
            return start.strftime('%a %d %b')
        if span == 'week':
            return '%s – %s' % (start.strftime('%d %b'), end.strftime('%d %b'))
        return start.strftime('%B %Y')

    @api.model
    def _board_strip(self, day, span, start, end, today, whose):
        """One bar per day: the fortnight up to today for a day, else the period.

        A day further back than a fortnight ends its own strip, so the day
        being read is always the last bar and never off the edge.
        """
        if span == 'day':
            last = today if (today - day).days < BOARD_STRIP_DAYS else day
            first = last - timedelta(days=BOARD_STRIP_DAYS - 1)
        else:
            first, last = start, end
        done = {
            when: (works or 0, int(units or 0))
            for when, works, units in self._read_group(
                [('finished_on', '>=', first), ('finished_on', '<=', last)] + whose,
                groupby=['finished_on:day'],
                aggregates=['works:sum', 'units:sum'])
        }
        strip = []
        for offset in range((last - first).days + 1):
            when = first + timedelta(days=offset)
            works, units = done.get(when, (0, 0))
            strip.append({
                'day': fields.Date.to_string(when),
                'dow': when.strftime('%a')[:1],
                'dom': when.day,
                'works': works,
                'units': units,
                'today': when == today,
                'picked': start <= when <= end,
                'future': when > today,
                'off': when.weekday() == 6,
            })
        return strip

    @api.model
    def _board_row(self, work):
        Station = self.env['lab.station']
        when = Station._lab_time(work.finished_at) if work.finished_at else None
        return {
            'id': work.id,
            'time': when.strftime('%H:%M') if when else '',
            'day': fields.Date.to_string(work.finished_on) if work.finished_on else '',
            'day_label': work.finished_on.strftime('%a %d %b') if work.finished_on else '',
            'patient': work.patient or '',
            # the plain name: the coded one leads with a reference the bench
            # does not say out loud (the station board's own rule)
            'product': (work.product_id.name or '').strip(),
            'categ': work.categ_id.name or '',
            'categ_id': work.categ_id.id,
            'operation': work.operation or '',
            'bench': work.workcenter_id.name or '',
            'units': int(work.units or 0),
            'order': work.sale_id.name or '',
            'job': work.production_id.name or '',
            'clinic': work.partner_id.name or '',
            'shade': work.shade or '',
            'arch': dict(self._fields['arch'].selection).get(work.arch, '') if work.arch else '',
            'role': work.role,
            'technician': work.technician_id.name or '',
            'technician_id': work.technician_id.id,
        }

    @api.model
    def _board_target(self, day, person):
        """The day's target for one person, counted by the station board's rule.

        `done` is jobs TAKEN OR FINISHED - what the board's chips and the
        targets report count - so this ring and the chip on the bench can
        never show two different numbers for one day.
        """
        Target = self.env['lab.work.target']
        target = Target.day_targets(day, [person.id]).get(person.id)
        if not target:
            return False
        done = Target._done_for(day, [person.id]).get(person.id, 0)
        return {
            'target': target,
            'done': done,
            'pct': min(100, round(done * 100 / target)),
            'met': done >= target,
        }

    @api.model
    def _board_month(self, day, today, person):
        """One person's month so far: the total, the average day, the best day."""
        start, end = self._board_span(day, 'month')
        days = [
            (when, works or 0, int(units or 0))
            for when, works, units in self._read_group(
                [('finished_on', '>=', start), ('finished_on', '<=', end),
                 ('technician_id', '=', person.id)],
                groupby=['finished_on:day'],
                aggregates=['works:sum', 'units:sum'])
        ]
        if not days:
            return False
        best = max(days, key=lambda d: (d[2], d[1]))
        units = sum(d[2] for d in days)
        works = sum(d[1] for d in days)
        return {
            'label': start.strftime('%B'),
            'works': works,
            'units': units,
            'days': len(days),
            'avg_units': round(units / len(days), 1),
            'avg_works': round(works / len(days), 1),
            'best': {'day': fields.Date.to_string(best[0]),
                     'label': '%s %d' % (best[0].strftime('%a'), best[0].day),
                     'works': best[1], 'units': best[2]},
        }
