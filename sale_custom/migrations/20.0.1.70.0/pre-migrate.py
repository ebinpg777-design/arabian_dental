# -*- coding: utf-8 -*-
"""Invoiced Date on every order there already is, in one statement.

The field is a stored compute: left to itself the upgrade would read every order and
its invoices through the ORM to fill a column that is one join away. The column is
made here, before the module loads, and filled the way `_compute_invoiced_date` reads
it: the latest posted customer invoice's date. A column that exists is not computed
again."""


def fill_invoiced_date(cr):
    cr.execute("""
        UPDATE sale_order so
           SET invoiced_date = billed.day
          FROM (SELECT sol.order_id, max(move.invoice_date) AS day
                  FROM sale_order_line_invoice_rel rel
                  JOIN sale_order_line sol ON sol.id = rel.order_line_id
                  JOIN account_move_line line ON line.id = rel.invoice_line_id
                  JOIN account_move move ON move.id = line.move_id
                 WHERE move.state = 'posted'
                   AND move.move_type = 'out_invoice'
                   AND move.invoice_date IS NOT NULL
                 GROUP BY sol.order_id) billed
         WHERE billed.order_id = so.id
           AND so.invoiced_date IS DISTINCT FROM billed.day
    """)
    return cr.rowcount


def migrate(cr, version):
    if not version:
        return
    cr.execute("ALTER TABLE sale_order ADD COLUMN IF NOT EXISTS invoiced_date date")
    fill_invoiced_date(cr)
