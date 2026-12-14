# -*- coding: utf-8 -*-
"""Every order's single impression answer becomes its first material: the set the
order keeps now (impression_material_ids). Impression Type itself is left as it was;
it reads the same from a set of one."""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        INSERT INTO sale_order_impression_material_rel (order_id, material_id)
             SELECT so.id, m.id
               FROM sale_order so
               JOIN lab_impression_material m ON m.code = so.impression_type
              WHERE so.impression_type IS NOT NULL
        ON CONFLICT DO NOTHING
    """)
