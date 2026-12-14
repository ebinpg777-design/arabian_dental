# -*- coding: utf-8 -*-
"""A clinic added from the road.

An executive meets a doctor the lab has never worked for. They were allowed to
add the clinic - on their own route, see res.partner.create - but no screen of
theirs offered it: the clinic was phoned in to the office and typed there before
a visit or a case could be raised against it.

This is that screen: a short form on My Day, apart from the clinic picker (which
stays a list of the clinics that exist), asking what somebody standing at the
door knows - the name, the doctor, the phone, the place. The route is theirs;
the state, which decides the tax on the first invoice, is the route's.

And before it is added, the round is searched for the same clinic under the same
phone, the same name or a name close to it, because two records of one clinic
are two ledgers of one customer. It is a warning, not a refusal: a doctor does
open a second clinic, and two clinics do share a number.
(client, 2026-12-14: "Field executive can able to add new Clinic in his route.
Provide a new option for it, not in clinic selection. Check duplicate warning
also if the clinic exists in the same route")
"""
import re
from difflib import SequenceMatcher

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# What a name is dressed in: left out before two names are compared.
TITLES = {'DR', 'DRS', 'DOCTOR', 'DOCTORS', 'PROF', 'MR', 'MRS', 'MS', 'SRI', 'SMT'}
# What nearly every clinic is called: two clinics are not the same clinic for
# both being a "dental clinic".
COMMON = {'DENTAL', 'DENTALS', 'DENT', 'DENTIST', 'DENTISTRY', 'CLINIC', 'CLINICS',
          'CARE', 'CENTRE', 'CENTER', 'HOSPITAL', 'HOSPITALS', 'SPECIALITY',
          'SPECIALTY', 'MULTI', 'MULTISPECIALITY', 'SUPER', 'THE', 'AND', 'OF',
          'DC', 'DENTO', 'LAB', 'LABS', 'SOLUTIONS'}
SIMILAR = 0.82      # how alike two names are before one is shown beside the other
SHOWN = 5


def words_of(text):
    return re.sub(r'[^A-Z0-9]+', ' ', (text or '').upper()).split()


def name_key(name, places=frozenset()):
    """A clinic's name, taken apart for comparing:

    - words: capitals, no punctuation, no titles;
    - core: without what every clinic is called ("dental clinic");
    - bare: without the town as well - half a route is named "... of its town";
    - telling: the bare words that are not initials.
    """
    words = [w for w in words_of(name) if w not in TITLES]
    core = [w for w in words if w not in COMMON]
    bare = [w for w in core if w not in places]
    return words, core, bare, {w for w in bare if len(w) > 2}


def alike(mine, theirs):
    """'same', 'similar' or None for two name keys."""
    words, core, bare, telling = mine
    t_words, t_core, t_bare, t_telling = theirs
    if not (words and t_words):
        return None
    if words == t_words or (core and (sorted(core) == sorted(t_core)
                                      or ''.join(core) == ''.join(t_core))):
        return 'same'
    # "DR ANSALA" and "DR ANSALA K, CITY DENTAL": every telling word of one
    # is in the other
    if telling and t_telling and (telling <= t_telling or t_telling <= telling):
        return 'similar'
    # a letter apart: compared on what tells them apart when both have it
    for a, b in ((bare, t_bare), (core, t_core), (words, t_words)):
        if a and b:
            close = SequenceMatcher(None, ' '.join(a), ' '.join(b)).ratio() >= SIMILAR
            return 'similar' if close else None
    return None


def phone_keys(*phones):
    """The numbers written in `phones`, each as its last ten digits - so +91,
    a leading 0 and the spacing do not make two numbers of one."""
    keys = set()
    for phone in phones:
        for part in re.split(r'[,;/]|\bor\b', phone or ''):
            digits = re.sub(r'\D', '', part)
            if len(digits) >= 7:
                keys.add(digits[-10:])
    return keys


