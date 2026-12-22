# -*- coding: utf-8 -*-
"""How a company's scans become orders - one of two ways, chosen in Settings.

**Order after printing** (the default, and how the module was built): the register is
its own document with its own number; its patients are printed plate by plate, and
only then are their orders made, one per patient.

**The scan is the order** (client, 2026-12-17): for a lab whose production runs on
work stations, where a scan is just another way a case arrives. Confirming the register
makes its ONE sale order at once and the register takes that order's number - no
second number to quote, no order typed again later, and never two orders from one
register. From there the case is the order's job: its benches, and the machine that
prints it, are read off the job (see lab_scan_station), and the register's own plates
are not used.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from .scan_line import ARCH_TO_JAW  # noqa: F401  (it lived here; still importable from here)

MODES = [
    ('separate', 'Order after printing'),
    ('job', 'The scan is the order'),
]
# What a register is called before its order exists, in the "scan is the order" way.
DRAFT_NAME = 'New scan'


class ResCompany(models.Model):
    _inherit = 'res.company'

    lab_scan_mode = fields.Selection(
        MODES, string='Scans Become Orders', default='separate', required=True,
        help="Order after printing: a register has its own number, is printed plate by plate and "
             "its orders are made afterwards, one per patient.\n"
             "The scan is the order: confirming a register makes its one sale order and the "
             "register takes that order's number; printing is followed from the order's job.")
    lab_scan_confirm_order = fields.Boolean(
        'Confirm the Order with the Scan', default=True,
        help="With 'The scan is the order': the order is confirmed in the same step, so its jobs "
             "start at once. An order the lab's own checks hold back (verification, credit "
             "limit) stays a quotation and says why.")


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    lab_scan_mode = fields.Selection(related='company_id.lab_scan_mode', readonly=False)
    lab_scan_confirm_order = fields.Boolean(related='company_id.lab_scan_confirm_order', readonly=False)


class Scan(models.Model):
    _inherit = 'lab.scan'

    scan_mode = fields.Selection(related='company_id.lab_scan_mode', string='Scan Workflow')
    sale_order_id = fields.Many2one(
        'sale.order', string='Order', readonly=True, copy=False, index='btree_not_null',
        help="The register's one order, where the scan is the order. Its number is the register's.")
    order_state = fields.Selection(related='sale_order_id.state', string='Order Status')

    def _is_job_mode(self):
        self.ensure_one()
        return self.company_id.lab_scan_mode == 'job'

    # ------------------------------------------------------------------ crud
    @api.model_create_multi
    def create(self, vals_list):
        Company = self.env['res.company']
        for vals in vals_list:
            company = Company.browse(vals['company_id']) if vals.get('company_id') else self.env.company
            # no number of its own: it takes its order's at Confirm
            if company.lab_scan_mode == 'job' and vals.get('name', 'New') == 'New':
                vals['name'] = DRAFT_NAME
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        if 'attachment_ids' in vals:
            # a file that arrives after the order was made reaches the order too
            for scan in self.filtered('sale_order_id'):
                scan._job_copy_files(scan.sale_order_id)
        return res

    # ------------------------------------------------------------------ confirm
    def action_confirm(self):
        job = self.filtered(lambda s: s._is_job_mode())
        for scan in job:
            if scan.state == 'draft':
                scan._job_check()
        res = super().action_confirm()
        for scan in job:
            if not scan.sale_order_id:
                scan._job_make_order()
        return res

    def _job_check(self):
        """What the order needs, asked at Confirm because the order is made there."""
        self.ensure_one()
        problems = []
        if not self.partner_id:
            problems.append(_("the doctor or clinic"))
        if not self.line_ids:
            problems.append(_("at least one line"))
        if self.line_ids.filtered(lambda l: not l.product_id):
            problems.append(_("a product on every line"))
        names = {(l.patient_name or '').strip().casefold() for l in self.line_ids} - {''}
        if len(names) > 1:
            problems.append(_("one patient only - a register is one order here, so the other "
                              "patient goes on a register of their own"))
        if self.line_ids and not names:
            problems.append(_("the patient's name"))
        if problems:
            raise UserError(_("Before %(scan)s can be confirmed it needs %(what)s.",
                              scan=self.display_name, what='; '.join(problems)))

    def _job_order_values(self):
        self.ensure_one()
        lines = self.line_ids.sorted(lambda l: (l.sequence, l.id))
        first = lines[:1]
        vals = self._order_values(first)
        vals['order_line'] = [Command.create(line._order_line_values()) for line in lines]
        vals['patient'] = next((l.patient_name.strip() for l in lines if (l.patient_name or '').strip()), False)
        # the register's own instructions first, then what each line says
        said = [(self.instruction or '').strip()] + [(l.description or '').strip() for l in lines]
        vals['instruction'] = '; '.join(dict.fromkeys(filter(None, said))) or False
        notes = [(l.note or '').strip() for l in lines] + [(self.note or '').strip()]
        if 'lab_note' in self.env['sale.order']._fields:
            vals['lab_note'] = '\n'.join(dict.fromkeys(filter(None, notes))) or False
        vals['origin'] = False            # the register carries the order's own number
        dates = [d for d in lines.mapped('date_delivery') if d]
        if dates:
            vals['date_due'] = min(dates)
        Order = self.env['sale.order']
        # a scanned case, the way the lab's own Scan cases mark it
        if 'is_3d_model_print' in Order._fields:
            vals['is_3d_model_print'] = True
        return vals

    def _job_copy_files(self, order):
        self.ensure_one()
        # on the order's side the person may have no rights of their own (see _job_make_order)
        self, order = self.sudo(), order.sudo()
        Attachment = self.env['ir.attachment']
        have = set(Attachment.search([('res_model', '=', 'sale.order'), ('res_id', '=', order.id)]).mapped('checksum'))
        for att in self.attachment_ids | self.line_ids.attachment_ids:
            if att.checksum not in have:
                att.copy({'res_model': 'sale.order', 'res_id': order.id})
                have.add(att.checksum)

    def _job_take_order(self, order, made):
        """The register and the order become one case, under the order's number."""
        self.ensure_one()
        self.line_ids.filtered(lambda l: not l.sale_order_id) \
            .with_context(scan_workflow=True).write({'sale_order_id': order.id})
        was = self.name
        vals = {'sale_order_id': order.id, 'name': order.name, 'date_ordered': fields.Datetime.now()}
        if self.state == 'draft':
            vals.update(state='confirmed', confirm_user_id=self.env.uid, date_confirmed=fields.Datetime.now())
        self._move(vals)
        self._job_copy_files(order)
        if made:
            order.message_post(body=_("Made from scan register %s.", self._get_html_link()))
            self.message_post(body=Markup(_("Order created: %s")) % order._get_html_link())
        else:
            order.message_post(body=_("Linked to its scan register %s.", self._get_html_link()))
            self.message_post(body=Markup(_("Existing order linked (was %(was)s): %(order)s")) % {
                'was': was, 'order': order._get_html_link()})

    def _job_make_order(self):
        self.ensure_one()
        if self.sale_order_id:
            return self.sale_order_id
        self._job_check()
        # Here the order IS the register, so whoever may register a scan may make its
        # order: a technician on the Scans desk has no Sales right and needs none.
        # Elevated for this one order only, under the person's own name; the lab's checks
        # at confirmation (verification, credit limit) are kept. (client, 2026-12-17)
        self.check_access('write')
        self = self.sudo()
        order = self.env['sale.order'].create(self._job_order_values())
        order.write({'scan_id': self.id, 'scan_line_id': self.line_ids.sorted(lambda l: (l.sequence, l.id))[:1].id})
        self._job_take_order(order, made=True)
        if self.company_id.lab_scan_confirm_order and order.state in ('draft', 'sent'):
            try:
                with self.env.cr.savepoint():
                    order.action_confirm()
            except UserError as error:
                # held back by the lab's own checks: it waits as a quotation, and says why
                reason = str(error.args[0]).split('\n')[0]
                self.message_post(body=_("%(order)s was not confirmed with the scan: %(why)s",
                                         order=order.name, why=reason))
        return order

    def action_job_make_order(self):
        """For a register confirmed before its company's scans became orders."""
        for scan in self:
            if not scan._is_job_mode():
                raise UserError(_("%s: orders are made after printing in this company.", scan.display_name))
            if scan.state in ('draft', 'cancel'):
                raise UserError(_("%s must be confirmed first.", scan.display_name))
            scan._job_make_order()
        return self[:1].action_view_orders() if len(self) == 1 else True

    def _job_link_order(self, order):
        """An order the lab already has - a field executive's Scan case, say - is this
        register's order: every line of the register goes to it."""
        self.ensure_one()
        if self.sale_order_id:
            raise UserError(_("%(scan)s already has its order (%(order)s).",
                              scan=self.display_name, order=self.sale_order_id.name))
        if order.state == 'cancel':
            raise UserError(_("%s is cancelled.", order.name))
        if order.scan_id and order.scan_id != self:
            raise UserError(_("%(order)s is already the order of register %(scan)s.",
                              order=order.name, scan=order.scan_id.display_name))
        order.write({'scan_id': self.id, 'scan_line_id': self.line_ids[:1].id})
        if not self.partner_id:
            self._move({'partner_id': order.partner_id.commercial_partner_id.id})
        self._job_take_order(order, made=False)
        return True

    def _link_orders(self, pairs, copy_files=True):
        self.ensure_one()
        if self._is_job_mode():
            orders = self.env['sale.order'].browse({order.id for _line, order in pairs})
            if len(orders) != 1:
                raise UserError(_("A register is one order here: choose the one order it belongs to."))
            return self._job_link_order(orders)
        return super()._link_orders(pairs, copy_files=copy_files)

    # ------------------------------------------------------------------ the other way's buttons
    def action_send_to_print(self):
        job = self.filtered(lambda s: s._is_job_mode())
        if job:
            raise UserError(_(
                "Here a scan is printed as part of its order's job: the Printing bench loads the job "
                "on a machine from the Station Board, and the register follows it. (%s)",
                ', '.join(job.mapped('name'))))
        return super().action_send_to_print()

    def action_create_orders(self):
        self.ensure_one()
        if self._is_job_mode():
            if self.state in ('draft', 'cancel'):
                raise UserError(_("%s must be confirmed first.", self.display_name))
            self._job_make_order()
            return self.action_view_orders()
        return super().action_create_orders()

    def action_view_orders(self):
        """Somebody who registers scans but has no right to open orders is told the
        order's number instead of meeting an access error."""
        if self.env['sale.order'].has_access('read'):
            return super().action_view_orders()
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _("The order is %s.", ', '.join(self.sudo().line_ids.sale_order_id.mapped('name'))),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def _job_order_cancelled(self):
        """The order was cancelled: so is the case, and the register says so."""
        for scan in self.filtered(lambda s: s.state != 'cancel'):
            scan._move({'state': 'cancel'})
            scan.message_post(body=_("Cancelled with its order %s.", scan.sale_order_id.name))


class ScanLinkOrders(models.TransientModel):
    _inherit = 'lab.scan.link.orders'

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        scan = self.env['lab.scan'].browse(values.get('scan_id') or self.env.context.get('default_scan_id'))
        # one order for the whole register: one row to choose it on
        if scan and scan._is_job_mode() and values.get('line_ids'):
            values['line_ids'] = values['line_ids'][:1]
        return values


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _action_cancel(self):
        res = super()._action_cancel()
        scans = self.env['lab.scan'].sudo().search([('sale_order_id', 'in', self.ids)])
        scans.filtered(lambda s: s._is_job_mode())._job_order_cancelled()
        return res
