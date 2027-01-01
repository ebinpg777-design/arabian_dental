# -*- coding: utf-8 -*-
"""Everything the public site says about the lab, in one place.

The facts (`LAB`), the services, the academy programmes, the FAQ and the gallery are
plain data here rather than typed into twelve templates, so a changed phone number or
a renamed service is one edit. Where a number can be measured from the database — how
many designs are in the catalogue, how many clinics are served — it is, so the site
cannot quietly drift from what the lab actually does.
"""
import bisect
import json
import math
import re

from markupsafe import Markup

from odoo import api, fields, models

IMG = '/lab_website/static/src/img/'

# Facts about the lab that are not in any record. Address, numbers and email addresses as
# printed on the lab's 2027 price list ("Connect with us"); plus code 44RC+H65 and hours
# from the lab's own listing.
LAB = {
    'name': 'Arabian Dental Lab',
    'short': 'ADL',
    'tagline': 'Your clear choice for a beautiful smile',
    'street': 'ADL Tower, Karikkad',
    'street2': 'Nilambur Road, Thrikkalangode P.O',
    'city': 'Manjeri',
    'district': 'Malappuram',
    'state': 'Kerala',
    'zip': '676123',
    'plus_code': '44RC+H65',
    # The office first: it is the one number the header, the footer and the phone bar ring.
    'phones': [('0483 2767 330', '+914832767330'), ('+91 8592 949 453', '+918592949453')],
    # The help desk, on WhatsApp: the first is the one every WhatsApp button opens.
    'helpdesk': [('+91 8592 949 411', '918592949411'), ('+91 8592 949 414', '918592949414')],
    'whatsapp': '918592949411',
    # Where the site's forms are sent; `emails` is what a visitor is shown.
    'email': 'arabiandentallab@gmail.com',
    'emails': ['info@arabiandentallab.com', 'arabiandentallab@gmail.com'],
    'hours': 'Monday – Saturday, 9:00 AM – 6:00 PM',
    'hours_short': 'Mon – Sat, 9 AM – 6 PM',
    'closed': 'Sunday closed',
    'website': 'https://arabiandentallab.com',
    'instagram': 'https://www.instagram.com/arabiandentallab_uae_kerala',
    'instagram_handle': '@arabiandentallab_uae_kerala',
    'academy_instagram': 'https://www.instagram.com/adl_dental_academy',
    'academy_instagram_handle': '@adl_dental_academy',
    # On the lab's own sign at the front desk and on the Clario poster: "Since 2000".
    'since': 2000,
    'maps': 'https://www.google.com/maps/search/?api=1&query=Arabian+Dental+Lab+Manjeri',
    'maps_embed': 'https://www.google.com/maps?q=Arabian+Dental+Lab+Manjeri+Kerala&output=embed',
    'google_rating': '4.6',
    'google_reviews': 17,
    'academy': 'ADL Dental Academy',
    'hall': 'Crown Conference Hall',
}

# "Departments & locations", from the same page of the price list. Every number here is
# +91 8592 949 and the three digits given. (key, name, what it is for, digits)
DEPARTMENTS = [
    ('care', 'Customer Care', 'Cases, dates and questions', '433'),
    ('accounts', 'Accounts', 'Bills, payments and statements', '430'),
    ('logistics', 'Logistics', 'Collection and delivery', '479'),
    ('administration', 'Manager · Administration', '', '411'),
    ('marketing', 'Manager · Marketing', '', '414'),
    ('operations', 'Manager · Operations', '', '400'),
]
# The areas the lab's people cover, with where each town is (degrees north and east) so
# the finder can set them out as they lie. Grouped the way the list groups them.
AREAS = [
    ('malappuram', 'Malappuram', 'Malappuram', '415', 11.073, 76.074),
    ('areekkodu', 'Areekkodu', 'Malappuram', '413', 11.236, 76.050),
    ('nilambur', 'Nilambur', 'Malappuram', '416', 11.277, 76.226),
    ('kondotty', 'Kondotty', 'Malappuram', '412', 11.146, 75.961),
    ('pandikkadu', 'Pandikkadu', 'Malappuram', '401', 11.097, 76.232),
    ('perinthalmanna', 'Perinthalmanna', 'Malappuram', '418', 10.976, 76.225),
    ('ootty', 'Ootty', 'Nilgiris', '488', 11.410, 76.695),
    ('kothagiri', 'Kothagiri', 'Nilgiris', '489', 11.421, 76.862),
    ('gudallur', 'Gudallur', 'Nilgiris', '417', 11.503, 76.492),
    ('wayanad', 'Wayanad', 'Wayanad', '406', 11.610, 76.083),
    ('bathery', 'Bathery', 'Wayanad', '406', 11.663, 76.257),
    ('manathavady', 'Manathavady', 'Wayanad', '403', 11.802, 76.003),
    ('mannarkkad', 'Mannarkkad', 'Palakkad & Calicut', '419', 10.993, 76.461),
    ('calicut', 'Calicut', 'Palakkad & Calicut', '439', 11.250, 75.780),
]
LAB_AT = (11.141, 76.121)
# Which side of its pin a town's name stands, where the right would run into another.
NAME_SIDE = {
    'areekkodu': 'top', 'kondotty': 'left', 'malappuram': 'left', 'perinthalmanna': 'left',
    'ootty': 'left', 'kothagiri': 'top',
}

WORK_IMG = IMG + 'work/'

