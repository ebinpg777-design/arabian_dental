# -*- coding: utf-8 -*-
from odoo import fields, models


class MrpWorkcenter(models.Model):
    _inherit = 'mrp.workcenter'

    optional_step = fields.Boolean(
        'Optional Step',
        help="Not every job needs this step. When the bench before hands a job on, "
             "the Station Board asks which of the optional steps coming next it needs; "
             "a step left out is closed as Skipped and the job goes on to the one "
             "after. A job finished any other way keeps the step.")
