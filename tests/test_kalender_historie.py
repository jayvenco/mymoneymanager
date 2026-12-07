from datetime import date

import pytest

from app.extensions import db
from app.models import RecurringRule, Transaction, User
from app.services import agenda
from app.services.people import HOUSEHOLD, PersonFilter


def add(
    ids, d, cents, desc, *, acc="Betaal Admin", type="expense", rule_id=None, review=None, to=None
):
    db.session.add(
        Transaction(
            household_id=1, date=d, amount_cents=cents, type=type, account_id=ids["acc"][acc],
            to_account_id=ids["acc"][to] if to else None,
            category_id=None if type == "transfer" else ids["cat"]["Salaris" if type == "income" else "Boodschappen"],
            description=desc, recurring_rule_id=rule_id, review_months=review,
        )
    )  # fmt: skip


@pytest.fixture()
def data(app, ids):
    with app.app_context():
        rule = RecurringRule(
            household_id=1, name="Huur", type="expense", amount_cents=90000, account_id=ids["acc"]["Gezamenlijk"],
            category_id=ids["cat"]["Huur/Hypotheek"], frequency="monthly", interval=1,
            next_date=date(2026, 4, 1), anchor_day=1, auto_create=True,
        )  # fmt: skip
        db.session.add(rule)
        db.session.flush()
        add(ids, date(2026, 3, 1), 90000, "Huur maart", acc="Gezamenlijk", rule_id=rule.id)
        add(ids, date(2026, 3, 5), 1500, "Netflix", review=6)
        add(ids, date(2026, 3, 5), 4000, "Boodschappen week")
        add(ids, date(2026, 3, 20), 2500, "Partner lunch", acc="Spaar Partner")
        add(ids, date(2026, 3, 21), 7777, "Geheim cadeau", acc="Prive Admin")
        add(ids, date(2026, 3, 22), 300000, "Salaris", type="income")
        add(ids, date(2026, 3, 23), 5000, "Sparen", type="transfer", to="Gezamenlijk")
        add(ids, date(2025, 12, 30), 1234, "Vorig jaar uitgave")
        db.session.commit()


def admin():
    return db.session.query(User).filter_by(username="admin").one()


def test_month_view_splits_recurring_and_other(app, ids, data):
    with app.app_context():
        view = agenda.month_view(2026, 3, HOUSEHOLD, admin(), today=date(2026, 3, 25))
        assert (
            view.recurring_cents == 90000 + 1500
        )  # huur (vaste last) + gemarkeerd als terugkerend
        assert view.other_cents == 4000 + 2500 + 7777
        assert view.planned_cents == 0  # eerste verwachte termijn is in april
        assert [e.label for e in view.by_day[date(2026, 3, 5)]] == ["Netflix", "Boodschappen week"]
        labels = {e.label for e in view.entries}
        assert "Salaris" not in labels and "Sparen" not in labels  # alleen kosten
        assert view.weeks[0][0].weekday() == 0  # week begint op maandag


def test_planned_terms_appear_in_future_months(app, ids, data):
    with app.app_context():
        april = agenda.month_view(2026, 4, HOUSEHOLD, admin(), today=date(2026, 3, 25))
        planned = [e for e in april.entries if e.planned]
        assert [(e.day, e.label, e.cents, e.overdue) for e in planned] == [
            (date(2026, 4, 1), "Huur", 90000, False)
        ]
        assert april.planned_cents == 90000 and april.booked_cents == 0
        december = agenda.month_view(2026, 12, HOUSEHOLD, admin(), today=date(2026, 3, 25))
        assert [e.day for e in december.entries] == [date(2026, 12, 1)]
        late = agenda.month_view(2026, 4, HOUSEHOLD, admin(), today=date(2026, 4, 3))
        assert late.entries[0].overdue


