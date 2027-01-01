# -*- coding: utf-8 -*-
"""The public pages answer, say where the lab is, and the hook filled in the blanks."""
import json
import re

from markupsafe import escape
from PIL import Image

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import file_open
from odoo.tools.binary import BinaryBytes

from ..controllers.main import _sitemap_services
from ..hooks import _drop_doctor_login, _set_favicon, _tidy_stock_pages, post_init_hook
from ..models.website import (BRANDS, CASE_TEETH, CASE_WORK, FAQ, LAB, REELS, SEO, SERVICES, STOCK_DESCRIPTIONS, STORY, WORK,
                              _design, _designs, _readable, _round_down)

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

    def test_the_price_list_gives_pictures_and_no_prices(self):
        """The pictures of the lab's price list are used; the list is not published."""
        self.assertIn('/img/lab/adl-tower.jpg', self.url_open('/about-us').text)
        tech = self.url_open('/technology').text
        for name, label in BRANDS:
            self.assertIn('/img/brands/%s.png' % name, tech)
            self.assertIn('alt="%s"' % label, tech)
        self.assertIn('/img/lab/braces-smile.jpg', self.url_open('/services/orthodontic-appliances').text)
        for url in PAGES + tuple('/services/%s' % s['slug'] for s in SERVICES):
            self.assertNotRegex(self.url_open(url).text, r'(₹|Rs\.?)\s?\d', url)

    def test_a_reel_plays_on_instagram_itself(self):
        """Each reel card is its own cover linking to the post: Instagram's in-page
        player is refused by some browsers, so none is used. (client, 2026-12-17)"""
        for url, posts in (('/', REELS[:4]), ('/gallery', REELS)):
            html = self.url_open(url).text
            self.assertNotIn('/embed/', html, url)
            for kind, code, _date in posts:
                self.assertIn('href="https://www.instagram.com/%s/%s/"' % (kind, code), html, url)
                with file_open('lab_website/static/src/img/reels/%s.jpg' % code, 'rb') as fh:
                    self.assertTrue(fh.read(16), code)
        self.assertIn(LAB['academy_instagram'], self.url_open('/academy').text)

    def test_the_case_slip_offers_the_work_and_every_tooth(self):
        """Home and "Send a case" carry the slip, and it goes to the lab's WhatsApp."""
        for url in ('/', '/send-a-case'):
            html = self.url_open(url).text
            self.assertEqual(html.count('id="case"'), 1, url)
            self.assertIn('data-wa="%s"' % LAB['whatsapp'], html, url)
            self.assertEqual(len(re.findall(r'aria-label="Tooth \d\d"', html)), 32, url)
            for step in '012':
                self.assertEqual(html.count('data-step="%s"' % step), 2, 'a tab and its step, %s' % url)
            for work in CASE_WORK:
                self.assertIn('data-key="%s"' % work['key'], html, url)
        self.assertIn('href="#case"', self.url_open('/send-a-case').text)

    def test_whatsapp_is_one_tap_away_on_every_page(self):
        for url in PAGES:
            self.assertIn('class="o_lab_fab"', self.url_open(url).text, url)

    def test_a_phone_has_call_whatsapp_and_send_a_case_along_the_bottom(self):
        """The bar a phone shows in place of the round button. It is in the page
        before the button (the stylesheet hides the button that follows a bar, so
        the two never sit on top of each other), on the pages this module writes
        and not on the doctor's login."""
        for url in PAGES + ('/services/%s' % SERVICES[0]['slug'],):
            html = self.url_open(url).text
            bars = re.findall(r'<nav [^>]*class="o_lab_dock[ "].*?</nav>', html, re.S)
            self.assertEqual(len(bars), 1, url)
            for href in ('tel:%s' % LAB['phones'][0][1], 'https://wa.me/%s' % LAB['whatsapp']):
                self.assertIn('href="%s"' % href, bars[0], url)
            self.assertLess(html.index('class="o_lab_dock'), html.index('class="o_lab_fab"'), url)
            # the home page opens on its own two buttons: there the bar waits below
            self.assertEqual('is-away' in bars[0], url == '/', url)
            if url == '/send-a-case':
                # a button to the page it is on would lead nowhere: it leads to the form
                self.assertNotIn('href="/send-a-case"', bars[0])
                self.assertIn('href="#call-back"', bars[0])
                self.assertRegex(html, r'<div [^>]*id="call-back"[^>]*>(?s:.*?)<form ')
            else:
                self.assertIn('href="/send-a-case"', bars[0], url)
        self.assertNotIn('o_lab_dock', self.url_open('/web/login').text)
        self.assertNotIn('o_lab_dock', self.url_open('/no-such-page-here').text)

    def test_a_figure_that_counts_up_is_written_in_the_page(self):
        """The script counts these from zero; the page itself carries the figure,
        so a visitor without the script - or a search engine - reads the number."""
        counted = re.findall(r'<span [^>]*data-lab-count="([^"]+)"[^>]*>([^<]*)</span>', self.url_open('/').text)
        self.assertGreaterEqual(len(counted), 3, 'the figures in the hero')
        for target, written in counted:
            self.assertEqual(written.strip(), target)
            float(target)

    def test_a_page_can_take_back_what_it_hides_until_scrolled_to(self):
        """Sections arrive as they are scrolled to only under a class the page's
        head puts on itself - never for a visitor who asked for less motion - and
        the head takes it back if the site's script does not say it is alive."""
        html = self.url_open('/').text
        head = html[:html.index('</head>')]
        for said in ('o_lab_motion', 'prefers-reduced-motion', 'o_lab_live', 'setTimeout'):
            self.assertIn(said, head)
        self.assertNotIn('o_lab_motion', html[html.index('</head>'):], 'only the head decides')

    def test_a_service_page_says_where_it_is(self):
        for service in SERVICES:
            html = self.url_open('/services/%s' % service['slug']).text
            crumbs = re.findall(r'<nav class="o_lab_crumbs" aria-label="Breadcrumb">.*?</nav>', html, re.S)
            self.assertEqual(len(crumbs), 1, service['slug'])
            self.assertLess(crumbs[0].index('href="/"'), crumbs[0].index('href="/services"'))
            self.assertIn('<span aria-current="page">%s</span>' % escape(service['title']), crumbs[0])

    def test_the_viewer_says_what_it_is_showing(self):
        """The full-size viewer is a dialog whose caption is read out as the
        photograph changes, and each of its buttons has a name."""
        for url in ('/', '/gallery'):
            viewer = re.search(r'<div class="o_lab_viewer"[^>]*>.*?</figure>.*?</div>', self.url_open(url).text, re.S).group(0)
            for said in ('role="dialog"', 'aria-modal="true"', 'hidden="hidden"', '<figcaption aria-live="polite">',
                         'aria-label="Close"', 'aria-label="Previous photograph"', 'aria-label="Next photograph"'):
                self.assertIn(said, viewer, url)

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
        self.assertIn('logo-h-white.png', html[html.index('<footer'):], 'the mark with the name beside it')

    def _meta(self, html, name):
        """A meta tag's content, by `name` or `property`."""
        found = re.search(r'<meta (?:name|property)="%s" content="([^"]*)"' % re.escape(name), html)
        return found and found.group(1)

    def test_every_page_says_what_it_is_to_a_search_engine(self):
        """A page's own title and description, not the template's name over nothing.

        Odoo 20 no longer reads a description handed to the layout; it asks the page's
        record, which has none until somebody types one. The lab's lines fill that."""
        website = self.env['website']
        titles = set()
        for url in tuple(SEO) + tuple('/services/%s' % s['slug'] for s in SERVICES):
            seo = website.lab_seo(url)
            html = self.url_open(url).text
            self.assertIn('<title>%s</title>' % escape(seo['title']), html, url)
            self.assertEqual(self._meta(html, 'description'), escape(seo['description']), url)
            self.assertEqual(self._meta(html, 'og:title'), escape(seo['title']), url)
            self.assertEqual(self._meta(html, 'og:description'), escape(seo['description']), url)
            for tag in ('og:image', 'twitter:image'):
                self.assertTrue(self._meta(html, tag).endswith(seo['image']), '%s %s' % (url, tag))
                self.assertTrue(self._meta(html, tag).startswith('http'), 'a full address: %s %s' % (url, tag))
            titles.add(seo['title'])
            self.assertLessEqual(len(seo['title']), 65, 'a title a result shows whole: %s' % url)
            self.assertTrue(60 <= len(seo['description']) <= 160, 'a description a result shows whole: %s' % url)
        self.assertEqual(len(titles), len(SEO) + len(SERVICES), 'no two pages share a title')

    def test_a_description_typed_in_the_editor_wins(self):
        view = self.env.ref('lab_website.page_services')
        view.write({'website_meta_title': 'Typed by the lab', 'website_meta_description': 'Typed by the lab too.'})
        html = self.url_open('/services').text
        self.assertIn('<title>Typed by the lab</title>', html)
        self.assertEqual(self._meta(html, 'description'), 'Typed by the lab too.')

    def test_every_share_picture_is_in_the_module_and_the_size_a_chat_app_wants(self):
        website = self.env['website']
        for url in tuple(SEO) + tuple('/services/%s' % s['slug'] for s in SERVICES):
            with file_open(website.lab_seo(url)['image'].lstrip('/'), 'rb') as fh:
                self.assertEqual(Image.open(fh).size, (1200, 630), url)

    def _graph(self, url):
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', self.url_open(url).text, re.S)
        self.assertEqual(len(blocks), 1, 'one block of structured data: %s' % url)
        return {node['@type']: node for node in json.loads(blocks[0])['@graph']}

    def test_the_structured_data_names_the_lab(self):
        lab = self._graph('/')['LocalBusiness']
        self.assertEqual(lab['name'], LAB['name'])
        self.assertEqual(lab['address']['postalCode'], LAB['zip'])
        self.assertTrue(lab['telephone'].startswith('+91'))
        self.assertNotIn('aggregateRating', lab, 'a business does not mark up its own reviews')
        faq = self._graph('/faq')
        self.assertEqual(len(faq['FAQPage']['mainEntity']), len(FAQ))
        self.assertEqual(faq['LocalBusiness']['name'], LAB['name'])
        trail = self._graph('/services/%s' % SERVICES[0]['slug'])['BreadcrumbList']['itemListElement']
        self.assertEqual([step['name'] for step in trail], ['Home', 'Services', SERVICES[0]['title']])

    def test_the_sitemap_is_told_about_every_service_page(self):
        """One route serves the six pages, so Odoo cannot list them unless told."""
        want = {'/services/%s' % s['slug'] for s in SERVICES}
        self.assertEqual({p['loc'] for p in _sitemap_services(self.env, None, None)}, want)
        self.assertEqual({p['loc'] for p in _sitemap_services(self.env, None, 'IMPLANT')},
                         {'/services/implant-prosthetics'})
        website = self.env['website'].search([], limit=1)
        listed = {p['loc'] for p in website._enumerate_pages(query_string='/services/')}
        self.assertTrue(want <= listed, sorted(want - listed))

    def test_a_page_asks_no_other_site_for_its_fonts(self):
        for url in ('/', '/services', '/contactus', '/web/login'):
            html = self.url_open(url).text
            self.assertNotIn('fonts.googleapis.com', html, url)
            self.assertNotIn('fonts.gstatic.com', html, url)
        for font in re.findall(r'<link rel="preload" as="font"[^>]*href="(/lab_website/[^"]+)"', self.url_open('/').text):
            with file_open(font.lstrip('/'), 'rb') as fh:
                self.assertEqual(fh.read(4), b'wOF2', font)
        self.assertEqual(self.env['website'].search([], limit=1)._get_font_urls(), [])

    def test_the_footer_is_the_labs_own(self):
        """No "Powered by Odoo - Create a free website", no switch between two kinds
        of English, and a way to the privacy page."""
        for url in ('/', '/contactus'):
            html = self.url_open(url).text
            footer = html[html.index('<footer'):]
            self.assertNotIn('o_brand_promotion', html, url)
            self.assertNotIn('Powered by', html, url)
            self.assertIn('href="/privacy"', footer, url)
            languages = {code.split('_')[0] for code in self.env['res.lang']._get_frontend()}
            if len(languages) < 2:
                self.assertNotIn('js_language_selector', html, url)

    def test_the_language_switch_comes_back_with_a_second_language(self):
        """Two kinds of English are one language to a reader; English and another are not."""
        self.env['res.lang']._activate_lang('fr_FR')
        website = self.env['website'].search([], limit=1)
        website.language_ids |= self.env['res.lang'].search([('code', '=', 'fr_FR')])
        self.assertIn('js_language_selector', self.url_open('/').text)

    def test_the_privacy_page_says_what_the_site_keeps(self):
        html = self.url_open('/privacy').text
        self.assertIn('o_lab_prose', html)
        for said in ('What you send us', 'Cookies', 'Google Maps', LAB['email']):
            self.assertIn(said, html)
        for stock in STOCK_DESCRIPTIONS:
            self.assertNotIn(stock, html)

    def test_page_not_found_still_looks_like_the_lab(self):
        answer = self.url_open('/no-such-page-here')
        self.assertEqual(answer.status_code, 404)
        self.assertIn('o_lab_notfound', answer.text)
        for url in ('/services', '/send-a-case', '/contactus'):
            self.assertIn('href="%s"' % url, answer.text)
        self.assertIn('class="o_lab_fab"', answer.text, 'WhatsApp is still one tap away')

    def test_the_contact_form_asks_a_clinic_not_john_doe(self):
        html = self.url_open('/contactus').text
        for demo in ('John Doe', 'ACME', 'business days'):
            self.assertNotIn(demo, html)
        self.assertIn('Clinic / practice', html)

    def test_a_wall_ends_with_its_closing_tile(self):
        """The tile that takes the cells the photographs leave on the last row. It
        is in the page hidden; the wall's script decides whether it shows."""
        for url, href in (('/gallery', LAB['instagram']), ('/', '/gallery'),
                          ('/services/%s' % SERVICES[0]['slug'], '/gallery')):
            html = self.url_open(url).text
            tiles = re.findall(r'<a [^>]*class="o_lab_wall_more"[^>]*>', html)
            self.assertEqual(len(tiles), 1, url)
            self.assertIn('hidden="hidden"', tiles[0], url)
            self.assertIn('href="%s"' % href, tiles[0], url)
            self.assertNotIn('src=""', html, 'an empty src makes a browser fetch the page again: %s' % url)

    def test_a_service_page_shows_its_own_photographs(self):
        for service in SERVICES:
            html = self.url_open('/services/%s' % service['slug']).text
            shown = [re.search(r'href="([^"]+)"', a).group(1)
                     for a in re.findall(r'<a [^>]*class="o_lab_wall_item[^>]*>', html)]
            self.assertEqual([src.rsplit('/', 1)[1][:-4] for src in shown], service.get('photos', []), service['slug'])
            self.assertNotIn(service['img'], shown, 'not the photograph the page opens with')


