# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

KINDS = [
    # (client, 2026-12-16: "there are two types of sintering machines: metal and zirconium")
    ('sinter_zr', 'Zirconia sintering furnace'),
    ('sinter_metal', 'Metal sintering furnace'),
    ('metal_print', 'Metal printer'),
    ('mill', 'Milling machine'),
    ('cast', 'Casting machine'),
    ('cure', 'Curing unit'),
    ('other', 'Other machine'),
]
SINTER = ('sinter_zr', 'sinter_metal')
PREFIX = {'sinter_zr': 'ZS', 'sinter_metal': 'MS', 'metal_print': 'MP', 'mill': 'MIL', 'cast': 'CST',
          'cure': 'CUR', 'other': 'MCH'}
# the benches that work in runs out of the box, and the machine each has (client,
# 2026-12-16: "Sintering and Printing process in work stations are entirely different
# from others. They print multiple works together")
RUN_BENCHES = {
    'lab_masters.wc_resin_printing': ('printer', False),
    # the model printed before the work, on the same 3D printers (client, 2026-12-18:
    # "Model creation (machines print needed in this stage) ... similar to printing")
    'lab_masters.wc_model_creation': ('printer', False),
    'lab_masters.wc_sintering': ('machine', 'sinter_zr'),
    'lab_masters.wc_metal_sintering': ('machine', 'sinter_metal'),
    'lab_masters.wc_metal_printing': ('machine', 'metal_print'),
}


class LabMachine(models.Model):
    """A machine on a bench that takes many jobs at once: a sintering furnace, a
    metal printer. The resin 3D printers are not here - they are the Scans app's
    own (lab.scan.printer), and the board reads them from there."""
    _name = 'lab.machine'
    _description = 'Bench Machine'
    _order = 'sequence, code, id'
    _rec_names_search = ['name', 'code']

    name = fields.Char(required=True)
    code = fields.Char(readonly=True, copy=False, index=True,
                       help="The short name on the machine's label; scanning it at the bench "
                            "opens the machine.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    kind = fields.Selection(KINDS, string='Machine', default='sinter_zr', required=True)
    workcenter_ids = fields.Many2many('mrp.workcenter', 'lab_machine_workcenter_rel', 'machine_id',
                                      'workcenter_id', string='Used At',
                                      help="The benches whose board shows this machine.")
    capacity = fields.Integer('Units per Run', help="How many units fit in one run. 0: no limit shown.")
    cycle_minutes = fields.Integer('Usual Run (minutes)',
                                   help="Offered when a run starts; the board counts down to it.")
    note = fields.Char()
    run_ids = fields.One2many('lab.machine.run', 'machine_id', string='Runs')
    run_count = fields.Integer(compute='_compute_run_count')

    _code_uniq = models.Constraint('unique(code)', 'Two machines cannot share a code.')

    def _compute_run_count(self):
        counts = dict(self.env['lab.machine.run']._read_group(
            [('machine_id', 'in', self.ids)], ['machine_id'], ['__count']))
        for machine in self:
            machine.run_count = counts.get(machine, 0)

    @api.depends('name', 'code')
    def _compute_display_name(self):
        for machine in self:
            machine.display_name = '%s · %s' % (machine.code, machine.name) if machine.code \
                else machine.name

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('code'):
                vals['code'] = self._next_code(vals.get('kind') or 'sinter_zr')
        return super().create(vals_list)

    @api.model
    def _next_code(self, kind):
        """ZS-01, ZS-02 (zirconia furnaces), MS-01 (metal furnaces)... counted from the codes there are, not from a sequence:
        nothing is used up by a try that is rolled back."""
        prefix = PREFIX.get(kind, 'MCH')
        taken = self.with_context(active_test=False).sudo().search(
            [('code', '=like', prefix + '-%')]).mapped('code')
        numbers = [int(c.split('-')[-1]) for c in taken if c.split('-')[-1].isdigit()]
        return '%s-%02d' % (prefix, max(numbers, default=0) + 1)

    def action_view_runs(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Runs of %s', self.display_name),
                'res_model': 'lab.machine.run', 'view_mode': 'list,form',
                'domain': [('machine_id', '=', self.id)], 'context': {'create': False}}


class MrpWorkcenter(models.Model):
    _inherit = 'mrp.workcenter'

    run_mode = fields.Selection(
        [('none', 'One job at a time'), ('printer', 'Runs on the 3D printers'),
         ('machine', 'Runs on its bench machines')],
        string='Works In', default='none', required=True,
        help="A bench that loads many jobs onto one machine shows its machines on the "
             "Station Board: load, start and take off the whole run together.")
    machine_ids = fields.Many2many('lab.machine', 'lab_machine_workcenter_rel', 'workcenter_id',
                                   'machine_id', string='Bench Machines')
    run_machine_kind = fields.Selection(
        KINDS, string='Its Machines Are',
        help="What a machine added from this bench's board is: a zirconia furnace at "
             "Sintering, a metal furnace at Metal/Sintering.")

    @api.model
    def _lab_set_run_benches(self):
        """The printing and sintering benches work in runs. Only a bench still on
        the default is touched: what the lab set stays."""
        for xmlid, (mode, kind) in RUN_BENCHES.items():
            bench = self.env.ref(xmlid, raise_if_not_found=False)
            if bench and bench.run_mode == 'none':
                bench.write({'run_mode': mode, 'run_machine_kind': kind})


class ScanPrinter(models.Model):
    """The Scans app's 3D printers also run the Printing bench's jobs. One machine,
    one thing on it: a bench run keeps scan plates off it, and a plate keeps bench
    runs off."""
    _inherit = 'lab.scan.printer'

    bench_run_ids = fields.One2many('lab.machine.run', 'printer_id', string='Bench Print Orders')
    bench_run_count = fields.Integer(compute='_compute_bench_run')
    bench_run_id = fields.Many2one('lab.machine.run', string='Bench Run Now',
                                   compute='_compute_bench_run')

    def _compute_bench_run(self):
        Run = self.env['lab.machine.run'].sudo()
        running = {run.printer_id.id: run for run in Run.search(
            [('printer_id', 'in', self.ids), ('state', '=', 'running')])}
        counts = dict(Run._read_group([('printer_id', 'in', self.ids)], ['printer_id'], ['__count']))
        for printer in self:
            printer.bench_run_id = running.get(printer.id, False)
            printer.bench_run_count = counts.get(printer, 0)

    def _compute_stats(self):
        super()._compute_stats()
        for printer in self:
            run = printer.bench_run_id
            if run and not printer.is_busy:
                printer.is_busy = True
                printer.expected_free_at = run.expected_end
                printer.status_text = _("Bench run %(run)s · %(n)s job(s) · off %(at)s",
                                        run=run.name, n=len(run.line_ids),
                                        at=printer._clock_text(run.expected_end) or '?')

    def _ensure_free(self):
        self.ensure_one()
        run = self.sudo().bench_run_id
        if run:
            raise UserError(_(
                "%(machine)s is running %(run)s from the %(bench)s bench (%(n)s job(s)), expected "
                "off at %(at)s - take that off first or pick another machine.",
                machine=self.display_name, run=run.name, bench=run.workcenter_id.display_name,
                n=len(run.line_ids), at=self._clock_text(run.expected_end) or '?'))
        return super()._ensure_free()

    def action_view_bench_runs(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': _('Bench print orders on %s', self.display_name),
                'res_model': 'lab.machine.run', 'view_mode': 'list,form',
                'domain': [('printer_id', '=', self.id)], 'context': {'create': False}}
