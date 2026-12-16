"""The case slips' notes for the lab and photos onto their orders (client, 2026-12-16:
"The info entering in anything special not coming in SO form view"). Only where the
order has none of its own; quietly, without a tracking message on every order."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {'tracking_disable': True, 'active_test': False})
    cases = env['lab.case'].search([('sale_order_id', '!=', False), '|', ('note', '!=', False), ('photo', '!=', False)])
    notes = photos = 0
    for case in cases:
        order = case.sale_order_id
        values = {}
        if case.note and not order.lab_note:
            values['lab_note'] = case.note
            notes += 1
        if case.photo and not order.case_photo:
            values['case_photo'] = case.photo
            photos += 1
        if values:
            order.write(values)
    _logger.info("lab_fieldwork 20.0.9.28.0: %s notes and %s photos copied from %s case slips to their orders",
                 notes, photos, len(cases))