# The lab's own photographs (December 2026, from the lab), one entry per piece of work:
# no two shots of the same piece. `cat` is the filter chip it sits under. The captions
# say what can be seen - the photographs do not say which material was used, so the
# captions do not either.
CATEGORIES = [
    ('bridges', 'Bridges'),
    ('crowns', 'Crowns'),
    ('implants', 'Implant work'),
    ('partials', 'Partials'),
    ('bench', 'Digital & bench'),
]
WORK = [
    ('bridge-heliconia', 'Bridge with gum-shade ceramic', 'bridges'),
    ('anterior-crown-flower', 'Single anterior crown', 'crowns'),
    ('cast-partial-leaves', 'Cast partial framework', 'partials'),
    ('implant-crowns-screw', 'Screw-retained implant crowns', 'implants'),
    ('full-arch-flower', 'Full-arch bridge', 'bridges'),
    ('full-arch-on-model', 'Full arch, checked on the model', 'bench'),
    ('molar-crown', 'Molar crown', 'crowns'),
    ('cast-partial-on-model', 'Cast partial on the working model', 'partials'),
    ('bridge-violet', 'Ceramic bridge', 'bridges'),
    ('crown-printed-model', 'Crown on a 3D-printed model', 'bench'),
    ('implant-crown-tweezers', 'Screw-retained implant crown', 'implants'),
    ('anterior-crown-model', 'Anterior crown on the model', 'crowns'),
    ('bridge-ivy', 'Bridge with gum-shade ceramic', 'bridges'),
    ('crowns-printed-model', 'Crowns on the printed model', 'bench'),
    ('anterior-bridge-leaf', 'Anterior bridge', 'bridges'),
    ('bridge-polishing', 'Final polish at the bench', 'bench'),
    ('full-arch-heliconia', 'Full-arch bridge', 'bridges'),
    ('anterior-layering', 'Anterior crown, layered by hand', 'crowns'),
    ('bridge-violet-2', 'Bridge with gum-shade ceramic', 'bridges'),
    ('bridge-on-model', 'Bridge seated on the model', 'bench'),
    ('packed-for-dispatch', 'Packed for dispatch', 'bench'),
    ('anterior-bridge-fern', 'Anterior bridge', 'bridges'),
    ('checked-against-photo', "Checked against the clinic's photograph", 'bench'),
    ('pmma-disc', 'Milled from a PMMA disc', 'bench'),
    ('long-span-bridge', 'Long-span bridge', 'bridges'),
    ('smile-forever-mug', 'Fresh off the bench', 'bridges'),
    ('front-desk-bridge', 'At the front desk, Manjeri', 'bridges'),
    ('bridge-dark-leaves', 'Ceramic bridge', 'bridges'),
]
# The ones shot wide rather than tall, so the wall can give them a wider tile.
WIDE = {'full-arch-on-model', 'crown-printed-model', 'crowns-printed-model', 'anterior-layering', 'bridge-on-model'}

# The homepage story player: tall photographs, shown the way a story plays on the
# lab's Instagram. The front desk with the lab's sign opens it.
STORY = ['front-desk-bridge', 'bridge-heliconia', 'anterior-crown-flower', 'cast-partial-leaves',
         'full-arch-flower', 'implant-crowns-screw']

# The homepage shows each photograph once: the story, the service panels, the
# scan-to-seat steps, "why clinics stay" and the academy band each have their own, and
# the short wall below "Work that leaves here" is the rest. The gallery has them all.
HOME_MORE = ['molar-crown', 'anterior-bridge-leaf', 'full-arch-heliconia', 'bridge-violet-2',
             'anterior-bridge-fern', 'smile-forever-mug', 'bridge-dark-leaves', 'packed-for-dispatch']

# Reels on the lab's Instagram (public posts, newest first), with the date each went up.
# Each shows its own cover (img/reels/<code>.jpg, taken from the post's public embed);
# Instagram's player goes in only when the visitor taps play, and the card always links
# to the post - some browsers' privacy settings refuse Instagram inside another site.
# The academy account's posts have embedding switched off, so the academy page links to
# the account instead.
REELS = [
    ('reel', 'Dg-dpWRSIzV', '15 Dec 2026'), ('reel', 'Dg1vyXEyVMC', '11 Dec 2026'),
    ('reel', 'DgvEAzWyMdE', '9 Dec 2026'), ('reel', 'Dgra__axUCc', '7 Dec 2026'),
    ('reel', 'DgpVyw1S0Vs', '7 Dec 2026'), ('reel', 'DglFC1EyMVz', '5 Dec 2026'),
    ('reel', 'DghVxpCxFTW', '4 Dec 2026'), ('reel', 'DgbUkgNyU-3', '1 Dec 2026'),
]
REEL_IMG = IMG + 'reels/'

# Clario Aligners - the lab's own clear-aligner line; artwork from the lab's door poster.
CLARIO = {
    'name': 'Clario Aligners',
    'tagline': ('Aligned', 'Clear', 'Confident'),
    # cut out of the poster, so they sit straight on the band's own colour
    'logo': WORK_IMG + 'clario-logo.webp',
    'img': WORK_IMG + 'clario-model.webp',
}

# "From scan to seat": the technology steps, each over one photograph of that step.
TECH_IMG = {
    'Scan intake': 'checked-against-photo', 'CAD design': 'crowns-printed-model', 'Milling': 'pmma-disc',
    '3D printing': 'crown-printed-model', 'Ceramic layering': 'anterior-layering', 'Quality gate': 'bridge-on-model',
}

