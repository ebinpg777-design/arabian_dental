# -*- coding: utf-8 -*-


def post_init_hook(env):
    env['mrp.workcenter']._lab_set_run_benches()
