"""Rapport 'Vaste lasten': snel inzicht via grafieken.

Een uitgave telt als *vaste last* als ze bij een vaste-lastregel hoort, als terugkerend is
gemarkeerd, of in de categorie 'Vaste lasten' (of een subcategorie) valt.
"""

from sqlalchemy import case, or_, select

from ..extensions import db
from ..models import Category, Transaction
from . import recurring as recurring_svc
from . import report_core as core
from .agenda import _owned_by
from .household import household_id
from .periods import fin_month_expr, financial_month, months_between, shift_ym, ym_of
from .report_model import M, N, P, Report, Section, T, series

FIXED_COLOR = "#7c3aed"
INCOME_COLOR = "#10b981"
OTHER_COLOR = "#f43f5e"
FREQ_LABEL = {
    "weekly": "Wekelijks",
    "monthly": "Maandelijks",
    "quarterly": "Per kwartaal",
    "yearly": "Jaarlijks",
}
MONTHS_PER_TERM = {"monthly": 1, "quarterly": 3, "yearly": 12}


def monthly_equivalent(amount_cents: int, frequency: str, interval: int) -> int:
    """Bedrag per termijn omgerekend naar een gemiddelde maand."""
    interval = max(1, interval)
    if frequency == "weekly":
        return round(amount_cents * 52 / 12 / interval)
    return round(amount_cents / (MONTHS_PER_TERM[frequency] * interval))


def fixed_category_ids() -> list[int]:
    roots = select(Category.id).where(
        Category.household_id == household_id(), Category.name == "Vaste lasten"
    )
    children = select(Category.id).where(Category.parent_id.in_(roots))
    return [*db.session.execute(roots).scalars(), *db.session.execute(children).scalars()]


def _is_fixed():
    return or_(
        Transaction.recurring_rule_id.isnot(None),
        Transaction.review_months.isnot(None),
        Transaction.category_id.in_(fixed_category_ids() or [-1]),
    )


def _short(ym: str) -> str:
    from .report_builders import ym_label

    return ym_label(ym)


def _monthly_split(
    params: core.ReportParams, ym_from: str, ym_to: str, user=None
) -> dict[str, dict[str, int]]:
    """{ym: {income, fixed, other}} per financiële maand."""
    start_day = params.start_day
    window = core.Period(
        financial_month(ym_from, start_day).start, financial_month(ym_to, start_day).end
    )
    month = fin_month_expr(Transaction.date, start_day)
    flag = case((_is_fixed(), 1), else_=0)
    rows = db.session.execute(
        core.base_query(
            params,
            window,
            [month.label("ym"), Transaction.type, flag.label("f"), core._sum_amount()],
            user=user,
        ).group_by(month, Transaction.type, flag)
    )
    result = {ym: {"income": 0, "fixed": 0, "other": 0} for ym in months_between(ym_from, ym_to)}
    for ym, tx_type, fixed, total in rows:
        bucket = "income" if tx_type == "income" else ("fixed" if fixed else "other")
        result[ym][bucket] += int(total)
    return result


def _fixed_by_label(params: core.ReportParams, ym: str, user=None) -> dict[str, int]:
    """Geboekte vaste lasten in één financiële maand, per omschrijving."""
    period = financial_month(ym, params.start_day)
    label = Transaction.description
    rows = db.session.execute(
        core.base_query(params, period, [label, core._sum_amount()], types=("expense",), user=user)
        .where(_is_fixed())
        .group_by(label)
    )
    return {(name or "(zonder omschrijving)"): int(total) for name, total in rows}


