# -*- coding: utf-8 -*-
"""The live layer over the trail: last position, status, arrivals the trail noticed,
halts, speed, the trip's km, and the one call the live map draws from.
(client, 2026-10-19: "implement live GPS in field executive visits and travel")"""
from datetime import timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_live_track import LiveTrackCase
from ..models import location_live


def at(t0, seconds, north_m, speed=0.0, motion=None, heading=0.0, east_m=0.0):
    """A trail point as _day_fixes gives it, `north_m` north of 10N 76E."""
    return (t0 + timedelta(seconds=seconds), 10.0 + north_m / 111_320.0, 76.0 + east_m / 109_640.0, speed,
            False, 0.0, 10.0, 'app', motion, heading)


def letters(modes):
    return ''.join('.' if m == 'still' else m[0].upper() for m in modes)


def walk(start_lat, start_lon, steps, metres_each=100.0, seconds_each=30, speed=None):
    """A straight walk north: `steps` fixes `metres_each` apart, `seconds_each` apart."""
    out = []
    for i in range(steps):
        out.append((start_lat + i * metres_each / 111_320.0, start_lon,
                    seconds_each * i, speed))
    return out


@tagged('post_install', '-at_install')
class TestLiveLayer(LiveTrackCase):

    def setUp(self):
        super().setUp()
        # 11:00 in Kolkata on the real date: every scenario here places pings
        # "N minutes ago" and reads the day they fall in, which after midnight IST
        # is yesterday for half of them. (2026-10-21, the suite run at 00:43)
        day = fields.Date.context_today(self.exec_user)
        self._freezer = freeze_time(day.strftime('%Y-%m-%d') + ' 05:30:00')
        self._freezer.start()
        self.addCleanup(self._freezer.stop)

    def _start_day(self, user, when):
        """On duty since `when` and still on duty now (an open attendance)."""
        return self.env['hr.attendance'].sudo().create({
            'employee_id': self.employee.id, 'check_in': when, 'check_out': False})

    def _pings(self, user, when, path):
        """Record `path` ([(lat, lon, +seconds, speed_kmh|None)]) from `when` as `user`."""
        Ping = self.env['lab.location.ping'].with_user(user)
        batch = []
        for lat, lon, offset, speed in path:
            batch.append({'latitude': lat, 'longitude': lon, 'accuracy_m': 10,
                          'ts': fields.Datetime.to_string(when + timedelta(seconds=offset)),
                          **({'speed_kmh': speed} if speed is not None else {})})
        return Ping.record(batch)

    def test_helpers_split_measure_and_thin_the_trail(self):
        t0 = fields.Datetime.now()
        pts = [(t0 + timedelta(seconds=s), 10.0 + s * 1e-5, 76.0, 20.0) for s in (0, 30, 60)]
        pts += [(t0 + timedelta(seconds=s), 10.01 + s * 1e-5, 76.0, 20.0) for s in (2000, 2030)]
        legs, gaps = location_live.split_legs(pts)
        self.assertEqual([len(l) for l in legs], [3, 2], "a 32-minute silence breaks the trail")
        self.assertEqual(len(gaps), 1)
        km = location_live.trail_km(pts)
        # the two legs walk ~66 m and ~33 m; the 1.1 km between them is a gap, not a road
        self.assertGreater(km, 0.05)
        self.assertLess(km, 0.2, "the gap itself (1.1 km) is never counted as distance")
        jumpy = [(t0, 10.0, 76.0, 0.0), (t0 + timedelta(seconds=10), 10.5, 76.0, 0.0)]
        self.assertEqual(location_live.trail_km(jumpy), 0.0, "55 km in ten seconds is a GPS jump")
        thinned = location_live.downsample(list(range(100)), 10)
        self.assertLessEqual(len(thinned), 11)
        self.assertEqual(thinned[-1], 99, "the last point always survives")

    def test_the_modes_tell_a_drive_from_a_walk_and_a_blind_stretch(self):
        """A travel claim is about the vehicle: the walk between two doors is not a
        kilometre to reimburse, and a stretch the phone crossed with nothing
        reliable recorded is a straight line under the road. (2026-10-23)"""
        t0 = fields.Datetime.now()
        north = lambda i, metres: 10.0 + i * metres / 111_320.0        # noqa: E731
        pts = []
        # a drive: 300 m every 30 s (36 km/h), 6 steps
        pts += [(t0 + timedelta(seconds=30 * i), north(i, 300), 76.0, 36.0) for i in range(7)]
        # ...a signal: 40 s crawling at 3 km/h inside the drive (two short steps)
        base = pts[-1]
        pts += [(base[0] + timedelta(seconds=20 * i), base[1] + i * 17 / 111_320.0, 76.0, 3.0) for i in (1, 2)]
        # ...then on again
        base = pts[-1]
        pts += [(base[0] + timedelta(seconds=30 * i), base[1] + i * 300 / 111_320.0, 76.0, 36.0) for i in (1, 2, 3)]
        # a walk: 60 m every 40 s (5.4 km/h), 5 steps
        base = pts[-1]
        pts += [(base[0] + timedelta(seconds=40 * i), base[1] + i * 60 / 111_320.0, 76.0, 5.0) for i in range(1, 6)]
        # blind: the next reliable fix 2 km away, 8 minutes later (15 km/h implied)
        base = pts[-1]
        pts += [(base[0] + timedelta(seconds=480), base[1] + 2000 / 111_320.0, 76.0, 0.0)]
        modes = location_live.classify_modes(pts)
        self.assertEqual(modes[0], 'still')
        # points 0-6 the drive, 7-8 the crawl, 9-11 on again, 12-16 the walk, 17 blind
        self.assertEqual(set(modes[1:12]), {'vehicle'}, "the crawl at the signal is part of the drive")
        self.assertEqual(set(modes[12:17]), {'foot'})
        self.assertEqual(modes[17], 'blind')
        km = location_live.mode_km(pts, modes)
        self.assertAlmostEqual(km['vehicle'], 2.73, 1)
        self.assertAlmostEqual(km['foot'], 0.3, 1)
        self.assertAlmostEqual(km['blind'], 2.0, 1)
        self.assertAlmostEqual(km['travel'], km['vehicle'] + km['blind'], 2)
        self.assertAlmostEqual(km['total'], location_live.trail_km(pts), 1, "the total is the trail")
        # a GPS flick: one 15-second "drive" step inside a walk stays a walk
        walk = [(t0 + timedelta(seconds=40 * i), north(i, 60), 76.0, 5.0) for i in range(4)]
        flick = walk[:2] + [(walk[1][0] + timedelta(seconds=15), walk[1][1] + 80 / 111_320.0, 76.0, 19.0)] + \
            [(walk[2][0] + timedelta(seconds=20), walk[2][1] + 80 / 111_320.0, 76.0, 5.0),
             (walk[3][0] + timedelta(seconds=20), walk[3][1] + 80 / 111_320.0, 76.0, 5.0)]
        self.assertEqual(set(location_live.classify_modes(flick)[1:]), {'foot'})

    def test_the_live_map_carries_the_mode_and_counts_only_travel(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=10)
        self._start_day(user, now - timedelta(minutes=30))
        # a 2.1 km drive at 36 km/h, then a 240 m walk
        path = walk(10.0, 76.0, 8, metres_each=300.0, seconds_each=30, speed=36.0)
        last = path[-1]
        path += [(last[0] + i * 60 / 111_320.0, 76.0, last[2] + 40 * i, 5.0) for i in range(1, 5)]
        self._pings(user, now, path)
        [ex] = self.env['lab.location.ping'].with_user(user).get_live_map()['executives']
        modes = [p[4] for leg in ex['legs'] for p in leg]
        self.assertEqual(modes[0], 'still')
        self.assertEqual(modes[1:8], ['vehicle'] * 7)
        self.assertEqual(modes[8:], ['foot'] * 4)
        self.assertAlmostEqual(ex['km'], 2.1, 1, "travelled: the drive")
        self.assertAlmostEqual(ex['foot_km'], 0.24, 1)
        self.assertAlmostEqual(ex['trail_km'], ex['km'] + ex['foot_km'], 1)

    def test_a_trip_is_judged_against_the_drive_not_the_walk(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=10)
        self._start_day(user, now - timedelta(minutes=30))
        trip = self.env['lab.trip'].sudo().create({
            'user_id': user.id, 'date': self.env['lab.location.ping']._today_for(user),
            'vehicle': 'bike', 'odo_start': 100, 'odo_end': 102})
        path = walk(10.0, 76.0, 8, metres_each=300.0, seconds_each=30, speed=36.0)
        last = path[-1]
        path += [(last[0] + i * 60 / 111_320.0, 76.0, last[2] + 40 * i, 5.0) for i in range(1, 5)]
        self._pings(user, now, path)
        self.assertAlmostEqual(trip.gps_km, 2.1, 1, "the claim is judged against the drive")

    def test_heartbeats_are_neither_a_walk_nor_a_hurry(self):
        """A heartbeat repeats the last position with a fresh time. A parked phone
        wandering by 20-45 m between heartbeats walked nowhere; and the stretch that
        leaves a run of heartbeats may have begun right after the first of them - a
        600 m walk out of a hospital is a walk, not a 21 km/h drive. (review, 2026-10-23)"""
        t0 = fields.Datetime.now()
        wander = [at(t0, 0, 0)] + [at(t0, 300 * i, (-1) ** i * (10 + i)) for i in range(1, 13)]
        km = location_live.mode_km(wander)
        self.assertEqual((km['foot'], km['travel']), (0.0, 0.0), letters(location_live.classify_modes(wander)))
        for leave in (700, 800):
            out = [at(t0, 0, 0, 4.0), at(t0, 300, 0), at(t0, 600, 0), at(t0, leave, 600, 4.0)]
            km = location_live.mode_km(out)
            self.assertAlmostEqual(km['foot'], 0.6, 1, "left at %d s" % leave)
            self.assertEqual(km['travel'], 0.0)

    def test_traffic_is_not_a_walk_but_a_visit_makes_one(self):
        """Walking pace between two drives with no stop in it is a jam; a walk to a
        clinic has the visit in it. (review, 2026-10-23)"""
        t0 = fields.Datetime.now()
        pts, t, y = [], 0, 0
        for _i in range(4):
            pts.append(at(t0, t, y, 36.0)); t += 10; y += 100           # noqa: E702
        for _i in range(20):                                             # 1 km in 20 min
            pts.append(at(t0, t, y, 3.0)); t += 60; y += 50             # noqa: E702
        for _i in range(3):
            pts.append(at(t0, t, y, 36.0)); t += 10; y += 100           # noqa: E702
        km = location_live.mode_km(pts)
        self.assertEqual(km['foot'], 0.0, letters(location_live.classify_modes(pts)))
        self.assertAlmostEqual(km['travel'], 1.6, 1)
        pts, t, y = [], 0, 0
        for _i in range(5):
            pts.append(at(t0, t, y, 36.0)); t += 10; y += 100           # noqa: E702
        for _i in range(3):
            pts.append(at(t0, t, y, 4.0)); t += 45; y += 55             # noqa: E702
        for _i in range(4):                                              # the visit
            pts.append(at(t0, t, y)); t += 300                          # noqa: E702
        for _i in range(3):
            y -= 55; pts.append(at(t0, t, y, 4.0)); t += 45            # noqa: E702
        for _i in range(3):
            y += 100; pts.append(at(t0, t, y, 36.0)); t += 10          # noqa: E702
        km = location_live.mode_km(pts)
        self.assertAlmostEqual(km['foot'], 0.33, 1, letters(location_live.classify_modes(pts)))

    def test_a_long_silence_ending_elsewhere_is_linked_and_counted(self):
        """Client, 2026-10-24: "not recorded time should not needed. It should be
        linked." An hour with nothing recorded, after which the phone is 8 km on, was
        a journey: counted. One that ends where it began is the phone still there."""
        t0 = fields.Datetime.now()
        pts = [at(t0, 0, 0, 36.0), at(t0, 20, 200, 36.0), at(t0, 3620, 8200, 36.0), at(t0, 3640, 8400, 36.0)]
        modes = location_live.classify_modes(pts)
        self.assertEqual(modes[2], 'blind', letters(modes))
        self.assertAlmostEqual(location_live.mode_km(pts, modes)['travel'], 8.4, 1)
        parked = [at(t0, 0, 0), at(t0, 3600, 40)]
        self.assertEqual(location_live.classify_modes(parked)[1], 'still')
        # 100 km in twenty minutes is a GPS error, not a journey
        wild = [at(t0, 0, 0, 36.0), at(t0, 1200, 100_000, 36.0)]
        self.assertEqual(location_live.mode_km(wild)['travel'], 0.0)

    def test_the_map_draws_one_linked_trail(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=90)
        self._start_day(user, now - timedelta(minutes=30))
        path = walk(10.0, 76.0, 3, metres_each=200.0, seconds_each=20, speed=36.0)
        path += [(10.0 + 6000 / 111_320.0, 76.0, 3600, 36.0), (10.0 + 6200 / 111_320.0, 76.0, 3620, 36.0)]
        self._pings(user, now, path)
        [ex] = self.env['lab.location.ping'].with_user(user).get_live_map()['executives']
        self.assertEqual(len(ex['legs']), 1, "one trail, no break")
        self.assertEqual(ex['gaps'], [])
        self.assertIn('blind', {p[4] for p in ex['legs'][0]}, "drawn as the journey it was")
        self.assertAlmostEqual(ex['km'], 6.2, 1)

    def test_a_recording_gap_is_never_smoothed_across(self):
        t0 = fields.Datetime.now()
        pts = [at(t0, 0, 0, 36.0), at(t0, 10, 100, 36.0), at(t0, 20, 200, 36.0), at(t0, 30, 300, 36.0),
               at(t0, 60, 340, 4.0), at(t0, 1260, 350, 4.0), at(t0, 1285, 385, 4.0),
               at(t0, 1295, 485, 36.0), at(t0, 1305, 585, 36.0)]
        modes = location_live.classify_modes(pts)
        self.assertEqual(modes[4], 'foot', letters(modes))
        self.assertEqual(modes[5], 'still', "the gap itself is no distance")
        self.assertEqual(modes[6], 'foot', letters(modes))

    def test_the_phones_sensors_decide_first(self):
        """The Lab app 1.0.4 sends Android's activity recognition with each fix: a jam
        is a drive at any pace, and a walk the sensors saw is never smoothed into the
        drive around it. A speed nobody's speedometer reads is ignored."""
        t0 = fields.Datetime.now()
        jam = [at(t0, 60 * i, 50 * i, 3.0, 'vehicle') for i in range(10)]
        self.assertEqual(set(location_live.classify_modes(jam)[1:]), {'vehicle'})
        mixed = [at(t0, 0, 0, 36.0, 'vehicle'), at(t0, 10, 100, 36.0, 'vehicle'),
                 at(t0, 40, 150, 6.0, 'foot'), at(t0, 70, 200, 6.0, 'foot'),
                 at(t0, 80, 300, 36.0, 'vehicle'), at(t0, 90, 400, 36.0, 'vehicle')]
        self.assertEqual(letters(location_live.classify_modes(mixed)), '.VFFVV')
        # "on foot" at 40 km/h is a phone in a hand in a bus
        bus = [at(t0, 0, 0, 40.0, 'foot'), at(t0, 10, 110, 40.0, 'foot'), at(t0, 20, 220, 40.0, 'foot')]
        self.assertEqual(set(location_live.classify_modes(bus)[1:]), {'vehicle'})
        bogus = [at(t0, 0, 0, 4.0), at(t0, 60, 60, 240.0)]
        self.assertEqual(location_live.classify_modes(bogus)[1], 'foot', "240 km/h is a jump, not a reading")

    def test_the_overview_thins_without_losing_a_walk_or_a_blind_stretch(self):
        """Field Live draws 300 points a person. Thinned the plain way, each kept point
        carried the mode of its own last 10-second step, so a blind stretch or a walk
        between two kept points was drawn as road. (review, 2026-10-23)"""
        t0 = fields.Datetime.now()
        pts, t, y = [], 0, 0
        for i in range(1200):
            if i == 1001:
                t += 360; y += 2000                                      # noqa: E702
            elif 501 <= i <= 505:
                t += 45; y += 50                                         # noqa: E702
            elif i:
                t += 10; y += 100                                        # noqa: E702
            walking = 501 <= i <= 505
            pts.append(at(t0, t, y, 4.0 if walking else 36.0, 'foot' if walking else None))
        modes = location_live.classify_modes(pts)
        kept = location_live.thin_runs(pts, modes, 300)
        self.assertLess(len(kept), 320)
        drawn = {}
        for (a, _ma), (b, mode) in zip(kept, kept[1:]):
            if mode != 'still':
                drawn[mode] = drawn.get(mode, 0.0) + location_live.metres_between(a[1], a[2], b[1], b[2]) / 1000
        counted = location_live.mode_km(pts, modes)
        for mode in ('vehicle', 'foot', 'blind'):
            self.assertAlmostEqual(drawn.get(mode, 0.0), counted[mode], 1, mode)

    def test_the_phone_says_what_it_was_doing(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=10)
        self._start_day(user, now - timedelta(minutes=30))
        Ping = self.env['lab.location.ping'].with_user(user)
        Ping.record([{'latitude': 10.0 + i * 60 / 111_320.0, 'longitude': 76.0, 'accuracy_m': 8,
                      'speed_kmh': 3.0, 'motion': 'vehicle' if i else 'nonsense',
                      'ts': fields.Datetime.to_string(now + timedelta(seconds=60 * i))} for i in range(6)])
        pings = self.env['lab.location.ping'].sudo().search([('user_id', '=', user.id)], order='ts')
        self.assertEqual(pings.mapped('motion'), [False] + ['vehicle'] * 5)
        [ex] = Ping.get_live_map()['executives']
        self.assertAlmostEqual(ex['km'], 0.3, 1, "a jam at 3 km/h the phone knew was a drive")
        self.assertEqual(ex['foot_km'], 0.0)

    def test_a_speed_the_phone_did_not_give_is_never_measured_from_a_tower(self):
        """A browser fix carries no speed: it is the ground covered since the last
        fix that sits on a road - 2 km "covered" from a tower in 30 s read 240 km/h."""
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=10)
        self._start_day(user, now - timedelta(minutes=30))
        self.env['lab.location.ping'].with_user(user).record([
            {'latitude': lat, 'longitude': 76.0, 'accuracy_m': acc,
             'ts': fields.Datetime.to_string(now + timedelta(seconds=seconds))}
            for lat, acc, seconds in ((10.0, 8, 0), (10.018, 150, 30), (10.00054, 8, 60))])
        last = self.env['lab.location.ping'].sudo().search([('user_id', '=', user.id)], order='ts desc', limit=1)
        self.assertLess(last.speed_kmh, 10.0, "60 m in a minute from the last real fix")
        self.assertFalse(last.overspeed)

    def test_a_network_position_is_where_the_phone_is_but_never_a_road(self):
        """Indoors the phone reports a cell tower's fixed position at "100 m" every
        other fix, between real GPS fixes: drawn, the trail was a star of lines
        radiating from the tower (Abdul Latheef, 2026-10-21/22). Such a fix still
        says where the phone is; it is never part of the trail or its distance."""
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=10)
        self._start_day(user, now - timedelta(minutes=30))
        tower = (10.01, 76.0)
        fixes = [(10.0, 76.0, 8), tower + (100,), (10.0003, 76.0, 9),
                 tower + (100,), (10.0006, 76.0, 7), tower + (200,)]
        self.env['lab.location.ping'].with_user(user).record([
            {'latitude': lat, 'longitude': lon, 'accuracy_m': acc,
             'ts': fields.Datetime.to_string(now + timedelta(seconds=30 * i))}
            for i, (lat, lon, acc) in enumerate(fixes)])
        [ex] = self.env['lab.location.ping'].with_user(user).get_live_map()['executives']
        self.assertEqual([[p[0] for p in leg] for leg in ex['legs']], [[10.0, 10.0003, 10.0006]])
        self.assertEqual((ex['last']['lat'], ex['last']['accuracy_m']), (10.01, 200.0),
                         "the latest fix is still where the phone is")
        self.assertLess(ex['km'], 0.1, "and the tower is no distance driven")

    def test_a_fix_the_phones_sensors_contradict_is_not_the_trail(self):
        """Indoors a phone lands fixes 500 m to 1.5 km away, each somewhere else,
        while its sensors say still or on foot (Abdul Latheef at Kavanoor,
        2026-10-26 13:03-13:23): nobody still covers 800 m in 20 s. A riding phone
        is believed up to 100 km/h; a phone that says nothing is judged by that alone."""
        t0 = fields.Datetime.now() - timedelta(hours=1)
        drop = location_live.drop_impossible
        still = [at(t0, 0, 0, motion='still'), at(t0, 300, 2, motion='still')]
        # 800 m in 20 s with the sensors saying still, then 900 m elsewhere on foot: gone
        scatter = still + [at(t0, 320, 800, speed=0.0, motion='still'),
                           at(t0, 350, -700, speed=1.5, motion='foot'),
                           at(t0, 380, 5, speed=0.0, motion='still')]
        self.assertEqual(drop(scatter), still + [scatter[-1]])
        # the same ground with the sensors saying vehicle and a speed read: a ride
        ride = still + [at(t0, 300 + 20 * i, 150 * i, speed=27.0, motion='vehicle') for i in range(1, 5)]
        self.assertEqual(drop(ride), ride)
        # ...and with the sensors saying vehicle and the speed read 0.0: Android's "no
        # speed estimate", which Abdul Latheef's phone sent at 40 km/h for most of a ride
        # (2026-10-26 16:15-16:42) - a ride all the same
        mute_ride = still + [at(t0, 300 + 20 * i, 150 * i, speed=0.0, motion='vehicle') for i in range(1, 5)]
        self.assertEqual(drop(mute_ride), mute_ride)
        # 1.5 km in 42 s is a jump whatever the sensors say
        jump = still + [at(t0, 342, 1500, speed=135.0, motion='vehicle'), at(t0, 400, 10, speed=0.0, motion='still')]
        self.assertEqual(drop(jump), still + [jump[-1]])
        # a walk is a walk
        walk = still + [at(t0, 300 + 30 * i, 2 + 40 * i, speed=4.8, motion='foot') for i in range(1, 5)]
        self.assertEqual(drop(walk), walk)
        # a phone that gives neither sensors nor a speed reading: only the jump rule judges it
        mute = [at(t0, 0, 0), at(t0, 20, 300)]
        mute[1] = mute[1][:3] + (round(location_live._step(mute[0], mute[1])[2], 1),) + mute[1][4:]
        self.assertEqual(drop(mute), mute, "54 km/h with nothing said either way is kept")
        # a wrong first fix: the true ones are "fast" from it, but a phone really
        # standing somewhere says so twice - believed at once
        wrong = [at(t0, 0, 1000, motion='still'), at(t0, 30, 0, speed=0.0, motion='still'),
                 at(t0, 200, 1, speed=0.0, motion='still'), at(t0, 400, 2, speed=0.0, motion='still')]
        self.assertEqual(drop(wrong), wrong)
        # ...while scatter is somewhere else every time: a still phone drifting 470 m
        # in 146 s (11.6 km/h, under the old one bar) and 370 m on from there
        drift = still + [at(t0, 446, 470, speed=0.0, motion='still'), at(t0, 462, 840, speed=0.0, motion='still'),
                         at(t0, 600, 3, speed=0.0, motion='still')]
        self.assertEqual(drop(drift), still + [drift[-1]])

    def test_a_lone_fix_the_phones_speedometer_contradicts_is_not_the_trail(self):
        """Riding, a phone put one fix 600 m off the road and the next back on it,
        reached at 67 km/h and left at 89 while it read 26 and 29 (Abdul Latheef,
        2026-10-27): no ride. A ride at the speed the phone reads is kept."""
        t0 = fields.Datetime.now() - timedelta(hours=1)
        drop = location_live.drop_spikes
        ride = [at(t0, 30 * i, 250 * i, speed=30.0, motion='vehicle') for i in range(5)]
        self.assertEqual(drop(ride), ride, "250 m every 30 s at a read 30 km/h")
        spike = ride[:2] + [at(t0, 90, 250 + 1100, speed=26.0, motion='vehicle'),
                            at(t0, 120, 250 + 350, speed=29.0, motion='vehicle')]
        self.assertEqual(drop(spike), ride[:2] + [spike[-1]])
        fast = ride[:2] + [at(t0, 50, 250 + 400, speed=72.0, motion='vehicle'),
                           at(t0, 70, 250 + 800, speed=72.0, motion='vehicle')]
        self.assertEqual(drop(fast), fast, "fast, but as fast as the phone reads")
        mute = ride[:2] + [at(t0, 90, 250 + 1100, motion='vehicle'), at(t0, 120, 600, motion='vehicle')]
        self.assertEqual(drop(mute), mute, "no reading either side: not judged here")

    def test_a_rough_fix_between_satellite_ones_is_not_the_trail(self):
        """Riding, the phone sent a satellite fix with a heading, then one worked out from
        Wi-Fi and towers with none, 300 m off the road, and so on every few seconds
        (Shajimon, 2026-10-29: 202.9 km on a bike that read 162). Between satellite
        fixes the rough ones are dropped; where there are no satellites they stay."""
        t0 = fields.Datetime.now() - timedelta(hours=1)
        drop = location_live.drop_headless
        road = [at(t0, 20 * i, 250 * i, speed=45.0, motion='vehicle', heading=1.0) for i in range(5)]
        zigzag = []
        for i, fix in enumerate(road):
            zigzag.append(fix)
            if i < len(road) - 1:
                zigzag.append(at(t0, 20 * i + 10, 250 * i + 125, motion='vehicle', east_m=300))
        self.assertEqual(drop(zigzag), road)
        straight = location_live.mode_km(road)['travel']
        self.assertGreater(location_live.mode_km(zigzag)['travel'], 2 * straight, "every crossing was counted")
        self.assertAlmostEqual(location_live.mode_km(drop(zigzag))['travel'], straight, places=2)
        # the satellites lost for longer than HEADLESS_SECONDS: the network's fixes are the trail
        tunnel = road[:2] + [at(t0, 20 + 60 * i, 250 + 300 * i, motion='vehicle') for i in range(1, 6)] \
            + [at(t0, 20 + 60 * 6 + 1, 250 + 1800, speed=45.0, motion='vehicle', heading=1.0)]
        self.assertEqual(drop(tunnel), tunnel)
        # before the first satellite fix and after the last: kept
        ends = [at(t0, 0, 0, motion='vehicle')] + road + [at(t0, 200, 1100, motion='vehicle')]
        self.assertEqual(drop(ends), ends)
        # a phone that never gives a heading keeps every fix
        network = [fix[:9] + (0.0,) for fix in zigzag]
        self.assertEqual(drop(network), network)
        self.assertEqual(drop([fix[:9] for fix in zigzag]), [fix[:9] for fix in zigzag], "the tuple without one")

    def test_a_lone_fix_off_the_road_with_no_heading_is_not_the_trail(self):
        """Riding, a phone placing itself from Wi-Fi and towers landed one fix 650 m off
        the road and the next back on it, 174 m along, in 65 s (Abdul Latheef,
        2026-10-31): a V on the map and in the km. A satellite fix is believed, and a
        real errand down a side road leaves more than one fix."""
        t0 = fields.Datetime.now() - timedelta(hours=1)
        drop = location_live.drop_detours
        road = [at(t0, 30 * i, 100 * i, motion='vehicle') for i in range(3)]
        spike = at(t0, 90, 200, motion='vehicle', east_m=620)
        after = [at(t0, 120, 300, motion='vehicle'), at(t0, 150, 400, motion='vehicle')]
        trail = road + [spike] + after
        self.assertEqual(drop(trail), road + after)
        self.assertLess(location_live.mode_km(drop(trail))['travel'], location_live.mode_km(trail)['travel'] - 1.0)
        # the same place, with a heading: a satellite fix on the move is believed
        sure = at(t0, 90, 200, motion='vehicle', east_m=620, heading=90.0)
        self.assertEqual(drop(road + [sure] + after), road + [sure] + after)
        # a bend in the road: the way round is not three times the way straight
        bend = road + [at(t0, 90, 300, motion='vehicle', east_m=150), at(t0, 120, 450, motion='vehicle')]
        self.assertEqual(drop(bend), bend)
        # close to the road: GPS wander, for the road to sort out
        near = road + [at(t0, 90, 200, motion='vehicle', east_m=60)] + after
        self.assertEqual(drop(near), near)
        # an errand: out at walking pace and back minutes later
        errand = road + [at(t0, 300, 200, east_m=400), at(t0, 600, 300)]
        self.assertEqual(drop(errand), errand)
        # the first fix and the latest have no way back to judge
        self.assertEqual(drop([spike] + after), [spike] + after)
        self.assertEqual(drop(road + [spike]), road + [spike])
        # two in turn: both go, each judged from the last fix kept
        twice = road + [spike, at(t0, 120, 300, motion='vehicle'),
                        at(t0, 140, 350, motion='vehicle', east_m=-500), at(t0, 160, 400, motion='vehicle')]
        self.assertEqual([round((p[1] - 10.0) * 111_320.0) for p in drop(twice)], [0, 100, 200, 300, 400])

    def test_a_fix_the_phone_never_went_to_is_not_the_trail(self):
        """Standing at a clinic the phone puts a fix 500 m out at "7 m" and is back
        seconds later (ASHIQ, 2026-10-26): a spike on the map and km never driven.
        Such a run - one fix or a few - is dropped; a ride out and back is not."""
        t0 = fields.Datetime.now() - timedelta(hours=1)
        drop = location_live.drop_excursions
        still = [at(t0, 0, 0), at(t0, 300, 2)]
        # one fix 512 m out, back 24 s later; two fixes 1.2 km out, back 15 s later
        trail = still + [at(t0, 547, 512, speed=3.2), at(t0, 571, 1),
                         at(t0, 780, 1221, speed=3.7), at(t0, 793, 1076, speed=2.2),
                         at(t0, 808, 12), at(t0, 1100, 3)]
        self.assertEqual([round((p[1] - 10.0) * 111_320.0) for p in drop(trail)], [0, 2, 1, 12, 3])
        # a ride: the phone reads its speed and records the road in between
        ride = still + [at(t0, 300 + 20 * i, 150 * i, speed=27.0) for i in range(1, 5)] \
            + [at(t0, 380 + 20 * i, 600 - 150 * i, speed=27.0) for i in range(1, 5)]
        self.assertEqual(drop(ride), ride)
        quick = still + [at(t0, 330, 400, speed=30.0), at(t0, 360, 0)]
        self.assertEqual(drop(quick), quick, "one fix out, but the phone said it was riding")
        shop = still + [at(t0, 600, 150, speed=4.0), at(t0, 900, 0)]
        self.assertEqual(drop(shop), shop, "a walk to the shop and back")
        last = still + [at(t0, 330, 500, speed=2.0)]
        self.assertEqual(drop(last), last, "the latest fix is where the phone is: no way back to judge")
        # a phone that gives no speed: the server's speed is the jump itself, no reading
        stay = [at(t0, 0, 0, motion='still'), at(t0, 300, 2, motion='still')]
        jump = at(t0, 330, 500, motion='still')
        jump = jump[:3] + (round(location_live._step(stay[-1], jump)[2], 1),) + jump[4:]
        back = at(t0, 350, 1, motion='still')
        back = back[:3] + (round(location_live._step(jump, back)[2], 1),) + back[4:]
        self.assertEqual(drop(stay + [jump, back]), stay + [back])
        # the same shape while the sensors said "vehicle" is a ride
        ridden = jump[:8] + ('vehicle',)
        self.assertEqual(drop(stay + [ridden, back]), stay + [ridden, back])

    def test_the_map_and_the_km_leave_out_where_the_phone_never_went(self):
        user = self.exec_user
        start = fields.Datetime.now() - timedelta(minutes=15)
        self._start_day(user, start - timedelta(minutes=30))
        out = 10.0 + 500 / 111_320.0
        fixes = [(10.0, 0, 0.0), (10.00002, 300, 0.0), (out, 330, 3.0),
                 (10.00001, 350, 0.0), (10.00003, 600, 0.0)]
        Ping = self.env['lab.location.ping']
        Ping.with_user(user).record([
            {'latitude': lat, 'longitude': 76.0, 'accuracy_m': 7, 'speed_kmh': speed,
             'ts': fields.Datetime.to_string(start + timedelta(seconds=seconds))}
            for lat, seconds, speed in fixes])
        [ex] = Ping.with_user(user).get_live_map()['executives']
        self.assertNotIn(round(out, 6), [round(p[0], 6) for leg in ex['legs'] for p in leg])
        self.assertLess(ex['km'], 0.1, "500 m out and back in 20 s is no distance")
        self.assertTrue(Ping.sudo().search_count([('user_id', '=', user.id), ('latitude', '>', 10.004)]),
                        "the fix itself stays stored")

    def test_a_phone_lying_still_is_not_a_walk_round_the_house(self):
        """A phone on a table all afternoon (2026-11-07): a heartbeat every five
        minutes, and now and then a burst of fixes every 10-20 s, 100-190 m away,
        reading 0.0-0.6 km/h of itself, back beside the table a minute later -
        drawn, walks and a ride round the house. Such a run is dropped; a walk, a
        ride, a phone settling somewhere new and the latest fixes are not."""
        t0 = fields.Datetime.now() - timedelta(hours=1)
        drop = location_live.drop_wander
        home = [at(t0, 0, 0), at(t0, 300, 3), at(t0, 600, 0)]
        burst = [at(t0, 864, 97, speed=0.1), at(t0, 874, 186), at(t0, 887, 135, speed=0.6, motion='still')]
        back = [at(t0, 903, 4, speed=0.4, motion='still'), at(t0, 1200, 2)]
        self.assertEqual(drop(home + burst + back), home + back)
        self.assertEqual(drop(home + burst[:2]), home + burst[:2], "the latest fixes: no way back to judge yet")
        # where the phone stood is where the stay began, not the last fix kept: a
        # 46 m wander kept, the phone's true place after it is no wander
        creep = home + [at(t0, 900, 46, speed=0.1), at(t0, 950, -11, speed=0.1), at(t0, 1000, 40, speed=0.1)]
        self.assertEqual(drop(creep), creep)
        errand = home + [at(t0, 700, 120, speed=4.5), at(t0, 800, 2, speed=4.5)]
        self.assertEqual(drop(errand), errand, "a walk reads its pace")
        ride = home + [at(t0, 620, 150, motion='vehicle'), at(t0, 640, 3, motion='vehicle')]
        self.assertEqual(drop(ride), ride, "0.0 while the sensors say vehicle is no reading")
        moved = home + [at(t0, 900, 120, speed=0.1), at(t0, 1200, 122, speed=0.1), at(t0, 1500, 121, speed=0.1)]
        self.assertEqual(drop(moved), moved, "settled somewhere new and never came back")
        far = home + [at(t0, 864, 450, speed=0.1), at(t0, 903, 4, speed=0.1)]
        self.assertEqual(drop(far), far, "beyond WANDER_M is for the other rules")
        # a "ride" of two fixes between two heartbeats by the house: 84 m out at a
        # claimed 19.4 km/h, back 38 s later at 31.7, standing there five minutes on
        lone = home + [at(t0, 813, 84, speed=19.4), at(t0, 851, 3, speed=31.7), at(t0, 1157, 1)]
        self.assertEqual(drop(lone), home + [lone[-1]])
        rode = home + [at(t0, 813, 84, speed=19.4), at(t0, 851, 3, speed=31.7), at(t0, 861, 90, speed=30.0)]
        self.assertEqual(drop(rode), rode, "no heartbeat after it: the phone rode on")
        sensed = home + [at(t0, 813, 84, speed=19.4, motion='vehicle'), at(t0, 851, 3, speed=31.7),
                         at(t0, 1157, 1)]
        self.assertEqual(drop(sensed), sensed, "the sensors said vehicle")
        # the steps the phone read itself standing at both ends of are no walk...
        wobble = home + [at(t0, 690, 57, speed=0.1), at(t0, 760, 4, speed=0.1), at(t0, 850, 50, speed=0.1)]
        self.assertEqual(letters(location_live.classify_modes(wobble)), '......')
        self.assertEqual(location_live.mode_km(wobble)['total'], 0.0)
        walked = home + [at(t0, 690, 57, speed=3.5), at(t0, 760, 4, speed=4.0)]
        self.assertEqual(letters(location_live.classify_modes(walked)), '...FF')
        # ...but 650 m in five minutes between two stops on a ride is a drive
        stop_go = [at(t0, 20 * i, 166 * i, speed=30.0) for i in range(5)] + [
            at(t0, 100, 670, speed=0.2), at(t0, 400, 1320, speed=0.9)] + [
            at(t0, 400 + 20 * i, 1320 + 166 * i, speed=30.0) for i in range(1, 4)]
        self.assertNotEqual(location_live.classify_modes(stop_go)[6], 'still')

    def test_a_phone_left_at_home_is_one_place_on_the_map(self):
        """The same afternoon through the map: one place, no line, no km. (A fix under
        MIN_MOVE_METRES from the last is stored only a heartbeat on: five minutes.)"""
        user = self.exec_user
        start = fields.Datetime.now() - timedelta(minutes=60)
        self._start_day(user, start - timedelta(minutes=5))
        path = [(10.0 + metres / 111_320.0, 76.0, seconds, speed) for metres, seconds, speed in (
            (0, 0, 0.0), (14, 300, 0.0), (46, 600, 0.1), (-11, 650, 0.1), (40, 700, 0.1), (2, 1000, 0.0),
            (97, 1264, 0.1), (186, 1274, 0.0), (135, 1287, 0.6), (18, 1303, 0.4), (111, 1314, 0.0),
            (16, 1333, 0.2), (5, 1640, 0.0), (84, 1853, 19.4), (3, 1891, 31.7), (1, 2197, 0.0))]
        self._pings(user, start, path)
        [ex] = self.env['lab.location.ping'].with_user(user).get_live_map()['executives']
        self.assertEqual({(round(p[0], 6), round(p[1], 6)) for leg in ex['legs'] for p in leg}, {(10.0, 76.0)})
        self.assertEqual(ex['km'], 0.0)

    def test_a_browsers_heartbeat_on_waking_is_not_where_the_phone_is(self):
        """A phone's browser, locked in a pocket between two clinics (2026-11-09 to
        11): on waking, its recorder's heartbeat repeats the place the page went
        dark at, stamped now, and the true fix follows a second later, kilometres on.
        The heartbeat is dropped and the true fix follows the one before the silence;
        the app, a still phone whose position jumped out and back, and a heartbeat
        with nothing yet to contradict it are left alone."""
        t0 = fields.Datetime.now() - timedelta(hours=2)
        drop = location_live.drop_stale

        def web(point):
            return point[:7] + ('browser',) + point[8:]

        def derived(point, prev):
            # as location_ping.record stores a fix that came with no speed of its own
            return point[:3] + (round(location_live._step(prev, point)[2], 1),) + point[4:]

        before = web(at(t0, 0, 0))
        beat = web(at(t0, 842, 4, speed=2.0, heading=313.0))        # the place of `before`, 14 min on
        true = derived(web(at(t0, 843, 4600)), beat)                # 4.6 km on, one second later
        again = web(at(t0, 1700, 4610))                             # the next waking's heartbeat: there
        self.assertGreater(true[3], 10000, "the server read the jump as a speed")
        kept = drop([before, beat, true, again])
        self.assertEqual([p[0] for p in kept], [before[0], true[0], again[0]])
        self.assertEqual(kept[1][3], round(location_live._step(before, true)[2], 1),
                         "the speed is worked out from the fix before the silence")
        self.assertEqual(kept[1][:3] + kept[1][4:], true[:3] + true[4:])
        # through the rest of the rules: the true fix stays, a stretch nobody recorded
        points = location_live.drop_impossible(kept)
        self.assertEqual(len(points), 3)
        self.assertEqual(letters(location_live.classify_modes(points)), '.B.')
        self.assertAlmostEqual(location_live.mode_km(points)['travel'], 4.6, places=1)
        # ...where before the heartbeat stood and the true fix went as an impossible jump
        self.assertEqual(len(location_live.drop_impossible([before, beat, true])), 2)
        # the same fixes from the app: its fixes carry the time the phone took them
        app = [at(t0, 0, 0), at(t0, 842, 4), at(t0, 843, 4600), at(t0, 1700, 4610)]
        self.assertEqual(drop(app), app)
        # a phone standing still whose position jumped out and came back
        jumped = [before, beat, true, web(at(t0, 900, 2))]
        self.assertEqual(drop(jumped), jumped)
        # the fix after it not borne out: somewhere else again, faster than any road
        wild = [before, beat, true, web(at(t0, 850, 9000))]
        self.assertEqual(drop(wild), wild)
        # the latest fixes: a silence longer than a page awake leaves decides...
        self.assertEqual([p[0] for p in drop([before, beat, true])], [before[0], true[0]])
        # ...and a heartbeat on time (the page was awake) is believed until there is more
        on_time = web(at(t0, 320, 4))
        self.assertEqual(drop([before, on_time, derived(web(at(t0, 321, 4600)), on_time)])[1], on_time)
        # a real fix some way on, at a pace a road allows, is a ride
        ride = [before, beat, web(at(t0, 902, 800)), web(at(t0, 960, 1600))]
        self.assertEqual(drop(ride), ride)
        near = [before, beat, web(at(t0, 843, 70)), web(at(t0, 1700, 75))]
        self.assertEqual(drop(near), near, "70 m in a second is the GPS settling, not a journey")

    def test_the_apps_heartbeat_with_location_off_is_not_where_the_phone_is(self):
        """Location switched off for three hours (2026-12-05): the app's heartbeat
        repeats the place it was switched off at, stamped now, and the first fix with
        Location back on is at home 16 km away, 19 s after the last heartbeat. The
        heartbeats go, the way home is a stretch nobody recorded; the same fixes with
        no switch said, heartbeats the phone is found at again, a ride on from there
        and a day that ends with Location off are left as they were."""
        t0 = fields.Datetime.now() - timedelta(hours=5)
        before = at(t0, 0, 0, speed=0.4, motion='foot')
        beats = [at(t0, 360 + 300 * i, 6) for i in range(36)]
        last = 360 + 300 * 35
        home = at(t0, last + 19, 16000, motion='still')
        off = ((t0 + timedelta(seconds=70), t0 + timedelta(seconds=last + 6)),)
        fixes = [before] + beats + [home]
        drop = location_live.drop_blind_beats
        kept = drop(fixes, off)
        self.assertEqual(kept, [before, home])
        points = location_live.drop_impossible(kept)
        self.assertEqual(points, [before, home], "standing at home after three hours silent is no drift")
        self.assertAlmostEqual(location_live.mode_km(points)['blind'], 16.0, places=1)
        # ...where before the heartbeats stood and the way home went as an impossible jump
        self.assertEqual(location_live.drop_impossible(fixes)[-1], beats[-1])
        self.assertEqual(drop(fixes, ()), fixes, "no switch said: nothing changes")
        near = [before] + beats + [at(t0, last + 60, 20, motion='still')]
        self.assertEqual(drop(near, off), near, "found where it stood")
        ride = [before] + beats + [at(t0, last + 120, 1500, speed=40.0, motion='vehicle')]
        self.assertEqual(drop(ride, off), ride, "on from there at a pace a road allows")
        self.assertEqual(drop([before] + beats, ((off[0][0], None),)), [before] + beats)
        # a still phone 470 m on after four minutes is still a drift
        stand, drift = at(t0, 0, 0, speed=0.2, motion='still'), at(t0, 240, 470, speed=0.1, motion='still')
        self.assertEqual(location_live.drop_impossible([stand, drift]), [stand])

    def test_the_day_leaves_out_the_heartbeats_of_a_location_switched_off(self):
        """The same through the day's trail: the switch as the app told it."""
        user = self.exec_user
        Ping = self.env['lab.location.ping'].sudo()
        day = Ping._today_for(user)
        t0 = fields.Datetime.now() - timedelta(hours=5)
        north = lambda metres: 10.0 + metres / 111_320.0        # noqa: E731
        rows = [(0, 0, 0.4, 'foot')] + [(360 + 300 * i, 6, 0.0, None) for i in range(36)] \
            + [(360 + 300 * 35 + 19, 16000, 0.0, 'still')]
        for seconds, metres, speed, motion in rows:
            Ping.create({'user_id': user.id, 'date': day, 'source': 'app', 'latitude': north(metres),
                         'longitude': 76.0, 'accuracy_m': 10, 'speed_kmh': speed, 'motion': motion,
                         'ts': t0 + timedelta(seconds=seconds)})
        self.assertEqual(len(Ping._day_points(user, day)), 1 + 36, "the way home dropped as a jump")
        self.env['lab.location.event'].sudo()._record(user, [
            {'kind': 'location_off', 'ts': fields.Datetime.to_string(t0 + timedelta(seconds=70))},
            {'kind': 'location_on', 'ts': fields.Datetime.to_string(t0 + timedelta(seconds=360 + 300 * 35 + 6))}])
        points = Ping._day_points(user, day)
        self.assertEqual([round(p[1], 4) for p in points], [round(north(0), 4), round(north(16000), 4)])
        self.assertAlmostEqual(Ping._trail_split_for(user, day)['travel'], 16.0, places=1)

    def test_the_map_goes_where_a_browser_woke_up(self):
        """The same through the map: a clinic 7 km off the line between the fix before
        the silence and the one after the visit is on the trail and in the km."""
        user = self.exec_user
        start = fields.Datetime.now() - timedelta(hours=3)
        self._start_day(user, start - timedelta(minutes=5))
        north = lambda metres: 10.0 + metres / 111_320.0        # noqa: E731
        east = lambda metres: 76.0 + metres / 109_640.0         # noqa: E731
        fixes = [(north(0), east(0), 0, None),
                 # the page asleep 23 min; the heartbeat, then the clinic 7 km south-west
                 (north(30), east(0), 1391, None), (north(-5800), east(-4200), 1587, None),
                 (north(-5745), east(-4215), 1808, 3.9),
                 # asleep again; on waking at the next clinic the page is reloaded: no heartbeat
                 (north(-2500), east(-4800), 3380, None), (north(-2500), east(-4800), 3700, None)]
        Ping = self.env['lab.location.ping']
        Ping.with_user(user).record([
            {'latitude': lat, 'longitude': lon, 'accuracy_m': 12,
             'ts': fields.Datetime.to_string(start + timedelta(seconds=seconds)),
             **({'speed_kmh': speed} if speed is not None else {})}
            for lat, lon, seconds, speed in fixes])
        self.assertEqual(Ping.sudo().search_count([('user_id', '=', user.id), ('source', '=', 'browser')]), 6)
        [ex] = Ping.with_user(user).get_live_map()['executives']
        drawn = {(round(p[0], 4), round(p[1], 4)) for leg in ex['legs'] for p in leg}
        self.assertIn((round(north(-5800), 4), round(east(-4200), 4)), drawn, "the clinic is on the map")
        there = location_live.metres_between(north(30), east(0), north(-5800), east(-4200))
        on = location_live.metres_between(north(-5745), east(-4215), north(-2500), east(-4800))
        self.assertAlmostEqual(ex['km'], (there + on) / 1000.0, delta=0.2)
        straight = location_live.metres_between(north(30), east(0), north(-2500), east(-4800))
        self.assertGreater(ex['km'], straight / 1000.0 + 4.0, "not the line that cut straight past it")

    def test_a_batch_writes_the_last_fix_forward_only(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=10)
        self._start_day(user, now - timedelta(minutes=30))
        self._pings(user, now, [(10.0, 76.0, 0, 30.0), (10.001, 76.0, 60, 25.0)])
        me = user.sudo()
        self.assertEqual((me.fw_last_lat, me.fw_last_speed), (10.001, 25.0))
        first_seen = me.fw_last_ping_at
        # a late batch from before does not move the position back
        self._pings(user, now - timedelta(minutes=5), [(9.9, 76.0, 0, 5.0)])
        self.assertEqual((me.fw_last_lat, me.fw_last_ping_at), (10.001, first_seen))
        ping = self.env['lab.location.ping'].sudo().search(
            [('user_id', '=', user.id)], order='ts desc', limit=1)
        self.assertEqual(ping.speed_kmh, 25.0, "the phone's own speed is kept")

    def test_speed_is_derived_when_the_phone_gives_none_and_flags_the_limit(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=5)
        self._start_day(user, now - timedelta(minutes=30))
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.speed_limit', '40')
        # 1 km in 60 s = 60 km/h, no speed sent - twice: one such step is a GPS
        # error as often as a hurry, the second in a row is a verdict (2026-10-26)
        self._pings(user, now, [(10.0, 76.0, 0, None), (10.0 + 1000 / 111_320.0, 76.0, 60, None),
                                (10.0 + 2000 / 111_320.0, 76.0, 120, None)])
        first, second = self.env['lab.location.ping'].sudo().search(
            [('user_id', '=', user.id)], order='ts desc', limit=2).sorted('ts')
        self.assertAlmostEqual(first.speed_kmh, 60.0, delta=1.0)
        self.assertFalse(first.overspeed, "one derived step over the limit is not a verdict")
        self.assertTrue(second.overspeed, "the second in a row is")
        self.assertEqual(self.env['lab.location.ping'].sudo()._day_summary(
            user, second.date)['overspeed_count'], 1)
        # a speed the phone itself read over the limit counts at once - when the
        # ground covered bears it out, and never past what a two-wheeler can do
        Ping = self.env['lab.location.ping']
        self._pings(user, now + timedelta(seconds=180), [(10.0 + 3000 / 111_320.0, 76.0, 0, 55.0)])
        self.assertTrue(Ping.sudo().search([('user_id', '=', user.id)], order='ts desc', limit=1).overspeed,
                        "55 km/h read, 60 km/h covered")
        self._pings(user, now + timedelta(seconds=240), [(10.0 + 3100 / 111_320.0, 76.0, 0, 70.0)])
        self.assertFalse(Ping.sudo().search([('user_id', '=', user.id)], order='ts desc', limit=1).overspeed,
                         "70 km/h read over 100 m in a minute: the GPS velocity glitched")
        self._pings(user, now + timedelta(seconds=300), [(10.0 + 4100 / 111_320.0, 76.0, 0, 131.0)])
        self.assertFalse(Ping.sudo().search([('user_id', '=', user.id)], order='ts desc', limit=1).overspeed,
                         "131 km/h is no two-wheeler, whatever the GPS says")

    def test_the_trail_notices_arrival_and_leaving(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=20)
        self._start_day(user, now - timedelta(minutes=30))
        clinic = self.env['res.partner'].create({
            'name': 'Live Clinic', 'is_clinic': True,
            'partner_latitude': 10.05, 'partner_longitude': 76.05, 'visit_radius_m': 200})
        day = self.env['lab.location.ping']._today_for(user)
        visit = self.env['lab.visit'].sudo().create({
            'partner_id': clinic.id, 'user_id': user.id, 'date': day})
        # on the way: nothing yet
        self._pings(user, now, [(10.0, 76.0, 0, 30.0)])
        self.assertFalse(visit.auto_arrived_at)
        # standing at the clinic while the visit is still only planned
        self._pings(user, now + timedelta(minutes=2), [(10.0501, 76.05, 0, 0.0)])
        self.assertTrue(visit.auto_arrived_at, "the phone inside the radius is noticed")
        state = self.env['lab.my.day'].with_user(user).tracking_state()
        self.assertEqual([n['kind'] for n in state['nudges']], ['arrived'])
        self.assertEqual(state['nudges'][0]['visit_id'], visit.id)
        self.assertIn('km_today', state)
        # they check in; later the phone walks 500 m away while the visit is open
        visit.with_user(user).do_check_in(10.0501, 76.05)
        self.assertEqual(visit.state, 'open')
        self._pings(user, now + timedelta(minutes=10), [(10.0501 + 500 / 111_320.0, 76.05, 0, 4.0)])
        self.assertTrue(visit.auto_left_at)
        state = self.env['lab.my.day'].with_user(user).tracking_state()
        self.assertEqual([n['kind'] for n in state['nudges']], ['left'])
        # back inside: it was a walk to the car, not a departure
        self._pings(user, now + timedelta(minutes=12), [(10.0502, 76.05, 0, 1.0)])
        self.assertFalse(visit.auto_left_at)

    def test_a_long_stop_away_from_clinics_is_a_halt_and_a_clinic_is_not(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=60)
        self._start_day(user, now - timedelta(minutes=30))
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.halt_minutes', '10')
        clinic = self.env['res.partner'].create({
            'name': 'Halt Clinic', 'is_clinic': True,
            'partner_latitude': 10.2, 'partner_longitude': 76.2, 'visit_radius_m': 200})
        day = self.env['lab.location.ping']._today_for(user)
        self.env['lab.visit'].sudo().create({'partner_id': clinic.id, 'user_id': user.id, 'date': day})
        # 15 minutes still at a tea shop (heartbeats every 5 min), then 15 minutes at the clinic
        path = [(10.0, 76.0, s, 0.0) for s in (0, 300, 600, 900)]
        path += [(10.2, 76.2, s, 0.0) for s in (1200, 1500, 1800, 2100)]
        path += [(10.3, 76.3, 2400, 30.0)]
        self._pings(user, now, path)
        halts = self.env['lab.location.halt'].sudo().search([('user_id', '=', user.id)])
        self.assertEqual(len(halts), 1, "the clinic stop is a visit, the tea shop a halt")
        self.assertEqual((halts.latitude, halts.minutes), (10.0, 15))
        self.assertTrue(halts.ended_at)
        # re-reading the day changes nothing
        self.env['lab.location.ping'].sudo()._detect_halts(user, day)
        self.assertEqual(self.env['lab.location.halt'].sudo().search_count([('user_id', '=', user.id)]), 1)
        self.assertEqual(self.env['lab.location.ping'].sudo()._day_summary(user, day)['halt_minutes'], 15)

    def test_a_halt_ends_with_the_day_and_a_stop_at_the_lab_is_no_halt(self):
        """Abdul Latheef ended his day at 13:30 at the lab and at 19:15 the board said
        "stopped 345 min away from any clinic": the stop stayed open after the day, and
        the lab had no pin. Open only while the day runs; gone once the lab is pinned."""
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=60)
        attendance = self._start_day(user, now - timedelta(minutes=30))
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.halt_minutes', '10')
        Ping = self.env['lab.location.ping'].sudo()
        day = Ping._today_for(user)
        self._pings(user, now, [(10.0, 76.0, s, 0.0) for s in (0, 300, 600, 900)])
        halt = self.env['lab.location.halt'].sudo().search([('user_id', '=', user.id)])
        self.assertEqual(len(halt), 1)
        self.assertFalse(halt.ended_at, "the day is running: still there")
        # the day ends: the stop ends with the last fix, whatever the clock says after
        self.env['hr.attendance'].sudo().search(
            [('employee_id.user_id', '=', user.id), ('check_out', '=', False)]).write(
            {'check_out': now + timedelta(seconds=950)})
        Ping._detect_halts(user, day)
        self.assertEqual(halt.ended_at, now + timedelta(seconds=900))
        self.assertEqual(halt.minutes, 15)
        # the lab pinned: the day read again has no halt there
        self.env.company.partner_id.sudo().write({'partner_latitude': 10.0, 'partner_longitude': 76.0})
        Ping._detect_halts(user, day)
        self.assertFalse(halt.exists(), "a stop at the lab is no halt, and it goes")
        self.assertEqual(Ping._day_summary(user, day)['halt_minutes'], 0)

    def test_the_trip_carries_the_trails_km_beside_the_claim(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=30)
        self._start_day(user, now - timedelta(minutes=30))
        day = self.env['lab.location.ping']._today_for(user)
        trip = self.env['lab.trip'].sudo().create({
            'user_id': user.id, 'date': day, 'vehicle': 'bike', 'odo_start': 100, 'odo_end': 110})
        self._pings(user, now, walk(10.0, 76.0, 51, metres_each=100.0, seconds_each=20, speed=18.0))
        self.assertAlmostEqual(trip.gps_km, 5.0, delta=0.2, msg="fifty 100 m steps")
        self.assertGreater(trip.km_variance_pct, 90, "a 10 km claim on a 5 km trail")

    def test_the_live_map_shows_the_team_to_managers_and_only_me_to_me(self):
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=2)
        self._start_day(user, now - timedelta(minutes=30))
        self._pings(user, now, [(10.0, 76.0, 0, 30.0), (10.001, 76.0, 60, 28.0)])
        Ping = self.env['lab.location.ping']
        data = Ping.with_user(self.ops_user).get_live_map()
        mine = next(e for e in data['executives'] if e['user_id'] == user.id)
        self.assertEqual(mine['status'], 'moving')
        self.assertEqual(mine['last']['speed_kmh'], 28.0)
        self.assertEqual(len(mine['legs']), 1)
        self.assertEqual(len(mine['legs'][0]), 2)
        self.assertTrue(mine['on_duty'])
        self.assertIn('tiles', data)
        self.assertIn('lat', data['home'], "somewhere to open on before anybody has a fix")
        self.assertTrue(data['is_today'])
        # the executive: themselves only, and never somebody else
        own = Ping.with_user(user).get_live_map(user_ids=[user.id])
        self.assertEqual([e['user_id'] for e in own['executives']], [user.id])
        with self.assertRaises(AccessError):
            Ping.with_user(user).get_live_map(user_ids=[self.ops_user.id])
        # the desk board carries the live facts
        board = self.env['lab.desk'].with_user(self.ops_user)._field_board(
            Ping._today_for(self.ops_user))
        row = next(r for r in board['rows'] if r['id'] == user.id)
        self.assertEqual(row['live'], 'moving')
        self.assertEqual(row['where'], 'on the road')
        self.assertIsNotNone(row['last_age_s'])

    def test_status_follows_the_age_of_the_last_fix(self):
        Ping = self.env['lab.location.ping']
        now = fields.Datetime.now()
        fresh_moving = (now - timedelta(minutes=1), 10.0, 76.0, 30.0, False, 0, 10)
        fresh_still = (now - timedelta(minutes=1), 10.0, 76.0, 0.0, False, 0, 10)
        old = (now - timedelta(minutes=12), 10.0, 76.0, 30.0, False, 0, 10)
        gone = (now - timedelta(minutes=45), 10.0, 76.0, 30.0, False, 0, 10)
        none = self.env['lab.visit']
        self.assertEqual(Ping._status_of(self.exec_user, fresh_moving, none, True, True, now)[0], 'moving')
        self.assertEqual(Ping._status_of(self.exec_user, fresh_still, none, True, True, now)[0], 'stopped')
        self.assertEqual(Ping._status_of(self.exec_user, old, none, True, True, now)[0], 'stopped')
        self.assertEqual(Ping._status_of(self.exec_user, gone, none, True, True, now)[0], 'offline')
        self.assertEqual(Ping._status_of(self.exec_user, gone, none, False, True, now)[0], 'off')
        self.assertEqual(Ping._status_of(self.exec_user, None, none, True, True, now)[0], 'offline')
        self.assertEqual(Ping._status_of(self.exec_user, None, none, False, True, now)[0], 'off')
        self.assertEqual(Ping._status_of(self.exec_user, fresh_moving, none, True, False, now)[0], 'off')

    def test_the_cron_reads_the_phones_that_went_quiet(self):
        """Halts used to be re-detected on every read of the live map; the batch
        that arrives does it now, and the five-minute cron does the rest - for the
        on-duty phones and for anyone with a halt still open. (2026-10-21)"""
        user = self.exec_user
        now = fields.Datetime.now() - timedelta(minutes=60)
        self._start_day(user, now - timedelta(minutes=30))
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.halt_minutes', '10')
        # fifteen minutes parked, then silence: the batch opened the halt...
        self._pings(user, now, [(10.0, 76.0, s, 0.0) for s in (0, 300, 600, 900)])
        halts = self.env['lab.location.halt'].sudo().search([('user_id', '=', user.id)])
        self.assertEqual(len(halts), 1)
        self.assertFalse(halts.ended_at, "still there as far as the trail knows")
        # ...and the cron, with nothing new, changes nothing (idempotent)
        self.env['lab.location.ping']._cron_close_halts()
        self.assertEqual(self.env['lab.location.halt'].sudo().search_count([('user_id', '=', user.id)]), 1)
        # the phone moves on (2 km in the five minutes since: a ride, not a jump the
        # trail would refuse); the read of the map no longer detects anything, the cron does
        self._pings(user, now + timedelta(minutes=20), [(10.018, 76.0, 0, 30.0)])
        self.env['lab.location.ping']._cron_close_halts()
        halts = self.env['lab.location.halt'].sudo().search([('user_id', '=', user.id)])
        self.assertEqual(len(halts), 1)
        self.assertTrue(halts.ended_at, "the halt was closed")
        self.assertEqual(halts.minutes, 15)
