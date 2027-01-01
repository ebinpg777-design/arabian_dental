# -*- coding: utf-8 -*-
"""Machine runs on the Station Board.

A bench that works in runs (mrp.workcenter.run_mode) gets its machines across
the top of its board: free, loading or running, with how long is left. One
dialog loads a machine with the jobs waiting at the bench and starts it; one
more takes the run off. Every method the browser calls is @api.model - an
override without it loses its first argument to record ids.
"""
import calendar

from odoo import _, api, fields, models
from odoo.exceptions import UserError

CLOSED = ('done', 'cancel')
CANDIDATE_LIMIT = 200
FAILURES = {
    'printer': ['Came off the plate', 'Supports failed', 'Ran out of resin', 'Layer shift',
                'Power cut', 'Machine fault', 'Other'],
    'sinter_zr': ['Cracked', 'Chipped', 'Shade not right', 'Distorted', 'Not fully sintered',
                  'Power cut', 'Machine fault', 'Other'],
    'sinter_metal': ['Distorted', 'Not fully sintered', 'Porous', 'Oxidised', 'Power cut',
                     'Machine fault', 'Other'],
    'metal_print': ['Came off the plate', 'Supports failed', 'Ran out of powder', 'Distorted',
                    'Power cut', 'Machine fault', 'Other'],
}
OTHER_FAILURES = ['Damaged', 'Not complete', 'Power cut', 'Machine fault', 'Other']


def _epoch(when):
    return calendar.timegm(when.timetuple()) if when else False


