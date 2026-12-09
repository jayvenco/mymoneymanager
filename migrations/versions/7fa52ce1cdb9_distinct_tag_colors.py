"""distinct tag colors

Revision ID: 7fa52ce1cdb9
Revises: abe08b2f560b
Create Date: 2026-12-09 14:39:18.181380

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7fa52ce1cdb9'
down_revision = 'abe08b2f560b'
branch_labels = None
depends_on = None


PALETTE = [
    "#dc2626", "#2563eb", "#16a34a", "#ca8a04", "#7c3aed", "#0d9488", "#db2777",
    "#ea580c", "#4f46e5", "#65a30d", "#0891b2", "#c026d3", "#0284c7", "#e11d48",
]  # zelfde palet (en volgorde) als app/services/tag_colors.py
DEFAULT = "#64748b"


def upgrade():
    """Alleen gegevens: bestaande tags met de standaard grijze kleur krijgen elk een eigen kleur.

    Geen schemawijziging, dus geen tabel-herbouw (dat zou via cascades koppelingen kunnen wissen).
    """
    bind = op.get_bind()
    households = [r[0] for r in bind.execute(sa.text("SELECT DISTINCT household_id FROM tag"))]
    for household_id in households:
        rows = bind.execute(
            sa.text("SELECT id, color FROM tag WHERE household_id = :h ORDER BY id"), {"h": household_id}
        ).fetchall()
        used = [c.lower() for _id, c in rows if c.lower() != DEFAULT]
        counter = 0
        for tag_id, color in rows:
            if color.lower() != DEFAULT:
                continue
            free = [c for c in PALETTE if c not in used]
            new = free[0] if free else PALETTE[counter % len(PALETTE)]
            counter += 1
            used.append(new)
            bind.execute(sa.text("UPDATE tag SET color = :c WHERE id = :i"), {"c": new, "i": tag_id})


def downgrade():
    pass  # kleuren terugzetten naar grijs is niet nodig
