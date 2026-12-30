# -*- coding: utf-8 -*-
"""What a search result and a shared link say about the lab's pages.

Odoo builds a page's description and its sharing tags from the record behind the page -
for these pages, the view - and a view has none until somebody types one into the
editor. So the lab's own lines (SEO in models/website.py) are offered as the defaults:
they fill the page's description and the title, line and picture a chat app shows when
the link is shared, and a description written in the editor's "Optimize SEO" box still
takes their place.
"""
from odoo import models
from odoo.http import request


class IrUiView(models.Model):
    _inherit = 'ir.ui.view'

    def _default_website_meta(self):
        res = super()._default_website_meta()
        if not request:
            return res
        seo = self.env['website'].sudo().lab_seo(request.httprequest.path)
        if not seo:
            return res
        res['default_meta_description'] = seo['description']
        res['default_opengraph'].update({
            'og:title': seo['title'],
            'og:description': seo['description'],
            'og:image': seo['image'],
            'og:image:width': '1200',
            'og:image:height': '630',
            'og:locale': 'en_IN',
        })
        res['default_twitter'].update({
            'twitter:title': seo['title'],
            'twitter:description': seo['description'],
            'twitter:image': seo['image'],
        })
        return res
