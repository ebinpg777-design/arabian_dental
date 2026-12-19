# -*- coding: utf-8 -*-
from . import models

# The steps a job may or may not need after it is designed (client, 2026-12-19:
# "The Operations Printing, Model Creation and Milling are optional").
OPTIONAL_BENCHES = ('lab_masters.wc_milling', 'lab_masters.wc_model_creation',
                    'lab_masters.wc_resin_printing')


def post_init_hook(env):
    """Mark the three benches optional, once, at install: after that it is the
    lab's setting on the work centre, and an upgrade never puts it back."""
    for xmlid in OPTIONAL_BENCHES:
        bench = env.ref(xmlid, raise_if_not_found=False)
        if bench:
            bench.optional_step = True
