# -*- coding: utf-8 -*-
"""What a bench-bound reader's board says about the benches beside their own.

(client, 2026-12-14: "Improve the UI of manufacturing Station board ... add more
innovative features which helps users more. Improve the loading and performances")

A bench-bound user reads only the work at their own benches. Three things on
their board are ABOUT another bench, and read as them all three were blank:
where a job goes next, what they sent on that nobody has taken, and how long a
job has stood here since the bench before let go of it. Only an administrator
ever saw the board the way it was drawn.
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBenchReadsItsOwnBoard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        bound = [cls.env.ref('base.group_user').id,
                 cls.env.ref('mrp.group_mrp_user').id,
                 cls.env.ref('lab_workcenter_scan.group_workcenter_bound').id]
        cls.tech = cls.env['res.users'].create({
            'name': 'Bound Tech', 'login': 'bench_view_tech',
            'group_ids': [(6, 0, bound)]})
        cls.before = cls.env['mrp.workcenter'].create({'name': 'View Cast'})
        cls.here = cls.env['mrp.workcenter'].create({
            'name': 'View Scoop', 'users': [(6, 0, cls.tech.ids)]})
        cls.after = cls.env['mrp.workcenter'].create({'name': 'View Block'})
        product = cls.env['product.product'].create({
            'name': 'View Crown', 'type': 'consu', 'is_storable': True})
        cls.mo = cls.env['mrp.production'].create({
            'product_id': product.id, 'product_qty': 1.0})
        Workorder = cls.env['mrp.workorder']
        cls.wo_before = Workorder.create({
            'name': 'Casting', 'sequence': 10, 'production_id': cls.mo.id,
            'workcenter_id': cls.before.id})
        cls.wo_here = Workorder.create({
            'name': 'Scooping', 'sequence': 20, 'production_id': cls.mo.id,
            'workcenter_id': cls.here.id})
        cls.wo_after = Workorder.create({
            'name': 'Blocking', 'sequence': 30, 'production_id': cls.mo.id,
            'workcenter_id': cls.after.id})
        # The bench before finished and handed on three days ago.
        cls.wo_before.write({
            'state': 'done',
            'handed_over_at': fields.Datetime.now() - timedelta(days=3, hours=1)})
        cls.wo_here.write({'handed_from_workcenter_id': cls.before.id})
        cls.Station = cls.env['lab.station'].with_user(cls.tech)

    def _card(self, board, column):
        return [c for c in board[column] if c['id'] == self.wo_here.id][0]

    def test_the_rule_itself_still_holds(self):
        """Nothing here opens another bench's work to a bench-bound reader."""
        visible = self.env['mrp.workorder'].with_user(self.tech).search(
            [('production_id', '=', self.mo.id)])
        self.assertEqual(visible, self.wo_here)
        with self.assertRaises(AccessError):
            self.wo_after.with_user(self.tech).read(['name'])

    def test_the_card_names_the_bench_the_job_goes_to(self):
        """It said "Hand on to finish" for a job going to the bench beside them."""
        board = self.Station.get_station(self.here.id)
        self.assertEqual(self._card(board, 'incoming')['next_station'], 'View Block')
        self.env.invalidate_all()
        step = self.wo_here.with_user(self.tech)
        self.assertEqual(step.next_workcenter_id, self.after)
        self.assertEqual(step.next_workorder_id, self.wo_after)

    def test_the_card_says_how_long_the_job_has_stood_here(self):
        """The clock starts when the bench before let go - a step they cannot read."""
        board = self.Station.get_station(self.here.id)
        self.assertEqual(self._card(board, 'incoming')['here_days'], 3)

    def test_what_the_bench_sent_on_waits_on_its_own_board(self):
        """The column was drawn for the bench that sent the work, and that bench
        was the one reader who could never see it."""
        self.Station.accept(self.wo_here.id)
        self.wo_here.action_assign_bench_user(self.tech.id)
        self.Station.handover(self.wo_here.id)
        board = self.Station.get_station(self.here.id)
        self.assertEqual([c['id'] for c in board['awaiting']], [self.wo_after.id])
        self.assertEqual(board['totals']['awaiting'], 1)
        line = board['awaiting'][0]
        self.assertEqual(line['at_station'], 'View Block')
        self.assertEqual(line['production'], self.mo.name)
        self.assertEqual(line['waiting_days'], 0)
        self.assertFalse(line['can_open'], "the job's form is the other bench's to open")
        # ...and somebody who may read the whole floor may open it.
        whole = self.env['lab.station'].get_station(self.here.id)
        self.assertTrue(whole['awaiting'][0]['can_open'])

        self.env['lab.station'].accept(self.wo_after.id)
        board = self.Station.get_station(self.here.id)
        self.assertEqual(board['awaiting'], [], "taken on there: no longer theirs")
        self.assertEqual(board['totals']['awaiting'], 0)

    def test_only_what_this_bench_sent(self):
        """Elevated, so it must stay narrow: another bench's hand-overs are not here."""
        other = self.env['mrp.production'].create({
            'product_id': self.mo.product_id.id, 'product_qty': 1.0})
        stray = self.env['mrp.workorder'].create({
            'name': 'Blocking', 'sequence': 30, 'production_id': other.id,
            'workcenter_id': self.after.id})
        stray.write({'handed_from_workcenter_id': self.before.id})
        board = self.Station.get_station(self.here.id)
        self.assertNotIn(stray.id, [c['id'] for c in board['awaiting']])
        self.assertEqual(board['totals']['awaiting'], 0)

    def test_a_waiting_line_is_not_a_whole_card(self):
        """Forty whole cards were half of what the board sent to a phone."""
        self.wo_after.write({'handed_from_workcenter_id': self.here.id})
        board = self.Station.get_station(self.here.id)
        self.assertEqual(set(board['awaiting'][0]), {
            'id', 'name', 'production', 'order', 'patient', 'clinic',
            'product_name', 'at_station', 'waiting_days', 'can_open'})
