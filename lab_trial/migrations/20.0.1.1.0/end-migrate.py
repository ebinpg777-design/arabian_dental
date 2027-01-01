# -*- coding: utf-8 -*-
"""The trials the doctor has already spoken on are closed the way a word recorded
from now on closes one: no delivery left waiting, the trial's transfer closed
without a message to the clinic, and the order off the lists of open work.

An `end-` script: closing a transfer runs code of modules loaded after this one.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    trials = env['sale.order'].search([
        ('trial_of_id', '!=', False), ('trial_verdict', '!=', False),
        ('state', '=', 'sale'), ('invoicing_closed', '=', False)])
    closed = 0
    for trial in trials:
        try:
            with cr.savepoint():
                trial._lab_trial_close()
                trial._lab_trial_close_books()
                closed += 1
        except Exception as exc:                                        # noqa: BLE001
            _logger.warning("lab_trial: %s could not be closed: %s", trial.name, exc)
    _logger.info("lab_trial: %s of %s decided trial(s) closed", closed, len(trials))
