# -*- coding: utf-8 -*-
"""Model Creation works in runs on the 3D printers, as Printing does (client,
2026-12-18). An END script: lab_masters makes the bench in its own END script,
which runs before this one."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    api.Environment(cr, SUPERUSER_ID, {})['mrp.workcenter']._lab_set_run_benches()
