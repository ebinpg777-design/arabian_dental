from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOrderFormLayout(TransactionCase):
    """The order's head keeps every field, each where the layout puts it, once."""

    def test_every_field_in_its_place(self):
        arch = etree.fromstring(self.env['sale.order'].get_view(view_type='form')['arch'])
        places = {
            "//div[@name='lab_flags']": ['is_rework', 'is_trial', 'is_repair', 'is_3d_model_print',
                                         'deliver_to_patient', 'deliver_to_custom', 'call_doctor_required',
                                         'call_status'],
            "//group[@name='lab_rework_details']": ['rework_origin_id', 'rework_reason_id',
                                                     'rework_responsibility', 'rework_note'],
            "//group[@name='lab_delivery_details']": ['patient_address', 'custom_address'],
            "//group[@name='lab_call_details']": ['call_doctor_reason', 'call_doctor_resolved'],
            "//group[@name='partner_details']": ['partner_id', 'patient', 'color_scheme', 'material_id', 'technician_ids'],
            "//group[@name='order_details']": ['priority', 'validity_date', 'payment_term_id', 'commitment_date'],
            "//group[@name='lab_people']": ['department_id', 'user_id', 'team_id'],
            "//div[@name='lab_answers']": ['impression_material_ids', 'impression_tray', 'scanned_impression',
                                           'wax_bite', 'opposing_model', 'pre_cutting_model'],
        }
        sheet = arch.find('.//sheet')
        for where, names in places.items():
            block = arch.xpath(where)
            self.assertEqual(len(block), 1, where)
            for name in names:
                self.assertTrue(block[0].xpath(".//field[@name='%s']" % name), "%s not in %s" % (name, where))
                outside_notebook = [f for f in sheet.xpath(".//field[@name='%s']" % name)
                                    if not f.xpath("ancestor::notebook")]
                self.assertEqual(len(outside_notebook), 1, "%s is in the head once" % name)
        self.assertFalse(arch.xpath("//group[@name='lab_impression']"), "the emptied block is gone")
        flags = arch.xpath("//div[@name='lab_flags']/field[@widget='flag_chip']")
        self.assertEqual(len(flags), 7)
        self.assertEqual(arch.xpath("//group[@name='sale_header']")[0].get('col'), '3')
        first = [f.get('name') for f in arch.xpath("//group[@name='partner_details']/field")]
        self.assertEqual(first.index('technician_ids'), first.index('material_id') + 1, "technicians under the material")
