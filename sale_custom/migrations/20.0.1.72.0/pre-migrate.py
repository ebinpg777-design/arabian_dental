# -*- coding: utf-8 -*-
"""The tray columns of the order line, made before the module loads.

`tray_count` and `tray_price` are stored computes. Left to itself the upgrade
would run both over every order line there is, to write a zero on each: no line
has trays yet, and no product is priced per tray until somebody says so. A
column that exists is not computed again, so they are added here, empty."""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        ALTER TABLE sale_order_line
            ADD COLUMN IF NOT EXISTS tray_count integer,
            ADD COLUMN IF NOT EXISTS tray_price numeric
    """)
