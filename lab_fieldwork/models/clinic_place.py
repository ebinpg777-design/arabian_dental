# -*- coding: utf-8 -*-
"""Where a clinic is, learnt from the visits made to it.

Almost none of the lab's clinics carry a pin, so "at the clinic" could be judged for
almost no visit - and a clinic's own record of where it was visited was never read
back. Two things come from it here (client, 2026-12-15):

* **A warning, never a block.** A visit started or finished far (a kilometre by
  default) from where the same clinic was visited before tells the executive so, on
  the phone, at that moment - the wrong clinic picked from the list, or the button
  pressed on the road. The visit is recorded all the same, with the distance on it.
  Not measured and not said when the lab has switched "Check the Place of a Visit"
  off (2026-12-28).
* **The pin, by itself.** When a clinic's last visits (five by default) all started
  and finished at the same spot (within 100 m of their middle), that spot becomes its
  pin. A pin somebody set by hand is never moved; one set from visits follows the
  clinic when the visits agree on another place.

"Where it was visited before" is the pin when there is one, else the middle of the
positions of the clinic's last visits - a median, so one visit closed on the road
does not drag it.
"""
from statistics import median

from odoo import _, api, fields, models

from .lab_visit import has_fix, metres_between

PIN_AFTER_VISITS = 5        # this many visits in a row at one spot pin the clinic
PIN_WITHIN_M = 100.0        # ... every start and finish within this of their middle
USUAL_WARN_M = 1000.0       # a visit this far from the clinic's usual place warns


def middle(fixes):
    """(lat, lon): the median of [(lat, lon), ...] - the place most of them agree on."""
    return median(f[0] for f in fixes), median(f[1] for f in fixes)


def together(fixes, within_m):
    """(lat, lon) when every fix lies within `within_m` of their middle, else None."""
    if not fixes:
        return None
    centre = middle(fixes)
    if all((metres_between(lat, lon, centre[0], centre[1]) or 0.0) <= within_m for lat, lon in fixes):
        return centre
    return None


def visit_fixes(lat, lon, out_lat, out_lon):
    """[(lat, lon)] of one visit: where it started and, when recorded, where it ended."""
    fixes = [(lat, lon)] if has_fix(lat, lon) else []
    if has_fix(out_lat, out_lon):
        fixes.append((out_lat, out_lon))
    return fixes


def distance_word(env, metres):
    """'850 m' / '2.4 km' - a distance as a person says it (`env`: whose language)."""
    if metres < 1000:
        return env._('%s m', int(round(metres / 10.0) * 10))
    return env._('%s km', '%.1f' % (metres / 1000.0))


