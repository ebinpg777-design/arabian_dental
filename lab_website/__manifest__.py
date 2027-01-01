# -*- coding: utf-8 -*-
{
    'name': 'Arabian Dental Lab Website',
    'version': '20.0.4.6.0',
    'summary': "The lab's public site — services, technology, academy, gallery, contact directory",
    'description': """
Arabian Dental Lab Website
==========================
The public site, built on Odoo's website builder so every page stays editable in the
front-end editor.

* **Home** — the lab's own photographs throughout: a story player in the hero (played
  the way a story plays on Instagram), the six services as opening photo panels, a wall
  of work that opens into a full-size viewer, the five case stages as a
  journey a case travels, "from scan to seat" steps, Clario Aligners, the lab's reels
  from Instagram (loaded only when scrolled to), why clinics stay, the academy and a map. No photograph shows twice on a page.
* **Services** — an overview and a page per line: crown & bridge, implant prosthetics,
  veneers & aesthetics, removable prosthetics, digital dentistry, orthodontic &
  speciality — each with what the lab offers, what to send, and live examples from
  the catalogue.
* **Case slip** (home and "Send a case") - the work, the teeth tapped on a drawn mouth,
  shade and delivery become a clear prescription that opens in the visitor's own
  WhatsApp. The page sends nothing and keeps nothing.
* **Technology**, **Gallery** (every photograph once, filtered by kind, with the
  viewer, and the lab's reels), **Academy** (a programme picker that fills in the
  enquiry form, how a batch runs, the Crown Conference Hall, the academy's Instagram), **About**, **Send a case** (three ways, a
  checklist, a call-back form), **Careers**, **FAQ**, and the contact page with a map.

The pages move, quietly: sections arrive as they are scrolled to, the hero's figures
count up, a line along the header says how far down the page is, and on a phone a bar
along the bottom keeps call, WhatsApp and "send a case" one tap away. A visitor who
has asked their device for less motion gets the same pages standing still, and so
does one whose browser runs no script.

Enquiry forms use Odoo's own website form mechanics and land in the lab's inbox; no
extra app is needed. The lab's facts live in one place (`models/website.py`), and the
service counts are read from the product catalogue at request time.

Found and shared: every page has its own title, description and share picture (`SEO`
in `models/website.py`; anything typed in the editor's "Optimize SEO" box still wins),
search engines are told the lab is a local business with an address and hours, and the
sitemap lists the six service pages. The fonts are served from the module, so a page
asks no other site for them, and the theme under the pages carries the lab's red and
grey, so the login, the forms and "page not found" match the rest. A service's designs
are what the lab makes - products with a bill of materials - and never what it buys.

On install the hook names the website after the company, points "/" at the new
homepage, sets the lab's shield as the favicon, and fills in the lab's address, phone,
email and Instagram wherever those fields are still blank — never over something typed
in by hand.
    """,
    'author': 'Ebin P G',
    'maintainer': 'Ebin P G',
    'category': 'Website',
    'license': 'LGPL-3',
    'depends': ['website', 'product'],
    'data': [
        'views/layout.xml',
        'views/snippets.xml',
        'views/home.xml',
        'views/services.xml',
        'views/company.xml',
        'views/academy.xml',
        'views/contact.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web._assets_primary_variables': [
            'lab_website/static/src/scss/primary_variables.scss',
        ],
        'web.assets_frontend': [
            'lab_website/static/src/scss/site.scss',
            'lab_website/static/src/js/site.js',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
}
