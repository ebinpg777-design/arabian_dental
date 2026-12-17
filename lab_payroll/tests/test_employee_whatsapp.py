from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestEmployeeWhatsapp(TransactionCase):

    def test_one_number_profile_and_contact(self):
        officer = new_test_user(self.env, login='ewa_officer', groups='hr.group_hr_user')
        clerk = new_test_user(self.env, login='ewa_clerk', groups='base.group_user')
        employee = self.env['hr.employee'].with_user(officer).create(
            {'name': 'Number Person', 'whatsapp_number': '+91 98470 12345'})
        self.assertEqual(employee.sudo().work_contact_id.whatsapp_number, '+91 98470 12345')
        employee.sudo().work_contact_id.whatsapp_number = '+91 98470 54321'
        self.assertEqual(employee.whatsapp_number, '+91 98470 54321', "the number a payslip goes to")
        with self.assertRaises(UserError):
            employee.whatsapp_number = '12345'
        employee.whatsapp_number = False
        self.assertFalse(employee.sudo().work_contact_id.whatsapp_number)
        with self.assertRaises(AccessError):
            employee.with_user(clerk).read(['whatsapp_number'])
