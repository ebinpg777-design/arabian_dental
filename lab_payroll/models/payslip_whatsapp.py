# -*- coding: utf-8 -*-
"""The payslip to the employee on WhatsApp (client, 2026-12-16: "Provide whatsapp send
button [in] payslips to send payslip pdf to the employees").

The PDF travels the way the lab's other documents do - a private link in the
message, opened in WhatsApp by the person sending. A payslip is the employee's
alone, so two things are stricter here:

* it goes only to a number saved as THAT employee's WhatsApp number. The first
  time, the number is asked for (the employee's private mobile is offered), never
  taken from a work phone, which several people may share;
* its link stops working sooner than an invoice's.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

LINK_DAYS = 30
SENT = ('opened', 'sent', 'delivered', 'read')


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    whatsapp_state = fields.Selection(
        [('none', 'Not sent'), ('sent', 'Sent'), ('seen', 'Opened by employee')],
        string='WhatsApp', compute='_compute_whatsapp')
    whatsapp_sent_at = fields.Datetime('Sent on WhatsApp', compute='_compute_whatsapp')
    whatsapp_number = fields.Char('WhatsApp Number', compute='_compute_whatsapp_number')

    def _compute_whatsapp(self):
        Message = self.env['epg.whatsapp.message'].sudo()
        latest = {}
        for message in Message.search([('res_model', '=', 'hr.payslip'), ('res_id', 'in', self.ids),
                                       ('state', 'in', SENT)], order='id'):
            latest[message.res_id] = message
        for slip in self:
            message = latest.get(slip.id)
            slip.whatsapp_state = 'none' if not message else 'seen' if message.seen_at else 'sent'
            slip.whatsapp_sent_at = message and (message.sent_at or message.opened_at) or False

    @api.depends('employee_id')
    def _compute_whatsapp_number(self):
        for slip in self:
            slip.whatsapp_number = slip.sudo().employee_id.work_contact_id.whatsapp_number or False

    def _whatsapp_payslip_text(self):
        self.ensure_one()
        return _("Dear %(name)s,\nPlease find your payslip for %(month)s.\n- %(company)s",
                 name=self.employee_id.name, company=self.company_id.name,
                 month=format_date(self.env, self.date_from, date_format='MMMM y'))

    def action_whatsapp_payslip(self):
        """The payslip's PDF to the employee. No number on file: ask for it once,
        then go on."""
        self.ensure_one()
        if self.state not in ('done', 'paid'):
            raise UserError(_("Confirm the payslip first: a draft is not sent to the employee."))
        employee = self.sudo().employee_id
        partner = employee.work_contact_id
        if not partner:
            raise UserError(_("%s has no contact to send to. Open the employee and save it once.",
                              employee.name))
        if not partner.whatsapp_number:
            # their own mobile, offered for a look - not the work phone, which may
            # be the office's
            return {
                'type': 'ir.actions.act_window', 'name': _("%s's WhatsApp number", employee.name),
                'res_model': 'lab.whatsapp.number', 'view_mode': 'form', 'target': 'new',
                'context': {'default_partner_id': partner.id,
                            'default_number': employee.private_phone or employee.mobile_phone or False,
                            'then_whatsapp_payslip': self.id},
            }
        report = self.env.ref('ebshel_hr_payroll.action_report_payslip')
        pdf, _ext = report.sudo()._render_qweb_pdf(report.report_name, self.ids)
        filename = 'Payslip - %s - %s.pdf' % (employee.name, self.date_from.strftime('%b %Y'))
        Message = self.env['epg.whatsapp.message']
        before = Message.sudo().search([('res_model', '=', 'hr.payslip'), ('res_id', '=', self.id)])
        action = Message._lab_send_documents(
            self, partner, partner.whatsapp_number,
            [(self._whatsapp_payslip_text(), filename, pdf, 'application/pdf')])
        limit = fields.Datetime.now() + timedelta(days=LINK_DAYS)
        for message in Message.sudo().search([('res_model', '=', 'hr.payslip'), ('res_id', '=', self.id)]) - before:
            if not message.link_expires_at or message.link_expires_at > limit:
                message.link_expires_at = limit
        return action


class LabWhatsappNumber(models.TransientModel):
    _inherit = 'lab.whatsapp.number'

    def action_save(self):
        action = super().action_save()
        slip_id = self.env.context.get('then_whatsapp_payslip')
        if slip_id:
            # the number was asked for in order to send: go on to the payslip
            send = self.env['hr.payslip'].browse(slip_id).exists().action_whatsapp_payslip()
            if send and send.get('tag') == 'epg_whatsapp_send':
                send['params'] = dict(send['params'], close=True)
            return send
        return action
