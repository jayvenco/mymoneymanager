"""Kalender met herhalende en overige kosten."""

import re
from datetime import date

from flask import Blueprint, render_template, request
from flask_login import login_required

from ...services import agenda
from ...services.people import current_person
from ...services.periods import shift_ym
from ...utils.dates import month_label, parse_date

bp = Blueprint("kalender", __name__, url_prefix="/kalender")
_YM = re.compile(r"^(19|20|21)\d{2}-(0[1-9]|1[0-2])$")
FILTERS = {"alles": "Alles", "herhalend": "Herhalend", "overig": "Overig"}


@bp.get("/")
@login_required
def index():
    today = date.today()
    ym = request.args.get("maand", "")
    if not _YM.match(ym):
        ym = f"{today:%Y-%m}"
    year, month = (int(p) for p in ym.split("-"))
    show = request.args.get("toon") if request.args.get("toon") in FILTERS else "alles"
    view = agenda.month_view(year, month, current_person(), today=today)
    if show != "alles":
        want = show == "herhalend"
        view.by_day = {
            d: kept
            for d, items in view.by_day.items()
            if (kept := [e for e in items if e.recurring == want])
        }
    selected = None
    if request.args.get("dag"):
        try:
            selected = parse_date(request.args["dag"])
        except ValueError:
            selected = None
    if selected is not None and (selected.year, selected.month) != (year, month):
        selected = None
    return render_template(
        "kalender/index.html",
        view=view,
        ym=ym,
        title=month_label(ym),
        prev_ym=shift_ym(ym, -1),
        next_ym=shift_ym(ym, 1),
        current_ym=f"{today:%Y-%m}",
        today=today,
        selected=selected,
        show=show,
        filters=FILTERS,
    )
