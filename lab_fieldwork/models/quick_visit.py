# -*- coding: utf-8 -*-
"""A visit marked from the clinic card: Routine Round, No Requirement Today, one tap.

Most calls at a clinic bring work, and those are recorded on the visit as before.
Some are only a call to ask - the doctor has nothing today - and opening the visit
form for that, checking in, picking two chips and checking out was four screens
for a fact that takes one. The card now records it at once, at the door, with the
phone's position, through the same check-in and check-out every visit goes through.

A clinic marked so has said it has no work today: no case is taken for it that
day, by anybody but a manager, until the mark is undone - a visit saying "no
requirement" and a case from the same clinic that day cannot both be true.
(client, 2026-12-20: "Some times the executives needed just a visit to enquire
about any work... For this kind of visit they cannot create cases for this clinic
on that day")
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import format_datetime


class _FarFromClinic(Exception):
    """Raised inside the savepoint to undo a half-made visit: the phone is far from
    the clinic and the person has not said why yet."""

    def __init__(self, metres):
        super().__init__(metres)
        self.metres = metres


def _is_manager(env):
    return env.su or env.user.has_group('lab_fieldwork.group_fieldwork_manager')


class LabVisitQuick(models.Model):
    _inherit = 'lab.visit'

    fw_quick = fields.Boolean(
        'Marked from the Card', readonly=True, copy=False, index=True,
        help="Recorded in one tap from the clinic's card: Routine Round, No "
             "Requirement Today. No case is taken for this clinic on that day "
             "unless the mark is undone.")

    @api.model
    def _fw_no_requirement_on(self, partner, day):
        """The completed one-tap visits that said this clinic had no work on `day`
        - the clinic and everybody filed under it, so a doctor's card and the
        clinic's card are the same clinic."""
        clinic = partner.commercial_partner_id
        return self.sudo().search([
            ('fw_quick', '=', True), ('state', '=', 'done'), ('date', '=', day),
            ('partner_id', 'child_of', clinic.id)], order='check_out desc, id desc')

    def _fw_no_requirement_words(self):
        """"marked 'No requirement today' at 10:42 by Anas" - for the refusals."""
        self.ensure_one()
        return _("%(clinic)s was marked \"No requirement today\" at %(when)s by %(who)s",
                 clinic=self.partner_id.sudo().display_name,
                 when=format_datetime(self.env, self.check_out, dt_format='HH:mm'),
                 who=self.user_id.sudo().name)

    def action_new_case(self):
        """Refused before the slip opens, not after it was filled in."""
        for visit in self:
            if _is_manager(self.env):
                break
            marked = self._fw_no_requirement_on(visit.partner_id, visit.date)
            if marked:
                raise UserError(_(
                    "%(said)s. No case can be taken for it today.\n\nIf the doctor "
                    "has work after all, undo the mark on the clinic's card first.",
                    said=marked[0]._fw_no_requirement_words()))
        return super().action_new_case()

    def action_undo_no_requirement(self):
        """Take back a one-tap visit marked by mistake, or one the doctor changed their
        mind about: it is cancelled, with a note, and cases can be taken for the clinic
        again that day. The person who marked it, on the day itself; a manager, any
        day. A visit something else was recorded on since - a payment, a delivery -
        is refused, saying what."""
        visit = self.exists()
        visit.ensure_one()
        if not visit.fw_quick or visit.state != 'done':
            raise UserError(_("Only a clinic marked \"No requirement today\" from its card is undone here."))
        manager = _is_manager(self.env)
        if not manager:
            if visit.user_id != self.env.user:
                raise UserError(_("Only %(who)s or a manager can undo this.", who=visit.user_id.name))
            if visit.date != fields.Date.context_today(self):
                raise UserError(_("A mark is undone on the day it was made. Ask your manager."))
        reasons = visit._remove_blockers()
        if reasons:
            raise UserError(_(
                "The visit to %(clinic)s cannot be undone. It has:\n%(what)s",
                clinic=visit.partner_id.sudo().display_name,
                what='\n'.join('• ' + r for r in reasons)))
        # elevated for the state only: a completed visit is locked for an executive,
        # and everything that could make this wrong was refused above
        visit.sudo().write({'state': 'cancel'})
        visit.message_post(body=_(
            "\"No requirement today\" undone by %(who)s: cases can be taken for this "
            "clinic again today.", who=self.env.user.name))
        return True


class LabCaseNoRequirement(models.Model):
    _inherit = 'lab.case'

    @api.constrains('partner_id', 'date')
    def _check_no_requirement_day(self):
        # Constraints run elevated (Odoo 20's _validate_fields), so who is taking
        # the case is the env's USER, not whether the env is superuser.
        person = self.env.user
        if person._is_superuser() or person.has_group('lab_fieldwork.group_fieldwork_manager'):
            return
        Visit = self.env['lab.visit']
        for case in self:
            if case.state == 'cancel' or not case.partner_id or not case.date:
                continue
            marked = Visit._fw_no_requirement_on(case.partner_id, case.date)
            if marked:
                raise ValidationError(_(
                    "%(said)s. No case can be taken for it that day.\n\nIf the doctor "
                    "has work after all, undo the mark on the clinic's card first.",
                    said=marked[0]._fw_no_requirement_words()))


