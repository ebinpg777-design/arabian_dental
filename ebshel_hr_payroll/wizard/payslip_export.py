# Part of ebshel_hr_payroll. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models
from odoo.tools.binary import BinaryBytes


class HrPayslipExport(models.TransientModel):
    _name = 'hr.payslip.export'
    _description = 'Export a Pay Run'

    run_id = fields.Many2one('hr.payslip.run', required=True, ondelete='cascade')
    file_format = fields.Selection(
        selection='_selection_file_format', string='File', required=True,
        default=lambda self: self._selection_file_format()[0][0])

    @api.model
    def _selection_file_format(self):
        return self.env['hr.payslip.run']._export_formats()

    def action_export(self):
        """Make the file, keep it on the pay run and hand it to the browser."""
        self.ensure_one()
        name, content, mimetype = self.run_id._export(self.file_format)
        attachment = self.env['ir.attachment'].create({
            'name': name, 'raw': BinaryBytes(content), 'mimetype': mimetype,
            'res_model': 'hr.payslip.run', 'res_id': self.run_id.id,
        })
        self.run_id.message_post(
            body=self.env._("Exported: %s", dict(self._selection_file_format())[self.file_format]),
            attachment_ids=attachment.ids)
        return {
            'type': 'ir.actions.act_url', 'target': 'download',
            'url': '/web/content/%s?download=true' % attachment.id,
        }
