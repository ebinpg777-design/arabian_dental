# -*- coding: utf-8 -*-
"""Checking after Investing (client, 2026-12-16; models/floor_layout.py).

An END script, as the other bench additions: the new bench has fields other modules
add (the production sheet's required `sheet_position`, the station's leads).

The bills of materials only. The jobs already on the floor are put right online,
after the upgrade: `add_open_wax_checking`."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['lab.masters.loader']._floor_add_wax_checking()
