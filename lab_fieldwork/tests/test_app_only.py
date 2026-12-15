# -*- coding: utf-8 -*-
""""ADL Pro only": one person's day is not started from a phone's browser.

Switched on per person, for somebody whose days kept being run from the browser
(which records the road only while its page is on the screen). Everything here
is about who it does NOT touch as much as who it does: nobody else, no desk, the
app itself, and never the end of a day. (client, 2026-12-15)
"""
import json

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged

APP = ('Mozilla/5.0 (Linux; Android 15; K) AppleWebKit/537.36 (KHTML, like Gecko) '
       'Version/4.0 Chrome/130.0 Mobile Safari/537.36 ADLField/1.0.19')
BROWSER = ('Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) '
           'Chrome/130.0 Mobile Safari/537.36')
DESK = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/130.0 Safari/537.36')


@tagged('post_install', '-at_install')
class TestAppOnly(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env(su=True)
        base = env.ref('base.group_user').id
        executive = env.ref('lab_fieldwork.group_fieldwork_executive').id
        admin = env.ref('lab_fieldwork.group_fieldwork_admin').id
        Users = env['res.users']
        cls.only = Users.create({
            'login': 'only_exec', 'password': 'only_exec_pw1', 'name': 'Only Exec',
            'fw_app_only': True, 'group_ids': [(6, 0, [base, executive])]})
        cls.free = Users.create({
            'login': 'free_exec', 'password': 'free_exec_pw1', 'name': 'Free Exec',
            'group_ids': [(6, 0, [base, executive])]})
        cls.office = Users.create({
            'login': 'only_office', 'password': 'only_office_pw1', 'name': 'Only Office',
            'group_ids': [(6, 0, [base, admin])]})
        Employee = env['hr.employee']
        cls.only_emp = Employee.create({'name': 'Only Exec', 'user_id': cls.only.id})
        cls.free_emp = Employee.create({'name': 'Free Exec', 'user_id': cls.free.id})

    # ------------------------------------------------------------------ helpers
    def _call(self, url, params, agent):
        reply = self.url_open(url, data=json.dumps(
            {'jsonrpc': '2.0', 'method': 'call', 'params': params}),
            headers={'Content-Type': 'application/json', 'User-Agent': agent})
        return reply.json()

    def _press(self, login, agent, start):
        """My Day's own button, as the page presses it."""
        self.authenticate(login, login + '_pw1')
        return self._call('/web/dataset/call_kw/lab.my.day/attendance_toggle', {
            'model': 'lab.my.day', 'method': 'attendance_toggle',
            'args': [], 'kwargs': {'start': start}}, agent)

    def _state(self, employee):
        employee.invalidate_recordset()
        self.env['hr.attendance'].invalidate_model()
        return employee.sudo().attendance_state

    def _refused(self, reply):
        error = reply.get('error')
        return bool(error and 'ADL Pro' in (error.get('data') or {}).get('message', ''))

    # -------------------------------------------------------------------- rules
    def test_a_phone_browser_does_not_start_the_day(self):
        reply = self._press('only_exec', BROWSER, True)
        self.assertTrue(self._refused(reply), reply)
        self.assertEqual(self._state(self.only_emp), 'checked_out')

    def test_the_app_starts_it(self):
        reply = self._press('only_exec', APP, True)
        self.assertNotIn('error', reply)
        self.assertEqual(self._state(self.only_emp), 'checked_in')

    def test_a_desk_starts_it(self):
        reply = self._press('only_exec', DESK, True)
        self.assertNotIn('error', reply)
        self.assertEqual(self._state(self.only_emp), 'checked_in')

    def test_nobody_else_is_refused(self):
        reply = self._press('free_exec', BROWSER, True)
        self.assertNotIn('error', reply)
        self.assertEqual(self._state(self.free_emp), 'checked_in')

    def test_a_day_is_ended_from_anywhere(self):
        self._press('only_exec', APP, True)
        self.assertEqual(self._state(self.only_emp), 'checked_in')
        reply = self._press('only_exec', BROWSER, False)
        self.assertNotIn('error', reply)
        self.assertEqual(self._state(self.only_emp), 'checked_out')

    def test_the_top_bar_is_refused_as_well(self):
        self.authenticate('only_exec', 'only_exec_pw1')
        reply = self._call('/hr_attendance/systray_check_in_out', {}, BROWSER)
        self.assertTrue(self._refused(reply), reply)
        self.assertEqual(self._state(self.only_emp), 'checked_out')
        # ...and from the app it goes through
        reply = self._call('/hr_attendance/systray_check_in_out', {}, APP)
        self.assertNotIn('error', reply)
        self.assertEqual(self._state(self.only_emp), 'checked_in')

    def test_no_request_no_refusal(self):
        """A scheduled job, a shell, HR's own correction: nothing says "phone"."""
        self.only_emp.with_user(self.only).sudo()._attendance_action_change()
        self.assertEqual(self._state(self.only_emp), 'checked_in')

    def test_somebody_else_starting_it_for_them_is_not_refused(self):
        """The rule is about the person's own phone, not about their record."""
        self.authenticate('only_office', 'only_office_pw1')
        self.only_emp.with_user(self.office).sudo()._attendance_action_change()
        self.assertEqual(self._state(self.only_emp), 'checked_in')

    # ------------------------------------------------------------------ session
    def test_the_session_says_so_to_the_person_only(self):
        self.authenticate('only_exec', 'only_exec_pw1')
        info = self._call('/web/session/get_session_info', {}, BROWSER)['result']
        self.assertIs(info.get('fw_app_only'), True)
        self.authenticate('free_exec', 'free_exec_pw1')
        info = self._call('/web/session/get_session_info', {}, BROWSER)['result']
        self.assertIs(info.get('fw_app_only'), False)

    # ------------------------------------------------------------------- switch
    def test_only_a_field_work_administrator_switches_it(self):
        on = {'fw_exception': 'app_only', 'fw_value': True}
        with self.assertRaises(AccessError):
            self.free.with_user(self.free).with_context(**on).action_fw_set_exception()
        self.assertFalse(self.free.fw_app_only)
        self.free.with_user(self.office).with_context(**on).action_fw_set_exception()
        self.assertTrue(self.free.fw_app_only)
        note = self.free.partner_id.message_ids[:1]
        self.assertIn('ADL Pro Only', note.body)
        self.assertIn('Only Office', note.body)
        off = {'fw_exception': 'app_only', 'fw_value': False}
        self.free.with_user(self.office).with_context(**off).action_fw_set_exception()
        self.assertFalse(self.free.fw_app_only)

    def test_it_is_off_until_switched_on(self):
        fresh = self.env['res.users'].sudo().create({
            'login': 'fresh_exec', 'name': 'Fresh Exec',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        self.assertFalse(fresh.fw_app_only)
        self.assertFalse(fresh._fw_app_only())
