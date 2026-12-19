# -*- coding: utf-8 -*-
"""Milling right after Designing in every bill of materials that designs
(client, 2026-12-19). The open jobs get theirs online, after the upgrade:
lab.masters.loader.add_open_milling."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['lab.masters.loader']._floor_add_milling()
