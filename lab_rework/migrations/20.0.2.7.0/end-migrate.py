# -*- coding: utf-8 -*-
"""A trial is never billed: the trial orders on file stop asking for an invoice.

`qty_to_invoice` and the two invoice statuses are stored, so the new rule reaches
the orders already confirmed only when they are computed again.

An `end-` script: which trials a delivery closes is also said by modules loaded
after this one.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    orders = env['sale.order'].search([('is_trial', '=', True), ('state', '=', 'sale')])
    if not orders:
        return
    lines = orders.order_line
    was = orders.filtered(lambda o: o.invoice_status == 'to invoice')
    for name in ('qty_to_invoice', 'invoice_status'):
        env.add_to_compute(lines._fields[name], lines)
    env.add_to_compute(orders._fields['invoice_status'], orders)
    env.flush_all()
    orders.invalidate_recordset(['invoice_status'])
    _logger.info("lab_rework: %s trial order(s) read again, %s no longer ask for an invoice",
                 len(orders), len(was.filtered(lambda o: o.invoice_status != 'to invoice')))
    # ... and the ones that have already gone out are finished with
    open_ = orders.filtered(lambda o: not o.invoicing_closed)
    open_._lab_close_delivered_trials()
    _logger.info("lab_rework: %s delivered trial order(s) closed",
                 len(open_.filtered('invoicing_closed')))
