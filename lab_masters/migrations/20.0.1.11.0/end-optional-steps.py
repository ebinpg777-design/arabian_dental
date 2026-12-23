# -*- coding: utf-8 -*-
"""Milling, Model Creation and Printing after Designing in every bill of materials
that designs (client, 2026-12-23). The open jobs get theirs online, not in the
upgrade: lab.masters.loader.add_open_optional_steps."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['lab.masters.loader']._floor_add_optional_steps()
