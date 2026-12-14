# -*- coding: utf-8 -*-
"""A field executive adds a clinic to their own route, and is shown the clinics
of the round it may already be before it is added - proven AS the executive.

(client, 2026-12-14: "Field executive can able to add new Clinic in his route.
Provide a new option for it, not in clinic selection. Check duplicate warning
also if the clinic exists in the same route")
"""
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, tagged

from ..wizard.new_clinic import alike, name_key, phone_keys


@tagged('post_install', '-at_install')
class TestNewClinic(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        G = cls.env.ref
        groups = [G('base.group_user').id, G('lab_fieldwork.group_fieldwork_executive').id]

        def executive(login):
            return cls.env['res.users'].create({
                'name': login.replace('_', ' ').title(), 'login': login,
                'group_ids': [(6, 0, groups)]})

        cls.exec_a = executive('nc_exec_a')
        cls.exec_b = executive('nc_exec_b')
        cls.nobody = executive('nc_exec_nowhere')
        Team = cls.env['crm.team']
        cls.route_a = Team.create({'name': 'NC Hilltown', 'user_id': cls.exec_a.id})
        cls.route_a2 = Team.create({'name': 'NC Lakeside', 'user_id': cls.exec_a.id})
        cls.route_b = Team.create({'name': 'NC Farside', 'user_id': cls.exec_b.id})
        cls.kerala = G('base.state_in_kl')
        cls.tamil = G('base.state_in_tn')
        Partner = cls.env['res.partner']

        def clinic(name, route, **more):
            return Partner.create({'name': name, 'is_clinic': True, 'team_id': route.id, **more})

        cls.philip = clinic('DR. P.C. PHILIP', cls.route_a, city='Hilltown',
                            phone='+91 98470 11111', state_id=cls.kerala.id)
        cls.ansala = clinic('DR ANSALA', cls.route_a, city='Hilltown', state_id=cls.kerala.id)
        cls.city = clinic('CITY DENTAL CLINIC HILLTOWN', cls.route_a, city='Hilltown',
                          phone='0483 2700111, 98470 22222', state_id=cls.kerala.id)
        cls.lake = clinic('LAKE DENTAL CARE', cls.route_a2, city='Lakeside',
                          state_id=cls.tamil.id)
        cls.far = clinic('DR FARAWAY', cls.route_b, city='Farside', phone='98470 33333')

    def _wizard(self, user=None, **vals):
        vals.setdefault('city', 'Hilltown')
        if not user:
            vals.setdefault('route_key', str(self.route_a.id))
        return self.env['lab.clinic.new'].with_user(user or self.exec_a).create(vals)

    def _mine(self, name):
        return self.env['res.partner'].search([('name', '=', name)])

    # ------------------------------------------------------------- adding one
    def test_an_executive_adds_a_clinic_to_their_own_route(self):
        wizard = self._wizard(name='  dr. new   door ', phone='98470 44444',
                              doctor_name='Dr New', street='Market Road')
        self.assertFalse(wizard.similar_count)
        self.assertEqual(wizard.state_id, self.kerala, "the state the route is in")
        done = wizard.action_add()
        clinic = self._mine('DR. NEW DOOR')
        self.assertEqual(len(clinic), 1, "written as the lab writes its clinics: in capitals")
        self.assertEqual(done['type'], 'ir.actions.act_window_close')
        self.assertEqual(done['infos']['clinic_id'], clinic.id)
        self.assertEqual(
            (clinic.team_id, clinic.is_clinic, clinic.city, clinic.street, clinic.doctor_name,
             clinic.state_id, clinic.country_id, clinic.create_uid),
            (self.route_a, True, 'Hilltown', 'Market Road', 'Dr New',
             self.kerala, self.kerala.country_id, self.exec_a))
        self.assertTrue(clinic.customer_rank, "a customer: it can be ordered for")
        # theirs at once: the picker, the cards, the month's new doors
        me = self.exec_a
        self.assertEqual(clinic.with_user(me).read(['name'])[0]['name'], 'DR. NEW DOOR')
        picked = self.env['lab.case'].with_user(me).clinic_picker('new door')
        self.assertIn(clinic.id, [row['id'] for row in picked['results']])
        cards = self.env['lab.my.day'].with_user(me).get_clinics('new door')
        self.assertIn(clinic.id, [row['id'] for row in cards['rows']])
        self.assertIn(self.exec_a.name, clinic.message_ids[0].body)

    def test_the_form_as_the_phone_fills_it(self):
        with Form(self.env['lab.clinic.new'].with_user(self.exec_a),
                  view='lab_fieldwork.view_new_clinic_form') as form:
            self.assertFalse(form.route_key, "several routes of their own: it is asked")
            form.route_key = str(self.route_a.id)
            form.name = 'Dr Fresh'
            form.city = 'Hilltown'
            self.assertFalse(form.similar_count)
            form.phone = '9847011111'
            self.assertEqual(form.similar_count, 1, "said while it is typed")
            self.assertIn('DR. P.C. PHILIP', form.similar_html)
            form.phone = '9847055555'
            self.assertFalse(form.similar_count)
        form.record.action_add()
        self.assertTrue(self._mine('DR FRESH'))

    # ------------------------------------------------------------- look-alikes
    def test_a_clinic_already_on_the_route_is_shown_before_it_is_added(self):
        """The same number written another way: nothing is added until the
        executive says it is a different clinic."""
        wizard = self._wizard(name='Philip Dental', phone='09847011111')
        self.assertEqual([(p, why) for p, why in wizard._similar()],
                         [(self.philip, 'same phone number')])
        back = wizard.action_add()
        self.assertEqual((back['type'], back['res_id']), ('ir.actions.act_window', wizard.id),
                         "the form comes back with the look-alike on it")
        self.assertFalse(self._mine('PHILIP DENTAL'))
        wizard.with_context(fw_clinic_different=True).action_add()
        clinic = self._mine('PHILIP DENTAL')
        self.assertEqual(clinic.team_id, self.route_a)
        self.assertIn('DR. P.C. PHILIP', clinic.message_ids[0].body,
                      "the office reads what it was told apart from")

    def test_one_name_written_two_ways_is_one_name(self):
        similar = lambda **vals: [(p.name, why) for p, why in self._wizard(**vals)._similar()]
        self.assertEqual(similar(name='Dr Philip P C'), [('DR. P.C. PHILIP', 'same name')])
        self.assertEqual(similar(name='dr.ansala'), [('DR ANSALA', 'same name')])
        self.assertEqual(similar(name='DR. ANZALA'), [('DR ANSALA', 'similar name')])
        self.assertEqual(similar(name='Dr Ansala K, Hilltown'), [('DR ANSALA', 'similar name')])
        self.assertEqual(similar(name='City Dental Care'),
                         [('CITY DENTAL CLINIC HILLTOWN', 'similar name')])
        self.assertEqual(similar(name='Hilltown City Dental Clinic'),
                         [('CITY DENTAL CLINIC HILLTOWN', 'same name')])
        self.assertEqual(similar(name='Dr Philip', phone='98470 11111'),
                         [('DR. P.C. PHILIP', 'same phone number')])
        self.assertEqual(similar(name='DR. P C PHILIP', phone='98470 11111'),
                         [('DR. P.C. PHILIP', 'same name and phone number')])
        # the second number on a card counts too
        self.assertEqual(similar(name='Someone Else', phone='+91-98470-22222'),
                         [('CITY DENTAL CLINIC HILLTOWN', 'same phone number')])

    def test_a_shared_town_or_a_dental_clinic_is_not_a_look_alike(self):
        for name in ('Dr New Hilltown', 'Hilltown Smile Dental Clinic',
                     'Royal Dental Clinic', 'Dr Anil'):
            self.assertFalse(self._wizard(name=name)._similar(), name)

    def test_the_comparing_itself(self):
        places = {'HILLTOWN'}
        key = lambda name: name_key(name, places)
        self.assertEqual(alike(key('Dr. P.C. Philip'), key('DR PHILIP PC')), 'similar')
        self.assertEqual(alike(key('JK Dental Clinic'), key('MK Dental Clinic')), None)
        self.assertEqual(alike(key('JK Dental Clinic'), key('J.K. Dental Care')), 'same')
        self.assertEqual(alike(key('JK Dental Clinic'), key('JK DENTAL CARE HILLTOWN')), 'similar')
        self.assertEqual(alike(key('Dr Anil Hilltown'), key('Dr Sunil Hilltown')), None)
        self.assertEqual(phone_keys('+91 98470 11111', '0483-2700111 / 098470 22222'),
                         {'9847011111', '4832700111', '9847022222'})
        self.assertEqual(phone_keys('12345', ''), set(), "too short to be a number")

    # ------------------------------------------------------------- whose route
    def test_another_round_is_neither_searched_nor_added_to(self):
        wizard = self._wizard(name='Dr Faraway', phone='98470 33333')
        self.assertFalse(wizard._similar(), "not theirs to be told about")
        with self.assertRaises(UserError):
            self._wizard(name='Dr Elsewhere', route_key=str(self.route_b.id)).action_add()
        self.assertFalse(self._mine('DR ELSEWHERE'))
        with self.assertRaises(AccessError):
            self.far.with_user(self.exec_a).read(['name'])

    def test_with_two_routes_the_clinic_goes_to_the_one_chosen(self):
        wizard = self._wizard(name='Lakeview Dental', city='Lakeside',
                              route_key=str(self.route_a2.id))
        self.assertTrue(wizard.several_routes)
        self.assertEqual(wizard.state_id, self.tamil, "the state of the route chosen")
        wizard.action_add()
        self.assertEqual(self._mine('LAKEVIEW DENTAL').team_id, self.route_a2)
        # the whole round is searched, the chosen route first
        again = self._wizard(name='Lake Dental Care', route_key=str(self.route_a.id))
        self.assertEqual([p for p, _why in again._similar()], [self.lake])
        self.assertIn('NC Lakeside', again.similar_html)

    def test_one_route_is_not_asked(self):
        wizard = self._wizard(user=self.exec_b, name='Dr Farther', city='Farside')
        self.assertEqual(wizard.route_key, str(self.route_b.id))
        self.assertFalse(wizard.several_routes)
        self.assertEqual(wizard.route_name, 'NC Farside')
        wizard.action_add()
        self.assertEqual(self._mine('DR FARTHER').team_id, self.route_b)

    def test_someone_on_no_route_is_told_so(self):
        with self.assertRaises(UserError):
            self.env['lab.clinic.new'].with_user(self.nobody).default_get(['name'])
