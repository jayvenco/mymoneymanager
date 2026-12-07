"""Historie: alle uitgaven in één lijst, per financiële maand gegroepeerd."""

from datetime import date
from itertools import groupby

from flask import Blueprint, render_template, request
from flask_login import login_required
from sqlalchemy import func, or_, select

from ...extensions import db
from ...models import Account, Transaction
from ...services import access, agenda
from ...services.household import get_household, household_id, members_by_id
from ...services.people import current_person, owner_clause
from ...services.periods import fin_month_expr, ym_of
from ...services.transactions import _int
from ...utils.dates import format_date

bp = Blueprint("historie", __name__, url_prefix="/historie")
PAGE_SIZE = 100
FILTERS = {"alles": "Alle uitgaven", "herhalend": "Herhalend", "overig": "Overig"}


@bp.get("/")
@login_required
def index():
    person = current_person()
    start_day = get_household().financial_month_start_day
    years = agenda.expense_years()
    year = _int(request.args.get("jaar"))
    if year not in years:
        year = None
    show = request.args.get("toon") if request.args.get("toon") in FILTERS else "alles"
    q = (request.args.get("q") or "").strip()[:100]

    conditions = [
        access.transaction_visibility_clause(),
        Transaction.household_id == household_id(),
        Transaction.type == "expense",
    ]
    clause = owner_clause(person)
    if clause is not None:
        conditions.append(clause)
    if year:
        conditions += [Transaction.date >= date(year, 1, 1), Transaction.date <= date(year, 12, 31)]
    recurring = or_(
        Transaction.recurring_rule_id.isnot(None), Transaction.review_months.isnot(None)
    )
    if show == "herhalend":
        conditions.append(recurring)
    elif show == "overig":
        conditions.append(~recurring)
    if q:
        like = f"%{q.lower().replace('%', '').replace('_', '')}%"
        conditions.append(
            or_(
                func.lower(Transaction.description).like(like),
                func.lower(Transaction.payee).like(like),
                func.lower(Transaction.notes).like(like),
            )
        )

    def scoped(*columns):
        return (
            select(*columns)
            .select_from(Transaction)
            .join(Account, Account.id == Transaction.account_id)
            .where(*conditions)
        )

    count, total = db.session.execute(
        scoped(func.count(Transaction.id), func.coalesce(func.sum(Transaction.amount_cents), 0))
    ).one()
    month_expr = fin_month_expr(Transaction.date, start_day)
    month_totals = dict(
        db.session.execute(
            scoped(month_expr, func.sum(Transaction.amount_cents)).group_by(month_expr)
        ).all()
    )
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(1, _int(request.args.get("pagina")) or 1), pages)
    items = list(
        db.session.execute(
            scoped(Transaction)
            .order_by(Transaction.date.desc(), Transaction.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        ).scalars()
    )
    groups = [
        (ym, list(rows)) for ym, rows in groupby(items, key=lambda t: ym_of(t.date, start_day))
    ]
    export = {"type": "expense"}
    if year:
        export.update(
            {"from": format_date(date(year, 1, 1)), "to": format_date(date(year, 12, 31))}
        )
    if q:
        export["q"] = q
    return render_template(
        "historie/index.html",
        groups=groups,
        month_totals=month_totals,
        count=count,
        total=total,
        years=years,
        year=year,
        show=show,
        filters=FILTERS,
        q=q,
        page=page,
        pages=pages,
        export=export,
        members=members_by_id(),
    )