def test_person_filter_and_privacy(app, ids, data, partner_client):
    with app.app_context():
        partner = db.session.query(User).filter_by(username="partner").one()
        view = agenda.month_view(2026, 3, HOUSEHOLD, partner, today=date(2026, 3, 25))
        assert "Geheim cadeau" not in {e.label for e in view.entries}
        mine = PersonFilter(f"member:{ids['partner_member']}", "member", ids["partner_member"])
        assert {e.label for e in agenda.month_view(2026, 3, mine, admin()).entries} == {
            "Partner lunch"
        }
    for url in ("/kalender/?maand=2026-03", "/historie/"):
        assert "Geheim cadeau" not in partner_client.get(url).get_data(as_text=True)
    assert "77,77" not in partner_client.get("/transacties/export.csv?type=expense").get_data(
        as_text=True
    )


def test_calendar_page_filters_and_day_selection(configured, data):
    html = configured.get("/kalender/?maand=2026-03").get_data(as_text=True)
    for needle in (
        "Herhalende kosten",
        "Overige kosten",
        "Netflix",
        "Boodschappen week",
        "Huur maart",
        "Maart 2026",
    ):
        assert needle.lower() in html.lower(), needle
    day = configured.get("/kalender/?maand=2026-03&dag=2026-03-05").get_data(as_text=True)
    agenda_list = day.split('id="dag"')[1]
    assert "Netflix" in agenda_list and "Huur maart" not in agenda_list
    only = (
        configured.get("/kalender/?maand=2026-03&toon=herhalend")
        .get_data(as_text=True)
        .split('id="dag"')[1]
    )
    assert "Netflix" in only and "Boodschappen week" not in only
    april = configured.get("/kalender/?maand=2026-04").get_data(as_text=True)
    assert "Verwacht" in april and "Huur" in april
    # ongeldige invoer valt veilig terug
    assert configured.get("/kalender/?maand=kapot&dag=nope&toon=x").status_code == 200


def test_history_lists_all_expenses_with_totals(configured, data):
    html = configured.get("/historie/").get_data(as_text=True)
    for needle in (
        "Huur maart",
        "Netflix",
        "Boodschappen week",
        "Partner lunch",
        "Geheim cadeau",
        "Vorig jaar uitgave",
    ):
        assert needle in html, needle
    assert ">Salaris<" not in html and "Sparen</a>" not in html
    assert html.index("Geheim cadeau") < html.index("Vorig jaar uitgave")  # nieuwste eerst
    assert "€ 1.070,11" in html  # 900 + 15 + 40 + 25 + 77,77 + 12,34
    year = configured.get("/historie/?jaar=2025").get_data(as_text=True)
    assert "Vorig jaar uitgave" in year and "Netflix" not in year
    recurring = configured.get("/historie/?toon=herhalend").get_data(as_text=True)
    assert (
        "Netflix" in recurring
        and "Huur maart" in recurring
        and "Boodschappen week" not in recurring
    )
    search = configured.get("/historie/?q=lunch").get_data(as_text=True)
    assert "Partner lunch" in search and "Netflix" not in search


def test_history_pagination_and_month_totals(app, configured, ids):
    with app.app_context():
        for i in range(130):
            add(ids, date(2026, 2, 1), 100, f"Item {i}")
        db.session.commit()
    first = configured.get("/historie/").get_data(as_text=True)
    second = configured.get("/historie/?pagina=2").get_data(as_text=True)
    assert "Pagina 1 van 2" in first and "Pagina 2 van 2" in second
    assert (
        "€ 130,00" in first and "€ 130,00" in second
    )  # maandtotaal telt alle regels, niet alleen de pagina


def test_navigation_contains_new_pages(configured):
    html = configured.get("/").get_data(as_text=True)
    assert 'href="/kalender/"' in html and 'href="/historie/"' in html
    mobile = html.split('aria-label="Hoofdnavigatie">')[-1]
    assert "Kalender" in mobile and "Historie" in mobile
    settings = configured.get("/instellingen").get_data(as_text=True)
    assert (
        'href="/spaardoelen/"' in settings and 'href="/rekeningen/"' in settings
    )  # niet in de onderbalk
