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
from odoo import api, fields, models, tools

# The step a row stands for is `id // ROW_ID_STEP`, the person `id % ROW_ID_STEP`:
# a stable id, so a row opened from the list is the row that was clicked.
ROW_ID_STEP = 10_000_000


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
