# -*- coding: utf-8 -*-
""""No requirement today", marked from the clinic card, and the Clinics tile.

A call that found no work is recorded in one tap - Routine Round, No Requirement
Today, checked in and out at once with the phone's position - and no case is taken
for that clinic that day until the mark is undone. Field Live's tile says how many
of the round's clinics were called at, a clinic visited twice counting once.
(client, 2026-12-20)
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

LAT, LON = 9.98160, 76.57790
FAR_LAT = LAT + 0.02          # about 2.2 km north


@tagged('post_install', '-at_install')
class TestNoRequirementToday(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        exec_groups = [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id])]
        cls.route = cls.env['crm.team'].create({'name': 'NR Route'})
        cls.other_route = cls.env['crm.team'].create({'name': 'NR Elsewhere'})
        cls.exec_user = cls.env['res.users'].create({
            'name': 'NR Exec', 'login': 'fw_nr_exec', 'group_ids': exec_groups})
        cls.other_user = cls.env['res.users'].create({
            'name': 'NR Other', 'login': 'fw_nr_other', 'group_ids': exec_groups})
        cls.manager = cls.env['res.users'].create({
            'name': 'NR Manager', 'login': 'fw_nr_mgr',
            'group_ids': [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_manager').id])]})
        cls.route.user_id = cls.exec_user.id
        cls.other_route.user_id = cls.other_user.id
        cls.route.member_ids = [(4, cls.other_user.id)]   # covers this round too
        cls.clinic = cls.env['res.partner'].create({
            'name': 'NR Clinic', 'is_clinic': True, 'team_id': cls.route.id,
            'partner_latitude': LAT, 'partner_longitude': LON, 'visit_radius_m': 200.0})
        cls.doctor = cls.env['res.partner'].create({
            'name': 'Dr NR', 'parent_id': cls.clinic.id, 'type': 'contact'})
        cls.second = cls.env['res.partner'].create({
            'name': 'NR Second Clinic', 'is_clinic': True, 'team_id': cls.route.id})
        cls.off = cls.env['res.partner'].create({
            'name': 'NR Off Route', 'is_clinic': True, 'team_id': cls.other_route.id})
        params = cls.env['ir.config_parameter'].sudo()
        params.set_str('lab_fieldwork.require_attendance', 'False')

    def setUp(self):
        super().setUp()
        self.Day = self.env['lab.my.day'].with_user(self.exec_user)
        self.today = fields.Date.context_today(self.Day)

    def _mark(self, partner=None, lat=LAT, lon=LON, **kw):
        return self.Day.mark_no_requirement((partner or self.clinic).id, latitude=lat, longitude=lon, **kw)

    def _visit(self, answer):
        return self.env['lab.visit'].sudo().browse(answer['visit_id'])

    def _case(self, user=None, partner=None, **vals):
        return self.env['lab.case'].with_user(user or self.exec_user).create(dict({
            'partner_id': (partner or self.clinic).id, 'received_via': 'clinic',
            'patient': 'NR Patient'}, **vals))

    def _row(self, partner=None):
        self.env.transaction.invalidate_ormcache()
        rows = self.Day.get_clinics()['rows']
        return next(r for r in rows if r['id'] == (partner or self.clinic).id)

    # ------------------------------------------------------------------ the mark
    def test_one_tap_records_a_completed_routine_round_with_no_requirement(self):
        answer = self._mark(note='Met the doctor')
        self.assertEqual(answer['status'], 'done')
        visit = self._visit(answer)
        self.assertEqual(visit.state, 'done')
        self.assertTrue(visit.fw_quick)
        self.assertEqual((visit.purpose, visit.outcome), ('round', 'none'))
        self.assertEqual(visit.purpose_ids.mapped('code'), ['round'])
        self.assertEqual(visit.outcome_ids.mapped('code'), ['none'])
        self.assertTrue(visit.check_in and visit.check_out)
        self.assertEqual(visit.gps_state, 'ok', "checked in where the clinic is")
        self.assertEqual(visit.user_id, self.exec_user)
        self.assertIn('Met the doctor', visit.note)
        self.assertIn('Marked from the clinic', visit.message_ids[:1].body)
        again = self._mark()
        self.assertEqual(again['visit_id'], visit.id, "a second tap is the first one's visit")

    def test_the_visit_on_todays_round_is_the_one_marked(self):
        planned = self.env['lab.visit'].sudo().create({
            'partner_id': self.clinic.id, 'user_id': self.exec_user.id, 'date': self.today,
            'purpose': 'payment'})
        answer = self._mark()
        self.assertEqual(answer['visit_id'], planned.id)
        self.assertEqual((planned.state, planned.purpose, planned.outcome), ('done', 'round', 'none'))
        self.assertEqual(self.env['lab.visit'].sudo().search_count(
            [('partner_id', '=', self.clinic.id), ('date', '=', self.today)]), 1)

    def test_far_from_the_clinic_is_just_recorded_when_the_lab_does_not_check_the_place(self):
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.place_check', 'False')
        answer = self._mark(lat=FAR_LAT)
        self.assertEqual(answer['status'], 'done')
        self.assertFalse(answer.get('warning'))
        visit = self._visit(answer)
        self.assertEqual((visit.state, visit.gps_state, visit.gps_reason), ('done', 'far', False))

    def test_far_from_the_clinic_records_nothing_until_a_reason_is_given(self):
        self.env['ir.config_parameter'].sudo().set_str('lab_fieldwork.place_check', 'True')
        answer = self._mark(lat=FAR_LAT)
        self.assertEqual(answer['status'], 'far')
        self.assertGreater(answer['metres'], 1500)
        self.assertFalse(self.env['lab.visit'].sudo().search(
            [('partner_id', '=', self.clinic.id), ('date', '=', self.today)]),
            "nothing half-made is left on the day")
        answer = self._mark(lat=FAR_LAT, reason='Met the doctor outside')
        visit = self._visit(answer)
        self.assertEqual((visit.state, visit.gps_state), ('done', 'far'))
        self.assertEqual(visit.gps_reason, 'Met the doctor outside')

    def test_a_clinic_that_gave_cases_today_is_not_marked(self):
        self._case(partner=self.doctor)
        with self.assertRaisesRegex(UserError, 'gave 1 case'):
            self._mark()
        self.assertEqual(self._row()['cases_today'], 1)

    def test_a_visit_under_way_with_a_slip_on_it_is_not_marked(self):
        visit = self.env['lab.visit'].browse(self.Day.add_stop(self.clinic.id)).with_user(self.exec_user)
        visit.do_check_in(LAT, LON)
        self.env['lab.case'].with_user(self.exec_user).create({'visit_id': visit.id, 'patient': 'NR Slip'})
        self.env['lab.case'].sudo().search([('visit_id', '=', visit.id)]).write({'date': self.today - timedelta(days=1)})
        with self.assertRaisesRegex(UserError, 'already has'):
            self._mark()

    def test_somebody_who_is_not_a_clinic_nor_on_my_round_is_not_marked(self):
        stranger = self.env['res.partner'].create({'name': 'NR Stranger', 'team_id': self.other_route.id})
        with self.assertRaises(UserError):
            self._mark(partner=stranger)

    # ------------------------------------------------------------------ no case that day
    def test_no_case_for_the_clinic_that_day_by_any_way_in(self):
        self._mark()
        with self.assertRaisesRegex(ValidationError, 'No requirement today'):
            self._case()
        with self.assertRaises(ValidationError, msg="the doctor's card is the same clinic"):
            self._case(partner=self.doctor)
        with self.assertRaises(ValidationError, msg="nor for somebody else on the route"):
            self._case(user=self.other_user)
        # another visit to the clinic today opens no slip
        visit = self.env['lab.visit'].sudo().create({
            'partner_id': self.clinic.id, 'user_id': self.exec_user.id, 'date': self.today,
            'state': 'open', 'check_in': fields.Datetime.now()})
        with self.assertRaisesRegex(UserError, 'undo the mark'):
            visit.with_user(self.exec_user).action_new_case()
        # other clinics, other days, and the office are not held
        self.assertTrue(self._case(partner=self.second))
        self.assertTrue(self._case(date=self.today - timedelta(days=1)))
        self.assertTrue(self._case(user=self.manager))

    # ------------------------------------------------------------------ undo
    def test_undo_takes_the_mark_back_and_cases_can_be_taken_again(self):
        visit = self._visit(self._mark())
        with self.assertRaisesRegex(UserError, 'Only NR Exec'):
            visit.with_user(self.other_user).action_undo_no_requirement()
        visit.with_user(self.exec_user).action_undo_no_requirement()
        self.assertEqual(visit.state, 'cancel')
        self.assertIn('undone', visit.message_ids[:1].body)
        self.assertTrue(self._case(), "a case can be taken again")
        self.assertFalse(self._row()['no_requirement'])

    def test_undo_is_refused_once_money_was_recorded_on_it(self):
        visit = self._visit(self._mark())
        visit.with_user(self.exec_user).write({'collected': 500.0, 'pay_mode': 'online'})
        with self.assertRaisesRegex(UserError, 'cannot be undone'):
            visit.with_user(self.exec_user).action_undo_no_requirement()

    def test_undo_is_for_the_day_itself_unless_a_manager(self):
        visit = self._visit(self._mark())
        visit.write({'date': self.today - timedelta(days=1)})
        with self.assertRaisesRegex(UserError, 'on the day'):
            visit.with_user(self.exec_user).action_undo_no_requirement()
        visit.with_user(self.manager).action_undo_no_requirement()
        self.assertEqual(visit.state, 'cancel')

    # ------------------------------------------------------------------ the card
    def test_the_card_says_when_and_who_and_whether_it_may_be_undone(self):
        row = self._row()
        self.assertFalse(row['no_requirement'])
        self.assertEqual(row['cases_today'], 0)
        self._mark()
        mark = self._row()['no_requirement']
        self.assertTrue(mark['mine'])
        self.assertTrue(mark['time'])
        self.assertTrue(self.env['lab.visit']._fw_no_requirement_on(self.doctor, self.today),
                        "the doctor filed under the clinic is the same clinic")
        self.assertFalse(self._row(self.second)['no_requirement'])


@tagged('post_install', '-at_install')
class TestClinicsTile(TransactionCase):
    """Field Live: clinics called at / clinics on the round, each clinic once."""

    def test_a_clinic_visited_twice_counts_once(self):
        Partner = self.env['res.partner']
        route = self.env['crm.team'].create({'name': 'Tile Route'})
        other = self.env['crm.team'].create({'name': 'Tile Other'})
        a = Partner.create({'name': 'Tile A', 'is_clinic': True, 'team_id': route.id})
        b = Partner.create({'name': 'Tile B', 'is_clinic': True, 'team_id': route.id})
        doctor = Partner.create({'name': 'Dr Tile', 'parent_id': b.id})
        branch = Partner.create({'name': 'Tile Branch', 'is_clinic': True, 'parent_id': a.id})
        c = Partner.create({'name': 'Tile C', 'is_clinic': True, 'team_id': other.id})
        Live = self.env['lab.field.live']
        self.assertEqual(Live._clinics_visited([a.id, a.id, doctor.id, branch.id, c.id], route), (3, 1),
                         "A, B through its doctor, A's branch on A's route; C off it")
        self.assertEqual(Live._clinics_on(route)[route.id], 3)
        self.assertEqual(Live._clinics_visited([], route), (0, 0))

    def test_the_map_lists_each_place_called_at_once(self):
        G = self.env.ref
        user = self.env['res.users'].create({
            'name': 'Tile Exec', 'login': 'fw_tile_exec',
            'group_ids': [(6, 0, [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id])]})
        clinic = self.env['res.partner'].create({'name': 'Tile Map Clinic', 'is_clinic': True})
        day = self.env['lab.location.ping'].sudo()._today_for(user)
        Visit = self.env['lab.visit'].sudo()
        for state in ('done', 'done', 'planned'):
            Visit.create({'partner_id': clinic.id, 'user_id': user.id, 'date': day, 'state': state,
                          'check_in': fields.Datetime.now() if state == 'done' else False})
        data = self.env['lab.location.ping'].sudo().get_live_map(day=fields.Date.to_string(day), user_ids=[user.id])
        [ex] = [e for e in data['executives'] if e['user_id'] == user.id]
        self.assertEqual(ex['visited_partner_ids'], [clinic.id])
        self.assertEqual(ex['visits_done'], 2)
