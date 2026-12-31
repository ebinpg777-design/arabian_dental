# -*- coding: utf-8 -*-
"""Public pages.

Served by controllers rather than as plain website.page records because the content is
driven by data — the services and their design counts are read at request time, so the
site cannot drift from what the lab actually makes.
"""
from urllib.parse import quote

from odoo import http
from odoo.http import request
from werkzeug.exceptions import NotFound

from ..models.website import SERVICES

# How many example designs to name under each service. Enough to show the range, few
# enough that the page stays a summary rather than a price list.
SAMPLES = 12


def _sitemap_services(env, rule, qs):
    """The six service pages, for the sitemap: one route serves them all, so Odoo
    cannot list them on its own and a search engine was never told they exist."""
    for service in SERVICES:
        loc = '/services/%s' % service['slug']
        if not qs or qs.lower() in loc:
            yield {'loc': loc}


class LabWebsite(http.Controller):

    def _values(self, **extra):
        website = request.env['website'].sudo()
        values = {'lab': website.lab_info(), 'content': website.lab_content(),
                  'services': website.lab_services()}
        values.update(extra)
        return values

    def _with_products(self, service):
        """The service with what only its own page shows: a few of its designs by
        name, and its photographs."""
        website = request.env['website'].sudo()
        service['products'] = website.lab_service_designs(service, SAMPLES)
        service['photos'] = website.lab_service_photos(service)
        return service

    @http.route('/services', type='http', auth='public', website=True, sitemap=True)
    def services(self, **kw):
        return request.render('lab_website.page_services', self._values())

    @http.route('/services/<string:slug>', type='http', auth='public', website=True, sitemap=_sitemap_services)
    def service(self, slug, **kw):
        website = request.env['website'].sudo()
        service = website.lab_service(slug)
        if not service:
            raise NotFound()
        services = website.lab_services()
        index = next(i for i, s in enumerate(services) if s['slug'] == slug)
        return request.render('lab_website.page_service', self._values(
            service=self._with_products(service),
            wa_text=quote('Hello, I have a question about %s.' % service['title']),
            prev_service=services[index - 1],
            next_service=services[(index + 1) % len(services)],
        ))

    @http.route('/technology', type='http', auth='public', website=True, sitemap=True)
    def technology(self, **kw):
        return request.render('lab_website.page_technology', self._values())

    @http.route('/gallery', type='http', auth='public', website=True, sitemap=True)
    def gallery(self, **kw):
        return request.render('lab_website.page_gallery', self._values())

    @http.route('/academy', type='http', auth='public', website=True, sitemap=True)
    def academy(self, **kw):
        return request.render('lab_website.page_academy', self._values())

    @http.route('/about-us', type='http', auth='public', website=True, sitemap=True)
    def about(self, **kw):
        return request.render('lab_website.page_about', self._values(
            stats=request.env['website'].sudo().lab_stats()))

    @http.route('/send-a-case', type='http', auth='public', website=True, sitemap=True)
    def send_a_case(self, **kw):
        return request.render('lab_website.page_send_case', self._values())

    @http.route('/arabian-dental-lab.vcf', type='http', auth='public', website=True, sitemap=False)
    def contact_file(self, **kw):
        """The lab's numbers, to keep in a phone."""
        return request.make_response(request.env['website'].sudo().lab_vcard(), headers=[
            ('Content-Type', 'text/vcard; charset=utf-8'),
            ('Content-Disposition', 'attachment; filename="arabian-dental-lab.vcf"')])

    @http.route('/careers', type='http', auth='public', website=True, sitemap=True)
    def careers(self, **kw):
        return request.render('lab_website.page_careers', self._values())

    @http.route('/faq', type='http', auth='public', website=True, sitemap=True)
    def faq(self, **kw):
        return request.render('lab_website.page_faq', self._values())
