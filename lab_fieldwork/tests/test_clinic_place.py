# -*- coding: utf-8 -*-
"""Where a clinic is, learnt from its visits (client, 2026-12-15).

Three things asked together: a stop where a visit was started or finished is time at
the clinic and never "stopped away from any clinic" (one clinic in a thousand was
pinned, so an hour inside a clinic read as a halt); a visit made far from where the
same clinic was visited before warns the executive and is recorded all the same; and
a clinic whose last five visits agree on a spot is pinned there.
"""
from datetime import timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from ..models import location_live
from ..models.clinic_place import middle, together

LAT, LON = 11.2, 76.2


def north(metres, lat=LAT):
    return lat + metres / 111_320.0


@tagged('post_install', '-at_install')
class TestClinicPlace(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env(su=True)
        ref = env.ref
        cls.exec_user = env['res.users'].create({
            'login': 'cp_exec', 'name': 'CP Exec', 'tz': 'Asia/Kolkata',
            'group_ids': [(4, ref('lab_fieldwork.group_fieldwork_executive').id),
                          (4, ref('base.group_user').id)]})
        cls.other_exec = env['res.users'].create({
            'login': 'cp_exec2', 'name': 'CP Other', 'tz': 'Asia/Kolkata',
            'group_ids': [(4, ref('lab_fieldwork.group_fieldwork_executive').id),
                          (4, ref('base.group_user').id)]})
        cls.manager = env['res.users'].create({
            'login': 'cp_manager', 'name': 'CP Manager', 'tz': 'Asia/Kolkata',
            'group_ids': [(4, ref('lab_fieldwork.group_fieldwork_ops_manager').id),
                          (4, ref('base.group_user').id)]})
        cls.employee = env['hr.employee'].create({
            'name': 'CP Exec', 'user_id': cls.exec_user.id, 'company_id': env.company.id})
        params = env['ir.config_parameter']
        params.set_str('lab_fieldwork.track_live', 'True')
        params.set_str('lab_fieldwork.halt_minutes', '10')
        for key in ('usual_place_warn_m', 'pin_after_visits', 'pin_within_m', 'place_check'):
            params.search([('key', '=', 'lab_fieldwork.%s' % key)]).unlink()     # the defaults
        cls.Ping = env['lab.location.ping']
        cls.Live = env['lab.field.live']
        cls.Visit = env['lab.visit']
        cls.clinic = env['res.partner'].create({'name': 'CP Clinic', 'is_clinic': True})

    def setUp(self):
        super().setUp()
        # 11:00 in Kolkata on the real date (see TestFieldLive.setUp)
        self.day = fields.Date.context_today(self.exec_user)
        self._freezer = freeze_time(self.day.strftime('%Y-%m-%d') + ' 05:30:00')
        self._freezer.start()
        self.addCleanup(self._freezer.stop)
        self.now = fields.Datetime.now()

    # ------------------------------------------------------------- fixtures
    def _on_duty(self, hours_ago=3):
        return self.env['hr.attendance'].sudo().create({
            'employee_id': self.employee.id, 'check_in': self.now - timedelta(hours=hours_ago)})

    def _stand(self, from_minutes_ago, minutes, lat, lon):
        """The phone still at one spot: a heartbeat every five minutes."""
        start = self.now - timedelta(minutes=from_minutes_ago)
        return self.Ping.with_user(self.exec_user).record([
            {'latitude': lat, 'longitude': lon, 'speed_kmh': 0.0, 'accuracy_m': 10,
             'ts': fields.Datetime.to_string(start + timedelta(minutes=m))}
            for m in range(0, minutes + 1, 5)])

    def _ride(self, minutes_ago, lat, lon, speed=30.0):
        return self.Ping.with_user(self.exec_user).record([
            {'latitude': lat, 'longitude': lon, 'speed_kmh': speed, 'accuracy_m': 10,
             'ts': fields.Datetime.to_string(self.now - timedelta(minutes=minutes_ago))}])

    def _made(self, clinic, days_ago, lat, lon, out=None, user=None, minutes=20):
        """A visit already made: started at (lat, lon), finished at `out` (the same
        spot unless said; False = closed by the end-of-day job, no position)."""
        when = self.now - timedelta(days=days_ago, hours=1)
        out = (lat, lon) if out is None else out
        vals = {'partner_id': clinic.id, 'user_id': (user or self.exec_user).id,
                'date': self.day - timedelta(days=days_ago), 'state': 'done', 'outcome': 'absent',
                'check_in': when, 'check_out': when + timedelta(minutes=minutes),
                'gps_lat': lat, 'gps_lon': lon}
        if out:
            vals.update(out_gps_lat=out[0], out_gps_lon=out[1])
        return self.Visit.create(vals)

    def _planned(self, clinic=None):
        return self.Visit.with_user(self.exec_user).create({
            'partner_id': (clinic or self.clinic).id, 'date': self.day})

    def _halts(self):
        return self.env['lab.location.halt'].sudo().search(
            [('user_id', '=', self.exec_user.id)], order='started_at')

    def _me(self):
        board = self.Live.with_user(self.manager).get_board()
        return next(ex for ex in board['executives'] if ex['user_id'] == self.exec_user.id)

    # ------------------------------------------- a stop at a clinic is no halt
    def test_the_stops_of_a_trail_and_the_one_it_ends_in(self):
        t0 = self.now - timedelta(hours=2)
        point = lambda minute, lat, speed=0.0: (t0 + timedelta(minutes=minute), lat, LON, speed)   # noqa: E731
        trail = [point(m, LAT) for m in (0, 5, 10, 15)] + [point(17, north(600), 30.0)] \
            + [point(m, north(900)) for m in (20, 25)]
        found, tail = location_live.find_stops(trail, timedelta(minutes=10))
        self.assertEqual([(s - t0, e - t0) for s, e, _lat, _lon in found],
                         [(timedelta(0), timedelta(minutes=15))])
        self.assertEqual((tail[0] - t0, tail[3] - t0), (timedelta(minutes=20), timedelta(minutes=25)),
                         "the stop the trail ends in is handed over, however short")
        self.assertEqual(location_live.find_stops(trail[:1], timedelta(minutes=10)), ([], None))

    def test_standing_where_a_visit_was_started_is_no_halt(self):
        """The day this was asked about: 73 minutes "stopped away from any clinic",
        45 m from two clinics the executive had checked in at - neither pinned."""
        self._on_duty()
        tea, door = (LAT, LON), (north(2000), LON)
        self._stand(150, 15, *tea)              # a tea shop on the way
        self._stand(110, 30, *door)             # the clinic's door (40 min later: 2 km at a walk's pace)
        self._ride(75, north(2600), LON)        # off again
        halts = self._halts()
        self.assertEqual(halts.mapped('minutes'), [15, 30], "nobody has said yet that this is a clinic")
        # the visit: started two minutes after getting there, closed a minute later
        visit = self._planned()
        visit.sudo().write({'state': 'done', 'outcome': 'absent',
                            'check_in': self.now - timedelta(minutes=108),
                            'check_out': self.now - timedelta(minutes=107),
                            'gps_lat': north(2010), 'gps_lon': LON,
                            'out_gps_lat': north(2010), 'out_gps_lon': LON})
        self.assertFalse(self.clinic.is_geolocated, "still not a clinic on the map")
        self.Ping.sudo()._detect_halts(self.exec_user, self.day)
        halts = self._halts()
        self.assertEqual(halts.mapped('minutes'), [15], "the half hour at the clinic's door is no halt")
        self.assertAlmostEqual(halts.latitude, LAT, places=5)
        self.assertEqual(self.Ping.sudo()._day_summary(self.exec_user, self.day)['halt_minutes'], 15)
        # ... and Field Live counts it as time at the clinic, once
        me = self._me()
        self.assertEqual(me['halt_minutes'], 15)
        self.assertEqual([s['name'] for s in me['stays']], ['CP Clinic'])
        split = me['split']
        self.assertEqual((split['stopped'], split['clinic']), (15, 30),
                         "the visit was a minute; the half hour there is the clinic's")
        stays = [b for b in me['bands'] if b['kind'] == 'stay']
        self.assertEqual([(b['to_epoch'] - b['from_epoch']) // 60 for b in stays], [2, 27],
                         "drawn where no visit was open: before the check-in and after the check-out")
        self.assertTrue(all('CP Clinic' in b['label'] for b in stays))
        self.assertEqual(split['road'], split['duty'] - 30 - 15 - split['unrecorded'])

    def test_a_stop_far_from_the_check_in_is_still_a_halt_and_not_clinic_time(self):
        """Checked in, then gone - the visit left open: the stop three kilometres on
        is a halt, and its minutes are not the clinic's as well."""
        self._on_duty()
        visit = self._planned()
        visit.sudo().write({'state': 'open', 'check_in': self.now - timedelta(minutes=60),
                            'gps_lat': LAT, 'gps_lon': LON})
        self._stand(40, 20, north(3000), LON)
        self._ride(19, north(3400), LON)
        halts = self._halts()
        self.assertEqual(halts.mapped('minutes'), [20], "far from where the visit was started")
        split = self._me()['split']
        self.assertEqual((split['stopped'], split['clinic']), (20, 40),
                         "an hour of visit, twenty minutes of it stopped somewhere else")

    def test_a_pinned_clinic_and_the_lab_stay_what_they_were(self):
        self._on_duty()
        pinned = self.env['res.partner'].sudo().create({
            'name': 'CP Pinned', 'is_clinic': True,
            'partner_latitude': north(2000), 'partner_longitude': LON})
        self._planned(pinned)                   # planned only: no check-in at all
        self._stand(100, 20, north(2000), LON)
        self._ride(75, north(2600), LON)
        self.assertFalse(self._halts(), "inside a pinned clinic's radius, as before")
        self.assertEqual([s['name'] for s in self._me()['stays']], ['CP Pinned'])
        zones = self.Ping.sudo()._clinic_zones(self.exec_user, self.day)
        self.assertEqual(len(zones), 1 + int(bool(self.env.company.partner_id.partner_latitude)))
        self.assertEqual(len(self.Ping.sudo()._clinic_zones(self.exec_user, self.day, lab=False)), 1)

    def test_standing_at_a_clinic_reads_at_a_clinic_with_no_visit_open(self):
        Ping = self.Ping.sudo()
        zones = [(LAT, LON, 300.0, 'CP Clinic')]
        none = self.Visit.browse()
        fix = lambda lat, speed: (self.now - timedelta(minutes=1), lat, LON, speed, False, 0.0, 10.0, 'app', None, 0.0)   # noqa: E731
        status = lambda last, **kw: Ping._status_of(self.exec_user, last, none, True, True, self.now, **kw)[0]   # noqa: E731
        self.assertEqual(status(fix(north(50), 0.0), zones=zones), 'at_clinic')
        self.assertEqual(status(fix(north(50), 0.0)), 'stopped', "no clinic known there")
        self.assertEqual(status(fix(north(900), 0.0), zones=zones), 'stopped', "away from it")
        self.assertEqual(status(fix(north(50), 30.0), zones=zones), 'moving', "driving past is not being there")

    # --------------------------------------- far from where it was visited before
    def test_a_visit_far_from_the_earlier_ones_warns_and_is_recorded(self):
        self._on_duty()
        for days_ago in (9, 6, 3):
            self._made(self.clinic, days_ago, north(days_ago * 3), LON)
        visit = self._planned()
        answer = visit.do_check_in(latitude=north(2400), longitude=LON)
        self.assertIsInstance(answer, dict)
        self.assertIn('2.4 km', answer['fw_warning'])
        self.assertIn('CP Clinic', answer['fw_warning'])
        self.assertEqual(visit.state, 'open', "warned, never blocked")
        self.assertTrue(visit.usual_far)
        self.assertAlmostEqual(visit.usual_m, 2400, delta=25)
        self.assertIn('2.4 km', visit.place_note)
        self.assertTrue(any('visited before' in (m.body or '') for m in visit.sudo().message_ids))
        # the card on My Day carries the line
        card = next(v for v in self.env['lab.my.day'].with_user(self.exec_user).get_day()['visits']
                    if v['id'] == visit.id)
        self.assertIn('2.4 km', card['place_note'])
        # the same button pressed again (a held tap) says nothing twice
        notes = len(visit.sudo().message_ids)
        self.assertTrue(visit.do_check_in(latitude=north(2400), longitude=LON) is True)
        self.assertEqual(len(visit.sudo().message_ids), notes)
        # finishing back at the clinic is no second warning; finishing far is
        visit.outcome = 'absent'
        self.assertTrue(visit.do_check_out(latitude=north(20), longitude=LON) is True)
        self.assertFalse(visit.out_usual_far)
        self.assertLess(visit.out_usual_m, 50, "measured against the earlier visits, not its own start")

    def test_finishing_far_away_warns_too(self):
        self._on_duty()
        for days_ago in (9, 6, 3):
            self._made(self.clinic, days_ago, LAT, LON)
        visit = self._planned()
        self.assertTrue(visit.do_check_in(latitude=north(30), longitude=LON) is True)
        self.assertFalse(visit.usual_far)
        self.assertFalse(visit.place_note)
        visit.outcome = 'absent'
        answer = visit.do_check_out(latitude=north(5200), longitude=LON)
        self.assertIn('5.2 km', answer['fw_warning'])
        self.assertEqual(visit.state, 'done', "closed all the same")
        self.assertTrue(visit.out_usual_far)
        self.assertIn('Finished 5.2 km', visit.place_note)
        found = self.Visit.search(['|', ('usual_far', '=', True), ('out_usual_far', '=', True)])
        self.assertIn(visit, found, "the list a manager filters")

    def test_the_first_visit_and_a_switched_off_warning_say_nothing(self):
        self._on_duty()
        first = self._planned()
        self.assertTrue(first.do_check_in(latitude=LAT, longitude=LON) is True)
        self.assertEqual((first.usual_m, first.usual_far), (0.0, False), "nothing to compare with yet")
        other = self.env['res.partner'].sudo().create({'name': 'CP Quiet', 'is_clinic': True})
        self._made(other, 3, LAT, LON)
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.usual_place_warn_m', '0')
        visit = self._planned(other)
        self.assertTrue(visit.do_check_in(latitude=north(4000), longitude=LON) is True)
        self.assertFalse(visit.usual_far)
        self.assertAlmostEqual(visit.usual_m, 4000, delta=40, msg="measured all the same")

    def test_one_visit_closed_on_the_road_does_not_move_the_usual_place(self):
        for days_ago in (12, 9, 6):
            self._made(self.clinic, days_ago, LAT, LON)
        self._made(self.clinic, 3, LAT, LON, out=(north(7000), LON))
        place = self.clinic._fw_usual_place()
        self.assertAlmostEqual(place[0], LAT, places=4)
        self.assertEqual(middle([(1.0, 5.0), (2.0, 6.0), (9.0, 7.0)]), (2.0, 6.0))
        self.assertIsNone(together([(LAT, LON), (north(500), LON), (LAT, LON)], 100.0))
        self.assertIsNotNone(together([(LAT, LON), (north(60), LON), (LAT, LON)], 100.0))

    # ------------------------------------------------- the pin, from the visits
    def test_five_visits_at_one_spot_pin_the_clinic(self):
        self._on_duty()
        for days_ago, metres in ((12, 0), (9, 20), (6, 40), (3, 10)):
            self._made(self.clinic, days_ago, north(metres), LON)
        self.assertFalse(self.clinic._fw_pin_from_visits(), "four is not five")
        self.assertFalse(self.clinic.is_geolocated)
        visit = self._planned()
        visit.do_check_in(latitude=north(30), longitude=LON)
        self.assertTrue(self.clinic.is_geolocated, "the fifth visit at the same spot pins it")
        self.assertTrue(self.clinic.fw_pin_auto)
        self.assertAlmostEqual(self.clinic.partner_latitude, north(20), places=4)
        self.assertAlmostEqual(self.clinic.partner_longitude, LON, places=6)
        self.assertTrue(any('Pinned on the map from its visits' in (m.body or '')
                            for m in self.clinic.message_ids))
        self.assertEqual(visit.gps_state, 'ok', "and the visit is judged against it at once")

    def test_visits_that_do_not_agree_pin_nothing(self):
        for days_ago, metres in ((15, 0), (12, 20), (9, 900), (6, 10), (3, 30)):
            self._made(self.clinic, days_ago, north(metres), LON)
        self.assertFalse(self.clinic._fw_pin_from_visits())
        self.assertFalse(self.clinic.is_geolocated)
        # ... nor does a visit finished on the road, however good its start
        other = self.env['res.partner'].sudo().create({'name': 'CP Road', 'is_clinic': True})
        for days_ago in (12, 9, 6, 3):
            self._made(other, days_ago, LAT, LON)
        self._made(other, 1, LAT, LON, out=(north(3000), LON))
        self.assertFalse(other._fw_pin_from_visits())
        # five in a row AFTER the odd one do
        for days_ago in (5, 4):
            self._made(self.clinic, days_ago, north(15), LON, user=self.other_exec)
        self.assertFalse(self.clinic._fw_pin_from_visits(), "the 900 m one is still among the last five")
        for days_ago in (2, 1):
            self._made(self.clinic, days_ago, north(25), LON)
        self.assertTrue(self.clinic._fw_pin_from_visits(), "whoever made them")

    def test_a_pin_set_by_hand_is_never_moved_and_one_from_visits_follows(self):
        self.clinic.write({'partner_latitude': north(5000), 'partner_longitude': LON})
        self.assertFalse(self.clinic.fw_pin_auto)
        for days_ago in (10, 8, 6, 4, 2):
            self._made(self.clinic, days_ago, LAT, LON)
        self.assertFalse(self.clinic._fw_pin_from_visits(), "a person said where it is")
        self.assertAlmostEqual(self.clinic.partner_latitude, north(5000), places=6)
        # a clinic the visits pinned: it does not twitch, and it follows a move
        moving = self.env['res.partner'].sudo().create({'name': 'CP Moving', 'is_clinic': True})
        for days_ago in (30, 28, 26, 24, 22):
            self._made(moving, days_ago, LAT, LON)
        self.assertTrue(moving._fw_pin_from_visits())
        self.assertFalse(moving._fw_pin_from_visits(), "already there")
        self._made(moving, 20, north(40), LON)
        self.assertFalse(moving._fw_pin_from_visits(), "40 m is the same spot: the pin stays")
        self.assertAlmostEqual(moving.partner_latitude, LAT, places=6)
        for days_ago in (10, 8, 6, 4, 2):
            self._made(moving, days_ago, north(1500), LON)
        self.assertTrue(moving._fw_pin_from_visits(), "five in a row somewhere else: the clinic moved")
        self.assertAlmostEqual(moving.partner_latitude, north(1500), places=5)
        self.assertTrue(any('Pin moved' in (m.body or '') for m in moving.message_ids))
        # coordinates typed by hand make it a person's pin again
        moving.write({'partner_latitude': north(1490)})
        self.assertFalse(moving.fw_pin_auto)

    def test_the_rule_can_be_switched_off_and_tuned(self):
        for days_ago in (10, 8, 6, 4, 2):
            self._made(self.clinic, days_ago, LAT, LON)
        params = self.env['ir.config_parameter'].sudo()
        params.set_str('lab_fieldwork.pin_after_visits', '0')
        self.assertFalse(self.clinic._fw_pin_from_visits())
        params.set_str('lab_fieldwork.pin_after_visits', '6')
        self.assertFalse(self.clinic._fw_pin_from_visits(), "six asked, five made")
        settings = self.env['lab.fieldwork.settings'].create({})
        self.assertEqual((settings.fw_usual_place_warn_m, settings.fw_pin_after_visits, settings.fw_pin_within_m),
                         (1000.0, 6, 100.0))
        settings.fw_pin_after_visits = 5
        settings.fw_usual_place_warn_m = 2000.0
        settings.action_save()
        self.assertEqual(params.get_str('lab_fieldwork.usual_place_warn_m'), '2000.0')
        self.assertTrue(self.clinic._fw_pin_from_visits())

    # ------------------------------------------------ the visits already made
    def test_the_history_is_measured_the_way_a_new_visit_is(self):
        first = self._made(self.clinic, 12, LAT, LON)
        near = self._made(self.clinic, 9, north(60), LON)
        far = self._made(self.clinic, 6, north(3000), LON, out=(north(40), LON))
        auto = self._made(self.clinic, 3, north(20), LON, out=False)
        measured, far_count = self.Visit._fw_backfill_place_checks()
        self.assertGreaterEqual(measured, 3)
        self.assertGreaterEqual(far_count, 1)
        self.assertEqual((first.usual_m, first.usual_far), (0.0, False), "the first has nothing before it")
        self.assertAlmostEqual(near.usual_m, 60, delta=5)
        self.assertFalse(near.usual_far)
        self.assertTrue(far.usual_far)
        self.assertFalse(far.out_usual_far, "it finished back at the clinic")
        self.assertGreater(far.usual_m, 2900)
        self.assertEqual((auto.out_usual_m, auto.out_usual_far), (0.0, False), "closed by the job: no position")
        # the same figure the live rule gives for a visit made now
        self._on_duty()
        visit = self._planned()
        visit.do_check_in(latitude=north(3000), longitude=LON)
        again = self.Visit._fw_backfill_place_checks()
        self.assertEqual(again[0], measured + 1)
        self.assertAlmostEqual(visit.usual_m, far.usual_m, delta=60)

    # --------------------------------- a lab that does not check the place of a visit
    def _place_check(self, on):
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.place_check', 'True' if on else 'False')

    def _said_about_distance(self, visit):
        return [m.body for m in visit.sudo().message_ids
                if 'visited before' in (m.body or '') or 'from the clinic' in (m.body or '')]

    def test_with_the_check_off_a_far_visit_says_nothing_and_measures_nothing(self):
        """Client, 2026-12-28: "disable the checking of check in and check out location
        are near"."""
        self._on_duty()
        other = self.env['res.partner'].sudo().create({'name': 'CP Second', 'is_clinic': True})
        for clinic in (self.clinic, other):
            for days_ago in (9, 6, 3):
                self._made(clinic, days_ago, LAT, LON)
        self._place_check(False)
        visit = self._planned()
        self.assertFalse(visit.fw_place_check)
        self.assertTrue(visit.do_check_in(latitude=north(2400), longitude=LON) is True, "no warning to show")
        visit.outcome = 'absent'
        self.assertTrue(visit.do_check_out(latitude=north(8500), longitude=LON) is True)
        self.assertEqual(visit.state, 'done')
        self.assertEqual((visit.usual_m, visit.usual_far, visit.out_usual_m, visit.out_usual_far),
                         (0.0, False, 0.0, False), "not measured")
        self.assertFalse(visit.place_note)
        self.assertFalse(self._said_about_distance(visit))
        # where it was is kept all the same: the map and the trail draw it
        self.assertAlmostEqual(visit.gps_lat, north(2400), places=5)
        self.assertAlmostEqual(visit.out_gps_lat, north(8500), places=5)
        card = next(v for v in self.env['lab.my.day'].with_user(self.exec_user).get_day()['visits']
                    if v['id'] == visit.id)
        self.assertFalse(card['place_note'])
        # switched on again, the next visit is measured as before
        self._place_check(True)
        again = self._planned(other)
        self.assertTrue(again.fw_place_check)
        self.assertIn('2.4 km', again.do_check_in(latitude=north(2400), longitude=LON)['fw_warning'])

    def test_with_the_check_off_finish_asks_for_no_reason_at_a_pinned_clinic(self):
        self._on_duty()
        other = self.env['res.partner'].sudo().create({'name': 'CP Pinned Too', 'is_clinic': True})
        (self.clinic | other).sudo().write({'partner_latitude': LAT, 'partner_longitude': LON})
        # checked: a check-in away from the pin must be explained before Finish
        visit = self._planned(other)
        visit.do_check_in(latitude=north(900), longitude=LON)
        visit.outcome = 'absent'
        with self.assertRaises(UserError):
            visit.do_check_out(latitude=north(900), longitude=LON)
        self.assertEqual(visit.state, 'open')
        # not checked: the same visit closes, and so does a new one - nothing asked, nothing said
        self._place_check(False)
        self.assertTrue(visit.do_check_out(latitude=north(900), longitude=LON) is True)
        self.assertEqual((visit.state, visit.gps_reason), ('done', False))
        fresh = self._planned()
        self.assertTrue(fresh.do_check_in(latitude=north(900), longitude=LON) is True)
        fresh.outcome = 'absent'
        self.assertTrue(fresh.do_check_out(latitude=north(1200), longitude=LON) is True)
        self.assertEqual((fresh.state, fresh.gps_state, fresh.out_gps_state), ('done', 'far', 'far'),
                         "the distance stays on the visit for whoever looks")
        self.assertAlmostEqual(fresh.distance_m, 900, delta=10)
        self.assertFalse(self._said_about_distance(fresh))

    def test_with_the_check_off_the_office_is_not_alerted(self):
        self._on_duty()
        self.clinic.sudo().write({'partner_latitude': LAT, 'partner_longitude': LON})
        visit = self._planned()
        visit.do_check_in(latitude=north(900), longitude=LON)
        visit.write({'outcome': 'absent', 'gps_reason': 'met at the other branch'})
        visit.do_check_out(latitude=north(900), longitude=LON)
        self.assertIn('far', [alert['key'] for alert in self._me()['alerts']])
        self._place_check(False)
        self.assertNotIn('far', [alert['key'] for alert in self._me()['alerts']])

    def test_the_clinic_still_pins_itself_with_the_check_off(self):
        """The pin comes from where the visits were made, not from the check."""
        self._on_duty()
        for days_ago in (12, 9, 6, 3):
            self._made(self.clinic, days_ago, LAT, LON)
        self._place_check(False)
        visit = self._planned()
        visit.do_check_in(latitude=north(15), longitude=LON)
        visit.outcome = 'absent'
        visit.do_check_out(latitude=north(10), longitude=LON)
        self.assertTrue(self.clinic.fw_pin_auto)
        self.assertTrue(self.clinic.is_geolocated)