class ResPartner(models.Model):
    _inherit = 'res.partner'

    fw_pin_auto = fields.Boolean(
        'Pinned from Visits', readonly=True, copy=False,
        help="The pin was set from where the clinic's visits were made, not by a person. "
             "It follows the visits; a pin set by hand is never moved.")

    @api.model
    def _fw_place_param(self, key, default):
        raw = self.env['ir.config_parameter'].sudo().get_str('lab_fieldwork.%s' % key)
        try:
            return float(raw) if raw not in (None, False, '') else default
        except ValueError:
            return default

    def write(self, vals):
        # Coordinates written by anything but the rule below are a person's pin.
        if ('partner_latitude' in vals or 'partner_longitude' in vals) \
                and 'fw_pin_auto' not in vals and not self.env.context.get('fw_pin_from_visits'):
            vals = dict(vals, fw_pin_auto=False)
        return super().write(vals)

    def _fw_recent_visit_fixes(self, limit, exclude=None):
        """[[(lat, lon), ...], ...]: the positions of this clinic's last `limit` visits
        that recorded one, newest first - whoever made them."""
        self.ensure_one()
        domain = [('partner_id', '=', self.id), ('state', 'in', ('open', 'done')),
                  ('check_in', '!=', False), '|', ('gps_lat', '!=', 0), ('gps_lon', '!=', 0)]
        if exclude:
            domain.append(('id', 'not in', exclude.ids))
        visits = self.env['lab.visit'].sudo().search(domain, order='check_in desc, id desc', limit=limit)
        return [visit_fixes(v.gps_lat, v.gps_lon, v.out_gps_lat, v.out_gps_lon) for v in visits]

    def _fw_usual_place(self, exclude=None):
        """(lat, lon) this clinic is known to be at - its pin, else the middle of where
        its last visits were made - or None for a clinic never visited with a position."""
        self.ensure_one()
        if self.is_geolocated:
            return self.partner_latitude, self.partner_longitude
        count = int(self._fw_place_param('pin_after_visits', PIN_AFTER_VISITS)) or PIN_AFTER_VISITS
        fixes = [fix for visit in self._fw_recent_visit_fixes(count, exclude) for fix in visit]
        return middle(fixes) if fixes else None

    def _fw_pin_from_visits(self):
        """Pin the clinic where its last visits agree it is. True when the pin was set
        or moved. Nothing is done while the visits do not agree, for a clinic a person
        pinned, or when the rule is switched off (0 visits)."""
        self.ensure_one()
        count = int(self._fw_place_param('pin_after_visits', PIN_AFTER_VISITS))
        within = self._fw_place_param('pin_within_m', PIN_WITHIN_M)
        if count < 2 or within <= 0:
            return False
        if self.is_geolocated and not self.fw_pin_auto:
            return False                           # a person's pin stands
        visits = self._fw_recent_visit_fixes(count)
        if len(visits) < count:
            return False
        spot = together([fix for visit in visits for fix in visit], within)
        if not spot:
            return False
        moved = self.is_geolocated
        if moved and (metres_between(spot[0], spot[1], self.partner_latitude,
                                     self.partner_longitude) or 0.0) <= within:
            return False                           # already there: a pin does not twitch
        was = (self.partner_latitude, self.partner_longitude)
        self.with_context(fw_pin_from_visits=True).write({
            'partner_latitude': round(spot[0], 7),
            'partner_longitude': round(spot[1], 7),
            'date_localization': fields.Date.context_today(self),
            'fw_pin_auto': True,
        })
        if moved:
            body = _("Pin moved %(far)s: the last %(n)s visits all started and finished at "
                     "the new spot (it was at %(lat)s, %(lon)s).",
                     far=distance_word(self.env, metres_between(spot[0], spot[1], was[0], was[1]) or 0.0),
                     n=count, lat=was[0], lon=was[1])
        else:
            body = _("Pinned on the map from its visits: the last %(n)s all started and "
                     "finished within %(m)s m of this spot.", n=count, m=int(within))
        self.message_post(body=body)
        return True


