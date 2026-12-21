"""Rapport 'Terugkerende uitgaven': alle vaste-lastregels en als terugkerend gemarkeerde uitgaven.

Drie invalshoeken: wat kost het per frequentie, wat komt er de komende 12 maanden aan, en
welke gemarkeerde uitgaven moeten herzien worden.
"""

from datetime import timedelta

from . import recurring as recurring_svc
from . import report_core as core
from . import transactions as tx_svc
from .agenda import _owned_by, planned_entries
from .periods import add_months_clamped
from .report_fixed import FREQ_LABEL, monthly_equivalent
from .report_model import M, N, Report, Section, T, series

RECURRING_COLOR = "#0ea5e9"
LATE_COLOR = "#ef4444"
SOON_COLOR = "#f59e0b"
OK_COLOR = "#10b981"
FREQ_ORDER = ["weekly", "monthly", "quarterly", "yearly"]


def _ym_label(ym: str) -> str:
    from .report_builders import ym_label

    return ym_label(ym)


def build_recurring(params: core.ReportParams, user=None) -> Report:
    report = Report("terugkerend", "Terugkerende uitgaven")
    today = params.today

    rules = [
        r
        for r in recurring_svc.visible_rules(user, active_only=True)
        if r.type == "expense" and _owned_by(params.person, r.account)
    ]
    pairs = sorted(
        ((r, monthly_equivalent(r.amount_cents, r.frequency, r.interval)) for r in rules),
        key=lambda p: -p[1],
    )
    per_month = sum(m for _r, m in pairs)

    # --- 1. Verwachte kosten komende 12 maanden -------------------------------------------------
    first = today.replace(day=1)
    last = add_months_clamped(first, 12) - timedelta(days=1)
    upcoming: dict[str, int] = {}
    cursor = first
    for _ in range(12):
        upcoming[f"{cursor.year}-{cursor.month:02d}"] = 0
        cursor = add_months_clamped(cursor, 1)
    counts = dict.fromkeys(upcoming, 0)
    for entry in planned_entries(first, last, params.person, user, today):
        key = f"{entry.day.year}-{entry.day.month:02d}"
        if key in upcoming:
            upcoming[key] += entry.cents
            counts[key] += 1
    months = list(upcoming)
    report.sections.append(
        Section(
            "komende-maanden",
            "Verwachte terugkerende uitgaven, komende 12 maanden",
            ["Maand", "Termijnen", "Verwacht"],
            numeric_from=1,
            chart={
                "type": "bar",
                "labels": [_ym_label(m) for m in months],
                "datasets": [
                    series(
                        "Verwacht", [upcoming[m] for m in months], RECURRING_COLOR, borderRadius=4
                    )
                ],
                "legend": False,
                "height": 300,
            }
            if rules
            else None,
            rows=[[T(_ym_label(m)), N(counts[m]), M(upcoming[m])] for m in months],
            total=[T("Totaal"), N(sum(counts.values())), M(sum(upcoming.values()))],
            note="Pieken zijn jaarlijkse of kwartaaltermijnen: daar wil je geld voor opzij hebben."
            if rules
            else "Nog geen terugkerende uitgaven. Vink ‘Periodiek herhalen’ aan bij een nieuwe uitgave.",
        )
    )

    # --- 2. Per frequentie ------------------------------------------------------------------------
    by_freq = {f: [0, 0] for f in FREQ_ORDER}  # [aantal, per maand]
    for r, m in pairs:
        by_freq[r.frequency][0] += 1
        by_freq[r.frequency][1] += m
    report.sections.append(
        Section(
            "frequentie",
            "Per frequentie (omgerekend naar per maand)",
            ["Frequentie", "Aantal", "Per maand", "Per jaar"],
            numeric_from=1,
            chart={
                "type": "bar",
                "labels": [FREQ_LABEL[f] for f in FREQ_ORDER],
                "datasets": [
                    series(
                        "Per maand", [by_freq[f][1] for f in FREQ_ORDER], "#8b5cf6", borderRadius=4
                    )
                ],
                "legend": False,
                "height": 260,
            }
            if rules
            else None,
            rows=[
                [T(FREQ_LABEL[f]), N(by_freq[f][0]), M(by_freq[f][1]), M(by_freq[f][1] * 12)]
                for f in FREQ_ORDER
            ],
            total=[T("Totaal"), N(len(pairs)), M(per_month), M(per_month * 12)],
        )
    )

    # --- 3. Alle terugkerende uitgaven (regels) -------------------------------------------------
    listing = Section(
        "alle",
        "Alle terugkerende uitgaven",
        ["Omschrijving", "Categorie", "Rekening", "Frequentie", "Bedrag", "Per maand", "Volgende"],
        numeric_from=4,
        note=None if pairs else "Geen actieve terugkerende uitgaven.",
    )
    for r, m in pairs:
        every = FREQ_LABEL[r.frequency] + (f" (elke {r.interval})" if r.interval > 1 else "")
        listing.rows.append(
            [
                T(r.name),
                T(r.category.name if r.category else "—"),
                T(r.account.name),
                T(every),
                M(r.amount_cents),
                M(m),
                T(r.next_date.strftime("%d-%m-%Y")),
            ]
        )
    listing.total = [T("Totaal"), T(""), T(""), T(""), T(""), M(per_month), T("")]
    report.sections.append(listing)

    # --- 3b. Terugkerende overboekingen (geen kosten, dus apart) ----------------------------------
    transfers = [
        r
        for r in recurring_svc.visible_rules(user, active_only=True)
        if r.type == "transfer" and _owned_by(params.person, r.account)
    ]
    if transfers:
        moves = Section(
            "overboekingen",
            "Terugkerende overboekingen",
            ["Omschrijving", "Van", "Naar", "Frequentie", "Bedrag", "Per maand", "Volgende"],
            numeric_from=4,
            note="Overboekingen zijn geen uitgaven en tellen niet mee in de totalen hierboven.",
        )
        for r in sorted(transfers, key=lambda r: r.next_date):
            every = FREQ_LABEL[r.frequency] + (f" (elke {r.interval})" if r.interval > 1 else "")
            moves.rows.append(
                [
                    T(r.name),
                    T(r.account.name),
                    T(r.to_account.name if r.to_account else "—"),
                    T(every),
                    M(r.amount_cents),
                    M(monthly_equivalent(r.amount_cents, r.frequency, r.interval)),
                    T(r.next_date.strftime("%d-%m-%Y")),
                ]
            )
        report.sections.append(moves)

    # --- 4. Gemarkeerde uitgaven die herzien moeten worden ------------------------------------------
    items = [
        i
        for i in tx_svc.reviews(user, today)
        if i.tx.type == "expense" and _owned_by(params.person, i.tx.account)
    ]
    soon = today + timedelta(days=30)

    def status(due):
        return (
            ("Te laat", LATE_COLOR)
            if due < today
            else (("Binnen 30 dagen", SOON_COLOR) if due <= soon else ("In orde", OK_COLOR))
        )

    review = Section(
        "herzien",
        "Gemarkeerde uitgaven: wanneer herzien?",
        ["Omschrijving", "Bedrag", "Herzien elke", "Herzien vóór", "Status"],
        numeric_from=1,
        chart={
            "type": "bar",
            "labels": [(i.tx.description or i.tx.payee or "(zonder omschrijving)") for i in items],
            "datasets": [
                {
                    "label": "Bedrag",
                    "data": [round(i.tx.amount_cents / 100, 2) for i in items],
                    "backgroundColor": [status(i.due)[1] for i in items],
                    "borderRadius": 4,
                }
            ],
            "legend": False,
            "options": {"indexAxis": "y"},
            "height": max(220, 34 * len(items) + 80),
        }
        if items
        else None,
        note="Rood = te laat, oranje = binnen 30 dagen, groen = in orde."
        if items
        else "Geen uitgaven met een herzieningsdatum. Vink ‘Terugkerende uitgave’ aan bij een uitgave.",
    )
    for i in items:
        label, color = status(i.due)
        review.rows.append(
            [
                T(i.tx.description or i.tx.payee or "(zonder omschrijving)"),
                M(i.tx.amount_cents),
                T(f"{i.tx.review_months} maanden"),
                T(i.due.strftime("%d-%m-%Y")),
                T(label, color=color, bold=True),
            ]
        )
    report.sections.append(review)

    next_year = sum(upcoming.values())
    late = sum(1 for i in items if i.due < today)
    report.extras["kpis"] = [
        {"label": "Per maand (gemiddeld)", "value": per_month, "kind": "money", "tone": "fixed"},
        {"label": "Per jaar", "value": per_month * 12, "kind": "money", "tone": ""},
        {"label": "Komende 12 maanden", "value": next_year, "kind": "money", "tone": ""},
        {"label": "Aantal terugkerend", "value": len(pairs), "kind": "int", "tone": ""},
        {"label": "Te herzien (te laat)", "value": late, "kind": "int", "tone": ""},
    ]
    return report


__all__ = ["build_recurring"]
