import io
from datetime import date

import pytest
from openpyxl import load_workbook

from app.extensions import db
from app.models import RecurringRule, Transaction
from app.services import report_core as core
from app.services.people import HOUSEHOLD
from app.services.report_fixed import build_fixed_costs, monthly_equivalent

TODAY = date(2026, 3, 15)  # startdag 25 => financiële maand 2026-03 loopt 25 feb t/m 24 mrt


def rule(
    ids,
    name,
    cents,
    freq="monthly",
    interval=1,
    account="Gezamenlijk",
    cat="Huur/Hypotheek",
    active=True,
):
    r = RecurringRule(
        household_id=1, name=name, type="expense", amount_cents=cents, account_id=ids["acc"][account],
        category_id=ids["cat"][cat], frequency=freq, interval=interval, next_date=date(2026, 4, 1),
        anchor_day=1, auto_create=True, is_active=active,
    )  # fmt: skip
    db.session.add(r)
    db.session.flush()
    return r


def tx(
    ids,
    d,
    cents,
    desc,
    *,
    rule_id=None,
    cat="Boodschappen",
    acc="Betaal Admin",
    type="expense",
    review=None,
):
    db.session.add(
        Transaction(
            household_id=1, date=d, amount_cents=cents, type=type, account_id=ids["acc"][acc],
            category_id=ids["cat"]["Salaris" if type == "income" else cat], description=desc,
            recurring_rule_id=rule_id, review_months=review,
        )
    )  # fmt: skip


@pytest.fixture()
def data(app, ids):
    with app.app_context():
        huur = rule(ids, "Huur", 90000)
        internet = rule(ids, "Internet", 5000, cat="Internet & telefoon", account="Betaal Admin")
        rule(ids, "Verzekering", 120000, freq="yearly", cat="Verzekeringen")  # 100,00 per maand
        rule(
            ids, "Sport", 1000, freq="weekly", account="Betaal Admin", cat="Abonnementen"
        )  # 43,33 per maand
        rule(ids, "Oud abonnement", 9999, active=False)  # inactief telt niet mee
        # afgelopen maand = 2026-02 (25 jan t/m 24 feb); de maand ervoor = 2026-01
        tx(ids, date(2026, 2, 1), 90000, "Huur", rule_id=huur.id, acc="Gezamenlijk")
        tx(ids, date(2026, 2, 9), 5000, "Internet", rule_id=internet.id)
        tx(ids, date(2026, 2, 10), 1500, "Netflix", review=6)
        tx(ids, date(2026, 2, 12), 8000, "Boodschappen week")  # overig
        tx(ids, date(2026, 1, 1), 90000, "Huur", rule_id=huur.id, acc="Gezamenlijk")
        tx(ids, date(2026, 1, 9), 4500, "Internet", rule_id=internet.id)
        tx(
            ids, date(2026, 2, 3), 20000, "Gas en licht", cat="Energie", acc="Gezamenlijk"
        )  # categorie Vaste lasten
        tx(ids, date(2026, 2, 25), 300000, "Salaris", type="income")
        db.session.commit()


def params(person=HOUSEHOLD, **kw):
    period = core.resolve_period("this_month", 25, TODAY)
    return core.ReportParams("this_month", period, "none", None, person, today=TODAY, **kw)


def admin():
    from app.models import User

    return db.session.query(User).filter_by(username="admin").one()


def section(report, key):
    return next(s for s in report.sections if s.key == key)


def test_monthly_equivalent_conversion():
    assert monthly_equivalent(90000, "monthly", 1) == 90000
    assert monthly_equivalent(120000, "yearly", 1) == 10000
    assert monthly_equivalent(30000, "quarterly", 1) == 10000
    assert monthly_equivalent(1000, "weekly", 1) == 4333
    assert monthly_equivalent(20000, "monthly", 2) == 10000  # elke 2 maanden
    assert monthly_equivalent(1000, "weekly", 2) == 2167


