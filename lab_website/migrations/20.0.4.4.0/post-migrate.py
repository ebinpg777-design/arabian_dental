# -*- coding: utf-8 -*-
"""The "Doctor Login" entry leaves the site's menu, and the thank-you page's sidebar,
written once at install, takes the lab's present address and numbers.
(client, 2026-12-31)

The login page and the doctors' own pages are untouched.
"""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID
    from odoo.addons.lab_website.hooks import _drop_doctor_login, _refresh_thanks_page

    env = api.Environment(cr, SUPERUSER_ID, {})
    _drop_doctor_login(env)
    _refresh_thanks_page(env)
