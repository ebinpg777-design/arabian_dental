# -*- coding: utf-8 -*-
"""How long a visit button waits for the phone's position, run outside a browser.

"I'm at the Clinic" and "Finish Visit" were answered at once by the server and still
felt slow (client, 2026-12-28): the phone was asked where it was at every tap, and
now and then took many seconds to say - while the recorder, running all day,
already knew. `js/position_harness.js` runs
`position.js` in Node with a fake clock and a fake phone: the recorder's fix is taken
with no wait when it is fresh enough for the purpose, a lab that does not check the
place of a visit is not kept waiting for a precise one, and starting the day is as
it was.
"""
import os
import shutil
import subprocess

from odoo.tests import TransactionCase, tagged

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, 'js', 'position_harness.js')
POSITION = os.path.join(os.path.dirname(HERE), 'static', 'src', 'js', 'position.js')


@tagged('post_install', '-at_install')
class TestPositionInHand(TransactionCase):

    def test_a_button_takes_the_position_in_hand_and_waits_no_longer_than_it_must(self):
        node = shutil.which('node') or shutil.which('nodejs')
        if not node:
            self.skipTest('no Node.js on this machine to run the position helper in')
        run = subprocess.run([node, HARNESS, POSITION], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('ok   a fresh fix in hand is taken at once', run.stdout)
        self.assertIn('ok   ... and then any position will do (2.5 s, not 15)', run.stdout)
        self.assertNotIn('FAIL', run.stdout)
