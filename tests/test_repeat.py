import json
from datetime import date, timedelta

from app.extensions import db
from app.models import RecurringRule, Transaction
from app.services import recurring as rec
from tests.conftest import tx_form


def salary(ids, **over):
    base = {
        "type": "income",
        "amount": "3.200,00",
        "account_id": ids["acc"]["Betaal Admin"],
        "category_id": ids["cat"]["Salaris"],
        "description": "Salaris",
        "payee": "Werkgever BV",
        "date": "25-01-2026",
        "repeat": "1",
        "repeat_frequency": "monthly",
    }
    base.update(over)
    return tx_form(ids, **base)


def test_form_has_repeat_checkbox_only_for_new(configured, ids):
    new = configured.get("/transacties/nieuw").get_data(as_text=True)
    assert 'name="repeat"' in new and "Elke maand" in new and "Periodiek bijschrijven" in new
    configured.post("/transacties/", data=tx_form(ids))
    from app.models import Transaction as T

    with configured.application.app_context():
        tx_id = db.session.query(T).one().id
    assert 'name="repeat"' not in configured.get(f"/transacties/{tx_id}/bewerken").get_data(
        as_text=True
    )


def test_salary_creates_monthly_auto_rule_and_links_transaction(app, configured, ids):
    resp = configured.post("/transacties/", data=salary(ids))
    assert resp.status_code == 204
    toast = json.loads(resp.headers["HX-Trigger"])["toast"]["message"]
    assert "elke maand" in toast and "automatisch bijgeschreven" in toast
    with app.app_context():
        rule = db.session.query(RecurringRule).one()
        assert (rule.type, rule.amount_cents, rule.frequency, rule.interval) == (
            "income",
            320000,
            "monthly",
            1,
        )
        assert (
            rule.auto_create and rule.is_active and rule.anchor_day == 25 and rule.name == "Salaris"
        )
        assert (
            rule.category_id == ids["cat"]["Salaris"]
            and rule.account_id == ids["acc"]["Betaal Admin"]
        )
        # de ingevoerde transactie is de eerste termijn; verleden termijnen zijn direct ingehaald
        txs = db.session.query(Transaction).order_by(Transaction.date).all()
        assert txs[0].date == date(2026, 1, 25) and txs[0].recurring_rule_id == rule.id
        assert all(
            t.recurring_rule_id == rule.id and t.type == "income" and t.amount_cents == 320000
            for t in txs
        )
        days = [t.date for t in txs]
        assert days == sorted(set(days)) and all(d.day == 25 or d == days[0] for d in days)
        assert rule.next_date > date.today()


def test_future_start_waits_and_following_months_are_generated(app, configured, ids):
    start = date.today() + timedelta(days=3)
    configured.post("/transacties/", data=salary(ids, date=start.strftime("%d-%m-%Y")))
    with app.app_context():
        rule = db.session.query(RecurringRule).one()
        assert db.session.query(Transaction).count() == 1
        assert rule.next_date == rec.advance(start, "monthly", 1, start.day)
        later = rule.next_date + timedelta(days=1)
        assert rec.generate_due(later) == 1
        assert db.session.query(Transaction).count() == 2
        assert rec.generate_due(later) == 0  # idempotent


def test_other_frequencies_and_expenses(app, configured, ids):
    configured.post(
        "/transacties/",
        data=tx_form(
            ids, date="10-01-2026", repeat="1", repeat_frequency="yearly", description="Verzekering"
        ),
    )
    configured.post(
        "/transacties/",
        data=salary(ids, date="01-01-2026", repeat_frequency="weekly", description="Wekelijks"),
    )
    with app.app_context():
        rules = {r.name: r for r in db.session.query(RecurringRule)}
        assert rules["Verzekering"].frequency == "yearly" and rules["Verzekering"].type == "expense"
        assert rules["Wekelijks"].frequency == "weekly"
        assert (
            rules["Verzekering"].next_date.year > 2026
            or rules["Verzekering"].next_date > date.today()
        )


def test_no_checkbox_no_rule_and_validation(app, configured, ids):
    configured.post("/transacties/", data=tx_form(ids))
    bad = configured.post("/transacties/", data=salary(ids, repeat_frequency="dagelijks"))
    assert bad.status_code == 422 and "maandelijks" in bad.get_data(as_text=True)
    with app.app_context():
        assert (
            db.session.query(RecurringRule).count() == 0
            and db.session.query(Transaction).count() == 1
        )


def test_repeat_ignored_when_editing(app, configured, ids):
    configured.post("/transacties/", data=tx_form(ids))
    with app.app_context():
        tx_id = db.session.query(Transaction).one().id
    configured.post(
        f"/transacties/{tx_id}", data=tx_form(ids, repeat="1", repeat_frequency="monthly")
    )
    with app.app_context():
        assert db.session.query(RecurringRule).count() == 0


def test_tags_and_review_flag_carry_over_and_rule_listed(app, configured, ids):
    configured.post(
        "/transacties/",
        data=tx_form(
            ids,
            tags="abo, tv",
            repeat="1",
            repeat_frequency="monthly",
            date="05-01-2026",
            description="Netflix",
        ),
    )
    with app.app_context():
        rule = db.session.query(RecurringRule).one()
        assert len(json.loads(rule.tag_ids_json)) == 2
        assert all(
            sorted(t.name for t in x.tags) == ["abo", "tv"] for x in db.session.query(Transaction)
        )
    page = configured.get("/vaste-lasten/").get_data(as_text=True)
    assert "Netflix" in page and "Maandelijks" in page and "automatisch" in page


def test_private_account_rule_hidden_from_partner(app, configured, partner_client, ids):
    configured.post(
        "/transacties/",
        data=salary(ids, account_id=ids["acc"]["Prive Admin"], description="Geheim loon"),
    )
    assert "Geheim loon" in configured.get("/vaste-lasten/").get_data(as_text=True)
    assert "Geheim loon" not in partner_client.get("/vaste-lasten/").get_data(as_text=True)


def test_transfer_can_repeat_and_is_generated(app, configured, ids):
    resp = configured.post(
        "/transacties/",
        data=tx_form(
            ids,
            type="transfer",
            amount="250,00",
            account_id=ids["acc"]["Betaal Admin"],
            to_account_id=ids["acc"]["Spaar Partner"],
            date="05-01-2026",
            description="Sparen",
            repeat="1",
            repeat_frequency="monthly",
        ),
    )
    assert resp.status_code in (200, 204, 302)
    with app.app_context():
        rule = db.session.query(RecurringRule).filter_by(name="Sparen").one()
        assert rule.type == "transfer" and rule.to_account_id == ids["acc"]["Spaar Partner"]
        # verleden termijnen zijn bij het opslaan al ingehaald (overboekingen, de hele reeks)
        txs = db.session.query(Transaction).filter_by(description="Sparen").all()
        assert len(txs) >= 2 and all(t.type == "transfer" for t in txs)
        assert all(t.to_account_id == ids["acc"]["Spaar Partner"] for t in txs)
