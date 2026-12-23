"""Who cancelled each trip already cancelled, and from where, so an executive can take
back their own Cancel with Reset (client, 2026-12-23: "reset button is not showing to
executives"). Read from the state change in each trip's chatter."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    filled = env['lab.trip']._fill_cancelled_from_tracking()
    _logger.info("lab_fieldwork 20.0.9.37.0: who cancelled %s trips read from their chatter", filled)
