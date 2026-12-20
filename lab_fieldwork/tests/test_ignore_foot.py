# -*- coding: utf-8 -*-
"""Ignore "on foot": one phone whose motion sensor says "on foot" while its person rides.

Switched on per person. Where that phone's own speedometer read a ride, the trail
then decides walk or ride by the speed, as for a phone that gives no sensor
reading; a walk at walking pace stays a walk, "in a vehicle" and "still" are still
believed, and nobody else's trail changes. (client, 2026-12-20)
"""
from datetime import timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_live_track import LiveTrackCase


@tagged('post_install', '-at_install')
class TestIgnoreFoot(LiveTrackCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env(su=True)
        base = env.ref('base.group_user').id
        executive = env.ref('lab_fieldwork.group_fieldwork_executive').id
        admin = env.ref('lab_fieldwork.group_fieldwork_admin').id
        cls.other = env['res.users'].create({
            'login': 'foot_other', 'name': 'Foot Other', 'group_ids': [(6, 0, [base, executive])]})
        cls.office = env['res.users'].create({
            'login': 'foot_office', 'name': 'Foot Office', 'group_ids': [(6, 0, [base, admin])]})

    def setUp(self):
        super().setUp()
        # 11:00 in Kolkata: the fixes are placed hours ago and read as today's
        day = fields.Date.context_today(self.exec_user)
        self._freezer = freeze_time(day.strftime('%Y-%m-%d') + ' 05:30:00')
        self._freezer.start()
        self.addCleanup(self._freezer.stop)

    def _ride_off_from_a_clinic(self, user, motion='foot'):
        """Twenty minutes at a clinic, then 1.6 km north at 15 km/h with the phone
        saying `motion` all the way and its speedometer reading 18 - a ride off
        the door through town traffic."""
        Ping = self.env['lab.location.ping'].sudo()
        day = Ping._today_for(user)
        t0 = fields.Datetime.now() - timedelta(hours=3)
        north = lambda metres: 10.0 + metres / 111_320.0        # noqa: E731
        rows = [(300 * i, 0, 0.0, 'still') for i in range(5)]
        rows += [(1200 + 10 * i, 42 * i, 18.0, motion) for i in range(1, 39)]
        for seconds, metres, speed, said in rows:
            Ping.create({'user_id': user.id, 'date': day, 'source': 'app', 'latitude': north(metres),
                         'longitude': 76.0, 'accuracy_m': 8, 'speed_kmh': speed, 'motion': said,
                         'ts': t0 + timedelta(seconds=seconds)})
        return day

    def _split(self, user, day):
        return self.env['lab.location.ping'].sudo()._trail_split_for(user, day)

    def test_the_phones_on_foot_makes_the_ride_a_walk_until_switched_on(self):
        user = self.exec_user
        day = self._ride_off_from_a_clinic(user)
        before = self._split(user, day)
        self.assertGreater(before['foot'], 1.4, "the sensor's word: a walk")
        self.assertLess(before['travel'], 0.2)
        user.sudo().fw_ignore_foot = True
        after = self._split(user, day)
        self.assertAlmostEqual(after['travel'], before['foot'] + before['travel'], delta=0.05,
                               msg="the same road, now a ride")
        self.assertEqual(after['foot'], 0.0)
        self.assertTrue(all(p[8] != 'foot' for p in self.env['lab.location.ping'].sudo()._day_fixes(user, day)))

    def test_nobody_else_and_no_other_reading_is_touched(self):
        self.exec_user.sudo().fw_ignore_foot = True
        # somebody else's phone saying "on foot" is still heard
        day = self._ride_off_from_a_clinic(self.other)
        self.assertGreater(self._split(self.other, day)['foot'], 1.4)
        # and the switched person's "in a vehicle" and "still" still are
        self._ride_off_from_a_clinic(self.exec_user, motion='vehicle')
        said = {p[8] for p in self.env['lab.location.ping'].sudo()._day_fixes(self.exec_user, day)}
        self.assertEqual(said, {'still', 'vehicle'})

    def test_a_walk_at_walking_speed_is_still_a_walk(self):
        """A walk reads its pace: "on foot" at 5 km/h is believed from the switched
        phone too."""
        user = self.exec_user
        user.sudo().fw_ignore_foot = True
        Ping = self.env['lab.location.ping'].sudo()
        day = Ping._today_for(user)
        t0 = fields.Datetime.now() - timedelta(hours=3)
        rows = [(300 * i, 0, 0.0, 'still') for i in range(5)]
        rows += [(1200 + 30 * i, 40 * i, 5.0, 'foot') for i in range(1, 11)]
        for seconds, metres, speed, said in rows:
            Ping.create({'user_id': user.id, 'date': day, 'source': 'app',
                         'latitude': 10.0 + metres / 111_320.0, 'longitude': 76.0, 'accuracy_m': 8,
                         'speed_kmh': speed, 'motion': said, 'ts': t0 + timedelta(seconds=seconds)})
        split = self._split(user, day)
        self.assertGreater(split['foot'], 0.3)
        self.assertEqual(split['travel'], 0.0)

    def test_the_switch_is_the_administrators_and_reads_the_week_again(self):
        user = self.exec_user
        day = self._ride_off_from_a_clinic(user)
        trip = self.env['lab.trip'].sudo().create({
            'user_id': user.id, 'date': day, 'vehicle': 'bike', 'odo_start': 100, 'odo_end': 102})
        trip._refresh_gps_km()
        self.assertLess(trip.gps_km, 0.2)
        with self.assertRaises(AccessError):
            user.with_user(self.other).with_context(
                fw_exception='ignore_foot', fw_value=True).action_fw_set_exception()
        self.assertFalse(user.fw_ignore_foot)
        user.with_user(self.office).with_context(
            fw_exception='ignore_foot', fw_value=True).action_fw_set_exception()
        self.assertTrue(user.fw_ignore_foot)
        self.assertGreater(trip.gps_km, 1.4, "the trip's km read again at once")
        self.assertIn('Ignore', user.partner_id.message_ids[:1].body)
        # an approved trip keeps the figure it was approved with
        trip.sudo().write({'state': 'approved'})
        approved = trip.gps_km
        user.with_user(self.office).with_context(
            fw_exception='ignore_foot', fw_value=False).action_fw_set_exception()
        self.assertFalse(user.fw_ignore_foot)
        self.assertEqual(trip.gps_km, approved)
