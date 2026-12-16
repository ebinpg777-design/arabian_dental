# -*- coding: utf-8 -*-
from odoo import fields, models


class LabTrialType(models.Model):
    """A trial the lab sends to the clinic before it finishes the work.

    Each belongs to the department that makes it and that decides, on the
    doctor's word, how the work goes on (client, 2026-12-16): a resin trial is
    CAD's, a metal trial the Metal department's, a bisque trial Ceramic's. The
    board offers a bench only the trials of its own department.
    """
    _name = 'lab.trial.type'
    _description = 'Trial Type'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    department_id = fields.Many2one(
        'hr.department', 'Department', required=True, ondelete='restrict',
        help="Makes this trial, and decides on the doctor's word where the case's "
             "work goes on from.")
    description = fields.Char(translate=True, help="What the trial is, in a line.")
    color = fields.Char('Colour', default='#5b6b7f')
    icon = fields.Char(default='fa-flask', help="A Font Awesome icon, e.g. fa-cube.")
    check_ids = fields.Many2many(
        'lab.trial.check', 'lab_trial_type_check_rel', 'type_id', 'check_id',
        string='The Doctor Checks',
        help="Ticked for the doctor when the trial is sent: what this trial is for.")
    keep_workcenter_ids = fields.Many2many(
        'mrp.workcenter', 'lab_trial_type_keep_wc_rel', 'type_id', 'workcenter_id',
        string='Goes Out Through',
        help="Benches the trial still passes after it is made, on its way to the "
             "clinic. Every other step after it comes off the trial job.")

    _code_uniq = models.Constraint('unique(code)', 'Each trial type has a code of its own.')


class LabTrialCheck(models.Model):
    """One thing a doctor looks at on a trial - and, when it is not right, one thing
    the feedback names."""
    _name = 'lab.trial.check'
    _description = 'Trial Check'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