def test_overview_lists_active_rules_sorted_with_totals(app, ids, data):
    with app.app_context():
        r = build_fixed_costs(params(), admin())
        sec = section(r, "overzicht")
        # regels plus vaste lasten die alleen als transactie zijn geboekt; oud abonnement ontbreekt
        names = ["Huur", "Gas en licht", "Verzekering", "Internet", "Sport", "Netflix"]
        assert [row[0].v for row in sec.rows] == names
        amounts = [90000, 20000, 10000, 5000, 4333, 1500]
        assert [row[3].v for row in sec.rows] == amounts
        assert sec.total[3].v == 130833 and sec.total[4].v == 130833 * 12
        assert sec.chart["options"] == {"indexAxis": "y"} and sec.chart["labels"] == names
        kpis = {k["label"]: k["value"] for k in r.extras["kpis"]}
        assert kpis["Vaste lasten per maand"] == 130833 and kpis["Aantal vaste lasten"] == 6


def test_last_month_compares_with_month_before(app, ids, data):
    with app.app_context():
        sec = section(build_fixed_costs(params(), admin()), "afgelopen-maand")
        by_name = {row[0].v: (row[1].v, row[2].v) for row in sec.rows}
        assert by_name["Huur"] == (90000, 90000) and by_name["Internet"] == (5000, 4500)
        assert by_name["Netflix"] == (1500, 0)  # als terugkerend gemarkeerd
        assert by_name["Gas en licht"] == (20000, 0)  # categorie 'Vaste lasten'
        assert "Boodschappen week" not in by_name  # overige uitgave
        assert sec.total[1].v == 90000 + 5000 + 1500 + 20000 and sec.total[2].v == 94500
        assert sec.title.startswith("Vaste lasten afgelopen maand")


def test_monthly_chart_splits_income_fixed_other(app, ids, data):
    with app.app_context():
        sec = section(build_fixed_costs(params(), admin()), "maanden")
        assert [d["label"] for d in sec.chart["datasets"]] == [
            "Inkomsten",
            "Vaste lasten",
            "Overige uitgaven",
        ]
        assert len(sec.chart["labels"]) == 12
        feb = next(row for row in sec.rows if row[0].v.startswith("feb"))
        mar = next(row for row in sec.rows if row[0].v.startswith("mrt"))
        assert (feb[1].v, feb[2].v, feb[3].v) == (0, 90000 + 5000 + 1500 + 20000, 8000)
        assert feb[4].v == -(116500 + 8000)
        assert mar[1].v == 300000  # salaris van 25 feb hoort bij de financiële maand maart
        total_fixed = sum(row[2].v for row in sec.rows)
        assert sec.total[2].v == total_fixed == 116500 + 94500


def test_no_rules_shows_helpful_empty_state(app, ids):
    with app.app_context():
        r = build_fixed_costs(params(), admin())
        sec = section(r, "overzicht")
        assert sec.rows == [] and sec.chart is None and "Nog geen vaste lasten" in sec.note
        assert [s.key for s in r.sections if s.key == "categorie"] == []


def test_person_filter_limits_rules_and_transactions(app, ids, data):
    from app.services.people import PersonFilter

    with app.app_context():
        admin_filter = PersonFilter(f"member:{ids['admin_member']}", "member", ids["admin_member"])
        r = build_fixed_costs(params(admin_filter), admin())
        assert [row[0].v for row in section(r, "overzicht").rows] == [
            "Internet",
            "Sport",
            "Netflix",
        ]  # Betaal Admin
        last = {row[0].v for row in section(r, "afgelopen-maand").rows}
        assert last == {"Internet", "Netflix"}
        joint = PersonFilter("joint", "joint")
        rj = build_fixed_costs(params(joint), admin())
        assert {row[0].v for row in section(rj, "overzicht").rows} == {
            "Huur",
            "Verzekering",
            "Gas en licht",
        }


