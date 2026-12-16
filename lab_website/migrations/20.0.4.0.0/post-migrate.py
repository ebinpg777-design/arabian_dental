# -*- coding: utf-8 -*-
"""The lab's shield as the favicon, on a site that already has the module.

`post_init_hook` does not run on an upgrade. This calls the same function the install
does, which replaces the favicon only while it is still Odoo's own.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID
    from odoo.addons.lab_website.hooks import _set_favicon

    env = api.Environment(cr, SUPERUSER_ID, {})
    for website in env['website'].search([]):
        _set_favicon(env, website)
