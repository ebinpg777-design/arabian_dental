# -*- coding: utf-8 -*-
"""The products added since the category rule last ran get their steps too.

From this version a new product follows its category the moment it is saved
(models/category_boms.py). This is the catch-up for the ones added in between:
the rule's own candidates, nothing wider. Orders already confirmed keep what
they have; the next order of these products raises its job.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    made = env['lab.masters.loader']._category_candidates()._lab_follow_category()
    _logger.info("lab_masters: %s products caught up on their category's route: %s",
                 len(made), made.mapped('display_name'))
