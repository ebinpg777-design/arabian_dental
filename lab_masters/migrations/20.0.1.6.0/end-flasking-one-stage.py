# -*- coding: utf-8 -*-
"""Flasking as one stage, and the two repair benches (client, 2026-12-01;
models/floor_layout.py).

An END script, as the earlier ones: the benches have fields other modules add (the
production sheet's `sheet_position`, the station's leads, the technicians).

The bills of materials only. The jobs already on the floor are put right online,
after the upgrade: `merge_open_flasking`, which also archives the three benches once
nothing waits at them."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    loader = env['lab.masters.loader']
    benches = loader._floor_benches()
    loader._floor_merge_flasking()
    # The lab made the two repair benches by copying Acrylic/Model Preparation, so the
    # printed Production Report put them on the model preparation line under the
    # heading. They are rows of the acrylic table, after Flasking.
    trimming = benches['acrylic_trimming']
    for key in ('acrylic_tooth_repair', 'acrylic_repair'):
        bench = benches[key]
        loader._floor_twin(bench, trimming)
        if 'sheet_position' in bench._fields and bench.sheet_position != 'section':
            bench.sheet_position = 'section'
