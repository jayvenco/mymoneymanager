import io

from openpyxl import load_workbook

from app.services.report_recurring import build_recurring
from tests.test_report_fixed import TODAY, admin, data, params, section  # noqa: F401


def test_lists_all_active_rules_with_totals(app, ids, data):  # noqa: F811
    with app.app_context():
        rep = build_recurring(params(), admin())
        alle = section(rep, "alle")
        assert len(alle.rows) == 4  # inactieve regel telt niet
        # 900 + 50 + 100 + 43,33
        assert alle.total[5].v == 90000 + 5000 + 10000 + 4333
        assert rep.extras["kpis"][3]["value"] == 4


def test_upcoming_months_include_yearly_peak(app, ids, data):  # noqa: F811
    with app.app_context():
        up = section(build_recurring(params(), admin()), "komende-maanden")
        assert len(up.rows) == 12
        assert up.total[2].v >= 12 * 90000  # 12x huur plus rest


def test_review_items_flagged_with_status(app, ids, data):  # noqa: F811
    with app.app_context():
        rev = section(build_recurring(params(), admin()), "herzien")
        assert [r[0].v for r in rev.rows] == ["Netflix"]
        assert rev.rows[0][3].v == "10-08-2026"  # 10 feb + 6 maanden
        assert rev.rows[0][4].v == "In orde"


def test_empty_state(app, ids):
    with app.app_context():
        rep = build_recurring(params(), admin())
        assert section(rep, "alle").note and section(rep, "herzien").note


def test_page_and_exports(configured, ids, data):  # noqa: F811
    q = "?periode=this_month"
    html = configured.get("/rapportages/terugkerend" + q).get_data(as_text=True)
    for needle in ("Terugkerende uitgaven", "Alle terugkerende uitgaven", "Per frequentie"):
        assert needle in html, needle
    for fmt in ("csv", "xlsx", "pdf"):
        assert configured.get(f"/rapportages/terugkerend/export/{fmt}{q}").status_code == 200
    wb = load_workbook(io.BytesIO(configured.get(f"/rapportages/terugkerend/export/xlsx{q}").data))
    assert len(wb.worksheets) >= 3
