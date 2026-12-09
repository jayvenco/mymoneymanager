"""Kosten per dag voor de kalender: werkelijke uitgaven plus verwachte termijnen van vaste lasten.

"Herhalend" = hoort bij een vaste last (periodiek) of is als terugkerende uitgave gemarkeerd.
Alles loopt via de toegangscontrole, dus privé-rekeningen blijven verborgen.
"""

import calendar
import json
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select

from ..extensions import db
from ..models import Account, Tag, Transaction
from . import access
from . import recurring as recurring_svc
from .household import household_id
from .people import PersonFilter, owner_clause


@dataclass
class Entry:
    day: date
    label: str
    cents: int
    recurring: bool
    planned: bool  # verwachte termijn (nog niet geboekt)
    account: str
    category: str = ""
    color: str = "#64748b"
    tx_id: int | None = None
    overdue: bool = False  # verwacht, maar de datum is al voorbij (te bevestigen)
    tags: tuple[
        tuple[str, str], ...
    ] = ()  # (naam, kleur); de eerste bepaalt de kleur in de kalender

    @property
    def tag_color(self) -> str | None:
        return self.tags[0][1] if self.tags else None


@dataclass
class MonthView:
    year: int
    month: int
    weeks: list[list[date]]
    by_day: dict[date, list[Entry]]
    recurring_cents: int
    other_cents: int
    planned_cents: int
    tag_legend: list[tuple[str, str]] = field(default_factory=list)

    @property
    def booked_cents(self) -> int:
        return self.recurring_cents + self.other_cents

    @property
    def entries(self) -> list[Entry]:
        return [e for day in sorted(self.by_day) for e in self.by_day[day]]


def _owned_by(person: PersonFilter, account: Account) -> bool:
    if person.kind == "member":
        return account.owner_member_id == person.member_id
    if person.kind == "joint":
        return account.owner_member_id is None
    return True


def booked_entries(first: date, last: date, person: PersonFilter, user=None) -> list[Entry]:
    stmt = (
        access.visible_transactions(user)
        .join(Account, Account.id == Transaction.account_id)
        .where(
            Transaction.household_id == household_id(),
            Transaction.type == "expense",
            Transaction.date >= first,
            Transaction.date <= last,
        )
        .order_by(Transaction.date, Transaction.id)
    )
    clause = owner_clause(person)
    if clause is not None:
        stmt = stmt.where(clause)
    return [
        Entry(
            day=t.date,
            label=t.description or t.payee or (t.category.name if t.category else "Uitgave"),
            cents=t.amount_cents,
            recurring=bool(t.recurring_rule_id or t.review_months),
            planned=False,
            account=t.account.name,
            category=t.category.name if t.category else "",
            color=t.category.color if t.category else "#64748b",
            tx_id=t.id,
            tags=tuple(
                (tag.name, tag.color) for tag in sorted(t.tags, key=lambda x: x.name.lower())
            ),
        )
        for t in db.session.execute(stmt).scalars()
    ]


def rule_tag_ids(rule) -> list[int]:
    try:
        return [int(i) for i in json.loads(rule.tag_ids_json or "[]")]
    except (ValueError, TypeError):
        return []


def planned_entries(
    first: date, last: date, person: PersonFilter, user=None, today: date | None = None
) -> list[Entry]:
    """Termijnen van actieve vaste lasten die nog niet geboekt zijn (vanaf `next_date`)."""
    today = today or date.today()
    result: list[Entry] = []
    tag_by_id = {
        t.id: t
        for t in db.session.execute(select(Tag).where(Tag.household_id == household_id())).scalars()
    }
    for rule in recurring_svc.visible_rules(user, active_only=True):
        if rule.type != "expense" or not _owned_by(person, rule.account):
            continue
        due, guard = rule.next_date, 0
        while due <= last and guard < 1500:
            if rule.end_date and due > rule.end_date:
                break
            if due >= first:
                result.append(
                    Entry(
                        day=due,
                        label=rule.name,
                        cents=rule.amount_cents,
                        recurring=True,
                        planned=True,
                        account=rule.account.name,
                        category=rule.category.name if rule.category else "",
                        color=rule.category.color if rule.category else "#64748b",
                        overdue=due < today,
                        tags=tuple(
                            (tag_by_id[i].name, tag_by_id[i].color)
                            for i in rule_tag_ids(rule)
                            if i in tag_by_id
                        ),
                    )
                )
            due = recurring_svc.advance(due, rule.frequency, rule.interval, rule.anchor_day)
            guard += 1
    return result


def month_view(
    year: int, month: int, person: PersonFilter, user=None, today: date | None = None
) -> MonthView:
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    booked = booked_entries(first, last, person, user)
    planned = planned_entries(first, last, person, user, today)
    by_day: dict[date, list[Entry]] = {}
    for entry in [*booked, *planned]:
        by_day.setdefault(entry.day, []).append(entry)
    legend = sorted(
        {tag for e in [*booked, *planned] for tag in e.tags}, key=lambda t: t[0].lower()
    )
    return MonthView(
        year=year,
        month=month,
        weeks=calendar.Calendar(firstweekday=0).monthdatescalendar(year, month),
        by_day=by_day,
        recurring_cents=sum(e.cents for e in booked if e.recurring),
        other_cents=sum(e.cents for e in booked if not e.recurring),
        planned_cents=sum(e.cents for e in planned),
        tag_legend=legend,
    )


def expense_years(user=None) -> list[int]:
    """Jaren waarin (zichtbare) uitgaven voorkomen, nieuwste eerst."""
    stmt = (
        select(db.func.strftime("%Y", Transaction.date))
        .where(access.transaction_visibility_clause(user), Transaction.type == "expense")
        .distinct()
    )
    return sorted((int(y) for y in db.session.execute(stmt).scalars() if y), reverse=True)
