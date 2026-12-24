"""Investeren: live (alleen-lezen) Bitvavo-saldo en DEGIRO-imports. Alleen voor de beheerder."""

from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ...services import bitvavo, degiro
from ...services.tag_colors import PALETTE
from .. import admin_required

bp = Blueprint("investeren", __name__, url_prefix="/investeren")


@bp.get("/")
@admin_required
def index():
    imports = degiro.snapshots()
    latest = imports[0] if imports else None
    pie = history = None
    if latest:
        slices = [(p["name"], p["value_cents"]) for p in latest.positions if p["value_cents"] > 0]
        if latest.cash_cents > 0:
            slices.append(("Geld", latest.cash_cents))
        pie = _doughnut(slices)
    if len(imports) > 1:
        history = {
            "type": "line",
            "labels": [s.date.strftime("%d-%m-%Y") for s in reversed(imports)],
            "datasets": [
                {
                    "label": "Totale waarde",
                    "data": [round(s.total_cents / 100, 2) for s in reversed(imports)],
                    "borderColor": PALETTE[1],
                    "backgroundColor": PALETTE[1],
                }
            ],
        }
    return render_template(
        "investeren/index.html",
        configured=bitvavo.is_configured(),
        imports=imports,
        latest=latest,
        pie=pie,
        history=history,
        today=date.today(),
    )


@bp.post("/degiro")
@admin_required
def degiro_import():
    upload = request.files.get("file")
    try:
        day = date.fromisoformat(request.form.get("date") or "")
    except ValueError:
        day = None
    if upload is None or not upload.filename or day is None or day > date.today():
        flash("Kies een CSV-bestand en een datum die niet in de toekomst ligt.", "error")
    else:
        try:
            snapshot = degiro.save(upload.read(degiro.MAX_BYTES + 1), day)
            flash(f"DEGIRO geïmporteerd: {len(snapshot.positions)} posities.", "success")
        except degiro.DegiroError as exc:
            flash(str(exc), "error")
    return redirect(url_for("investeren.index"))


@bp.post("/degiro/<int:snapshot_id>/verwijderen")
@admin_required
def degiro_delete(snapshot_id: int):
    if not degiro.delete(snapshot_id):
        abort(404)
    flash("Import verwijderd.", "success")
    return redirect(url_for("investeren.index"))


def _doughnut(slices: list[tuple[str, int]]) -> dict | None:
    if not slices:
        return None
    return {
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
    return render_template(
        "investeren/_balance.html", error=None, data=data, chart=_doughnut(slices)
    )