# The services, in the order they are presented. `match` are the words that identify
# their product categories in the catalogue (case-insensitive "contains"), so the site
# can count and list the lab's real designs without anyone typing them twice. `names`
# are words in a design's own name, for a line the catalogue keeps no category for.
# `photos` are the photographs shown on the service's own page: never the one a service
# opens with, because the row of other services under them shows those.
SERVICES = [
    {
        'slug': 'crown-and-bridge',
        'title': 'Crown & Bridge',
        'kicker': 'Fixed prosthetics',
        'icon': 'fa-diamond',
        'img': WORK_IMG + 'bridge-violet.jpg',
        'summary': 'Monolithic and layered zirconia, lithium disilicate, PFM and full-metal '
                   'crowns and bridges, from a single unit to a full arch.',
        'body': [
            'Every crown starts on a poured or printed model, is designed against the '
            'opposing arch and the contacts you asked for, and is checked for margin, '
            'contact and occlusion on that model before it is glazed.',
            'Choose the material for the case: monolithic zirconia where strength matters, '
            'layered zirconia or lithium disilicate where it has to vanish in the smile, '
            'PFM or full metal where the budget or the bite calls for it.',
        ],
        'materials': ['Monolithic zirconia', 'Layered zirconia', 'Lithium disilicate (e.max)',
                      'Porcelain fused to metal', 'Full metal', 'PMMA temporaries'],
        'send': ['Impression or intra-oral scan', 'Opposing arch and bite',
                 'Shade (photo in daylight helps)', 'Prescription with the material'],
        'match': ['CROWN', 'BRIDGE', 'ZIRCONIA', 'PFM', 'METAL', 'EMAX', 'E.MAX', 'CERAMIC'],
        'photos': ['molar-crown', 'long-span-bridge', 'bridge-heliconia'],
    },
    {
        'slug': 'implant-prosthetics',
        'title': 'Implant Prosthetics',
        'kicker': 'Every major system',
        'icon': 'fa-anchor',
        'img': WORK_IMG + 'implant-crown-tweezers.jpg',
        'summary': 'Screw-retained and cemented crowns, custom abutments, bars and '
                   'full-arch hybrid prostheses, with passive fit verified on the model.',
        'body': [
            'Send the implant system and the transfer, and the lab builds on the matching '
            'analogue: single crowns on stock or custom abutments, screw-retained bridges, '
            'bars and hybrids for the full arch.',
            'A restoration that rocks on the model never leaves the bench — passive fit is '
            'checked on the verified cast before the case is packed.',
        ],
        'materials': ['Screw-retained crowns', 'Custom titanium & zirconia abutments',
                      'Cement-retained crowns', 'Implant bars', 'Full-arch hybrids',
                      'Surgical guides (digital cases)'],
        'send': ['Implant system and platform', 'Open or closed-tray impression, or scan body',
                 'Bite registration', 'Screw-retained or cemented'],
        'match': ['IMPLANT', 'ABUTMENT', 'HYBRID', 'BAR'],
        'photos': ['implant-crowns-screw', 'checked-against-photo', 'packed-for-dispatch'],
    },
    {
        'slug': 'veneers-and-aesthetics',
        'title': 'Veneers & Aesthetics',
        'kicker': 'Smile design',
        'icon': 'fa-star-o',
        'img': WORK_IMG + 'anterior-crown-model.jpg',
        'summary': 'Hand-layered ceramic veneers and anterior crowns, built to a wax-up '
                   'or a digital design and matched to the shade in daylight.',
        'body': [
            'Anterior work is judged at conversation distance. The ceramist layers dentine, '
            'enamel and effects to the photographs you send, so translucency and surface '
            'texture read as tooth, not as porcelain.',
            'Start from a diagnostic wax-up or a digital smile design and the patient sees '
            'the result in a mock-up before a tooth is prepared.',
        ],
        'materials': ['Feldspathic veneers', 'Lithium disilicate veneers', 'Layered anterior crowns',
                      'Diagnostic wax-ups', 'Mock-ups & temporaries'],
        'send': ['Impression or scan', 'Shade tab photos in daylight', 'Face and smile photographs',
                 'The look the patient wants'],
        'match': ['VENEER', 'LAMINATE', 'AESTHETIC', 'ESTHETIC'],
        'names': ['VENEER', 'LAMINATE', 'TABLE TOP'],
        'photos': ['anterior-crown-flower', 'anterior-layering', 'anterior-bridge-leaf'],
    },
    {
        'slug': 'removable-prosthetics',
        'title': 'Removable Prosthetics',
        'kicker': 'Dentures & partials',
        'icon': 'fa-smile-o',
        'img': WORK_IMG + 'cast-partial-on-model.jpg',
        'summary': 'Complete dentures, cast partial frameworks, flexible dentures and '
                   'over-dentures, finished so the patient will actually wear them.',
        'body': [
            'A denture is worn all day, so fit and finish matter more than on anything '
            'else the lab makes: borders polished, the fitting surface clean, the occlusion '
            'balanced on the articulator.',
            'Cast partials are surveyed and designed for the case, flexible dentures for '
            'the patient who cannot tolerate a clasp, and over-dentures on the attachment '
            'system the implant was placed with.',
        ],
        'materials': ['Complete dentures', 'Cast partial dentures (Co-Cr)', 'Flexible dentures',
                      'Acrylic partials', 'Implant over-dentures', 'Relines & repairs'],
        'send': ['Primary or final impression', 'Bite blocks / jaw relation', 'Shade and mould',
                 'Design for partials'],
        'match': ['DENTURE', 'REMOVABLE', 'PARTIAL', 'FLEXIBLE', 'ACRYLIC', 'RELINE', 'REPAIR'],
        'photos': ['cast-partial-leaves', 'bridge-polishing', 'packed-for-dispatch'],
    },
    {
        'slug': 'digital-dentistry',
        'title': 'Digital Dentistry',
        'kicker': 'Scan · Design · Mill · Print',
        'icon': 'fa-desktop',
        'img': WORK_IMG + 'full-arch-on-model.jpg',
        'summary': 'Intra-oral scans accepted from every major scanner, designed in CAD, '
                   'milled or printed in house — and still finished by hand.',
        'body': [
            'Send a scan instead of an impression and the case is on the design screen the '
            'same day. Frameworks are milled, models and guides are printed, and the '
            'ceramist still does the layering and the glaze.',
            'Digital does not mean automatic: every design is reviewed against the '
            'prescription before it goes to the mill, and every milled unit is checked on '
            'a printed model.',
        ],
        'materials': ['Intra-oral scan intake', 'CAD design', 'Milled zirconia & PMMA',
                      '3D-printed models', 'Surgical guides', 'Digital smile design'],
        'send': ['Scan export (STL / PLY) from any scanner', 'Bite scan', 'Shade and photographs',
                 'Prescription'],
        'match': ['DIGITAL', 'CAD', 'CAM', 'MILL', 'PRINT', 'SCAN'],
        'names': ['MODEL', 'PRINTED', 'MILLED', 'DMLS', 'SURGICAL GUIDE'],
        'photos': ['crown-printed-model', 'crowns-printed-model', 'pmma-disc'],
    },
    {
        'slug': 'orthodontic-appliances',
        'title': 'Orthodontic & Speciality',
        'kicker': 'Appliances & guards',
        'icon': 'fa-magic',
        'img': IMG + 'lab/braces-smile.jpg',
        'summary': 'Retainers, aligners, splints, night guards, space maintainers and the '
                   'one-off speciality work a general catalogue never lists.',
        'body': [
            'The appliances a general practice sends alongside its restorative work: '
            'Hawley and clear retainers, occlusal splints and night guards, space '
            'maintainers, bleaching trays.',
            'For anything unusual, send the case with a note and the lab will propose a '
            'design and tell you what it costs before starting.',
        ],
        'materials': ['Hawley & clear retainers', 'Aligners', 'Occlusal splints & night guards',
                      'Space maintainers', 'Bleaching trays', 'Sports guards'],
        'send': ['Impression or scan', 'Bite', 'Type of appliance', 'Any special instruction'],
        'match': ['ORTHO', 'ALIGNER', 'RETAINER', 'APPLIANCE', 'SPLINT', 'GUARD', 'TRAY'],
    },
]