@tagged('post_install', '-at_install')
class TestStylesheet(TransactionCase):

    def test_the_stylesheet_compiles_and_hides_nothing_on_its_own(self):
        """One expression the compiler cannot take and the whole public stylesheet
        is replaced by an error notice - every page loses its look at once. And a
        section that waits to be scrolled to may only be hidden under the class the
        page's head sets and can take back (`o_lab_motion`), or a visitor whose
        browser runs no script would be left with blank bands."""
        website = self.env['website'].search([], limit=1)
        bundle = self.env['ir.qweb']._get_asset_bundle(
            'web.assets_frontend', js=False, assets_params={'website_id': website.id})
        css = bundle.preprocess_css()
        self.assertFalse(bundle.css_errors)
        self.assertIn('.o_lab_dock', css, "the lab's stylesheet is in the bundle")
        waiting = [selectors for selectors, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css)
                   if '.o_lab_reveal' in selectors and re.search(r'opacity:\s*0\s*(;|$)|clip-path:\s*inset\([^)]*100%', body)]
        self.assertTrue(waiting, 'sections do arrive')
        for selectors in waiting:
            for selector in selectors.split(','):
                if '.o_lab_reveal' in selector:
                    self.assertTrue(selector.strip().startswith('html.o_lab_motion '), selector)


