# -*- coding: utf-8 -*-
import gzip
import tempfile
from unittest import skipUnless
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.web_asset_gzip.controllers import assets, packed


@tagged('post_install', '-at_install')
class TestAssetGzip(HttpCase):

    def setUp(self):
        super().setUp()
        # packing the real bundle takes over a minute: only where a test asks for it
        self.started = []
        self.startPatcher(patch.object(assets, '_cache', type(assets._cache)()))   # nothing kept from another test
        self.real_start = packed.start
        self.startPatcher(patch.object(packed, 'start', lambda db, checksum, content: self.started.append((db, checksum, content()))))
        self.startPatcher(patch.object(packed, 'ENABLED', packed.AVAILABLE))

    def _bundle_url(self, ext):
        """The address the web client asks for its main bundle."""
        bundle = self.env['ir.qweb']._get_asset_bundle('web.assets_web', css=ext == 'css', js=ext == 'js')
        (bundle.js() if ext == 'js' else bundle.css())
        return bundle.get_link(ext)

    def _raw(self, url, **headers):
        """The bytes as sent, not decoded on the way in."""
        return self.opener.get(self.base_url() + url, headers=headers, stream=True, timeout=60)

    def test_the_bundles_come_compressed_and_unchanged(self):
        for ext in ('js', 'css'):
            with self.subTest(ext=ext):
                url = self._bundle_url(ext)
                plain = self.url_open(url, headers={'Accept-Encoding': 'identity'})
                self.assertEqual(plain.status_code, 200)
                self.assertNotIn('Content-Encoding', plain.headers, "a browser that says no gets it plain")
                packed = self._raw(url, **{'Accept-Encoding': 'gzip, deflate, br'})
                self.assertEqual(packed.status_code, 200)
                self.assertEqual(packed.headers.get('Content-Encoding'), 'gzip')
                self.assertEqual(packed.headers.get('Vary'), 'Accept-Encoding')
                body = packed.raw.read()
                self.assertLess(len(body), len(plain.content) / 2, "at least halved")
                self.assertEqual(gzip.decompress(body), plain.content, "the same bytes once unpacked")
                self.assertIn('immutable', packed.headers.get('Cache-Control', ''), "cached as before")
                self.assertEqual(packed.headers.get('Content-Type'), plain.headers.get('Content-Type'))

    def test_a_revalidation_is_still_not_modified(self):
        url = self._bundle_url('js')
        first = self.url_open(url, headers={'Accept-Encoding': 'gzip'})
        etag = first.headers.get('ETag')
        self.assertTrue(etag)
        again = self.url_open(url, headers={'Accept-Encoding': 'gzip', 'If-None-Match': etag})
        self.assertEqual(again.status_code, 304)

    @skipUnless(packed.AVAILABLE, "the brotli library is not installed")
    def test_a_packed_copy_goes_to_who_takes_it_once_it_is_there(self):
        import brotli
        accepts = {'Accept-Encoding': 'gzip, deflate, br'}
        url = self._bundle_url('css')
        with tempfile.TemporaryDirectory() as kept, patch.object(packed, 'folder', lambda dbname: kept):
            first = self._raw(url, **accepts)
            self.assertEqual(first.headers.get('Content-Encoding'), 'gzip', "nobody waits for the packing")
            self.assertEqual(len(self.started), 1)
            dbname, checksum, plain = self.started[0]
            with patch.object(packed, 'PACK', packed.PACK.replace('quality=11', 'quality=4')):
                program = self.real_start(dbname, checksum, lambda: plain)
                self.assertIsNone(self.real_start(dbname, checksum, lambda: plain), "one at a time")
                self.assertEqual(program.wait(60), 0)
            sent = self._raw(url, **accepts)
            self.assertEqual(sent.headers.get('Content-Encoding'), 'br')
            self.assertIn('immutable', sent.headers.get('Cache-Control', ''))
            self.assertEqual(brotli.decompress(sent.raw.read()), plain)
            old = self._raw(url, **{'Accept-Encoding': 'gzip'})
            self.assertEqual(old.headers.get('Content-Encoding'), 'gzip', "who does not take it")