# The makers named in the lab's own 2027 price list: (file in img/brands, name).
BRANDS = [
    ('arum', 'Arum'), ('ivoclar', 'Ivoclar Vivadent'), ('upcera', 'Upcera'), ('vita', 'VITA'),
    ('dekema', 'Dekema'), ('ivobase', 'IvoBase'), ('runyes', 'Runyes'), ('jiny', 'Jiny'),
    ('profeta', 'Profeta'),
]

# What the lab's digital and manual workflow looks like, for the Technology page.
TECHNOLOGY = [
    ('fa-camera', 'Scan intake', 'Intra-oral scans from any scanner land on the design screen the same day; impressions are poured or scanned on arrival.'),
    ('fa-desktop', 'CAD design', 'Every unit is designed against the opposing arch and reviewed against the prescription before anything is cut.'),
    ('fa-cogs', 'Milling', 'Zirconia, PMMA and metal frameworks milled in house, sintered and checked on the model.'),
    ('fa-cube', '3D printing', 'Printed models, surgical guides and try-ins — the digital case still gets a physical check.'),
    ('fa-paint-brush', 'Ceramic layering', 'The part no machine does: dentine, enamel and effects layered by hand to the shade photographs.'),
    ('fa-check-circle', 'Quality gate', 'Margin, contact, occlusion and shade signed off on the model before the case is packed.'),
]

# The case slip: what a clinic can ask for, in the order the chips stand. `service` is
# the service line whose "what to send" list goes with it, `options` the choices that
# belong to the work, `whole` is for work made for an arch and not for single teeth, and
# `shade` is off where the work carries no tooth shade.
CASE_WORK = [
    {'key': 'crown', 'label': 'Crown', 'service': 'crown-and-bridge', 'asks': 'Material',
     'options': ['Monolithic zirconia', 'Layered zirconia', 'Lithium disilicate (e.max)',
                 'Porcelain fused to metal', 'Full metal', 'PMMA temporary']},
    {'key': 'bridge', 'label': 'Bridge', 'service': 'crown-and-bridge', 'asks': 'Material',
     'options': ['Monolithic zirconia', 'Layered zirconia', 'Lithium disilicate (e.max)',
                 'Porcelain fused to metal', 'Full metal', 'PMMA temporary']},
    {'key': 'implant', 'label': 'Implant work', 'service': 'implant-prosthetics', 'asks': 'Held by',
     'options': ['Screw-retained', 'Cement-retained']},
    {'key': 'veneer', 'label': 'Veneer', 'service': 'veneers-and-aesthetics', 'asks': 'Material',
     'options': ['Lithium disilicate', 'Feldspathic']},
    {'key': 'partial', 'label': 'Cast partial', 'service': 'removable-prosthetics'},
    {'key': 'flexible', 'label': 'Flexible denture', 'service': 'removable-prosthetics'},
    {'key': 'denture', 'label': 'Complete denture', 'service': 'removable-prosthetics', 'whole': True},
    {'key': 'guard', 'label': 'Splint or night guard', 'service': 'orthodontic-appliances',
     'whole': True, 'shade': False},
    {'key': 'retainer', 'label': 'Retainer', 'service': 'orthodontic-appliances', 'asks': 'Kind',
     'options': ['Hawley', 'Clear'], 'whole': True, 'shade': False},
    {'key': 'aligner', 'label': 'Clario aligners', 'service': 'orthodontic-appliances',
     'whole': True, 'shade': False},
    {'key': 'other', 'label': 'Something else', 'service': 'orthodontic-appliances'},
]
# The VITA classical guide, as its tabs are ordered.
CASE_SHADES = ['A1', 'A2', 'A3', 'A3.5', 'A4', 'B1', 'B2', 'B3', 'B4', 'C1', 'C2', 'C3', 'C4', 'D2', 'D3', 'D4',
               'Photo to follow']
CASE_WAYS = ['Digital scan', 'Please collect it', 'Courier']


def _arches():
    """Where each tooth stands on the slip's drawing, in percent of the drawing.

    Each jaw is half an ellipse, and the teeth share its length out by how wide they
    are - evened out a good deal, or a lower incisor would be too small for a thumb. The
    drawing is seen the way a chart is: the patient's right is on the left."""
    wide, high = 360.0, 480.0
    half, deep, size = 156.0, 198.0, 40.0
    widths = {'upper': (8.5, 6.5, 7.5, 7, 7, 10, 10, 9), 'lower': (5.3, 5.9, 6.9, 7, 7.1, 11, 10.5, 10)}
    # the curve, measured in small steps from the midline to the last molar
    steps = [i * (math.pi / 2) / 900 for i in range(901)]
    points = [(half * math.sin(t), deep * math.cos(t)) for t in steps]
    length = [0.0]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length.append(length[-1] + math.hypot(x1 - x0, y1 - y0))
    out = []
    for jaw, (right, left) in (('upper', (1, 2)), ('lower', (4, 3))):
        mean = sum(widths[jaw]) / 8
        share = [(w + 2 * mean) / 3 for w in widths[jaw]]
        scale, done = length[-1] / sum(share), 0.0
        for place, w in enumerate(share, 1):
            at = bisect.bisect_left(length, (done + w / 2) * scale)
            done += w
            t, (x, y) = steps[at], points[at]
            # the way the tooth faces: square to the curve
            turn = math.degrees(math.atan2(math.sin(t) / half, math.cos(t) / deep))
            kind = 'front' if place <= 3 else 'side' if place <= 5 else 'back'
            for quarter, side in ((right, -1), (left, 1)):
                up = jaw == 'upper'
                out.append({
                    'n': '%d%d' % (quarter, place), 'jaw': jaw, 'kind': kind,
                    'x': round((wide / 2 + side * x) / wide * 100, 2),
                    'y': round((high / 2 - 18 - y if up else high / 2 + 18 + y) / high * 100, 2),
                    'w': round((w * scale - 3) / wide * 100, 2),
                    'ratio': round((w * scale - 3) / size, 3),
                    'turn': round(side * turn if up else 180 - side * turn, 1),
                })
    # read across, as a chart is: 18 to 28, then 48 to 38
    across = [str(n) for n in [*range(18, 10, -1), *range(21, 29), *range(48, 40, -1), *range(31, 39)]]
    return sorted(out, key=lambda tooth: across.index(tooth['n']))


