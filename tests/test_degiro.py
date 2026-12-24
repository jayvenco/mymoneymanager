import io
from datetime import date

import pytest

from app.extensions import db
from app.models import PortfolioSnapshot
from app.services import degiro

CSV = (
    b"Product,Symbool/ISIN,Aantal,Slotkoers,Lokale waarde,,Waarde in EUR\n"
    b'CASH & CASH FUND & FTX CASH (EUR),,,,EUR,"125,50","125,50"\n'
    b'VANGUARD FTSE ALL-WORLD,IE00B3RBWM25,10,"112,34",EUR,"1123,40","1123,40"\n'
    b'APPLE INC,US0378331005,3,"200,00",USD,"600,00","550,25"\n'
)


def upload(client, data=CSV, day="2026-01-15"):
    return client.post(
        "/investeren/degiro",
        data={"file": (io.BytesIO(data), "Portfolio.csv"), "date": day},
        content_type="multipart/form-data",
        follow_redirects=True,
    )


def test_parse_positions_and_cash():
    positions, cash = degiro.parse(CSV)
    assert cash == 12550 and [p["value_cents"] for p in positions] == [112340, 55025]
    assert positions[1]["currency"] == "USD" and positions[0]["quantity"] == "10"


def test_parse_semicolon_and_dot_thousands():
    data = b"Product;ISIN;Amount;Closing;Local value;;Value in EUR\nX;NL0;2;1.000,50;EUR;2.001,00;2.001,00\n"
    positions, cash = degiro.parse(data)
    assert positions[0]["value_cents"] == 200100 and cash == 0


def test_wrong_export_is_explained():
    with pytest.raises(degiro.DegiroError, match="Portefeuille"):
        degiro.parse(b"Datum,Tijd,Product,ISIN\n1,2,3,4\n")


def test_import_shows_and_same_day_replaces(app, configured):
    html = upload(configured).get_data(as_text=True)
    assert "VANGUARD" in html and "1.799,15" in html and "data-chart=" in html
    upload(configured)
    upload(configured, day="2026-02-15")
    with app.app_context():
        rows = db.session.query(PortfolioSnapshot).order_by(PortfolioSnapshot.date).all()
        assert [r.date for r in rows] == [date(2026, 1, 15), date(2026, 2, 15)]
        first = rows[0].id
    assert configured.post(f"/investeren/degiro/{first}/verwijderen").status_code == 302
    with app.app_context():
        assert db.session.query(PortfolioSnapshot).count() == 1


def test_bad_file_and_future_date_store_nothing(app, configured):
    assert "niet gevonden" in upload(configured, b"a,b\n1,2\n").get_data(as_text=True)
    assert "toekomst" in upload(configured, day="2999-01-01").get_data(as_text=True)
    with app.app_context():
        assert db.session.query(PortfolioSnapshot).count() == 0


def test_partner_cannot_import(ids, partner_client):
    assert upload(partner_client).status_code == 403
