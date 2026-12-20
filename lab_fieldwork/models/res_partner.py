# -*- coding: utf-8 -*-
import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.fields import Domain
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)


# What `action_fw_set_exception` switches, by the name its buttons send.
FW_SWITCHES = {
    'location': 'fw_location_exception',
    'camera': 'fw_camera_exception',
    'app_only': 'fw_app_only',
    'ignore_foot': 'fw_ignore_foot',
}

class ResPartner(models.Model):
    """A clinic is just a partner with a flag, a pin and a radius.

    Deliberately not a separate model: a clinic is already a customer, already invoiced
    and already has a ledger. A parallel 'clinic' record would mean two things to keep
    in step and two places to look a doctor up.
    """
    _inherit = 'res.partner'

    is_clinic = fields.Boolean('Is a Clinic', index=True)
    visit_radius_m = fields.Float(
        'Visit Radius (m)',
        help="How close an executive must be for the check-in to count as at the "
             "clinic. Blank uses the company default.")
    is_geolocated = fields.Boolean(compute='_compute_is_geolocated', store=True,
                                   string='Pinned on Map')
    visit_ids = fields.One2many('lab.visit', 'partner_id', string='Visits')
    visit_count = fields.Integer(compute='_compute_visit_stats')
    last_visit = fields.Date(compute='_compute_visit_stats', string='Last Visited')
    # Everything the field force has produced at this clinic, reachable from the
    # clinic itself. A doctor's record should answer "what has come of visiting them"
    # without anyone having to build a filter.
    case_count = fields.Integer(compute='_compute_visit_stats', string='Cases')
    case_value = fields.Monetary(compute='_compute_visit_stats', string='Case Value',
                                 currency_field='currency_id')
    collected_total = fields.Monetary(compute='_compute_visit_stats',
                                      string='Collected', currency_field='currency_id')

    # ---------------------------------------------------------------- route scope
    # An executive works one round. Left unfiltered, the clinic picker on a visit
    # offered all 6,395 customers in the database, so a Kollam executive could raise
    # a visit against a Thrissur doctor by mistyping two letters. This narrows what
    # they can pick to the clinics on their OWN sales route - and only for them:
    # managers and administrators plan across routes and still see everything.
    # (client, 2026-08-22)
    #
    # A searchable computed field rather than a record rule on res.partner: a rule
    # would follow the executive into every other screen in Odoo - their own contact
    # card, the company, vendors - and lock them out of records that have nothing to
    # do with sales routes. This constrains the places field work actually offers a
    # clinic, and leaves the rest of the system alone.
    lab_on_my_route = fields.Boolean(
        string='On My Sales Route', compute='_compute_lab_on_my_route',
        search='_search_lab_on_my_route',
        help="For a field-work Executive: true when this clinic sits on a sales "
             "route they work. Always true for managers, who plan across routes.")

    @api.model
    def _lab_route_limited(self):
        """Is the CURRENT user one of the people this restriction is for?

        Only a plain Executive. Administrator implies Manager, so the one manager
        test covers both.
        """
        user = self.env.user
        return (user.has_group('lab_fieldwork.group_fieldwork_executive')
                and not user.has_group('lab_fieldwork.group_fieldwork_manager'))

    @api.model
    def _lab_my_route_ids(self):
        """The sales routes this user works today.

        Both ways a person is attached to a route for good: leading it (`user_id`,
        which is how every route on this database is staffed today) and being
        listed on it (`member_ids`) - plus the routes they are on today by a duty
        (covering a colleague, assisting, assigned for a spell; see
        lab.route.duty). sudo inside because an executive cannot read crm.team.
        """
        return self.env['lab.route.duty']._routes_on(self.env.user).ids

    def _compute_lab_on_my_route(self):
        limited = self._lab_route_limited()
        routes = set(self._lab_my_route_ids()) if limited else set()
        for partner in self:
            if not limited:
                partner.lab_on_my_route = True
                continue
            # A contact under a clinic belongs to the clinic's route, the same
            # fallback the collections and statement figures use.
            team = partner.team_id or partner.commercial_partner_id.team_id
            partner.lab_on_my_route = bool(team) and team.id in routes

    def _search_lab_on_my_route(self, operator, value):
        if operator not in ('=', '!='):
            raise UserError(_("Unsupported operator for On My Sales Route."))
        wanted = (operator == '=') == bool(value)
        if not self._lab_route_limited():
            return [(1, '=', 1)] if wanted else [(0, '=', 1)]
        routes = self._lab_my_route_ids()
        if not routes:
            # Fails CLOSED. An executive with no route assigned picks nothing rather
            # than everything - the empty list is the signal to give them a route,
            # where silently showing all 6,395 clinics would look like it worked.
            return [(0, '=', 1)] if wanted else [(1, '=', 1)]
        domain = ['|', ('team_id', 'in', routes),
                  '&', ('team_id', '=', False),
                       ('commercial_partner_id.team_id', 'in', routes)]
        return domain if wanted else ['!'] + domain

    # ------------------------------------------------------- what an executive reads
    # Odoo 20: the two Executive-group record rules that confined a field executive
    # to their round (own route, clinics they visited) became ONE restriction in
    # security/ir.access.csv (`rule_partner_executive_confined`). In 19 a group rule
    # restricted that group's users; in 20 a row with a group is a PERMISSION, OR-ed
    # with base's "internal users read every contact", so the converted rows
    # confined nobody. A restriction (no group) is AND-ed for everyone, and its
    # domain bites only for a plain executive - not a field manager, nor a system or
    # user administrator who also holds the Executive role (the 19 "all" twins).
    #
    # The restriction reads this field so that what an executive may reach is
    # written once, in Python, and other modules can widen it: lab_delivery adds
    # the clinics an executive carries work to by extending
    # `_fw_reachable_domain`. (A permission row cannot widen a restriction.)
    fw_reachable = fields.Boolean(
        string='Within My Round', compute='_compute_fw_reachable',
        search='_search_fw_reachable', compute_sudo=True,
        help="For a field-work Executive: a clinic on their own route, one they "
             "have visited (with its doctors), an internal user, or the company "
             "itself - what the partner restriction lets them read.")

    @api.model
    def _fw_reachable_domain(self):
        """The partners the CURRENT user reaches as a field executive."""
        user = self.env.user
        # Searched, not read off the cached `user.fw_route_ids`: a route handed
        # over moves its clinics on the very next read.
        routes = self._lab_my_route_ids()
        # Beyond the route: the people the SYSTEM speaks as. Every chatter message
        # has an author - a colleague, OdooBot, the company - and the mail layer
        # reads those partners on every screen load. (2026-08-24)
        # The clinics they have been to: a visit can be off their own route
        # (covering a colleague), and the visit form must still show its clinic.
        # (client, 2026-09-15)
        return Domain.OR([
            [('team_id', 'in', routes)],
            [('commercial_partner_id.team_id', 'in', routes)],
            [('id', '=', user.partner_id.id)],
            [('partner_share', '=', False)],
            [('id', 'in', user.company_ids.partner_id.ids)],
            [('visit_ids.user_id', '=', user.id)],
            [('parent_id.visit_ids.user_id', '=', user.id)],
        ])

    def _compute_fw_reachable(self):
        reachable = set()
        if self.ids:
            reachable = set(self.with_context(active_test=False).search(
                Domain('id', 'in', self.ids) & self._fw_reachable_domain()).ids)
        for partner in self:
            partner.fw_reachable = partner.id in reachable

    def _search_fw_reachable(self, operator, value):
        if operator not in ('in', 'not in'):
            return NotImplemented
        positive = (operator == 'in') == (True in value)
        domain = self._fw_reachable_domain()
        return domain if positive else ~domain

    @api.depends('partner_latitude', 'partner_longitude')
    def _compute_is_geolocated(self):
        for p in self:
            p.is_geolocated = bool(p.partner_latitude) or bool(p.partner_longitude)

    def _compute_visit_stats(self):
        """One grouped query for the whole recordset.

        This used to run a search PER PARTNER. On a form that is invisible; on the
        clinic list it is one query per row, so a lab with four hundred clinics paid
        four hundred round trips to draw one page.
        """
        for p in self:
            p.visit_count = p.case_count = 0
            p.case_value = p.collected_total = 0.0
            p.last_visit = False
        if not self.ids:
            return
        # sudo: these are aggregates shown on the clinic card. The compute runs for
        # EVERY user opening a contact (`case_count` sits on the form for all groups),
        # and a counter clerk or accountant has no lab.visit access — without sudo
        # they got "You are not allowed to access 'Clinic Visit'" just opening Contacts.
        # What is displayed stays governed by the views' `groups` on each field.
        groups = self.env['lab.visit'].sudo()._read_group(
            [('partner_id', 'in', self.ids), ('state', '=', 'done')],
            ['partner_id'],
            ['__count', 'date:max', 'order_count:sum', 'order_value:sum',
             'collected:sum'])
        by_partner = {g[0].id: g[1:] for g in groups}
        for p in self:
            row = by_partner.get(p.id)
            if not row:
                continue
            count, last, cases, value, collected = row
            p.visit_count = count
            p.last_visit = last
            p.case_count = cases or 0
            p.case_value = value or 0.0
            p.collected_total = collected or 0.0

    def action_view_visits(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': 'Visits',
            'res_model': 'lab.visit', 'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }

    def action_view_cases(self):
        """Every case this clinic handed over in the field."""
        self.ensure_one()
        orders = self.env['lab.visit'].search(
            [('partner_id', '=', self.id)]).mapped('order_ids')
        return {
            'type': 'ir.actions.act_window', 'name': _('Cases from Visits'),
            'res_model': 'sale.order', 'view_mode': 'list,form',
            'domain': [('id', 'in', orders.ids)],
        }

    def action_view_collections(self):
        """Money taken at this clinic by hand, and which visit it came from."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Cash Collected Here'),
            'res_model': 'lab.cash.movement', 'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id), ('kind', '=', 'collection')],
            'context': {'create': False},
        }

    def action_view_coverage(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Coverage'),
            'res_model': 'lab.coverage', 'view_mode': 'list',
            'domain': [('partner_id', '=', self.id)],
        }

    @api.model_create_multi
    def create(self, vals_list):
        """A field executive may open a new clinic — on their own round.

        The route is not optional and not a default they can change: the record rule
        that lets an executive READ a clinic tests its route against theirs, so a clinic
        created without one, or on somebody else's, is a clinic they would create and
        then instantly be unable to see. Stamping it here is what makes "executives can
        add a clinic" actually work rather than half-work.

        Write is deliberately NOT granted alongside create: the executive partner rule
        is read-only (perm_write False), so a write ACL would be constrained by no rule
        at all and would let a field executive edit any contact in the company.
        (client, 2026-08-27)
        """
        executive = (not self.env.su
                     and self.env.user.has_group(
                         'lab_fieldwork.group_fieldwork_executive')
                     and not self.env.user.has_group(
                         'lab_fieldwork.group_fieldwork_manager'))
        if executive:
            routes = self.env.user.fw_route_ids
            if not routes:
                raise UserError(_(
                    "You are not on a sales route yet, so a new clinic would have "
                    "nowhere to belong. Ask your manager to put you on one."))
            for vals in vals_list:
                team = vals.get('team_id')
                if team and int(team) not in routes.ids:
                    raise UserError(_(
                        "A clinic you add has to be on one of your own routes (%s).",
                        ', '.join(routes.mapped('name'))))
                vals.setdefault('team_id', routes[0].id)
                # A doctor is a customer; without this the clinic never reaches the
                # lists that matter and cannot be ordered for.
                vals.setdefault('customer_rank', 1)
        return super().create(vals_list)


class ResUsers(models.Model):
    """The routes a person works, for the record rules to read.

    Computed, not stored, for the same reason `fw_clinic_ids` is: a route gains and
    loses its people, and a stale copy would either leak another round's clinics or
    hide the person's own. Kept light on purpose - a rule that walked every partner
    would be evaluated on every read; this returns a handful of route ids and the
    rule joins on them.
    """
    _inherit = 'res.users'

    fw_route_ids = fields.Many2many(
        'crm.team', 'fw_user_route_rel', 'user_id', 'team_id',
        string='My Sales Routes', compute='_compute_fw_routes',
        help="Sales routes this person leads or is a member of, plus the ones "
             "they are on today by a route duty. Read by the partner record rule "
             "that confines a field executive to their own round.")

    fw_menu_ids = fields.Many2many(
        'ir.ui.menu', 'fw_user_menu_rel', 'user_id', 'menu_id',
        string='Field Work Menus', compute='_compute_fw_menus',
        help="The Field Work menu and everything under it. Read by the menu record "
             "rule that gives an executive this one menu and no other.")

    # Two exceptions the lab grants a person whose phone cannot do what the
    # field screens ask of it. Read by every screen through the session (see
    # ir_http.session_info) and by the server rules that would otherwise
    # refuse or flag the record. (client, 2026-09-28)
    fw_location_exception = fields.Boolean(
        string='Location Access Exception',
        help="This person's phone cannot give a position. Field work then "
             "records the time only: no location is asked for or stored on "
             "their visits, deliveries or day trail, and no location warning "
             "is shown to them or raised on their day sheet.")
    fw_camera_exception = fields.Boolean(
        string='Camera Access Exception',
        help="This person's phone cannot scan. On dispatched deliveries they "
             "type the order number from the case's sticker instead of scanning it.")

    # Not an exception but a rule, and for one person at a time: somebody whose
    # days keep being run from the phone's browser. A browser records the road
    # only while its page is in front with the screen on, so those days' trails
    # came out well short of the vehicle's own reading, where the same person's
    # days in the app agreed with it. A red strip on My Day said so and was
    # read past every morning. With this on, their My Day does not
    # run in a phone's browser at all and a day cannot be started from one.
    # Off for everybody until it is switched on for somebody. (client,
    # 2026-12-15: "has KM differences ... do not affect others")
    fw_app_only = fields.Boolean(
        string='ADL Pro Only',
        help="For this person, My Day does not run in a phone's browser and a "
             "day cannot be started from one: they are sent to the ADL Pro app, "
             "which records the road with the screen off. A desk computer is "
             "not affected, and nobody else is.")

    # For one phone at a time: one whose motion sensor says "on foot" while the
    # person rides. Its every move off a clinic's door was counted as a walk, and
    # a walk is not travel, so its days came out short of the vehicle's own
    # reading - a phone saying "on foot" at riding speed through most of the day,
    # where the other phones hardly ever say it. With this on, the trail does not
    # believe that phone's "on foot" where its own speedometer read a ride: the
    # speed decides there, as for a phone that gives no sensor reading. A walk
    # reads its pace and stays a walk; "in a vehicle" and "still" are believed.
    # (client, 2026-12-20: "has some Km difference in vehicle and GPS. May be his
    # phone's issue. Please fix without affecting others")
    fw_ignore_foot = fields.Boolean(
        string='Ignore "On Foot" Reading',
        help="This person's phone says \"on foot\" while they ride. With this on, "
             "their trail does not believe \"on foot\" where the phone's own "
             "speedometer read riding speed, so their km travelled is not cut by "
             "rides counted as walks; a walk at walking pace stays a walk. Nobody "
             "else is affected. A trip already approved and a day sheet already "
             "signed keep their figures.")

    def action_fw_set_exception(self):
        """Switch one phone exception on or off, from the executive's profile.

        A field-work administrator sets these, and does not hold Odoo's user-manager
        right that editing a user record needs - the boxes on the form were shown to
        them and could not be ticked. So the switch is a button, checked here and
        written elevated, and the change is written on the person's record."""
        which = self.env.context.get('fw_exception')
        value = bool(self.env.context.get('fw_value'))
        if which not in FW_SWITCHES:
            raise UserError(_("That is not a phone exception."))
        if not (self.env.su or self.env.user.has_group('lab_fieldwork.group_fieldwork_admin')
                or self.env.user.has_group('base.group_system')):
            raise AccessError(_("Only a Field Work administrator sets a phone exception."))
        field = FW_SWITCHES[which]
        label = self._fields[field].string
        for user in self.sudo():
            if user[field] == value:
                continue
            user.write({field: value})
            user.partner_id.message_post(body=_(
                "%(label)s switched %(state)s by %(who)s.", label=label,
                state=_("on") if value else _("off"), who=self.env.user.name))
            if which == 'ignore_foot':
                user._fw_refresh_recent_km()
        return True

    def _fw_refresh_recent_km(self):
        """The km of this person's recent days read again, now: the days the road
        job keeps measuring (ROAD_OPEN_DAYS). An approved trip and a signed day sheet
        keep their figures (_refresh_day_km)."""
        from .location_road import ROAD_OPEN_DAYS
        Ping = self.env['lab.location.ping'].sudo()
        for user in self.sudo():
            since = Ping._today_for(user) - timedelta(days=ROAD_OPEN_DAYS)
            self.env.cr.execute("SELECT DISTINCT date FROM lab_location_ping WHERE user_id = %s AND date >= %s",
                                [user.id, since])
            for (day,) in self.env.cr.fetchall():
                Ping._refresh_day_km(user, day)

    def _fw_app_only(self):
        """Is this person on "ADL Pro only"? Read elevated, as the exceptions are."""
        self.ensure_one()
        return bool(self.sudo().fw_app_only)

    def _fw_phone_exceptions(self):
        """{'location': bool, 'camera': bool} for one user, read elevated: a
        person may not be able to read their own user record's fields."""
        self.ensure_one()
        me = self.sudo()
        return {'location': bool(me.fw_location_exception),
                'camera': bool(me.fw_camera_exception)}

    def _compute_fw_routes(self):
        # Standing membership plus today's duties, read elevated inside: an
        # executive cannot read crm.team, and must still resolve their own.
        Duty = self.env['lab.route.duty']
        for user in self:
            user.fw_route_ids = Duty._routes_on(user)

    fw_is_field_person = fields.Boolean(
        string='Works the Field', compute='_compute_fw_is_field_person',
        search='_search_fw_is_field_person',
        help="Someone who works a round: a field-work Executive or Manager. The "
             "Executive pickers use this so the list is colleagues rather than "
             "every login in the database.")

    def _fw_field_group_ids(self):
        """The groups that make somebody a field person, if installed."""
        ids = []
        for xmlid in ('lab_fieldwork.group_fieldwork_executive',
                      'lab_fieldwork.group_fieldwork_manager'):
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group:
                ids.append(group.id)
        return ids

    def _compute_fw_is_field_person(self):
        groups = set(self._fw_field_group_ids())
        for user in self:
            user.fw_is_field_person = bool(groups & set(user.all_group_ids.ids))

    def _search_fw_is_field_person(self, operator, value):
        if operator not in ('=', '!='):
            raise UserError(_("Unsupported operator for Works the Field."))
        wanted = (operator == '=') == bool(value)
        groups = self._fw_field_group_ids()
        if not groups:
            return [(1, '=', 1)] if not wanted else [(0, '=', 1)]
        # all_group_ids covers implied groups, so an Administrator (who implies
        # Manager) is a field person without being listed twice.
        domain = [('all_group_ids', 'in', groups)]
        return domain if wanted else ['!'] + domain

    @api.model
    def _fw_migrate_manager_split(self):
        """One-shot: whoever held the old single Manager role directly lands on
        Operational Manager - the day-to-day half of what that role was. The
        Marketing Manager role starts empty and is assigned by name; the
        Administrator implies both desks, so nothing is unapprovable meanwhile.

        Guarded by a parameter, not by noupdate: a <function> in noupdate data
        never runs on upgrade at all, and one that reruns every upgrade would
        quietly re-grant a role the client had deliberately taken away.
        """
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_str('lab_fieldwork.manager_split_done'):
            return False
        base = self.env.ref('lab_fieldwork.group_fieldwork_manager',
                            raise_if_not_found=False)
        ops = self.env.ref('lab_fieldwork.group_fieldwork_ops_manager',
                           raise_if_not_found=False)
        marketing = self.env.ref('lab_fieldwork.group_fieldwork_marketing_manager',
                                 raise_if_not_found=False)
        if not (base and ops and marketing):
            return False
        moved = self.env['res.users']
        for user in base.sudo().user_ids:      # DIRECT holders only
            roles = user.all_group_ids
            if ops in roles or marketing in roles:
                continue
            user.sudo().write({'group_ids': [(4, ops.id)]})
            moved |= user
        icp.set_str('lab_fieldwork.manager_split_done', '1')
        if moved:
            _logger.info("manager split: %s moved to Operational Manager",
                         moved.mapped('login'))
        return True

    def _compute_fw_menus(self):
        """The Field Work subtree, resolved here because a rule domain cannot.

        `domain_force` is evaluated with only `user`, `company_ids` and `time` in
        scope - there is no `ref()` - so the subtree is resolved on the user record
        and the rule simply reads it. sudo because the rule is what grants menu
        visibility in the first place; resolving it must not depend on it.
        """
        Menu = self.env['ir.ui.menu'].sudo()
        root = self.env.ref('lab_fieldwork.menu_fieldwork_root',
                            raise_if_not_found=False)
        subtree = Menu.search([('id', 'child_of', root.id)]) if root else Menu.browse()
        for user in self:
            user.fw_menu_ids = subtree
