#!/usr/bin/env python3
"""Draw the pictures a chat app shows beside a shared link (static/src/img/share/).

One 1200 x 630 JPEG per entry of SEO and per service in models/website.py: the lab's
lockup, a line and a title on white, one of the lab's own photographs on the right.
Flat, like the site. Run it again after adding a service or changing a title:

    python3 tools/share_images.py            (needs playwright and a Chrome)

Not part of the module at run time; the pictures it writes are.
"""
import asyncio
import html
import io
import os
import sys

from PIL import Image
from playwright.async_api import async_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, '..', 'static', 'src')
OUT = os.path.join(STATIC, 'img', 'share')
CHROME = os.environ.get('CHROME', '/usr/bin/google-chrome')

# name: (line above the title, title, photograph, where the photograph is centred)
CARDS = {
    'home': ('Dental laboratory, Manjeri', 'Precision. Quality. Smiles.', 'front-desk-bridge', '50% 46%'),
    'services': ('What we make', 'Everything a clinic sends, under one roof', 'full-arch-flower', '50% 50%'),
    'technology': ('How the lab works', 'Digital where it helps, hand where it matters', 'crowns-printed-model', '50% 50%'),
    'gallery': ('Gallery', 'Work that leaves here', 'bridge-heliconia', '50% 50%'),
    'academy': ('ADL Dental Academy', 'Learn on the bench that ships the work', 'anterior-layering', '50% 50%'),
    'send-a-case': ('Send a case', 'Three ways to get a case to us', 'packed-for-dispatch', '50% 45%'),
    'crown-and-bridge': ('Fixed prosthetics', 'Crown & Bridge', 'bridge-violet', '50% 55%'),
    'implant-prosthetics': ('Every major system', 'Implant Prosthetics', 'implant-crown-tweezers', '50% 40%'),
    'veneers-and-aesthetics': ('Smile design', 'Veneers & Aesthetics', 'anterior-crown-model', '50% 50%'),
    'removable-prosthetics': ('Dentures & partials', 'Removable Prosthetics', 'cast-partial-on-model', '50% 55%'),
    'digital-dentistry': ('Scan, design, mill, print', 'Digital Dentistry', 'full-arch-on-model', '50% 50%'),
    'orthodontic-appliances': ('Appliances & guards', 'Orthodontic & Speciality', 'clario-aligner', '50% 30%'),
}

PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@font-face {{ font-family: Sora; font-weight: 500 700; src: url("file://{static}/fonts/sora-latin.woff2") format("woff2"); }}
@font-face {{ font-family: Manrope; font-weight: 400 700; src: url("file://{static}/fonts/manrope-latin.woff2") format("woff2"); }}
* {{ box-sizing: border-box; margin: 0; }}
body {{ width: 1200px; height: 630px; display: grid; grid-template-columns: 680px 520px; background: #fff; color: #111614; font-family: Manrope, sans-serif; }}
.copy {{ padding: 60px 56px 56px 64px; display: flex; flex-direction: column; }}
.logo {{ height: 66px; width: auto; align-self: flex-start; }}
.mid {{ margin: auto 0; }}
.kicker {{ color: #ed1c24; font-weight: 700; font-size: 24px; display: flex; align-items: center; gap: 14px; }}
.kicker::before {{ content: ""; width: 34px; height: 4px; background: #ed1c24; }}
h1 {{ font-family: Sora, sans-serif; font-weight: 600; font-size: {size}px; line-height: 1.1; letter-spacing: -.02em; margin-top: 18px; }}
.foot {{ font-weight: 600; font-size: 22px; color: #5b6661; border-top: 1px solid rgba(17, 22, 20, .12); padding-top: 22px; }}
.foot b {{ color: #111614; font-weight: 700; }}
.art {{ height: 630px; overflow: hidden; }}
.art img {{ width: 100%; height: 100%; object-fit: cover; object-position: {pos}; display: block; }}
</style></head><body>
<div class="copy">
  <img class="logo" src="file://{static}/img/logo-h.png">
  <div class="mid"><div class="kicker">{kicker}</div><h1>{title}</h1></div>
  <div class="foot"><b>arabiandentallab.com</b> &nbsp;·&nbsp; Manjeri, Kerala &nbsp;·&nbsp; Since 2000</div>
</div>
<div class="art"><img src="file://{static}/img/work/{photo}.jpg"></div>
</body></html>"""


async def main(only):
    os.makedirs(OUT, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=CHROME, args=['--no-sandbox', '--allow-file-access-from-files'])
        page = await browser.new_page(viewport={'width': 1200, 'height': 630})
        for name, (kicker, title, photo, pos) in CARDS.items():
            if only and name not in only:
                continue
            size = 68 if len(title) <= 24 else 56 if len(title) <= 34 else 50
            doc = PAGE.format(static=os.path.abspath(STATIC), kicker=html.escape(kicker), title=html.escape(title),
                              photo=photo, pos=pos, size=size)
            tmp = os.path.join(OUT, '_card.html')
            with open(tmp, 'w') as fh:
                fh.write(doc)
            await page.goto('file://' + tmp)
            await page.evaluate('document.fonts.ready')
            await page.wait_for_timeout(150)
            png = await page.screenshot(type='png')
            os.remove(tmp)
            Image.open(io.BytesIO(png)).convert('RGB').save(
                os.path.join(OUT, name + '.jpg'), 'JPEG', quality=86, optimize=True, progressive=True)
            print(name, os.path.getsize(os.path.join(OUT, name + '.jpg')) // 1024, 'KB')
        await browser.close()


if __name__ == '__main__':
    asyncio.run(main(set(sys.argv[1:])))