def build_fixed_costs(params: core.ReportParams, user=None) -> Report:
    report = Report("vaste-lasten", "Vaste lasten")
    start_day = params.start_day
    current = ym_of(params.today, start_day)

    # --- 1. Inkomsten vs vaste lasten vs overige uitgaven (12 maanden) --------------------------
    end_ym = ym_of(min(params.period.end, params.today), start_day)
    split = _monthly_split(params, shift_ym(end_ym, -11), end_ym, user)
    months = list(split)
    report.sections.append(
        Section(
            "maanden",
            "Inkomsten en uitgaven per maand",
            ["Maand", "Inkomsten", "Vaste lasten", "Overige uitgaven", "Saldo"],
            chart={
                "type": "bar",
                "labels": [_short(m) for m in months],
                "datasets": [
                    series(
                        "Inkomsten",
                        [split[m]["income"] for m in months],
                        INCOME_COLOR,
                        borderRadius=4,
                    ),
                    series(
                        "Vaste lasten",
                        [split[m]["fixed"] for m in months],
                        FIXED_COLOR,
                        borderRadius=4,
                    ),
                    series(
                        "Overige uitgaven",
                        [split[m]["other"] for m in months],
                        OTHER_COLOR,
                        borderRadius=4,
                    ),
                ],
                "height": 340,
            },
            rows=[
                [
                    T(_short(m)),
                    M(split[m]["income"]),
                    M(split[m]["fixed"]),
                    M(split[m]["other"]),
                    M(split[m]["income"] - split[m]["fixed"] - split[m]["other"]),
                ]
                for m in months
            ],
            total=[
                T("Totaal"),
                M(sum(v["income"] for v in split.values())),
                M(sum(v["fixed"] for v in split.values())),
                M(sum(v["other"] for v in split.values())),
                M(sum(v["income"] - v["fixed"] - v["other"] for v in split.values())),
            ],
            note="Vaste lasten = uitgaven van vaste-lastregels, als terugkerend gemarkeerde uitgaven en de categorie ‘Vaste lasten’.",
        )
    )

    # --- 2. Afgelopen maand per vaste last (met de maand ervoor) --------------------------------
    last = shift_ym(current, -1)
    before = shift_ym(current, -2)
    last_data = _fixed_by_label(params, last, user)
    before_data = _fixed_by_label(params, before, user)
    labels = sorted(
        set(last_data) | set(before_data),
        key=lambda n: -(last_data.get(n, 0) or before_data.get(n, 0)),
    )
    last_total, before_total = sum(last_data.values()), sum(before_data.values())
    report.sections.append(
        Section(
            "afgelopen-maand",
            f"Vaste lasten afgelopen maand ({_short(last)})",
            ["Vaste last", _short(last), _short(before), "Verschil"],
            chart={
                "type": "bar",
                "labels": labels,
                "datasets": [
                    series(
                        _short(last),
                        [last_data.get(n, 0) for n in labels],
                        FIXED_COLOR,
                        borderRadius=4,
                    ),
                    series(
                        _short(before),
                        [before_data.get(n, 0) for n in labels],
                        "#c4b5fd",
                        borderRadius=4,
                    ),
                ],
                "options": {"indexAxis": "y"},
                "height": max(260, 38 * len(labels) + 90),
            }
            if labels
            else None,
            rows=[
                [
                    T(n),
                    M(last_data.get(n, 0)),
                    M(before_data.get(n, 0)),
                    M(last_data.get(n, 0) - before_data.get(n, 0)),
                ]
                for n in labels
            ],
            total=[T("Totaal"), M(last_total), M(before_total), M(last_total - before_total)],
            note=None if labels else "Geen vaste lasten geboekt in deze maanden.",
        )
    )

    # --- 3. Alle vaste lasten, omgerekend naar per maand ------------------------------------------
    rules = [
        r
        for r in recurring_svc.visible_rules(user, active_only=True)
        if r.type == "expense" and _owned_by(params.person, r.account)
    ]
    rows_data = sorted(
        ((r, monthly_equivalent(r.amount_cents, r.frequency, r.interval)) for r in rules),
        key=lambda pair: -pair[1],
    )
    per_month = sum(m for _r, m in rows_data)
    overview = Section(
        "overzicht",
        "Alle vaste lasten per maand",
        ["Vaste last", "Frequentie", "Bedrag", "Per maand", "Per jaar", "Volgende"],
        numeric_from=2,
        chart={
            "type": "bar",
            "labels": [r.name for r, _m in rows_data],
            "datasets": [
                {
                    "label": "Per maand",
                    "data": [round(m / 100, 2) for _r, m in rows_data],
                    "backgroundColor": [
                        r.category.color if r.category else FIXED_COLOR for r, _m in rows_data
                    ],
                    "borderRadius": 4,
                }
            ],
            "legend": False,
            "options": {"indexAxis": "y"},
            "height": max(240, 34 * len(rows_data) + 80),
        }
        if rows_data
        else None,
        note=None
        if rows_data
        else "Nog geen vaste lasten. Maak ze aan onder Vaste lasten of vink ‘Periodiek herhalen’ aan bij een nieuwe uitgave.",
    )
    for r, m in rows_data:
        every = FREQ_LABEL[r.frequency] + (f" (elke {r.interval})" if r.interval > 1 else "")
        overview.rows.append(
            [
                T(r.name),
                T(every),
                M(r.amount_cents),
                M(m),
                M(m * 12),
                T(r.next_date.strftime("%d-%m-%Y")),
            ]
        )
    overview.total = [T("Totaal"), T(""), T(""), M(per_month), M(per_month * 12), T("")]
    report.sections.append(overview)

    # --- 4. Verdeling per categorie ------------------------------------------------------------------
    by_cat: dict[str, tuple[int, str]] = {}
    for r, m in rows_data:
        name = r.category.name if r.category else "Zonder categorie"
        color = r.category.color if r.category else "#94a3b8"
        by_cat[name] = (by_cat.get(name, (0, color))[0] + m, color)
    cats = sorted(by_cat.items(), key=lambda kv: -kv[1][0])
    if cats:
        share = Section(
            "categorie",
            "Verdeling over categorieën",
            ["Categorie", "Per maand", "Aandeel"],
            chart={
                "type": "doughnut",
                "labels": [n for n, _v in cats],
                "datasets": [
                    {
                        "data": [round(v[0] / 100, 2) for _n, v in cats],
                        "backgroundColor": [v[1] for _n, v in cats],
                        "borderWidth": 0,
                    }
                ],
                "legend": True,
            },
            rows=[
                [T(n), M(v[0]), P(v[0] / per_month * 100 if per_month else None)] for n, v in cats
            ],
            total=[T("Totaal"), M(per_month), P(100.0 if per_month else None)],
        )
        report.sections.append(share)

    # --- kerncijfers voor de kaarten bovenaan -----------------------------------------------------------
    income_months = [v["income"] for v in split.values() if v["income"]]
    avg_income = sum(income_months) // len(income_months) if income_months else 0
    report.extras["kpis"] = [
        {"label": "Vaste lasten per maand", "value": per_month, "kind": "money", "tone": "fixed"},
        {"label": "Per jaar", "value": per_month * 12, "kind": "money", "tone": ""},
        {
            "label": "Deel van je inkomsten",
            "value": (per_month / avg_income * 100) if avg_income else None,
            "kind": "pct",
            "tone": "",
        },
        {
            "label": f"Afgelopen maand ({_short(last)})",
            "value": last_total,
            "kind": "money",
            "tone": "",
        },
        {"label": "Aantal vaste lasten", "value": len(rows_data), "kind": "int", "tone": ""},
    ]
    return report


__all__ = ["build_fixed_costs", "monthly_equivalent", "N"]
