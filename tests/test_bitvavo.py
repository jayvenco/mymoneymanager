import pytest

from app.services import bitvavo

BALANCE = [
    {"symbol": "EUR", "available": "100.50", "inOrder": "0"},
    {"symbol": "BTC", "available": "0.5", "inOrder": "0.1"},
    {"symbol": "XYZ", "available": "3", "inOrder": "0"},
]
STAKING = [{"symbol": "ETH", "amount": "2"}]
PRICES = [{"market": "BTC-EUR", "price": "50000"}, {"market": "ETH-EUR", "price": "2000.25"}]


@pytest.fixture()
def fake(app, monkeypatch):
    app.config.update(BITVAVO_API_KEY="k", BITVAVO_API_SECRET="s")
    calls = []

    def get(path, *, private):
        calls.append((path, private))
        return {"/v2/balance": BALANCE, "/v2/stakingBalance": STAKING}.get(path, PRICES)

    monkeypatch.setattr(bitvavo, "_get", get)
    bitvavo.clear_cache()
    yield calls
    bitvavo.clear_cache()


def test_signature_matches_bitvavo_documentation():
    body = '{"market":"BTC-EUR","side":"buy","price":"5000","amount":"1.23","orderType":"limit"}'
    assert bitvavo.sign("bitvavo", 1548172481125, "POST", "/v2/order", body) == (
        "44d022723a20973a18f7ee97398b9fdd405d2d019c8d39e24b8cc0dcb39ca016"
    )


def test_portfolio_values_include_staking_and_euro(app, fake):
    with app.app_context():
        data = bitvavo.portfolio()
        assert data.euro_cents == 10050
        by = {a.symbol: a for a in data.assets}
        assert by["BTC"].value_cents == 3_000_000 and by["ETH"].value_cents == 400_050
        assert by["XYZ"].value_cents is None  # geen EUR-markt
        assert data.total_cents == 10050 + 3_000_000 + 400_050
        bitvavo.portfolio()
        assert len(fake) == 3  # tweede keer uit de cache
    assert fake[0] == ("/v2/balance", True) and ("/v2/ticker/price", False) in fake


def test_pages_show_balance_for_admin(configured, fake):
    assert 'hx-get="/investeren/saldo"' in configured.get("/investeren/").get_data(as_text=True)
    html = configured.get("/investeren/saldo").get_data(as_text=True)
    assert "BTC" in html and "34.101,00" in html and "data-chart=" in html


def test_unconfigured_shows_instructions(configured):
    html = configured.get("/investeren/").get_data(as_text=True)
    assert "BITVAVO_API_KEY" in html and "/investeren/saldo" not in html


def test_error_is_shown_without_secrets(app, configured, monkeypatch):
    app.config.update(BITVAVO_API_KEY="geheime-key", BITVAVO_API_SECRET="geheim-secret")

    def fail(path, *, private):
        raise bitvavo.BitvavoError("Bitvavo is niet bereikbaar.")

    monkeypatch.setattr(bitvavo, "_get", fail)
    bitvavo.clear_cache()
    html = configured.get("/investeren/saldo").get_data(as_text=True)
    assert "niet bereikbaar" in html and "geheim" not in html


def test_partner_has_no_access(ids, partner_client, fake):
    assert partner_client.get("/investeren/").status_code == 403
    assert partner_client.get("/investeren/saldo").status_code == 403
    assert 'href="/investeren/"' not in partner_client.get("/transacties/").get_data(as_text=True)
    assert not fake
