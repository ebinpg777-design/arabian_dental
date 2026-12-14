# -*- coding: utf-8 -*-
"""Every case's single impression answer becomes its first material: the set the case
keeps now (impression_material_ids). The materials come from sale_custom, upgraded
first."""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        INSERT INTO lab_case_impression_material_rel (case_id, material_id)
             SELECT c.id, m.id
               FROM lab_case c
               JOIN lab_impression_material m ON m.code = c.impression_type
              WHERE c.impression_type IS NOT NULL
        ON CONFLICT DO NOTHING
    """)