class NewClinic(models.TransientModel):
    _name = 'lab.clinic.new'
    _description = 'Add a Clinic'

    name = fields.Char('Clinic / Doctor', required=True)
    doctor_name = fields.Char('Doctor')
    phone = fields.Char('Phone')
    city = fields.Char('Place', required=True)
    street = fields.Char('Address')
    # A choice of names, not a many2one: an executive cannot read crm.team.
    route_key = fields.Selection(
        selection='_route_choices', string='Route', required=True,
        default=lambda self: self._default_route_key())
    several_routes = fields.Boolean(compute='_compute_route_facts')
    route_name = fields.Char('Your Route', compute='_compute_route_facts')
    country_id = fields.Many2one(
        'res.country', default=lambda self: self.env.company.country_id)
    state_id = fields.Many2one(
        'res.country.state', string='State', compute='_compute_route_place',
        domain="[('country_id', '=', country_id)]",
        store=True, readonly=False, precompute=True,
        help="Decides the tax on the clinic's invoices. The state most clinics "
             "of the route are in; change it for a clinic across the border.")
    district_id = fields.Many2one(
        'lab.district', string='District', compute='_compute_route_place',
        store=True, readonly=False, precompute=True)
    similar_count = fields.Integer(compute='_compute_similar')
    similar_html = fields.Html(compute='_compute_similar', sanitize=False)

    # ------------------------------------------------------------------- routes
    @api.model
    def _my_routes(self):
        return self.env.user.fw_route_ids.sudo()

    @api.model
    def _route_choices(self):
        return [(str(route.id), route.name) for route in self._my_routes()]

    @api.model
    def _default_route_key(self):
        """Their route when there is one to speak of: the only one, or the only
        one they lead while covering another today. With several of their own
        it is asked - a clinic filed on the wrong route is somebody else's."""
        routes = self._my_routes()
        own = routes.filtered(lambda r: r.user_id == self.env.user)
        for candidates in (routes, own):
            if len(candidates) == 1:
                return str(candidates.id)
        return False

    def _route(self):
        self.ensure_one()
        routes = self._my_routes()
        return routes.filtered(lambda r: str(r.id) == self.route_key)

    @api.model
    def default_get(self, fields_list):
        if not self._my_routes():
            raise UserError(_(
                "You are not on a sales route yet, so a new clinic would have "
                "nowhere to belong. Ask your manager to put you on one."))
        return super().default_get(fields_list)

    @api.depends('route_key')
    def _compute_route_facts(self):
        several = len(self._my_routes()) > 1
        for wizard in self:
            wizard.several_routes = several
            wizard.route_name = wizard._route().name or False

    @api.depends('route_key')
    def _compute_route_place(self):
        """The state the route is in, and its district when it has only one."""
        Partner = self.env['res.partner'].sudo()
        for wizard in self:
            route = wizard._route()
            state = district = False
            if route:
                on_route = [('team_id', '=', route.id), ('parent_id', '=', False)]
                states = Partner._read_group(
                    on_route + [('state_id', '!=', False)], ['state_id'], ['__count'],
                    order='__count DESC', limit=1)
                state = states[0][0].id if states else False
                districts = Partner._read_group(
                    on_route + [('district_id', '!=', False)], ['district_id'], ['__count'],
                    limit=2)
                district = districts[0][0].id if len(districts) == 1 else False
            wizard.state_id = state or self.env.company.state_id.id or False
            wizard.district_id = district

    # --------------------------------------------------------------- duplicates
    def _similar(self):
        """The clinics already on this person's routes that this one may be:
        [(partner, why)], the surest first. Every route of theirs is searched,
        the chosen one first - a round is one territory to its executive."""
        self.ensure_one()
        phones = phone_keys(self.phone)
        if not (words_of(self.name) or phones):
            return []
        routes = self._my_routes()
        chosen = self._route()
        clinics = self.env['res.partner'].sudo().search(
            [('team_id', 'in', routes.ids), ('parent_id', '=', False)], order='name')
        # the towns of the round, as they are written on it
        places = {w for text in [self.city, *routes.mapped('name'), *clinics.mapped('city')]
                  for w in words_of(text) if len(w) > 2}
        mine = name_key(self.name, places)
        has_wa = 'whatsapp_number' in clinics._fields
        found = []
        for clinic in clinics:
            same_phone = bool(phones & phone_keys(
                clinic.phone, clinic.whatsapp_number if has_wa else ''))
            name = alike(mine, name_key(clinic.name, places))
            if same_phone and name == 'same':
                rank, why = 0, _("same name and phone number")
            elif same_phone:
                rank, why = 1, _("same phone number")
            elif name == 'same':
                rank, why = 2, _("same name")
            elif name == 'similar':
                rank, why = 3, _("similar name")
            else:
                continue
            found.append((rank, clinic.team_id != chosen, clinic.name or '', clinic, why))
        found.sort(key=lambda row: row[:3])
        return [(row[3], row[4]) for row in found]

    @api.depends('name', 'phone', 'route_key')
    def _compute_similar(self):
        for wizard in self:
            similar = wizard._similar()
            wizard.similar_count = len(similar)
            rows = Markup()
            for partner, why in similar[:SHOWN]:
                where = ', '.join(filter(None, [
                    (partner.city or '').strip(), (partner.street or '').strip()]))
                facts = ' · '.join(filter(None, [
                    where, partner.phone or '',
                    partner.team_id.name if wizard.several_routes else '']))
                rows += Markup(
                    '<div class="o_fw_nclinic_row"><b>%s</b><span>%s</span>'
                    '<em>%s</em></div>') % (partner.name or '', facts, why)
            if len(similar) > SHOWN:
                rows += Markup('<div class="o_fw_nclinic_more">%s</div>') % _(
                    "and %s more", len(similar) - SHOWN)
            wizard.similar_html = rows or False

    # ----------------------------------------------------------------- the act
    def action_add(self):
        """Add the clinic - unless it looks like one already on the round and
        nobody has said it is a different one: then the form comes back with the
        look-alikes and the button that says so."""
        self.ensure_one()
        route = self._route()
        if not route:
            raise UserError(_("Choose the route this clinic is on."))
        name = ' '.join((self.name or '').split()).upper()
        city = ' '.join((self.city or '').split())
        if not name or not city:
            raise UserError(_("A clinic needs its name and its place."))
        similar = self._similar()
        if similar and not self.env.context.get('fw_clinic_different'):
            return {
                'type': 'ir.actions.act_window', 'name': _('New Clinic'),
                'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new',
            }
        Partner = self.env['res.partner']
        vals = {
            'name': name,
            'is_clinic': True,
            'team_id': route.id,
            'phone': (self.phone or '').strip() or False,
            'city': city,
            'street': ' '.join((self.street or '').split()) or False,
            'state_id': self.state_id.id or False,
            'country_id': (self.state_id.country_id or self.env.company.country_id).id or False,
            'district_id': self.district_id.id or False,
            'doctor_name': ' '.join((self.doctor_name or '').split()) or False,
        }
        if 'l10n_in_gst_treatment' in Partner._fields:
            # no GSTIN is asked for at the door; the office sets it with the number
            vals['l10n_in_gst_treatment'] = 'unregistered'
        # As the executive: res.partner.create is what holds them to their route.
        clinic = Partner.create(vals)
        said = _("Added from the field by %(who)s, on route %(route)s.",
                 who=self.env.user.name, route=route.name)
        if similar:
            said += ' ' + _(
                "Added as a different clinic from: %s.",
                ', '.join('%s (%s)' % (partner.name, why) for partner, why in similar[:SHOWN]))
        clinic.sudo().message_post(body=said, author_id=self.env.user.partner_id.id)
        return {
            'type': 'ir.actions.act_window_close',
            'infos': {'clinic_id': clinic.id, 'clinic_name': clinic.name,
                      'route': route.name},
        }
