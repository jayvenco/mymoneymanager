"""Investeren: live (alleen-lezen) saldo bij Bitvavo. Alleen voor de beheerder."""

from flask import Blueprint, render_template

from ...services import bitvavo
from ...services.tag_colors import PALETTE
from .. import admin_required

bp = Blueprint("investeren", __name__, url_prefix="/investeren")


@bp.get("/")
@admin_required
def index():
    return render_template("investeren/index.html", configured=bitvavo.is_configured())


@bp.get("/saldo")
@admin_required
def balance():
    if not bitvavo.is_configured():
        return render_template("investeren/_balance.html", error="Bitvavo is niet ingesteld.")
    try:
        data = bitvavo.portfolio()
    except bitvavo.BitvavoError as exc:
        return render_template("investeren/_balance.html", error=str(exc))
    slices = [(a.symbol, a.value_cents) for a in data.assets if a.value_cents]
    if data.euro_cents:
        slices.append(("EUR", data.euro_cents))
    chart = {
        "type": "doughnut",
        "labels": [s for s, _v in slices],
        "datasets": [
            {
                "data": [round(v / 100, 2) for _s, v in slices],
                "backgroundColor": [PALETTE[i % len(PALETTE)] for i in range(len(slices))],
                "borderWidth": 0,
            }
        ],
        "legend": True,
    }
    return render_template(
        "investeren/_balance.html", error=None, data=data, chart=chart if slices else None
    )