CASE_TEETH = _arches()

# The five stages the doctor sees in the portal, so the promise made here and the status
# shown later are the same thing.
PROCESS = [
    ('Registered', 'Impression or scan and the prescription reach us; the case is logged with a promised date.'),
    ('In the lab', 'Model, design, framework, ceramic, finishing — each bench records its step against your case.'),
    ('Ready', 'Checked against the prescription and the shade, photographed on request, packed.'),
    ('On its way', 'With our executive on the route to your clinic, or by courier with a tracking number.'),
    ('Delivered', 'In your hands, ready for the appointment. Anything to adjust, tell us the same day.'),
]

# Why a clinic sends here rather than anywhere else.
REASONS = [
    ('fa-diamond', 'Fit, first time', 'Margins, contacts and occlusion checked on the model before anything leaves the bench, so the chair-side adjustment is a minute, not a remake.'),
    ('fa-clock-o', 'A date you can plan around', 'Every case gets a promised date at registration, and you can see where it is instead of ringing to ask. Emergencies have their own lane.'),
    ('fa-motorcycle', 'We come to you', 'Our own field executives ride fixed routes — impressions collected from your clinic, finished work brought back to it.'),
    ('fa-comments-o', 'One message away', 'Case updates, questions about a shade or a design, and delivery notices on WhatsApp — from the lab, not a call centre.'),
    ('fa-graduation-cap', 'A lab that teaches', 'ADL Dental Academy trains technicians on the same benches; the Crown Conference Hall hosts the clinicians who send us work.'),
    ('fa-shield', 'Stands behind the work', 'A remake or an adjustment is handled as a priority, with the original case record in front of the technician.'),
]

# Academy programmes and who they are for.
COURSES = [
    ('fa-diamond', 'Crown & bridge fundamentals', 'Die work, wax-up, framework and the checks that make a crown seat first time.', 'Technicians · Hands-on'),
    ('fa-paint-brush', 'Ceramic layering & shade', 'Building natural translucency and matching the shade the clinic sent, under daylight.', 'Ceramists · Hands-on'),
    ('fa-desktop', 'Digital workflow', 'From intra-oral scan to CAD design, milling and printing — and where the hand still matters.', 'Technicians & clinicians'),
    ('fa-smile-o', 'Removable prosthetics', 'Complete and partial dentures, cast partial frameworks and flexible dentures.', 'Technicians · Hands-on'),
    ('fa-anchor', 'Implant prosthetics', 'Impression techniques, verification jigs, abutment selection and passive fit.', 'Clinicians · Lecture + bench'),
    ('fa-user-md', 'What the lab needs from you', 'Impressions, scans, shade photographs and prescriptions that get the case right the first time.', 'Clinicians · Study club'),
]

AUDIENCE = [
    ('fa-user', 'Fresh graduates', 'BDS and dental technology students who want bench skills a college cannot give.'),
    ('fa-wrench', 'Working technicians', 'Short courses on one material or one workflow, without leaving the trade for weeks.'),
    ('fa-user-md', 'Clinicians', 'See what the lab needs from an impression, a scan and a prescription — and why.'),
]

# Questions doctors actually ask when they first send a case.
FAQ = [
    ('How do I send my first case?',
     'Ring or WhatsApp the lab and we will put your clinic on a collection route. Our executive collects the impression, prescription and shade from your clinic; further afield, send it by courier to the address on the contact page.'),
    ('Do you accept intra-oral scans?',
     'Yes — export the scan (STL or PLY) from any scanner and send it with the bite scan and the prescription. Digital cases skip the impression and go straight to the design screen.'),
    ('How do I get the shade right?',
     'Send a photograph of the shade tab held next to the tooth, in daylight, with the tab number visible. For anterior work a face photograph helps the ceramist read the patient.'),
    ('How long does a case take?',
     'It depends on the work — a monolithic crown and a layered full-arch are not the same job. Every case gets a promised date when it is registered. Emergency cases have their own lane; ask when you send it.'),
    ('What if a crown needs adjusting or remaking?',
     'Tell us the same day. Adjustments and remakes are handled as a priority with the original case record in front of the technician, and we will tell you what, if anything, it costs before we start.'),
    ('How do I track my cases?',
     'Ring Customer Care or message the help desk on WhatsApp with the patient\'s name or the case number, and we will tell you where the case stands. The numbers are on the Contact page.'),
    ('Which materials do you work in?',
     'Monolithic and layered zirconia, lithium disilicate, PFM, full metal, PMMA, acrylic and flexible denture resins, cobalt-chrome frameworks, and the implant components for every major system. See each service page for the list.'),
    ('How do I join a course at the academy?',
     'Send an enquiry from the Academy page with the programme you are interested in. Batches are small and taught at the bench; we will reply with the next dates and the fee.'),
]

# Roles the lab hires for. Listed as what the lab looks for, not as open vacancies.
ROLES = [
    ('fa-paint-brush', 'Ceramist', 'Layering and staining anterior and posterior work to shade photographs.'),
    ('fa-desktop', 'CAD / CAM designer', 'Designing crowns, bridges and implant work in exocad or 3Shape; running the mill.'),
    ('fa-cube', 'Model & plaster technician', 'Pouring, trimming, die work and articulation — where every case begins.'),
    ('fa-smile-o', 'Denture technician', 'Complete and partial dentures, cast partials, flexible dentures.'),
    ('fa-motorcycle', 'Field executive', 'Riding a route, collecting and delivering cases, being the lab\'s face at the clinic.'),
    ('fa-phone', 'Front office', 'Registering cases, answering doctors on WhatsApp and the phone, keeping the promised dates honest.'),
]

# Real quotes go here when the lab supplies them; until then the site shows the Google
# rating and nothing invented.
TESTIMONIALS = []


