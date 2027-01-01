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

WHAT IS COUNTED. A row is a step, but a WORK is a job: somebody who scans, designs
and prints the same crown has finished one work that day, not three, and its
units are theirs once, not three times. So the rows carry `steps` (always 1) and
`works` / `units`, which are the job's on the first step a person finishes of it
in a day and 0 on their later steps of it that day - summed under a technician,
on the screen or in a sheet the list was exported to, they count works.

Every TOTAL counts the same way for whatever it is a total of - one person, a
bench, a category, the whole lab: each job once a day (`_read_group_select`).
So the day screen, the groups of the list and the pivot all say one number, and
a bench is not left without the units of a job whose first step was at another.
(client, 2026-12-30: "Finished count is wrong" - the units of one job were being
added once for every step of it the same person had finished.)
"""
import calendar
from datetime import timedelta

from odoo import _, api, fields, models, tools
from odoo.tools import SQL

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
        help="The job's units, counted once in a person's day: on the first step "
             "they finish of the job that day, and 0 on their later steps of it. "
             "Summed under a technician, it is the units they finished.")
    works = fields.Integer(
        'Works', readonly=True, aggregator='sum',
        help="1 on the first step a person finishes of a job in a day, 0 on their "
             "later steps of it that day: summed under a technician, it counts "
             "the works they finished, not the steps.")
    steps = fields.Integer(
        'Steps', readonly=True, aggregator='sum',
        help="Always 1: summed, it counts the finished steps.")
    job_units = fields.Float(
        'Job Units', readonly=True, aggregator=None, digits=(16, 0),
        help="The job's quantity: the units of the case this step was part of.")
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
        # "This person has already finished a step of this job on this lab day":
        # such a row adds no work and no units of its own. Written in the select
        # list, not as a join or a window, so it costs nothing where the columns
        # are not read and every filter still reaches the work orders.
        lab_day = """({stamp} AT TIME ZONE 'UTC' AT TIME ZONE
                        COALESCE(NULLIF(cp.tz, ''), 'Asia/Kolkata'))::date"""
        later_step = f"""EXISTS (
                        SELECT 1 FROM mrp_workorder w2
                         WHERE w2.production_id = wo.production_id
                           AND w2.handed_over_at IS NOT NULL
                           AND (w2.handed_over_at, w2.id) < (wo.handed_over_at, wo.id)
                           AND {lab_day.format(stamp='w2.handed_over_at')}
                               = {lab_day.format(stamp='wo.handed_over_at')}
                           AND (w2.bench_user_id = p.person
                                OR w2.finisher_user_id = p.person
                                OR EXISTS (SELECT 1 FROM mrp_workorder_bench_helper_rel h2
                                            WHERE h2.workorder_id = w2.id
                                              AND h2.user_id = p.person)))"""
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
                    CASE WHEN {later_step} THEN 0 ELSE mo.product_qty END
                                                               AS units,
                    CASE WHEN {later_step} THEN 0 ELSE 1 END   AS works,
                    1                                          AS steps,
                    mo.product_qty                             AS job_units,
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
    def _board_scope(self, day=None, span='day', who=None, categ_id=None):
        """What is being read - the period, whose work, which category - from what
        the browser sent. The screen and its exports both start here, so a sheet
        or a PDF is of exactly what the screen it was asked from is showing.
        """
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

        # Whose work: "me", everybody the viewer may see ("all"), or one person.
        if who in (None, False, ''):
            # Somebody with work of their own lands on it; an office user, who
            # has none, lands on everybody's.
            mine = self.search_count([('technician_id', '=', self.env.uid)], limit=1)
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
        return {
            'today': today, 'day': day, 'span': span, 'start': start, 'end': end,
            'who': who, 'person': person, 'categ_id': categ_id,
            'whose': whose, 'domain': period + whose,
        }

    @api.model
    def _board_total(self, domain):
        return self._board_figures(domain).get(False) or {'works': 0, 'units': 0, 'steps': 0}

    @api.model
    def _board_split(self, domain, field, limit=None):
        """The figures of `domain` under each value of a many2one, biggest first."""
        figures = self._board_figures(domain, field)
        figures.pop(False, None)
        records = self.env[self._fields[field].comodel_name].sudo().browse(list(figures))
        rows = [dict(figures[record.id], id=record.id, name=record.display_name or '')
                for record in records.exists()]
        rows.sort(key=lambda r: (-r['units'], -r['works'], r['name']))
        return rows[:limit] if limit else rows

    @api.model
    def board(self, day=None, span='day', who=None, categ_id=None):
        scope = self._board_scope(day, span, who, categ_id)
        today, day, span = scope['today'], scope['day'], scope['span']
        start, end = scope['start'], scope['end']
        who, person, categ_id = scope['who'], scope['person'], scope['categ_id']
        whose, domain = scope['whose'], scope['domain']
        total = self._board_total

        kpi = total(domain)
        before, than = self._board_before(start, end, span, today, whose)
        kpi['before'] = dict(total(before + whose), label=than)

        def split(field, limit=None):
            return self._board_split(domain, field, limit)

        listed = domain + ([('categ_id', '=', categ_id)] if categ_id else [])
        works = self.search(listed, limit=BOARD_ROWS, order='finished_at desc, id desc')
        data = self._board_frame(scope)
        data.update({
            'kpi': kpi,
            'categories': split('categ_id'),
            'benches': split('workcenter_id'),
            # ranked only where more than one person is being read
            'people': [] if person else self._board_with_team(split('technician_id', BOARD_PEOPLE)),
            'rows': [self._board_row(work) for work in works.sudo()],
            'row_total': self.search_count(listed) if len(works) == BOARD_ROWS else len(works),
            'day_target': False,
            'month': False,
        })
        if person:
            if span == 'day' and self._board_sees_target_of(person):
                data['day_target'] = self._board_target(day, person)
            data['month'] = self._board_month(day, today, person)
        return data

    @api.model
    def _board_frame(self, scope):
        """What is being read, as the screen's own controls say it: whose, which
        period, and the days beside it to step through."""
        today, day, span = scope['today'], scope['day'], scope['span']
        start, end, who, person = scope['start'], scope['end'], scope['who'], scope['person']
        return {
            'today': fields.Date.to_string(today),
            'day': fields.Date.to_string(day),
            'span': span,
            'start': fields.Date.to_string(start),
            'end': fields.Date.to_string(end),
            'label': self._board_label(start, end, span, today),
            'who': who if who in ('me', 'all') else person.id,
            'person': {'id': person.id, 'name': person.sudo().name} if person else False,
            'me': {'id': self.env.uid, 'name': self.env.user.name},
            # what "all" means to this viewer, for the switch's own label
            'bound': self.env.user.has_group('lab_workcenter_scan.group_workcenter_bound'),
            'strip': self._board_strip(day, span, start, end, today, scope['whose']),
            'categ_id': scope['categ_id'],
        }

    # ------------------------------------------------------------------
    # WHAT A TOTAL IS. Every sum of works and units - a group of the list, a
    # cell of the pivot, a figure of the day screen - comes through here.
    # ------------------------------------------------------------------
    def _read_group_select(self, table, aggregate_spec):
        """In any group a job counts once a day, whatever the rows are grouped by.

        A plain SUM of the rows is only right under one technician: the rows
        carry a job's work on the first step THAT PERSON finished of it. Grouped
        by bench it would give the bench of that first step the whole job and
        the next bench nothing; with no grouping it would count a crown once for
        every hand it passed. So the two totals are counted from the jobs
        themselves: under a technician that is the same number the rows add up
        to, and anywhere else it is the right one.
        """
        if aggregate_spec == 'works:sum':
            return SQL("COUNT(DISTINCT (%s, %s))", table.production_id, table.finished_on)
        if aggregate_spec == 'units:sum':
            # one entry per job and day (a later one of the same key replaces
            # the earlier, and they are the same units), then added up
            return SQL(
                """(SELECT COALESCE(SUM(job.value::numeric), 0)
                      FROM jsonb_each_text(jsonb_object_agg(
                               %s::text || '/' || %s::text, %s)) AS job)""",
                table.production_id, table.finished_on, table.job_units)
        return super()._read_group_select(table, aggregate_spec)

    @api.model
    def _board_figures(self, domain, groupby=None):
        """Works, units and steps among the rows of `domain`, read as the viewer.

        -> {group value (False when not grouped): {'works', 'units', 'steps'}}

        A WORK is a job on a day, counted once in whatever is being read: once
        for a technician however many steps of it they finished that day, once
        for a bench, once for the lab however many people it passed. Its units
        are added once with it. So a technician's figures are their own works,
        and the lab's are fewer than its technicians' added up - a crown that
        went through four hands is one crown. A week or a month adds its days.

        The STEPS are the rows: a step under every name on it, as the list
        under the figures shows them, so the two counts on the screen agree.
        """
        aggregates = ['works:sum', 'units:sum', 'steps:sum']
        if not groupby:
            [(works, units, steps)] = self._read_group(domain, [], aggregates)
            if not steps:
                return {}
            return {False: {'works': works, 'units': int(units or 0), 'steps': steps}}
        spec = '%s:day' % groupby if self._fields[groupby].type == 'date' else groupby
        return {
            (group.id if isinstance(group, models.BaseModel) else group) or False:
                {'works': works, 'units': int(units or 0), 'steps': steps or 0}
            for group, works, units, steps in self._read_group(domain, [spec], aggregates)
        }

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
        rest = [{'id': u.id, 'name': u.name or '', 'works': 0, 'units': 0, 'steps': 0}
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
        done = self._board_figures(
            [('finished_on', '>=', first), ('finished_on', '<=', last)] + whose, 'finished_on')
        strip = []
        for offset in range((last - first).days + 1):
            when = first + timedelta(days=offset)
            day_done = done.get(when) or {'works': 0, 'units': 0, 'steps': 0}
            works, units = day_done['works'], day_done['units']
            strip.append({
                'day': fields.Date.to_string(when),
                'dow': when.strftime('%a')[:1],
                'dom': when.day,
                'works': works,
                'units': units,
                'steps': day_done['steps'],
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
            # the job's own units: what the chip on the row says, on every step of it
            'units': int(work.job_units or 0),
            'order': work.sale_id.name or '',
            'job': work.production_id.name or '',
            # what the day headers of a week count a work by: the job, once
            'job_id': work.production_id.id,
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
            (when, done['works'], done['units'])
            for when, done in self._board_figures(
                [('finished_on', '>=', start), ('finished_on', '<=', end),
                 ('technician_id', '=', person.id)], 'finished_on').items()
            if when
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
