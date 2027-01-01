# -*- coding: utf-8 -*-
"""The visit form offers the sticker scan beside "Hand Over Work".

The button is a client widget - the Scan Station is a dialog of the page, there is
no server method behind it - so what can be held here is that the form asks for it,
under the same rule as the button it sits beside, and that the page is given the
code that answers. (client, 2027-01-01)
"""
from lxml import etree

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_open


@tagged('post_install', '-at_install')
class TestVisitScanButton(TransactionCase):

    def test_the_visit_form_offers_the_scan_while_the_visit_is_open(self):
        arch = etree.fromstring(self.env['lab.visit'].get_view(
            self.env.ref('lab_fieldwork.view_visit_form').id, 'form')['arch'])
        header, = arch.xpath('//header')
        scan, = header.xpath(".//widget[@name='lab_scan_hand_over']")
        hand_over, = header.xpath(".//button[@name='action_hand_over']")
        self.assertEqual(scan.get('invisible'), hand_over.get('invisible'),
                         "shown exactly when Hand Over Work is")
        self.assertEqual(scan.get('invisible'), "state != 'open'")
        self.assertEqual(scan.get('label'), 'Scan to Hand Over')
        actions = [node for node in header if node.tag in ('button', 'widget')]
        self.assertEqual(actions.index(scan), actions.index(hand_over) + 1,
                         "right after the button it is the quick way of")

    def test_the_page_is_given_the_button(self):
        manifest = self.env['ir.module.module'].get_module_info('lab_delivery')
        backend = manifest['assets']['web.assets_backend']
        for path in ('lab_delivery/static/src/js/scan_button.js',
                     'lab_delivery/static/src/xml/scan_button.xml'):
            self.assertIn(path, backend)
        # the station it opens must be loaded before it
        self.assertLess(backend.index('lab_delivery/static/src/js/scan_station.js'),
                        backend.index('lab_delivery/static/src/js/scan_button.js'))
        with file_open('lab_delivery/static/src/js/scan_button.js') as handle:
            source = handle.read()
        self.assertIn('add("lab_scan_hand_over"', source)
        self.assertIn('ScanStation', source)
