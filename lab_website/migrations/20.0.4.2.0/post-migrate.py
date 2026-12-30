# -*- coding: utf-8 -*-
"""On a site that already has the module: Odoo's stock page descriptions make way for
the lab's own, and the header search box, which cannot find this site's pages, is
switched off - once; see `_tidy_stock_pages`.

`post_init_hook` does not run on an upgrade, so this calls the same function.
"""


def migrate(cr, version):
    from odoo import api, SUPERUSER_ID
    from odoo.addons.lab_website.hooks import _tidy_stock_pages

    env = api.Environment(cr, SUPERUSER_ID, {})
    _tidy_stock_pages(env)