class TestServices(TransactionCase):

    def _made(self, name, category, **values):
        """A product the lab makes: where Manufacturing is installed, one with a bill
        of materials - which is how the site tells a design from a purchase."""
        product = self.env['product.template'].create(dict(
            {'name': name, 'categ_id': category.id, 'sale_ok': True}, **values))
        if 'bom_ids' in product._fields:
            self.env['mrp.bom'].create({'product_tmpl_id': product.id})
        return product

    def test_a_service_counts_only_what_the_lab_makes_in_matching_categories(self):
        # measured against what the database already has, so a lab's own catalogue
        # does not decide the result
        website = self.env['website']
        before = {s['slug']: s['count'] for s in website.lab_services()}
        Category = self.env['product.category']
        crowns = Category.create({'name': 'Zirconia Crowns'})
        other = Category.create({'name': 'Consumables'})
        self._made('Anterior zirconia', crowns)
        self._made('Posterior zirconia', crowns)
        self._made('Old design', crowns, sale_ok=False)
        self._made('Alginate', other)

        svc = {s['slug']: s for s in website.lab_services()}
        self.assertEqual(svc['crown-and-bridge']['count'] - before['crown-and-bridge'], 2)
        self.assertIn(crowns.id, svc['crown-and-bridge']['category_ids'])
        self.assertNotIn(other.id, svc['crown-and-bridge']['category_ids'])

    def test_what_the_lab_buys_is_not_a_design(self):
        """A price list keeps zirconia blanks next to zirconia crowns. The blank is
        bought, has no bill of materials, and is neither counted nor named."""
        if 'bom_ids' not in self.env['product.template']._fields:
            self.skipTest('Manufacturing is not installed: every saleable product counts')
        website = self.env['website']
        crowns = self.env['product.category'].create({'name': 'Zirconia Crowns'})
        self._made('TESTWORK CROWN', crowns)
        before = website.lab_service('crown-and-bridge')['count']
        self.env['product.template'].create({'name': 'TESTWORK BLANK 98MM', 'categ_id': crowns.id, 'sale_ok': True})
        service = website.lab_service('crown-and-bridge')
        self.assertEqual(service['count'], before)
        names = website.lab_service_designs(service, 10000)
        self.assertIn('Testwork Crown', names)
        self.assertFalse([n for n in names if 'Blank' in n])

    def test_a_design_under_two_services_is_counted_once_in_the_total(self):
        website = self.env['website']
        Product = self.env['product.template']
        crowns = self.env['product.category'].create({'name': 'Zirconia Crowns'})
        before = {s['slug']: s['count'] for s in website.lab_services()}
        total = Product.search_count(website._lab_made())
        self._made('TESTWORK PRINTED VENEER', crowns)
        after = {s['slug']: s['count'] for s in website.lab_services()}
        for slug in ('crown-and-bridge', 'veneers-and-aesthetics', 'digital-dentistry'):
            self.assertEqual(after[slug] - before[slug], 1, slug)
        self.assertEqual(Product.search_count(website._lab_made()) - total, 1)

    def test_a_catalogue_name_reads_as_a_name(self):
        self.assertEqual(_readable('FULL  METAL (DMLS)'), 'Full Metal (DMLS)')
        self.assertEqual(_readable('[XX0001]-C BASIC ZIRCONIA '), 'Basic Zirconia')
        self.assertEqual(_readable('PLATE WITH PBP & Z SPRING'), 'Plate with PBP & Z Spring')
        self.assertEqual(_readable('CROWN (E MAX)'), 'Crown (e.max)')
        self.assertEqual(_readable('BAR ( CO CR)'), 'Bar (Co-Cr)')
        self.assertEqual(_readable('SPLINT(PER JAW) 1.5MM'), 'Splint (per Jaw) 1.5MM')
        self.assertEqual(_readable(None), '')
        # the size of the case is not part of the design
        for name in ('BASIC ZIRCONIA ABOVE 6 UNIT BRIDGE/Units', 'Basic Zirconia  SINGLE UNIT',
                     'BASIC ZIRCONIA UP TO 6 UNIT BRIDGE/Units', 'BASIC ZIRCONIA'):
            self.assertEqual(_design(name), 'Basic Zirconia')
        self.assertEqual(_design('CAST PARTIAL DENTURE FIVE TO SIX UNITS'), 'Cast Partial Denture')
        self.assertEqual(_design('HARD SPLINT(PER JAW) 2MM'), 'Hard Splint')

    def test_the_designs_named_on_a_page_are_each_there_once(self):
        names = ['3 D MODEL', '3D  MODEL', 'BASIC ZIRCONIA', 'BASIC ZIRCONIA SINGLE UNIT', '', None, 'METAL COPING']
        self.assertEqual(_designs(names, 12), ['3D Model', 'Basic Zirconia', 'Metal Coping'])
        many = ['DESIGN %02d' % n for n in range(40)]
        picked = _designs(many, 8)
        self.assertEqual(len(picked), 8)
        self.assertEqual(len(set(picked)), 8)
        self.assertEqual(picked[0], 'Design 00')
        self.assertGreater(picked[-1], 'Design 30', 'taken through the whole list, not its first letters')

    def test_a_counted_figure_is_never_rounded_up(self):
        self.assertEqual([_round_down(n) for n in (7, 99, 100, 119, 1238)], [7, 99, 100, 110, 1230])

    def test_a_page_is_looked_up_without_its_language(self):
        website = self.env['website']
        self.assertEqual(website.lab_seo('/')['title'], SEO['/'][0])
        self.assertEqual(website.lab_seo('/services/')['title'], SEO['/services'][0])
        code = next(iter(self.env['res.lang']._get_frontend().values())).url_code
        self.assertEqual(website.lab_seo('/%s/services' % code)['title'], SEO['/services'][0])
        self.assertEqual(website.lab_seo('/%s' % code)['title'], SEO['/'][0])
        self.assertIsNone(website.lab_seo('/services/no-such-thing'))
        self.assertIsNone(website.lab_seo('/my/cases'))
        self.assertEqual(website.lab_structured_data('/my/cases'), '')

    def test_a_service_with_no_category_still_shows(self):
        """A lab that has not typed its catalogue in yet must not lose the page."""
        slugs = [s['slug'] for s in self.env['website'].lab_services()]
        self.assertEqual(slugs, [s['slug'] for s in SERVICES])
        self.assertIsNone(self.env['website'].lab_service('nope'))

    def test_the_drawn_mouth_holds_each_tooth_once_and_level(self):
        teeth = {t['n']: t for t in CASE_TEETH}
        self.assertEqual(set(teeth), {'%d%d' % (q, p) for q in (1, 2, 3, 4) for p in range(1, 9)})
        self.assertEqual(len(CASE_TEETH), 32)
        for right, left in ((1, 2), (4, 3)):
            for place in range(1, 9):
                a, b = teeth['%d%d' % (right, place)], teeth['%d%d' % (left, place)]
                self.assertAlmostEqual(a['x'] + b['x'], 100, delta=.05, msg="the patient's right mirrors the left")
                self.assertLess(a['x'], b['x'], "the patient's right is drawn on the left")
                self.assertEqual(a['y'], b['y'])
        for tooth in CASE_TEETH:
            self.assertEqual(tooth['jaw'], 'upper' if tooth['n'][0] in '12' else 'lower')
            self.assertGreaterEqual(tooth['w'], 6, 'wide enough for a thumb: %s' % tooth['n'])

    def test_each_work_on_the_slip_says_what_to_send(self):
        for work in self.env['website'].lab_content()['case']['work']:
            self.assertTrue(work['send'], work['label'])
            self.assertEqual(bool(work['asks']), bool(work['options']), work['label'])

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