def test_page_exports_and_all_people(configured, ids, data):
    q = "?periode=this_month"
    html = configured.get("/rapportages/vaste-lasten" + q).get_data(as_text=True)
    for needle in (
        "Vaste lasten per maand",
        "Alle vaste lasten per maand",
        "Inkomsten en uitgaven per maand",
        "Vaste lasten afgelopen maand",
        "Verdeling over categorieën",
    ):
        assert needle in html, needle
    assert html.count("data-chart=") >= 3 and "Vaste lasten</a>" in html
    for fmt in ("csv", "xlsx", "pdf"):
        resp = configured.get(f"/rapportages/vaste-lasten/export/{fmt}{q}")
        assert resp.status_code == 200, fmt
    wb = load_workbook(io.BytesIO(configured.get(f"/rapportages/vaste-lasten/export/xlsx{q}").data))
    assert len(wb.worksheets) >= 3
    for person in (
        "household",
        "joint",
        f"member:{ids['admin_member']}",
        f"member:{ids['partner_member']}",
    ):
        configured.post("/persoon", data={"person": person})
        assert configured.get("/rapportages/vaste-lasten" + q).status_code == 200


def test_private_rules_and_transactions_hidden_from_partner(app, configured, partner_client, ids):
    with app.app_context():
        r = rule(ids, "Geheim abonnement", 4321, account="Prive Admin", cat="Abonnementen")
        tx(ids, date(2026, 2, 5), 4321, "Geheim abonnement", rule_id=r.id, acc="Prive Admin")
        db.session.commit()
    for url in (
        "/rapportages/vaste-lasten",
        "/rapportages/vaste-lasten/export/csv",
        "/rapportages/vaste-lasten/export/pdf",
    ):
        assert (
            b"Geheim abonnement" not in partner_client.get(url).data
            and b"43,21" not in partner_client.get(url).data
        )
    assert "Geheim abonnement" in configured.get("/rapportages/vaste-lasten").get_data(as_text=True)


def test_demo_data_renders_fixed_costs(app):
    assert app.test_cli_runner().invoke(args=["seed-demo"]).exit_code == 0
    client = app.test_client()
    client.post("/login", data={"username": "demo", "password": "demo-wachtwoord-1"})
    html = client.get("/rapportages/vaste-lasten").get_data(as_text=True)
    assert "Huur" in html and "Zorgverzekering" in html and "Vaste lasten per maand" in html


def test_rent_booked_without_rule_shows_up(app, ids):
    with app.app_context():
        tx(ids, date(2026, 3, 1), 110000, "Hypotheek", cat="Huur/Hypotheek", acc="Gezamenlijk")
        db.session.commit()
        rep = build_fixed_costs(params(), admin())
        assert [r[0].v for r in section(rep, "overzicht").rows] == ["Hypotheek"]
        assert rep.extras["kpis"][0]["value"] == 110000
        assert [r[0].v for r in section(rep, "maandtaart").rows] == ["Hypotheek"]


def test_month_pie_can_go_back_in_time(app, configured, ids, data):
    with app.app_context():
        rep = build_fixed_costs(params(), admin(), month="2026-01")
        pie = section(rep, "maandtaart")
        assert pie.total[2].v == 94500 and rep.extras["month"] == "2026-01"
        assert rep.extras["month_prev"] is None and rep.extras["month_next"] == "2026-02"
        # onzin valt terug op de huidige maand
        assert build_fixed_costs(params(), admin(), month="x").extras["month"] == "2026-03"
    resp = configured.get("/rapportages/vaste-lasten?maand=2026-01")
    assert resp.status_code == 200 and 'name="maand"' in resp.get_data(as_text=True)


@pytest.mark.parametrize("day", [date(2026, 1, 3), date(2026, 2, 1), date(2026, 4, 1)])
def test_mortgage_older_or_booked_ahead_is_listed(app, ids, day):
    with app.app_context():
        tx(ids, day, 110000, "Hypotheek", cat="Huur/Hypotheek", acc="Gezamenlijk")
        db.session.commit()
        sec = section(build_fixed_costs(params(), admin()), "overzicht")
        assert [r[0].v for r in sec.rows] == ["Hypotheek"]


def test_mortgage_category_outside_vaste_lasten_still_counts(app, ids):
    from app.models import Category

    with app.app_context():
        db.session.get(Category, ids["cat"]["Huur/Hypotheek"]).parent_id = None
        tx(ids, date(2026, 3, 1), 110000, "Woning", cat="Huur/Hypotheek", acc="Gezamenlijk")
        db.session.commit()
        sec = section(build_fixed_costs(params(), admin()), "overzicht")
        assert [r[0].v for r in sec.rows] == ["Woning"]