# What a search result and a shared link say about each page: the title, the line
# under it, and the picture a chat app shows beside the link (img/share/<name>.jpg,
# 1200 x 630). Kept here rather than in the templates because Odoo 20 no longer reads a
# description handed to the layout - it asks the page's record - so the lines that
# used to be written on each template never reached a search engine. Anything typed
# into the website editor's "Optimize SEO" box for a page still wins over these.
SHARE_IMG = IMG + 'share/'
SEO = {
    '/': ('Arabian Dental Lab | Dental laboratory in Manjeri, Kerala',
          'Dental laboratory in Manjeri, Kerala, since 2000. Crowns, bridges, implant work, dentures '
          'and Clario aligners, collected from and delivered to your clinic.',
          'home'),
    '/services': ('Dental lab services | Arabian Dental Lab, Manjeri',
                  'Crown and bridge, implant prosthetics, veneers, dentures, digital dentistry and '
                  'orthodontic appliances from Arabian Dental Lab, Manjeri.',
                  'services'),
    '/technology': ('Lab technology: scan, CAD, mill, print | Arabian Dental Lab',
                    'Intra-oral scan intake, CAD design, milling, 3D printing and hand-layered ceramics: '
                    'how Arabian Dental Lab makes a case.',
                    'technology'),
    '/gallery': ('Gallery: crowns, bridges, implant work | Arabian Dental Lab',
                 'Crowns, bridges, partials and implant work photographed at the bench at Arabian '
                 'Dental Lab, Manjeri, before they ship.',
                 'gallery'),
    '/academy': ('ADL Dental Academy | Dental technology training, Manjeri',
                 'ADL Dental Academy: hands-on dental technology training in a working laboratory in '
                 'Manjeri, and the Crown Conference Hall for clinicians.',
                 'academy'),
    '/about-us': ('About Arabian Dental Lab | Manjeri, Kerala, since 2000',
                  'Arabian Dental Lab is a full-service dental laboratory in Manjeri, Kerala, home of the '
                  'ADL Dental Academy and the Crown Conference Hall.',
                  'home'),
    '/send-a-case': ('Send a case | Arabian Dental Lab, Manjeri',
                     'Three ways to send a case to Arabian Dental Lab: our own collection routes, '
                     'courier, or a digital scan.',
                     'send-a-case'),
    '/careers': ('Careers | Arabian Dental Lab, Manjeri',
                 'Ceramists, CAD designers, denture and model technicians, field executives: the roles '
                 'Arabian Dental Lab hires for in Manjeri.',
                 'home'),
    '/faq': ('Questions clinics ask | Arabian Dental Lab, Manjeri',
             'How to send a case, scans, shade, turnaround, remakes and tracking: questions clinics '
             'ask Arabian Dental Lab.',
             'home'),
    '/contactus': ('Contact | Arabian Dental Lab, Manjeri, Kerala',
                   'Call, WhatsApp or write to Arabian Dental Lab in Manjeri, Kerala. Open Monday to '
                   'Saturday, 9 AM to 6 PM.',
                   'home'),
    '/privacy': ('Privacy | Arabian Dental Lab',
                 'What the Arabian Dental Lab website collects when you send an enquiry or log in, '
                 'and what it is used for.',
                 'home'),
}
# The lines Odoo ships on its own home, contact and privacy pages. A page still carrying one
# has never had a description written for it, so it gets the lab's.
STOCK_DESCRIPTIONS = {
    'This is the homepage of the website',
    'This is the contact us page of the website',
    'This is the privacy policy page of the website',
}


def _round_down(n):
    """A counted figure shown with a "+": 1,238 reads as 1,230+, not as a count that
    happens to be one short of the next - and never more than was counted."""
    return n - n % 10 if n >= 100 else n


# A price list is typed in capitals. On a page the names are put in reading case, and
# these stay as they are because they are initials. A short word with no vowel in it is
# kept too, so most new initials need no entry here.
INITIALS = {'ABP', 'ADL', 'AIBP', 'CAD', 'CAM', 'IPS', 'PEEK', 'PMMA', 'RME', 'RPE', 'TPA', 'TMJ'}
SMALL_WORDS = {'a', 'and', 'of', 'on', 'or', 'per', 'to', 'up', 'with', 'without'}
# A stock code typed in front of a name: "[AB1234]-C Basic zirconia".
NAME_CODE = re.compile(r'^\s*\[[^\]]*\]\S*\s*')
# Where a name stops being the design and starts being the size of the case.
NAME_SIZE = re.compile(
    r'\b(above \d|up to \d|single unit|additional|(two|three|four|five|six|seven|eight) (to \w+ )?units?'
    r'|per (jaw|unit)|full arch)\b.*$', re.I)


def _readable(name):
    """A catalogue name in reading case: "FULL  METAL (DMLS)" is "Full Metal (DMLS)"."""
    words = iter(re.findall(r'[A-Za-z]+|[^A-Za-z]+', NAME_CODE.sub('', ' '.join((name or '').split()))))
    out, first = [], True
    for word in words:
        if not word.isalpha():
            out.append(word)
            continue
        upper = word.upper()
        if upper in INITIALS or (len(word) <= 4 and not set(upper) & set('AEIOUY')):
            word = upper
        elif word.lower() in SMALL_WORDS and not first:
            word = word.lower()
        else:
            word = word.capitalize()
        out.append(word)
        first = False
    text = ''.join(out)
    # the makers' own spellings
    text = re.sub(r'\be[ .-]?max\b', 'e.max', text, flags=re.I)
    text = re.sub(r'\b(co|ni)[ -]?cr\b', lambda m: m.group(1).capitalize() + '-Cr', text, flags=re.I)
    text = re.sub(r'\(\s+', '(', re.sub(r'\s+\)', ')', text))
    text = re.sub(r'(\w)\(', r'\1 (', text)
    return ' '.join(text.split())


def _design(name):
    """The design a catalogue line is for, without the size of the case: three lines
    for one, six and more than six units of a material are one design."""
    return NAME_SIZE.sub('', _readable(name)).strip(' -/,(&')