class LabMyDayQuick(models.AbstractModel):
    _inherit = 'lab.my.day'

    @api.model
    def mark_no_requirement(self, partner_id, latitude=False, longitude=False,
                            note='', reason=''):
        """Record a call at this clinic that found no work: Routine Round, No
        Requirement Today, checked in and out at once with this position.

        The visit already on today's round for the clinic is used when there is one
        holding nothing, else a new one is added (add_stop's own route rule). Far
        from the clinic's pin with no reason given, nothing is recorded and
        {'status': 'far', 'metres'} comes back for the card to ask why. A second
        tap answers with the visit the first one made."""
        today = fields.Date.context_today(self)
        partner = self.env['res.partner'].sudo().browse(int(partner_id)).exists()
        if not partner:
            raise UserError(_("That is not a clinic on your round."))
        Visit = self.env['lab.visit']
        marked = Visit._fw_no_requirement_on(partner, today).filtered(
            lambda v: v.user_id == self.env.user)
        if marked:
            return self._fw_marked_answer(marked[0])
        clinic = partner.commercial_partner_id
        cases = self.env['lab.case'].sudo().search_count([
            ('partner_id', 'child_of', clinic.id), ('date', '=', today),
            ('state', '!=', 'cancel')])
        if cases:
            raise UserError(_(
                "%(clinic)s gave %(n)s case(s) today, so it cannot be marked \"No "
                "requirement today\".", clinic=partner.display_name, n=cases))
        warnings = []
        try:
            with self.env.cr.savepoint():
                visit = Visit.browse(self.add_stop(partner.id, today))
                reasons = visit._remove_blockers()
                if reasons:
                    raise UserError(_(
                        "Your visit to %(clinic)s already has:\n%(what)s\n\nFinish it "
                        "from the visit instead.", clinic=partner.display_name,
                        what='\n'.join('• ' + r for r in reasons)))
                round_tag = Visit._tag_for('lab.visit.purpose', 'round')
                none_tag = Visit._tag_for('lab.visit.outcome', 'none')
                vals = {'purpose': 'round', 'outcome': 'none', 'fw_quick': True,
                        'purpose_ids': [(6, 0, round_tag.ids)],
                        'outcome_ids': [(6, 0, none_tag.ids)]}
                note = (note or '').strip()
                if note:
                    vals['note'] = '\n'.join(bit for bit in (visit.note, note) if bit)
                visit.write(vals)
                if visit.state == 'planned':
                    started = visit.do_check_in(latitude=latitude, longitude=longitude)
                    if isinstance(started, dict) and started.get('fw_warning'):
                        warnings.append(started['fw_warning'])
                reason = (reason or '').strip()
                if visit.gps_state == 'far' and not visit.gps_reason and Visit._fw_place_check_on():
                    if not reason:
                        raise _FarFromClinic(int(visit.distance_m))
                    visit.gps_reason = reason
                finished = visit.do_check_out(latitude=latitude, longitude=longitude)
                if isinstance(finished, dict) and finished.get('fw_warning'):
                    warnings.append(finished['fw_warning'])
                visit.message_post(body=_(
                    "Marked from the clinic's card: Routine Round, No Requirement Today."))
        except _FarFromClinic as far:
            return {'status': 'far', 'metres': far.metres, 'clinic': partner.display_name}
        answer = self._fw_marked_answer(visit)
        if warnings:
            answer['warning'] = '\n'.join(warnings)
        return answer

    @api.model
    def _fw_marked_answer(self, visit):
        return {
            'status': 'done', 'visit_id': visit.id, 'clinic': visit.partner_id.display_name,
            'time': format_datetime(self.env, visit.check_out, dt_format='HH:mm'),
        }

    @api.model
    def get_clinics(self, query='', favourites_only=False, team_id=None):
        """Each card also says whether the clinic was marked "No requirement today"
        (when, by whom, and whether this person may undo it) and how many cases it
        gave today - a clinic that gave cases is not offered the mark."""
        result = super().get_clinics(query, favourites_only, team_id)
        rows = result.get('rows') or []
        if not rows:
            return result
        today = fields.Date.context_today(self)
        Partner = self.env['res.partner'].sudo()
        partners = Partner.browse([row['id'] for row in rows])
        family = {p.id: p.commercial_partner_id.id for p in partners}
        clinics = list(set(family.values()))
        marks = {}
        for visit in self.env['lab.visit'].sudo().search([
                ('fw_quick', '=', True), ('state', '=', 'done'), ('date', '=', today),
                ('partner_id', 'child_of', clinics)], order='check_out desc, id desc'):
            marks.setdefault(visit.partner_id.commercial_partner_id.id, visit)
        cases = {}
        for clinic, count in self.env['lab.case'].sudo()._read_group(
                [('partner_id', 'child_of', clinics), ('date', '=', today), ('state', '!=', 'cancel')],
                ['partner_id'], ['__count']):
            key = clinic.commercial_partner_id.id
            cases[key] = cases.get(key, 0) + count
        for row in rows:
            key = family.get(row['id'])
            visit = marks.get(key)
            row['no_requirement'] = {
                'visit_id': visit.id,
                'time': format_datetime(self.env, visit.check_out, dt_format='HH:mm'),
                'who': visit.user_id.name,
                'mine': visit.user_id == self.env.user,
            } if visit else False
            row['cases_today'] = cases.get(key, 0)
        return result
