# -*- coding: utf-8 -*-
"""The Scans desk on the Station Board, and a scan's files at the bench.

Two audiences, two doors:

* the people who register scans (the Scans app's own groups) get the desk - what has
  arrived, what is in the lab - and act on a register with their own rights;
* a bench gets a job's scan files and download link, and nothing else of the register.
  Read as superuser for manufacturing users only, as a fixed list of plain values.
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

SCAN_GROUPS = ('lab_scan_register.group_scan_user', 'lab_scan_register.group_scan_manager')
DESK_LIMIT = 60
# A printed register stays on the desk's "in the lab" list this long.
PRINTED_DAYS = 2


class LabStation(models.AbstractModel):
    _inherit = 'lab.station'

    # ------------------------------------------------------------------ who
    @api.model
    def _scan_desk_user(self):
        user = self.env.user
        return any(user.has_group(g) for g in SCAN_GROUPS)

    @api.model
    def _scan_desk_on(self):
        return self.env.company.sudo().lab_scan_mode == 'job' and self._scan_desk_user()

    @api.model
    def _scan_desk_check(self):
        if not self._scan_desk_on():
            raise AccessError(_("The Scans desk is for the people who register scans."))

    # ------------------------------------------------------------------ the board
    @api.model
    def get_station(self, workcenter_id=None, person_id=None, done_day=None,
                    query=None, sort=None):
        data = super().get_station(workcenter_id, person_id, done_day, query, sort)
        data['scan_desk'] = False
        if self._scan_desk_on():
            # one count on a small, indexed table - the board asks every few seconds
            data['scan_desk'] = {'todo': self.env['lab.scan'].sudo().search_count(
                [('state', '=', 'draft'), ('company_id', '=', self.env.company.id)])}
        return data

    @api.model
    def _card(self, wo, ul_labels=None, usual=None):
        card = super()._card(wo, ul_labels, usual)
        # the order already knows its register: no search per card
        scan = wo.production_id.sale_id.sudo().scan_id
        card['scan'] = bool(scan)
        return card

    # ------------------------------------------------------------------ the desk
    @api.model
    def _scan_when(self, value):
        return self._lab_time(value).strftime('%d %b %H:%M') if value else ''

    @api.model
    def scan_desk(self):
        """What has arrived and waits to be registered, and the scans in the lab."""
        self._scan_desk_check()
        Scan = self.env['lab.scan']
        company = [('company_id', '=', self.env.company.id)]
        sources = dict(Scan._fields['source']._description_selection(self.env))
        states = dict(Scan._fields['state']._description_selection(self.env))
        drafts = Scan.search(company + [('state', '=', 'draft')], order='date_received desc, id desc',
                             limit=DESK_LIMIT)
        todo = []
        for scan in drafts:
            missing = []
            if not scan.partner_id:
                missing.append(_("clinic"))
            if not scan.line_ids or not any((l.patient_name or '').strip() for l in scan.line_ids):
                missing.append(_("patient"))
            if not scan.line_ids or scan.line_ids.filtered(lambda l: not l.product_id):
                missing.append(_("product"))
            todo.append({
                'id': scan.id,
                'patient': scan.patient_names or '',
                'clinic': scan.partner_id.display_name or scan.clinic_name or scan.doctor_name or '',
                'clinic_known': bool(scan.partner_id),
                'source': sources.get(scan.source, ''),
                'channel': scan.channel_id.name or '',
                'received': self._scan_when(scan.date_received),
                'products': ', '.join(scan.line_ids.product_id.mapped('display_name')[:3]),
                'files': scan.attachment_count,
                'link': bool(scan.download_url),
                'missing': missing,
            })
        horizon = fields.Datetime.subtract(fields.Datetime.now(), days=PRINTED_DAYS)
        live = Scan.search(company + [
            ('sale_order_id', '!=', False), '|', ('state', 'in', ('confirmed', 'printing', 'in_progress')),
            '&', ('state', '=', 'printed'), ('date_printed', '>=', horizon)],
            order='date_confirmed desc, id desc', limit=DESK_LIMIT)
        track = live._job_track()
        order_states = dict(self.env['sale.order']._fields['state']._description_selection(self.env))
        # Field Work, where it is installed, asks the doctor's route to acknowledge an
        # order the lab made: the desk shows whether they have, and who.
        route_asked = 'fw_ack_state' in self.env['sale.order']._fields
        lab = []
        for scan in live:
            t = track[scan.id]
            order = scan.sudo().sale_order_id
            ack = (order.fw_ack_state or '') if route_asked else ''
            lab.append({
                # read elevated: a bench has no right on the sales routes, only on its name here
                'route': scan.sudo().team_id.name or '',
                'ack': ack,
                'ack_by': order.fw_ack_user_id.name or '' if ack == 'done' else '',
                'ack_when': self._scan_when(order.fw_ack_date) if ack == 'done' else '',
                'id': scan.id,
                'name': scan.name,
                'patient': scan.patient_names or '',
                'clinic': scan.partner_id.display_name or '',
                'state': scan.state,
                'state_label': states.get(scan.state, ''),
                'quotation': order.state in ('draft', 'sent'),
                'order_state': order_states.get(order.state, ''),
                'where': t['where'],
                'machine': t['machine'],
                'expected_end': self._scan_when(t['expected_end']),
                'progress': t['progress'],
                'jobs': t['jobs'],
                'files': scan.attachment_count,
                'link': bool(scan.download_url),
            })
        return {'todo': todo, 'lab': lab,
                'form_view_id': self.env.ref('lab_scan_station.view_scan_form_desk').id}

    @api.model
    def scan_desk_confirm(self, scan_id):
        """Confirm & create order, from the desk - with the person's own rights."""
        self._scan_desk_check()
        scan = self.env['lab.scan'].browse(int(scan_id)).exists()
        if not scan:
            raise UserError(_("That register is no longer there."))
        scan.action_confirm()
        order = scan.sudo().sale_order_id
        return {'name': scan.name, 'confirmed': order.state not in ('draft', 'sent'),
                'message': _("%s is registered and its order is made.", scan.name)}

    # ------------------------------------------------------------------ at the bench
    @api.model
    def scan_files(self, workorder_id):
        """The scan behind a job, for whoever has the job in hand: where the files are.

        Read elevated like the rest of the floor look-ups, and for the floor only. The
        files' links carry their own tokens, so a bench needs no right on the Scans app.
        """
        self._check_floor_reader()
        wo = self.env['mrp.workorder'].sudo().browse(int(workorder_id)).exists()
        scan = wo.production_id.sale_id.scan_id if wo else self.env['lab.scan'].sudo()
        if not scan:
            return {'found': False}
        files = []
        for att in (scan.attachment_ids | scan.line_ids.attachment_ids).sorted('name'):
            token = att.generate_access_token()[0]
            files.append({'name': att.name or '', 'size': scan._human_size(att.file_size or 0),
                          'url': '/web/content/%s?download=true&access_token=%s' % (att.id, token)})
        return {
            'found': True,
            'name': scan.name,
            'patient': scan.patient_names or '',
            'received': self._scan_when(scan.date_received),
            'channel': scan.channel_id.name or '',
            'asked': '; '.join(filter(None, scan.line_ids.mapped('description'))),
            'note': scan.note or '',
            'link': scan.download_url or '',
            'link_expires': fields.Date.to_string(scan.download_expiry) if scan.download_expiry else '',
            'files': files,
        }