def _designs(names, limit):
    """`limit` designs out of a line's catalogue names, each once, taken evenly through
    the list so the page shows the range and not only the first letter."""
    seen = {}
    for name in names:
        design = _design(name)
        key = re.sub(r'[^a-z0-9]', '', design.lower())
        # two spellings of one name ("3 D Model", "3D Model"): the shorter one
        if key and (key not in seen or len(design) < len(seen[key])):
            seen[key] = design
    designs = sorted(seen.values(), key=str.lower)
    if len(designs) <= limit:
        return designs
    return [designs[i * len(designs) // limit] for i in range(limit)]


class Website(models.Model):
    _inherit = 'website'

    @api.model
    def lab_info(self):
        return dict(LAB)

    @api.model
    def lab_directory(self):
        """Who to ring: the departments, and the lab's people by area.

        Each area carries where it sits on the finder's picture (per cent from the left
        and from the top), worked out from the town's own place on the map, so the
        picture is to scale and a town added to AREAS places itself.
        """
        def number(digits):
            return {'phone': '+91 8592 949 %s' % digits, 'tel': '+918592949%s' % digits}

        places = [(lat, lon) for *_rest, lat, lon in AREAS] + [LAB_AT]
        top, bottom = max(p[0] for p in places), min(p[0] for p in places)
        left, right = min(p[1] for p in places), max(p[1] for p in places)

        def spot(lat, lon):
            return {'x': round(9 + 80 * (lon - left) / (right - left), 1),
                    'y': round(9 + 80 * (top - lat) / (top - bottom), 1)}

        areas = [{'key': key, 'name': name, 'group': group, 'side': NAME_SIDE.get(key, 'right'),
                  **number(digits), **spot(lat, lon)}
                 for key, name, group, digits, lat, lon in AREAS]
        return {
            'departments': [{'key': key, 'name': name, 'text': text, **number(digits)}
                            for key, name, text, digits in DEPARTMENTS],
            'areas': areas,
            'groups': list(dict.fromkeys(a['group'] for a in areas)),
            'lab': spot(*LAB_AT),
        }

    @api.model
    def lab_vcard(self):
        """Every number of the lab as one contact file a phone can keep."""
        def esc(text):
            return text.replace('\\', '\\\\').replace(',', '\\,').replace(';', '\\;')

        def card(name, lines):
            return ['BEGIN:VCARD', 'VERSION:3.0', 'N:%s;;;;' % esc(name), 'FN:%s' % esc(name),
                    'ORG:%s' % esc(LAB['name']), *lines, 'END:VCARD']

        directory = self.lab_directory()
        out = card(LAB['name'], [
            *['TEL;TYPE=WORK,VOICE:%s' % tel for _shown, tel in LAB['phones']],
            *['TEL;TYPE=CELL:+%s' % wa for _shown, wa in LAB['helpdesk']],
            *['EMAIL;TYPE=WORK:%s' % email for email in LAB['emails']],
            'ADR;TYPE=WORK:;;%s;%s;%s;%s;India' % (
                esc('%s, %s' % (LAB['street'], LAB['street2'])), LAB['city'], LAB['state'], LAB['zip']),
            'URL:%s' % LAB['website']])
        for row in directory['departments'] + directory['areas']:
            out += card('%s %s' % (LAB['short'], row['name'].replace(' ·', '')),
                        ['TEL;TYPE=WORK,CELL:%s' % row['tel']])
        return '\r\n'.join(out) + '\r\n'

    @api.model
    def lab_seo(self, path):
        """Title, description and share picture for a public path, or None.

        `path` is the request's own; a language prefix (/en_IN/services) is not part
        of the page's name, so it is dropped before looking the page up.
        """
        path = '/' + (path or '').strip('/')
        first = path.split('/')[1] if path != '/' else ''
        if first and first in {lang.url_code for lang in self.env['res.lang']._get_frontend().values()}:
            path = '/' + '/'.join(path.split('/')[2:])
        if path.startswith('/services/'):
            service = next((s for s in SERVICES if s['slug'] == path[len('/services/'):]), None)
            if not service:
                return None
            return {'path': path, 'title': '%s | %s, %s' % (service['title'], LAB['name'], LAB['city']),
                    'description': service['summary'], 'image': SHARE_IMG + service['slug'] + '.jpg',
                    'service': service}
        if path not in SEO:
            return None
        title, description, image = SEO[path]
        return {'path': path, 'title': title, 'description': description,
                'image': SHARE_IMG + image + '.jpg'}

    @api.model
    def lab_structured_data(self, path):
        """What the page is, said the way a search engine reads it (schema.org JSON-LD).

        Every page names the lab - address, phone, hours - so a search for the lab can
        show them; the FAQ page adds its questions, and a service page says where it
        sits. Only what the site itself states: no rating is declared here, because a
        business marking up its own reviews is exactly what search engines ignore.
        """
        seo = self.lab_seo(path)
        if not seo:
            return ''
        base = (self.env.website.get_base_url() if self.env.website else LAB['website']).rstrip('/')
        days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
        graph = [{
            '@type': 'LocalBusiness',
            '@id': base + '/#lab',
            'name': LAB['name'],
            'slogan': LAB['tagline'],
            'description': SEO['/'][1],
            'url': base + '/',
            'image': base + SHARE_IMG + 'home.jpg',
            'logo': base + IMG + 'icon-512.png',
            'telephone': LAB['phones'][0][1],
            'email': LAB['email'],
            'foundingDate': str(LAB['since']),
            'address': {
                '@type': 'PostalAddress',
                'streetAddress': '%s, %s' % (LAB['street'], LAB['street2']),
                'addressLocality': LAB['city'],
                'addressRegion': LAB['state'],
                'postalCode': LAB['zip'],
                'addressCountry': 'IN',
            },
            'openingHoursSpecification': [{
                '@type': 'OpeningHoursSpecification', 'dayOfWeek': days,
                'opens': '09:00', 'closes': '18:00',
            }],
            'hasMap': LAB['maps'],
            'sameAs': [LAB['instagram'], LAB['academy_instagram']],
        }]
        if seo['path'] == '/faq':
            graph.append({
                '@type': 'FAQPage',
                '@id': base + '/faq#questions',
                'mainEntity': [{
                    '@type': 'Question', 'name': question,
                    'acceptedAnswer': {'@type': 'Answer', 'text': answer},
                } for question, answer in FAQ],
            })
        if seo.get('service'):
            crumbs = [('Home', '/'), ('Services', '/services'), (seo['service']['title'], seo['path'])]
            graph.append({
                '@type': 'BreadcrumbList',
                'itemListElement': [{
                    '@type': 'ListItem', 'position': i, 'name': name, 'item': base + url,
                } for i, (name, url) in enumerate(crumbs, 1)],
            })
        data = json.dumps({'@context': 'https://schema.org', '@graph': graph}, ensure_ascii=False)
        # Inside a <script>: a "<" in a question must not be able to close the tag.
        return Markup(data.replace('<', '\\u003c'))

    @api.model
    def lab_content(self):
        """Static page content, for the templates."""
        cats = dict(CATEGORIES)
        work = [{'key': key, 'img': WORK_IMG + key + '.jpg', 'title': title, 'cat': cat,
                 'cat_label': cats[cat], 'wide': key in WIDE} for key, title, cat in WORK]
        by_key = {w['key']: w for w in work}
        technology = [{'icon': icon, 'title': title, 'text': text,
                       'img': by_key[TECH_IMG[title]]['img'] if title in TECH_IMG else None}
                      for icon, title, text in TECHNOLOGY]
        return {
            'work': work, 'by_key': by_key, 'categories': CATEGORIES, 'story': [by_key[k] for k in STORY],
            'home_more': [by_key[k] for k in HOME_MORE],
            'reels': [self._lab_post(kind, code, date) for kind, code, date in REELS],
            'clario': CLARIO, 'brands': BRANDS, 'technology': technology, 'process': PROCESS, 'reasons': REASONS,
            'courses': COURSES, 'audience': AUDIENCE, 'faq': FAQ, 'roles': ROLES,
            'case': self._lab_case(),
            'gallery': work, 'testimonials': TESTIMONIALS, 'years': self._lab_years(),
        }

    @api.model
    def _lab_case(self):
        """What the case slip offers, and what to send with each kind of work."""
        send = {service['slug']: service['send'] for service in SERVICES}
        return {
            'work': [dict({'asks': '', 'options': [], 'whole': False, 'shade': True}, **work,
                          send=send[work['service']]) for work in CASE_WORK],
            'teeth': CASE_TEETH, 'shades': CASE_SHADES, 'ways': CASE_WAYS,
        }

    @api.model
    def _lab_years(self):
        return max(1, fields.Date.context_today(self).year - LAB['since'])

    @api.model
    def _lab_post(self, kind, code, date=None):
        url = 'https://www.instagram.com/%s/%s/' % (kind, code)
        return {'kind': kind, 'code': code, 'url': url, 'embed': url + 'embed/', 'date': date,
                'cover': REEL_IMG + code + '.jpg'}

    @api.model
    def _lab_made(self):
        """What the catalogue sells that the lab itself makes.

        A price list also holds what the lab buys - wax, burs, resin, stock teeth - and
        the site counted those as designs and named them on the service pages. Where
        Manufacturing is in use, a design is a product with a bill of materials; where
        it is not, every saleable product counts."""
        domain = [('sale_ok', '=', True)]
        if 'bom_ids' in self.env['product.template']._fields \
                and self.env['mrp.bom'].sudo().search_count([], limit=1):
            domain.append(('bom_ids', '!=', False))
        return domain

    @api.model
    def lab_services(self):
        """The services, each with a live count of the catalogue designs behind it."""
        Category = self.env['product.category'].sudo()
        Product = self.env['product.template'].sudo()
        made = self._lab_made()
        out = []
        for service in SERVICES:
            words = service['match']
            cats = Category.search(['|'] * (len(words) - 1) + [('name', 'ilike', w) for w in words])
            where = [('categ_id', 'child_of', cats.ids)] if cats else []
            where += [('name', 'ilike', w) for w in service.get('names', ())]
            domain = made + ['|'] * (len(where) - 1) + where if where else None
            count = Product.search_count(domain) if domain else 0
            out.append(dict(service, count=count, category_ids=cats.ids, domain=domain))
        return out

    @api.model
    def lab_service(self, slug):
        return next((s for s in self.lab_services() if s['slug'] == slug), None)

    @api.model
    def lab_service_designs(self, service, limit):
        """A few of a service's designs by name, for its own page."""
        if not service.get('domain'):
            return []
        names = self.env['product.template'].sudo().search(service['domain']).mapped('name')
        return _designs(names, limit)

    @api.model
    def lab_service_photos(self, service):
        """The service's photographs, as tiles of one size for a single row."""
        by_key = self.lab_content()['by_key']
        return [dict(by_key[key], wide=False) for key in service.get('photos', ())]

    @api.model
    def lab_stats(self):
        """Four tiles, measured where a number exists and never shown as 0."""
        Product = self.env['product.template'].sudo()
        Partner = self.env['res.partner'].sudo()
        # counted once each: a design can sit under two services, so their counts
        # are not added up
        designs = Product.search_count(self._lab_made())
        # `is_clinic` comes with the lab's own modules and `customer_rank` with
        # Accounting; with neither installed there is nothing to count, and the
        # tile is left out rather than the page going down.
        if 'is_clinic' in Partner._fields:
            clinic_domain = [('is_clinic', '=', True)]
        elif 'customer_rank' in Partner._fields:
            clinic_domain = [('customer_rank', '>', 0)]
        else:
            clinic_domain = None
        clinics = Partner.search_count(clinic_domain) if clinic_domain is not None else 0
        tiles = [{'n': self._lab_years(), 'suffix': '', 'l': 'Years at the bench, since %d' % LAB['since'],
                  'short': 'years at the bench'}]
        if designs:
            tiles.append({'n': _round_down(designs), 'suffix': '+', 'l': 'Restoration designs in the catalogue',
                          'short': 'designs we make'})
        if clinics:
            tiles.append({'n': _round_down(clinics), 'suffix': '+', 'l': 'Clinics served', 'short': 'clinics served'})
        tiles += [
            {'n': LAB['google_rating'], 'suffix': ' ★', 'l': 'Google rating, %d reviews' % LAB['google_reviews'], 'text': True,
             'short': '%d Google reviews' % LAB['google_reviews'], 'star': True},
            {'n': 6, 'suffix': '', 'l': 'Service lines under one roof', 'short': 'service lines'},
            {'n': 5, 'suffix': '', 'l': 'Case stages you can track live', 'short': 'stages to follow'},
            {'n': 'Mon – Sat', 'suffix': '', 'l': 'Open 9 AM to 6 PM', 'text': True, 'short': 'open 9 to 6'},
        ]
        return tiles[:4]