@tagged('post_install', '-at_install')
class TestDirectory(HttpCase):

    def test_the_contact_page_has_every_number_of_the_directory(self):
        book = self.env['website'].lab_directory()
        self.assertEqual((len(book['departments']), len(book['areas'])), (6, 14))
        html = self.url_open('/contactus').text
        for row in book['departments'] + book['areas']:
            self.assertIn('tel:' + row['tel'], html, row['name'])
            self.assertRegex(row['tel'], r'^\+918592949\d{3}$')
        for _shown, number in LAB['helpdesk']:
            self.assertIn('https://wa.me/' + number, html)
        for mail in LAB['emails']:
            self.assertIn('mailto:' + mail, html)
        for spot in book['areas'] + [book['lab']]:
            self.assertTrue(0 < spot['x'] < 100 and 0 < spot['y'] < 100)

    def test_the_numbers_can_be_kept_in_a_phone(self):
        answer = self.url_open('/arabian-dental-lab.vcf')
        self.assertEqual(answer.status_code, 200)
        self.assertIn('text/vcard', answer.headers['Content-Type'])
        self.assertEqual(answer.text.count('BEGIN:VCARD'), 21, 'the lab, 6 departments, 14 areas')
        self.assertEqual(answer.text.count('END:VCARD'), 21)

    def test_no_page_offers_the_doctor_login(self):
        """Taken off the site by the client (2026-12-31); the login itself still works."""
        _drop_doctor_login(self.env)
        for url in ('/', '/services', '/services/crown-and-bridge', '/contactus', '/faq', '/send-a-case', '/no-such-page'):
            html = self.url_open(url).text
            self.assertNotIn('/my/cases', html, url)
            self.assertNotIn('doctor login', html.lower(), url)
        self.assertEqual(self.url_open('/web/login').status_code, 200)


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

    def test_odoo_stock_descriptions_make_way_and_a_typed_one_stays(self):
        contact = self.env.ref('website.contactus')
        privacy = self.env.ref('website.privacy_policy')
        contact.website_meta_description = sorted(STOCK_DESCRIPTIONS)[0]
        privacy.website_meta_description = 'Written by the lab.'
        _tidy_stock_pages(self.env)
        self.assertFalse(contact.website_meta_description)
        self.assertEqual(privacy.website_meta_description, 'Written by the lab.')

    def test_the_search_box_is_switched_off_once_and_can_be_switched_back(self):
        box = self.env.ref('website.header_search_box')
        box.active = True
        _tidy_stock_pages(self.env)
        self.assertFalse(box.active, 'it cannot find this site\'s pages')

    def test_a_placeholder_company_is_named_after_the_lab(self):
        company = self.env.company
        company.name = 'My Company'
        post_init_hook(self.env)
        self.assertEqual(company.name, LAB['name'])
