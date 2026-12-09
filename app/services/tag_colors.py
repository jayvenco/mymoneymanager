"""Kleurenpalet voor tags: elke nieuwe tag krijgt de eerstvolgende nog ongebruikte kleur."""

from sqlalchemy import select

from ..extensions import db
from ..models import Tag
from .household import household_id

DEFAULT_COLOR = "#64748b"  # de modelstandaard (grijs): telt als 'nog geen eigen kleur'

# Goed van elkaar te onderscheiden tinten die zowel in licht als donker thema leesbaar zijn.
PALETTE = [
    "#dc2626", "#2563eb", "#16a34a", "#ca8a04", "#7c3aed", "#0d9488", "#db2777",
    "#ea580c", "#4f46e5", "#65a30d", "#0891b2", "#c026d3", "#0284c7", "#e11d48",
]  # fmt: skip


def next_color() -> str:
    """Eerste palletkleur die nog niet door een andere tag wordt gebruikt; daarna roteren."""
    used = [
        c.lower()
        for c in db.session.execute(
            select(Tag.color).where(Tag.household_id == household_id())
        ).scalars()
    ]
    for color in PALETTE:
        if color not in used:
            return color
    return PALETTE[len(used) % len(PALETTE)]
