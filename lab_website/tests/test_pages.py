# -*- coding: utf-8 -*-
"""The public pages answer, say where the lab is, and the hook filled in the blanks."""
import re

from markupsafe import escape

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import file_open
from odoo.tools.binary import BinaryBytes

from ..hooks import _set_favicon, post_init_hook
from ..models.website import LAB, REELS, SERVICES, STORY, WORK

PAGES = ('/', '/services', '/technology', '/gallery', '/academy', '/about-us',
         '/send-a-case', '/careers', '/faq', '/contactus', '/contactus-thank-you')


@tagged('post_install', '-at_install')
class TestPublicPages(HttpCase):

    def test_every_public_page_answers_200(self):
        for url in PAGES + tuple('/services/%s' % s['slug'] for s in SERVICES):
            self.assertEqual(self.url_open(url).status_code, 200, url)

    def test_an_unknown_service_is_a_404_not_a_crash(self):
        self.assertEqual(self.url_open('/services/no-such-thing').status_code, 404)

    def test_the_homepage_is_ours_and_names_the_lab(self):
        """The hook must have pointed "/" at page_home - otherwise the visitor gets
        Odoo's stock homepage, which passes a 200 check for the wrong reason."""
        html = self.url_open('/').text
        self.assertIn('o_lab_hero2', html)
        self.assertIn('o_lab_story', html, 'the story player')
        self.assertIn('Arabian Dental Lab', html)

    def test_the_story_plays_the_lab_photographs(self):
        html = self.url_open('/').text
        self.assertEqual(len(re.findall(r'class="o_lab_story_frame[ "]', html)), len(STORY))
        self.assertEqual(html.count('<figure class="o_lab_story_frame is-on"'), 1, 'one frame shows first')
        self.assertEqual(len(re.findall(r'class="o_lab_wall_item[ "]', html)), 8, 'the short wall: the photographs not shown above it')

    def test_every_photograph_a_page_shows_is_in_the_module(self):
        """A renamed or deleted photograph is a broken tile, not an error - so read
        every page and open every file it points at."""
        seen = set()
        for url in PAGES + tuple('/services/%s' % s['slug'] for s in SERVICES):
            html = self.url_open(url).text
            seen.update(re.findall(r'/lab_website/static/src/img/[\w./-]+\.(?:jpg|png|svg|webp)', html))
        self.assertGreater(len(seen), 20)
        for path in sorted(seen):
            with file_open(path.lstrip('/'), 'rb') as fh:
                self.assertTrue(fh.read(16), path)

    def test_no_page_shows_the_same_photograph_twice(self):
        """The lab asked for no duplicate photographs: each page gives every section
        its own, and the gallery has each one once."""
        for url in PAGES + tuple('/services/%s' % s['slug'] for s in SERVICES):
            srcs = re.findall(r'src="(/lab_website/static/src/img/work/[^"]+)"', self.url_open(url).text)
            twice = sorted({p for p in srcs if srcs.count(p) > 1})
            self.assertFalse(twice, '%s shows twice: %s' % (url, twice))

    def test_instagram_waits_until_the_visitor_taps_play(self):
        """Each reel card carries its own cover and a link to the post; Instagram's
        player goes in only on a tap, so the page itself has no Instagram iframe."""
        for url, posts in (('/', REELS[:4]), ('/gallery', REELS)):
            html = self.url_open(url).text
            self.assertNotIn('<iframe src="https://www.instagram.com', html, url)
            for kind, code, _date in posts:
                self.assertIn('data-src="https://www.instagram.com/%s/%s/embed/"' % (kind, code), html, url)
                self.assertIn('href="https://www.instagram.com/%s/%s/"' % (kind, code), html, url)
                with file_open('lab_website/static/src/img/reels/%s.jpg' % code, 'rb') as fh:
                    self.assertTrue(fh.read(16), code)
        self.assertIn(LAB['academy_instagram'], self.url_open('/academy').text)

    def test_whatsapp_is_one_tap_away_on_every_page(self):
        for url in PAGES:
            self.assertIn('class="o_lab_fab"', self.url_open(url).text, url)

    def test_the_address_phone_and_email_are_on_the_contact_pages(self):
        for url in ('/', '/about-us', '/contactus', '/send-a-case'):
            html = self.url_open(url).text
            self.assertIn(LAB['city'], html, url)
            self.assertIn(LAB['zip'], html, url)
            self.assertIn('tel:' + LAB['phones'][0][1], html, url)
            self.assertIn(LAB['email'], html, url)

    def test_no_demo_company_text_survives_anywhere(self):
        """Odoo types "+1 555-555-5556", "info@yourcompany.example.com" and "3575 Fake
        Buena Vista Avenue" into the header, the footer, the contact page and its
        thank-you page. Every one of them is replaced.

        The cache is cleared first: in an upgrade-then-test run the template cache can
        still hold the header as it was before this module's override existed."""
        self.env.transaction.invalidate_ormcache()
        for url in PAGES:
            html = self.url_open(url).text
            for demo in ('555-555-5556', 'yourcompany.example.com', 'Fake Buena Vista', 'My Company',
                         'passionate people', '80781 02515'):
                at = html.find(demo)
                self.assertEqual(at, -1, '%s still shows %r in: %s' % (url, demo, html[max(0, at - 300):at + 60]))

    def test_every_service_is_listed_and_has_its_own_page(self):
        html = self.url_open('/services').text
        for service in self.env['website'].lab_services():
            self.assertIn('id="%s"' % service['slug'], html)
            self.assertIn(escape(service['title']), html)   # "Crown &amp; Bridge"
            page = self.url_open('/services/%s' % service['slug']).text
            self.assertIn(escape(service['title']), page)
            for item in service['send']:
                self.assertIn(escape(item), page, 'the "what to send" list')

    def test_the_enquiry_forms_post_to_the_lab_inbox(self):
        """Every form on the site is Odoo's own website form writing a mail.mail, so
        it must carry the fields the /website/form/ controller needs."""
        for url in ('/send-a-case', '/academy', '/careers'):
            html = self.url_open(url).text
            self.assertIn('data-model_name="mail.mail"', html, url)
            self.assertIn('name="email_to" value="%s"' % LAB['email'], html, url)
            self.assertIn('name="subject"', html, url)
            self.assertIn('s_website_form_send', html, url)

    def test_the_gallery_shows_every_photograph_once(self):
        html = self.url_open('/gallery').text
        tiles = [re.search(r'href="([^"]+)"', a).group(1)
                 for a in re.findall(r'<a [^>]*class="o_lab_wall_item[^>]*>', html)]
        self.assertEqual(len(tiles), len(WORK))
        self.assertEqual(len(set(tiles)), len(tiles), 'no photograph twice')
        self.assertIn('o_lab_viewer', html, 'the viewer the tiles open into')

    def test_the_academy_picker_offers_every_programme_in_the_form(self):
        html = self.url_open('/academy').text
        content = self.env['website'].lab_content()
        for course in content['courses']:
            self.assertIn('data-course="%s"' % escape(course[1]), html)
            self.assertIn('<option value="%s">' % escape(course[1]), html)

    def test_the_menu_points_at_pages_that_exist(self):
        """Odoo copies the generic menu tree into every website, so compare URLs, not
        rows — and every menu URL must be one this module answers."""
        menus = self.env['website.menu'].search([('url', 'like', '/%')])
        ours = {m.url for m in menus if m.url.startswith(('/services', '/technology', '/academy',
                                                          '/gallery', '/about-us', '/send-a-case',
                                                          '/faq', '/careers'))}
        expected = {'/services', '/technology', '/academy', '/gallery', '/about-us',
                    '/send-a-case', '/faq', '/careers'} | {'/services/%s' % s['slug'] for s in SERVICES}
        self.assertEqual(ours, expected)
        self.assertFalse(menus.filtered(lambda m: m.url in ('/restorations', '/appliances')),
                         'the old site\'s menus are gone')
        for url in expected:
            self.assertEqual(self.url_open(url).status_code, 200, url)

    def test_the_header_sends_a_case_and_the_footer_knows_the_lab(self):
        html = self.url_open('/technology').text
        self.assertIn('href="/send-a-case" class="oe_unremovable btn btn-primary btn_cta"', html)
        self.assertIn('o_lab_footer', html)
        self.assertIn('logo-white.png', html)