class LabStation(models.AbstractModel):
    _inherit = 'lab.station'

    # ------------------------------------------------------------------ machines
    @api.model
    def _run_bench(self, workcenter_id):
        bench = self.env['mrp.workcenter'].browse(int(workcenter_id or 0)).exists() \
            or self._default_workcenter()
        if not bench:
            raise UserError(_("Choose a station first."))
        role = self.env['mrp.workorder']._bench_role(bench)
        if not role:
            raise UserError(_("You are not posted to %s.", bench.display_name))
        return bench, role

    @api.model
    def _run_machines(self, bench):
        """(printers, machines) this bench runs its jobs on."""
        bench = bench.sudo()
        if bench.run_mode == 'printer':
            return self.env['lab.scan.printer'].sudo().search(
                [('state', '=', 'ready')], order='code, id'), self.env['lab.machine']
        if bench.run_mode == 'machine':
            return self.env['lab.scan.printer'], self.env['lab.machine'].sudo().search(
                [('workcenter_ids', 'in', bench.id)])
        return self.env['lab.scan.printer'], self.env['lab.machine']

    @api.model
    def _run_machine(self, key):
        """A tile's key back to its record: 'p12' a 3D printer, 'm3' a bench machine."""
        key = str(key or '')
        if key[:1] == 'p' and key[1:].isdigit():
            return self.env['lab.scan.printer'].sudo().browse(int(key[1:])).exists(), \
                self.env['lab.machine']
        if key[:1] == 'm' and key[1:].isdigit():
            return self.env['lab.scan.printer'], \
                self.env['lab.machine'].sudo().browse(int(key[1:])).exists()
        return self.env['lab.scan.printer'], self.env['lab.machine']

    @api.model
    def _run_row(self, run, bench=None):
        here = bool(bench and run.workcenter_id == bench)
        return {
            'id': run.id, 'name': run.name, 'state': run.state, 'jobs': run.job_count,
            'units': run.unit_count, 'kind': run._kind_label(),
            'started_epoch': _epoch(run.started_at), 'end_epoch': _epoch(run.expected_end),
            'started': self._clock(run.started_at), 'off_at': self._clock(run.expected_end),
            'minutes': run.minutes, 'note': run.note or '',
            'by': ', '.join(run.user_ids.mapped('name')) or run.started_by_id.name or '',
            'bench': run.workcenter_id.display_name,
            'here': here,
            # the printers are shared by two benches, and the same people work both:
            # whoever is posted to the run's bench takes it off from either board
            'can': here or bool(self.env['mrp.workorder']._bench_role(run.workcenter_id)),
        }

    @api.model
    def _run_tiles(self, bench):
        printers, machines = self._run_machines(bench)
        Run = self.env['lab.machine.run'].sudo()
        running = Run.search([('state', '=', 'running'), '|', ('printer_id', 'in', printers.ids),
                              ('machine_id', 'in', machines.ids)])
        by_printer = {r.printer_id.id: r for r in running if r.printer_id}
        by_machine = {r.machine_id.id: r for r in running if r.machine_id}
        tiles = []
        for printer in printers:
            run = by_printer.get(printer.id)
            plate = printer.running_order_id
            tiles.append({
                'key': 'p%s' % printer.id, 'code': printer.code or '', 'name': printer.name or '',
                'kind': 'printer', 'kind_label': _('3D printer'), 'capacity': 0, 'minutes': 0,
                'busy': 'run' if run else 'plate' if plate else False,
                'status': '' if run or not plate else _("Scans plate %(plate)s · off %(at)s",
                                                          plate=plate.name,
                                                          at=printer._clock_text(plate.expected_end)),
                'run': self._run_row(run, bench) if run else False,
            })
        labels = dict(self.env['lab.machine']._fields['kind'].selection)
        for machine in machines:
            run = by_machine.get(machine.id)
            tiles.append({
                'key': 'm%s' % machine.id, 'code': machine.code or '', 'name': machine.name or '',
                'kind': machine.kind, 'kind_label': labels.get(machine.kind, ''),
                'capacity': machine.capacity, 'minutes': machine.cycle_minutes,
                'busy': 'run' if run else False, 'status': '',
                'run': self._run_row(run, bench) if run else False,
            })
        return tiles

    @api.model
    def get_station(self, workcenter_id=None, person_id=None, done_day=None,
                    query=None, sort=None):
        data = super().get_station(workcenter_id, person_id, done_day, query, sort)
        workcenter = data.get('workcenter')
        data.update(run_mode='none', machines=[])
        if workcenter:
            bench = self.env['mrp.workcenter'].browse(workcenter['id'])
            mode = bench.sudo().run_mode
            if mode != 'none':
                kinds = dict(self.env['lab.machine']._fields['kind'].selection)
                kind = bench.sudo().run_machine_kind or 'other'
                data.update(run_mode=mode, machines=self._run_tiles(bench),
                            run_machine_kind=kind, run_machine_label=kinds.get(kind, ''),
                            now_epoch=_epoch(fields.Datetime.now()))
        return data

    @api.model
    def _card(self, wo, ul_labels=None, usual=None):
        card = super()._card(wo, ul_labels, usual)
        card['run'] = False
        if wo.workcenter_id.sudo().run_mode != 'none' and wo.accepted_at and wo.state not in CLOSED:
            line = wo._lab_run_lines()[:1]
            if line:
                card['run'] = {'id': line.run_id.id, 'name': line.run_id.name,
                               'machine': line.run_id.machine_label or ''}
        return card

    # ------------------------------------------------------------------ the dialog
    @api.model
    def _run_job(self, wo, ul_labels=None, usual=None, again=None):
        card = self._card(wo, ul_labels, usual)
        return {key: card.get(key) for key in (
            'id', 'production', 'order', 'patient', 'clinic', 'product_name', 'ul', 'colour', 'qty',
            'urgent', 'due_label', 'due_state', 'next_station', 'bench_user', 'accepted_at')} | {
            'taken': bool(wo.accepted_at), 'again': (again or {}).get(wo.id, 0)}

    @api.model
    def run_open(self, machine_key, workcenter_id=None):
        """Everything the machine's dialog shows: the machine, the run on it if
        there is one, and - where it is free - the jobs at the bench it can take."""
        bench, role = self._run_bench(workcenter_id)
        # a run whose every job was closed away from the machine is over: the tap
        # that asks about the machine finds it free
        printers, machines = self._run_machines(bench)
        self.env['lab.machine.run'].sudo().search([
            ('state', '=', 'running'), '|', ('printer_id', 'in', printers.ids),
            ('machine_id', 'in', machines.ids)])._release_finished()
        tile = next((t for t in self._run_tiles(bench) if t['key'] == str(machine_key)), None)
        if not tile:
            raise UserError(_("That machine is not on %s's board.", bench.display_name))
        ul_labels, usual = self._ul_labels(), self.env['lab.mrp.report']._usual_days()
        Workorder = self.env['mrp.workorder']
        result = {
            'machine': tile, 'bench': {'id': bench.id, 'name': bench.display_name},
            'can_assign': role in ('manager', 'lead'), 'me': self.env.uid,
            'people': [{'id': u.id, 'name': u.name}
                       for u in (bench.sudo().users | bench.sudo().head_user_ids).sorted('name')],
            'reasons': FAILURES.get(tile['kind'], OTHER_FAILURES),
            'lines': [], 'candidates': [], 'candidate_total': 0,
        }
        if tile['run']:
            run = self.env['lab.machine.run'].sudo().browse(tile['run']['id'])
            for line in run.line_ids:
                job = self._run_job(line.workorder_id.with_env(self.env).sudo(), ul_labels, usual)
                job.update(result=line.result, failure_note=line.failure_note or '')
                result['lines'].append(job)
            return result
        if tile['busy']:
            return result
        # free: the jobs at this bench - arrived, or taken on and not on a machine
        Floor = self.env['report.lab.floor']
        self = Floor._remember_live(self)
        here = self._open_here_ids(bench, Floor._first_steps_shared())
        domain = ['|', '&', ('id', 'in', here), ('accepted_at', '=', False),
                  '&', '&', ('workcenter_id', '=', bench.id), ('accepted_at', '!=', False),
                  ('state', 'not in', CLOSED)]
        steps = Workorder.search(domain, order='id', limit=CANDIDATE_LIMIT)
        on_machine = steps._lab_run_lines().workorder_id
        steps -= on_machine
        failed = dict(self.env['lab.machine.run.line'].sudo()._read_group(
            [('workorder_id', 'in', steps.ids), ('result', '=', 'failed')],
            ['workorder_id'], ['__count']))
        again = {wo.id: n for wo, n in failed.items()}
        result['candidates'] = [self._run_job(wo, ul_labels, usual, again) for wo in steps]
        result['candidate_total'] = Workorder.search_count(domain) - len(on_machine)
        return result

    @api.model
    def run_find(self, code, workcenter_id=None):
        """A job card scanned into the machine's dialog: its step at this bench."""
        bench, _role = self._run_bench(workcenter_id)
        wo = self._workorder_from_code(code, bench)
        if wo.workcenter_id != bench:
            raise UserError(_("%(job)s is at %(where)s, not here.", job=self._job_label(wo),
                              where=wo.workcenter_id.sudo().display_name))
        if wo._lab_run_lines():
            raise UserError(_("%s is already on a machine.", self._job_label(wo)))
        return self._run_job(wo, self._ul_labels(), self.env['lab.mrp.report']._usual_days())

    @api.model
    def run_start(self, machine_key, workorder_ids, user_ids=None, minutes=0, note=False,
                  workcenter_id=None, person_id=None):
        bench, role = self._run_bench(workcenter_id)
        printer, machine = self._run_machine(machine_key)
        printers, machines = self._run_machines(bench)
        if not ((printer and printer in printers) or (machine and machine in machines)):
            raise UserError(_("That machine is not on %s's board.", bench.display_name))
        steps = self.env['mrp.workorder'].browse(
            [int(i) for i in workorder_ids or []]).exists()
        wrong = steps.filtered(lambda s: s.workcenter_id != bench or s.state in CLOSED)
        if wrong:
            raise UserError(_("%s is not waiting at this bench any more. Open the machine again.",
                              self._job_label(wrong[0])))
        # the people running the machine: a lead names them; a technician is the one
        users = self.env['res.users'].browse(
            [int(u) for u in user_ids or []]).exists() if role in ('manager', 'lead') \
            else self.env['res.users']
        users = users or self.env.user
        Seq = self.env['ir.sequence'].sudo()
        run = self.env['lab.machine.run'].sudo().create({
            'name': Seq.next_by_code('lab.machine.run.print' if printer else 'lab.machine.run.machine')
            or _('New'),
            'workcenter_id': bench.id, 'printer_id': printer.id or False,
            'machine_id': machine.id or False,
        })
        run.with_env(self.env)._start(steps, users, minutes, note)
        off = self._clock(run.expected_end)
        return {
            'board': self.get_station(bench.id, person_id),
            'run_id': run.id,
            'message': _("%(run)s started on %(machine)s: %(n)s job(s) taken on together%(off)s.",
                         run=run.name, machine=run.machine_label, n=len(steps),
                         off=_(", off at %s", off) if off else ''),
        }

    @api.model
    def _run_of(self, run_id, bench):
        run = self.env['lab.machine.run'].sudo().browse(int(run_id or 0)).exists()
        if not run:
            raise UserError(_("That run no longer exists."))
        if run.workcenter_id != bench and not self.env['mrp.workorder']._bench_role(
                run.workcenter_id):
            raise UserError(_("%(run)s belongs to %(bench)s: it is taken off by the people of "
                              "that bench.", run=run.name, bench=run.workcenter_id.display_name))
        return run

    @api.model
    def run_finish(self, run_id, failed=None, workcenter_id=None, person_id=None):
        bench, _role = self._run_bench(workcenter_id)
        run = self._run_of(run_id, bench)
        good, bad = run.with_env(self.env)._finish(failed or {})
        message = _("%(run)s off %(machine)s: %(n)s job(s) handed on.", run=run.name,
                    machine=run.machine_label, n=good)
        if bad:
            message += ' ' + _("%(n)s failed - back at %(bench)s to run again.", n=bad,
                               bench=run.workcenter_id.display_name)
        return {'board': self.get_station(bench.id, person_id), 'message': message,
                'good': good, 'bad': bad}

    @api.model
    def run_cancel(self, run_id, workcenter_id=None, person_id=None):
        bench, _role = self._run_bench(workcenter_id)
        run = self._run_of(run_id, bench)
        run.with_env(self.env)._cancel()
        return {'board': self.get_station(bench.id, person_id),
                'message': _("%s cancelled: its jobs are waiting at the bench again.", run.name)}

    @api.model
    def machine_add(self, workcenter_id, name, kind=None, capacity=0, minutes=0):
        """A machine added from the board by the bench's lead: its name is enough."""
        bench, role = self._run_bench(workcenter_id)
        if role not in ('manager', 'lead'):
            raise UserError(_("Only the lead of %s adds its machines.", bench.display_name))
        if bench.sudo().run_mode != 'machine':
            raise UserError(_("%s runs on the 3D printers of the Scans app: add a printer there.",
                              bench.display_name))
        name = (name or '').strip()
        if not name:
            raise UserError(_("Give the machine its name."))
        kinds = dict(self.env['lab.machine']._fields['kind'].selection)
        machine = self.env['lab.machine'].sudo().create({
            'name': name,
            # what this bench's machines are, unless said otherwise
            'kind': kind if kind in kinds else (bench.sudo().run_machine_kind or 'other'),
            'capacity': max(0, int(capacity or 0)), 'cycle_minutes': max(0, int(minutes or 0)),
            'workcenter_ids': [fields.Command.set(bench.ids)],
        })
        return {'board': self.get_station(bench.id), 'key': 'm%s' % machine.id,
                'message': _("%(code)s %(name)s added to %(bench)s.", code=machine.code,
                             name=machine.name, bench=bench.display_name)}

    # ------------------------------------------------------------------ scans
    @api.model
    def _run_machine_from_code(self, code, bench):
        code = (code or '').strip().upper()
        if not code or bench.sudo().run_mode == 'none':
            return False
        printers, machines = self._run_machines(bench)
        printer = printers.filtered(lambda p: (p.code or '').upper() == code)[:1]
        if printer:
            return 'p%s' % printer.id
        machine = machines.filtered(lambda m: (m.code or '').upper() == code)[:1]
        return 'm%s' % machine.id if machine else False

    @api.model
    def scan(self, code, workcenter_id=None, person_id=None, confirmed=False, team=None):
        bench = self.env['mrp.workcenter'].browse(int(workcenter_id or 0)).exists() \
            or self._default_workcenter()
        key = bench and self._run_machine_from_code(code, bench)
        if key:
            # the machine's own label: open it - load it, or take its run off
            return {'action': 'machine', 'machine_key': key,
                    'message': _("Machine %s.", (code or '').strip().upper()),
                    'board': self.get_station(bench.id, person_id)}
        return super().scan(code, workcenter_id, person_id, confirmed, team)