class LabVisit(models.Model):
    _inherit = 'lab.visit'

    # How far the visit was from where the clinic had been visited before, as it was
    # when the button was pressed - kept, not computed again: a pin set next month does
    # not rewrite what was known today.
    usual_m = fields.Float('Metres from the Usual Place', readonly=True, copy=False)
    out_usual_m = fields.Float('Metres from the Usual Place (finish)', readonly=True, copy=False)
    usual_far = fields.Boolean('Started Away from the Usual Place', readonly=True, copy=False, index=True)
    out_usual_far = fields.Boolean('Finished Away from the Usual Place', readonly=True, copy=False)
    place_note = fields.Char('Place Check', compute='_compute_place_note')

    @api.depends('usual_far', 'out_usual_far', 'usual_m', 'out_usual_m')
    def _compute_place_note(self):
        for visit in self:
            visit.place_note = visit._fw_place_note()

    def _fw_place_note(self):
        """One line for the card and the form, or False."""
        self.ensure_one()
        if self.usual_far and self.out_usual_far:
            return _("Started %(start)s and finished %(end)s from where this clinic was visited before",
                     start=distance_word(self.env, self.usual_m), end=distance_word(self.env, self.out_usual_m))
        if self.usual_far:
            return _("Started %s from where this clinic was visited before", distance_word(self.env, self.usual_m))
        if self.out_usual_far:
            return _("Finished %s from where this clinic was visited before", distance_word(self.env, self.out_usual_m))
        return False

    def _fw_place_check(self, end):
        """Measure this visit's start ('in') or finish ('out') against where the clinic
        was visited before, keep the distance, and return the words for the phone when
        it is far - or False. Never raises: the visit is already recorded."""
        self.ensure_one()
        if not self._fw_place_check_on():
            return False                           # the lab does not check the place
        lat, lon = (self.gps_lat, self.gps_lon) if end == 'in' else (self.out_gps_lat, self.out_gps_lon)
        if not has_fix(lat, lon):
            return False
        clinic = self.partner_id.sudo()
        place = clinic._fw_usual_place(exclude=self)
        if not place:
            return False                           # the first visit: nothing to compare with
        metres = metres_between(lat, lon, place[0], place[1])
        if metres is None:
            return False
        limit = clinic._fw_place_param('usual_place_warn_m', USUAL_WARN_M)
        far = bool(limit > 0 and metres > limit)
        if end == 'in':
            self.sudo().write({'usual_m': round(metres, 1), 'usual_far': far})
        else:
            self.sudo().write({'out_usual_m': round(metres, 1), 'out_usual_far': far})
        if not far:
            return False
        word = distance_word(self.env, metres)
        if not clinic.is_geolocated or (self.gps_state if end == 'in' else self.out_gps_state) != 'far':
            # (a pinned clinic's far check-in is already said on the visit)
            self.sudo().message_post(body=_(
                "Started %s from where this clinic was visited before.", word) if end == 'in' else _(
                "Finished %s from where this clinic was visited before.", word))
        if end == 'in':
            return _("You are %(far)s from where %(clinic)s was visited before. The visit is "
                     "started - if this is not the right clinic, remove it and pick the right one.",
                     far=word, clinic=clinic.display_name)
        return _("You finished %(far)s from where %(clinic)s was visited before. The visit is "
                 "closed. Finish a visit before you leave the clinic.",
                 far=word, clinic=clinic.display_name)

    @api.model
    def _fw_backfill_place_checks(self):
        """The visits already made, each measured against the ones before it at the
        same clinic - the way _fw_place_check would have, had it been there. One read
        and one statement; nothing else on the visits is touched. Returns how many
        were measured and how many of those were far."""
        Partner = self.env['res.partner']
        count = int(Partner._fw_place_param('pin_after_visits', PIN_AFTER_VISITS)) or PIN_AFTER_VISITS
        limit = Partner._fw_place_param('usual_place_warn_m', USUAL_WARN_M)
        self.flush_model()
        self.env.cr.execute("""
            SELECT v.id, v.partner_id, v.gps_lat, v.gps_lon, v.out_gps_lat, v.out_gps_lon,
                   CASE WHEN p.is_geolocated THEN p.partner_latitude END,
                   CASE WHEN p.is_geolocated THEN p.partner_longitude END
              FROM lab_visit v
              JOIN res_partner p ON p.id = v.partner_id
             WHERE v.state IN ('open', 'done') AND v.check_in IS NOT NULL
               AND (coalesce(v.gps_lat, 0) <> 0 OR coalesce(v.gps_lon, 0) <> 0)
          ORDER BY v.partner_id, v.check_in, v.id""")
        rows, before, clinic_id = [], [], None
        for visit_id, partner_id, lat, lon, out_lat, out_lon, pin_lat, pin_lon in self.env.cr.fetchall():
            if partner_id != clinic_id:
                clinic_id, before = partner_id, []
            fixes = visit_fixes(lat, lon, out_lat or 0.0, out_lon or 0.0)
            place = (pin_lat, pin_lon) if pin_lat is not None else (
                middle([fix for visit in before[-count:] for fix in visit]) if before else None)
            if place:
                metres = [metres_between(f[0], f[1], place[0], place[1]) or 0.0 for f in fixes]
                start, end = metres[0], (metres[1] if len(metres) > 1 else 0.0)
                rows.append((visit_id, round(start, 1), bool(limit > 0 and start > limit),
                             round(end, 1), bool(limit > 0 and end > limit)))
            before.append(fixes)
        for at in range(0, len(rows), 1000):
            chunk = rows[at:at + 1000]
            self.env.cr.execute(
                "UPDATE lab_visit v SET usual_m = x.a, usual_far = x.b, out_usual_m = x.c, out_usual_far = x.d "
                "FROM (VALUES " + ", ".join(["(%s, %s, %s, %s, %s)"] * len(chunk)) + ") AS x(id, a, b, c, d) "
                "WHERE v.id = x.id", [value for row in chunk for value in row])
        self.invalidate_model(['usual_m', 'usual_far', 'out_usual_m', 'out_usual_far'])
        return len(rows), sum(1 for row in rows if row[2] or row[4])

    def do_check_in(self, latitude=False, longitude=False):
        started = self.filtered(lambda v: v.state == 'planned')
        result = super().do_check_in(latitude=latitude, longitude=longitude)
        for visit in started.filtered(lambda v: v.state == 'open'):
            warning = visit._fw_place_check('in')
            visit.partner_id.sudo()._fw_pin_from_visits()
            if warning:
                return {'fw_warning': warning}
        return result

    def do_check_out(self, latitude=False, longitude=False):
        closing = self.filtered(lambda v: v.state == 'open')
        result = super().do_check_out(latitude=latitude, longitude=longitude)
        for visit in closing.filtered(lambda v: v.state == 'done'):
            warning = visit._fw_place_check('out')
            visit.partner_id.sudo()._fw_pin_from_visits()
            if warning and not self.env.context.get('fw_auto_close'):
                return {'fw_warning': warning}
        return result