class TestServices(TransactionCase):

    def test_a_service_counts_only_saleable_products_in_matching_categories(self):
        # measured against what the database already has, so a lab's own catalogue
        # does not decide the result
        before = {s['slug']: s['count'] for s in self.env['website'].lab_services()}
        Category = self.env['product.category']
        crowns = Category.create({'name': 'Zirconia Crowns'})
        other = Category.create({'name': 'Consumables'})
        Product = self.env['product.template']
        Product.create({'name': 'Anterior zirconia', 'categ_id': crowns.id, 'sale_ok': True})
        Product.create({'name': 'Posterior zirconia', 'categ_id': crowns.id, 'sale_ok': True})
        Product.create({'name': 'Old design', 'categ_id': crowns.id, 'sale_ok': False})
        Product.create({'name': 'Alginate', 'categ_id': other.id, 'sale_ok': True})

        svc = {s['slug']: s for s in self.env['website'].lab_services()}
        self.assertEqual(svc['crown-and-bridge']['count'] - before['crown-and-bridge'], 2)
        self.assertIn(crowns.id, svc['crown-and-bridge']['category_ids'])
        self.assertNotIn(other.id, svc['crown-and-bridge']['category_ids'])

    def test_a_service_with_no_category_still_shows(self):
        """A lab that has not typed its catalogue in yet must not lose the page."""
        slugs = [s['slug'] for s in self.env['website'].lab_services()]
        self.assertEqual(slugs, [s['slug'] for s in SERVICES])
        self.assertIsNone(self.env['website'].lab_service('nope'))

    def test_the_stats_strip_is_always_four_tiles(self):
        tiles = self.env['website'].lab_stats()
        self.assertEqual(len(tiles), 4)
        self.assertTrue(all(t['n'] and t['l'] for t in tiles))

    def test_the_content_is_complete(self):
        content = self.env['website'].lab_content()
        self.assertEqual(len(content['process']), 5, 'the five portal stages')
        self.assertGreaterEqual(len(content['faq']), 6)
        self.assertGreaterEqual(len(content['work']), 20)
        self.assertEqual(len(content['story']), len(STORY))
        self.assertGreaterEqual(content['years'], 26, 'since 2000')
        keys = [w['key'] for w in content['work']]
        self.assertEqual(len(keys), len(set(keys)), 'one entry per photograph')
        cats = {c for c, _label in content['categories']}
        self.assertTrue({w['cat'] for w in content['work']} <= cats)
        for w in content['work']:
            with file_open(w['img'].lstrip('/'), 'rb') as fh:
                self.assertTrue(fh.read(16), w['img'])
        for step in content['technology']:
            self.assertTrue(step['img'], 'every scan-to-seat step has its photograph: %s' % step['title'])


