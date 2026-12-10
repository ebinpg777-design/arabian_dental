# -*- coding: utf-8 -*-
"""Change Type: a case and its order made new work, a rework, a trial or a repair
after the case was submitted.

The executive has no right to write a sale order, so the change is made here, for
them, and only on their own cases and orders; the office and the field managers may
change any. (client, 2026-12-10)
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..models.case_kind import CASE_KINDS

# who may change the type of any order, not only their own
ANY_ORDER_GROUPS = (
    'lab_fieldwork.group_fieldwork_manager',
    'lab_order_control.group_lab_order_checker',
    'sales_team.group_sale_salesman_all_leads',
)


class LabKindChange(models.TransientModel):
    _name = 'lab.kind.change'
    _description = 'Change the type of a case and its order'

    case_id = fields.Many2one('lab.case', readonly=True)
    order_id = fields.Many2one('sale.order', readonly=True)
    order_name = fields.Char(readonly=True)
    patient = fields.Char(readonly=True)
    partner_id = fields.Many2one('res.partner', readonly=True)
    kind_was = fields.Selection(CASE_KINDS, string='Entered as', readonly=True)
    kind = fields.Selection(CASE_KINDS, string='Correct type', required=True)
    rework_reason_id = fields.Many2one('lab.rework.reason', string='Rework Reason')
    rework_origin_id = fields.Many2one(
        'sale.order', string='Original Order',
        domain="[('is_rework', '=', False), ('partner_id', '=?', partner_id), "
               "('id', '!=', order_id)]")
    rework_note = fields.Char('What Came Back')

    @api.model
    def _open(self, order, case):
        order = order.sudo()
        case = case.sudo()
        if order:
            refusal = order._lab_kind_change_refusal()
            if refusal:
                raise UserError(refusal)
        source = order if order else case
        kind = order._lab_kind() if order else case.case_kind
        wizard = self.create({
            'case_id': case.id or False,
            'order_id': order.id or False,
            'order_name': order.name or False,
            'patient': (case.patient if case else order.patient) or False,
            'partner_id': source.partner_id.id or False,
            'kind_was': kind,
            'kind': kind,
            'rework_reason_id': source.rework_reason_id.id or False,
            'rework_origin_id': source.rework_origin_id.id or False,
            'rework_note': source.rework_note or False,
        })
        return {
            'type': 'ir.actions.act_window', 'name': _('Change Type'),
            'res_model': self._name, 'res_id': wizard.id, 'view_mode': 'form',
            'target': 'new',
        }

    @api.onchange('kind')
    def _onchange_kind(self):
        if self.kind != 'rework':
            self.rework_reason_id = False
            self.rework_origin_id = False
            self.rework_note = False

    def _check_allowed(self):
        """Their own cases and orders for an executive; any for the office."""
        user = self.env.user
        if self.env.su or any(user.has_group(g) for g in ANY_ORDER_GROUPS):
            return
        case, order = self.case_id.sudo(), self.order_id.sudo()
        if user in (case.user_id | order.user_id):
            return
        raise AccessError(_(
            "%(what)s is not yours: ask its executive or the office to change its type.",
            what=order.name or case.patient or _("This case")))

    def action_apply(self):
        self.ensure_one()
        self._check_allowed()
        if self.kind == 'rework' and not self.rework_reason_id:
            raise UserError(_("A rework needs its reason: why is it being made again?"))
        case, order = self.case_id.sudo(), self.order_id.sudo()
        if order:
            # the case follows its order (sale.order._lab_case_follows_order)
            order._lab_change_kind(self.kind, reason=self.rework_reason_id,
                                   origin=self.rework_origin_id, note=self.rework_note)
        elif case and case.case_kind != self.kind:
            # submitted, its order not made yet: the order will be made this kind
            case.write({
                'case_kind': self.kind,
                'rework_reason_id': self.rework_reason_id.id or False,
                'rework_origin_id': self.rework_origin_id.id or False,
                'rework_note': self.rework_note or False,
            })
        if case and self.kind != self.kind_was:
            labels = dict(CASE_KINDS)
            case.message_post(body=_(
                "Type changed from %(was)s to %(now)s by %(user)s%(order)s.",
                was=labels[self.kind_was], now=labels[self.kind], user=self.env.user.name,
                order=_(", order %s with it", order.name) if order else ''))
        return {'type': 'ir.actions.act_window_close'}
