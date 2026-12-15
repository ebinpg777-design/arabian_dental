# -*- coding: utf-8 -*-
"""A stop at a clinic is not a halt; a visit knows how far it was from the last ones.

* Every visit already made is measured against the ones before it at the same clinic
  (usual_m, usual_far): the "Far from Where the Clinic Was Visited Before" filter
  shows the history at once.
* The last seven days with a trail are read again: a halt standing where a visit was
  started or finished goes, and day sheets no desk has signed take the new minutes.

Clinics are NOT pinned here: each is pinned at its next visit, when its last five
agree. Run at the end: other modules add to the visit and the trail.
"""
import logging
from datetime import timedelta

from odoo import SUPERUSER_ID, api, fields

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    measured, far = env['lab.visit']._fw_backfill_place_checks()
    Ping = env['lab.location.ping']
    Users = env['res.users'].with_context(active_test=False)
    Halt = env['lab.location.halt']
    since = fields.Date.today() - timedelta(days=7)
    before = Halt.search_count([('date', '>=', since)])
    cr.execute("SELECT DISTINCT user_id, date FROM lab_location_ping WHERE date >= %s ORDER BY date", [since])
    days = cr.fetchall()
    for user_id, day in days:
        user = Users.browse(user_id)
        Ping._detect_halts(user, day)
        Ping._refresh_day_km(user, day)
    env.flush_all()
    _logger.info(
        "lab_fieldwork 20.0.9.27.0: %d visit(s) measured against their clinic's earlier ones, %d far; "
        "halts read again for %d person-day(s): %d -> %d",
        measured, far, len(days), before, Halt.search_count([('date', '>=', since)]))