class TestHook(TransactionCase):

    def test_the_hook_fills_blanks_and_never_overwrites(self):
        company = self.env.company
        company.write({'street': 'Somewhere else', 'phone': False, 'zip': False,
                       'city': False, 'website': False, 'email': False})
        post_init_hook(self.env)
        self.assertEqual(company.street, 'Somewhere else', 'a typed-in street is kept')
        self.assertEqual(company.phone, LAB['phones'][0][0])
        self.assertEqual(company.email, LAB['email'])
        self.assertEqual(company.zip, LAB['zip'])
        self.assertEqual(company.city, LAB['city'])
        self.assertEqual(company.website, LAB['website'])
        website = self.env['website'].search([], limit=1)
        self.assertEqual(website.name, company.name)
        home = self.env['website.page'].search([('url', '=', '/')])
        self.assertEqual(len(home), 1)
        self.assertEqual(home.view_id, self.env.ref('lab_website.page_home'))

    def test_the_favicon_becomes_the_shield_unless_one_was_uploaded(self):
        website = self.env['website'].search([], limit=1)
        website.favicon = website._default_favicon()
        _set_favicon(self.env, website)
        with file_open('lab_website/static/src/img/favicon.png', 'rb') as fh:
            ours = fh.read()
        self.assertTrue(website.favicon)
        self.assertNotEqual(bytes(website.favicon), bytes(website._default_favicon()), 'no longer Odoo\'s')
        # somebody uploads their own: it stays
        own = bytes(website.favicon)
        website.favicon = BinaryBytes(ours, 'mine.png')
        uploaded = bytes(website.favicon)
        _set_favicon(self.env, website)
        self.assertEqual(bytes(website.favicon), uploaded)
        self.assertTrue(own)

    def test_a_placeholder_company_is_named_after_the_lab(self):
        company = self.env.company
        company.name = 'My Company'
        post_init_hook(self.env)
        self.assertEqual(company.name, LAB['name'])
