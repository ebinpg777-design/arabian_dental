# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestFieldHours(TransactionCase):

    def test_only_the_field_executives_are_flexible(self):
        people = {}
        for login, group in (('fh_exec', 'lab_fieldwork.group_fieldwork_executive'),
                             ('fh_admin', 'lab_fieldwork.group_fieldwork_admin'), ('fh_clerk', 'base.group_user')):
            user = new_test_user(self.env, login=login, groups='base.group_user,' + group)
            people[login] = self.env['hr.employee'].create({'name': login, 'user_id': user.id})
        everybody = self.env['hr.employee'].union(*people.values())
        self.assertEqual(self.env['attendance.dashboard']._flexible_hours(everybody), {people['fh_exec'].id: 8})
