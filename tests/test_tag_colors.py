import json
from datetime import date

from app.extensions import db
from app.models import RecurringRule, Tag, Transaction
from app.services import agenda
from app.services.people import HOUSEHOLD
from app.services.tag_colors import DEFAULT_COLOR, PALETTE
from tests.conftest import tx_form


def test_every_new_tag_gets_a_different_color(app, configured, ids):
    configured.post(
        "/transacties/", data=tx_form(ids, tags="vakantie, boodschappen, abonnement, auto")
    )
    configured.post(
        "/transacties/", data=tx_form(ids, tags="vakantie, sport")
    )  # 'vakantie' bestaat al
    with app.app_context():
        tags = {t.name: t.color for t in db.session.query(Tag)}
        assert set(tags) == {"vakantie", "boodschappen", "abonnement", "auto", "sport"}
        assert len(set(tags.values())) == 5 and DEFAULT_COLOR not in tags.values()
        assert all(c in PALETTE for c in tags.values())


def test_colors_rotate_after_palette_is_used_up(app, configured, ids):
    names = ", ".join(f"t{i}" for i in range(len(PALETTE) + 3))
    configured.post("/transacties/", data=tx_form(ids, tags=names))
    with app.app_context():
        colors = [t.color for t in db.session.query(Tag).order_by(Tag.id)]
        assert colors[: len(PALETTE)] == PALETTE and len(colors) == len(PALETTE) + 3


def test_manual_color_survives_and_is_not_reused(app, configured, ids):
    configured.post("/transacties/", data=tx_form(ids, tags="een"))
    with app.app_context():
        tag_id = db.session.query(Tag).one().id
    assert (
        configured.post(
            f"/categorieen/tags/{tag_id}", data={"name": "een", "color": "#123456"}
        ).status_code
        == 204
    )
    configured.post("/transacties/", data=tx_form(ids, tags="twee"))
    with app.app_context():
        colors = {t.name: t.color for t in db.session.query(Tag)}
        assert colors["een"] == "#123456" and colors["twee"] == PALETTE[0]


def test_migration_recolors_grey_tags_only_and_keeps_data(tmp_path):
    import sqlite3

    from flask_migrate import upgrade

    from app import create_app

    app = create_app(
        {
            "SECRET_KEY": "t",
            "DATA_DIR": tmp_path / "d",
            "BACKUP_DIR": tmp_path / "b",
            "TESTING": True,
        }
    )
    with app.app_context():
        upgrade(revision="abe08b2f560b")
        db.engine.dispose()
        con = sqlite3.connect(tmp_path / "d" / "mymoneymanager.db")
        con.executescript(
            """
            insert into household(id,name,financial_month_start_day,created_at) values(1,'h',1,'2026-01-01');
            insert into account(id,household_id,name,bank,iban_last4,type,visibility,opening_balance_cents,opening_date,color,icon,is_archived,sort_order)
              values(1,1,'a','','','checking','shared',0,'2026-01-01','#000','w',0,0);
            insert into tag(id,household_id,name,color) values(1,1,'a','#64748b'),(2,1,'b','#64748b'),(3,1,'c','#abcdef'),(4,1,'d','#64748b');
            insert into "transaction"(id,household_id,date,amount_cents,type,account_id,description,payee,notes,created_at,updated_at)
              values(1,1,'2026-01-02',100,'expense',1,'x','','','2026-01-02','2026-01-02');
            insert into transaction_tag values(1,1),(1,2);
            """
        )
        con.commit()
        con.close()
        upgrade()
        con = sqlite3.connect(tmp_path / "d" / "mymoneymanager.db")
        colors = dict(con.execute("select name, color from tag"))
        assert colors["c"] == "#abcdef"  # eigen kleur blijft
        assert (
            len({colors["a"], colors["b"], colors["d"]}) == 3 and "#64748b" not in colors.values()
        )
        assert colors["a"] == PALETTE[0]
        assert con.execute("select count(*) from transaction_tag").fetchone()[0] == 2
        con.close()
        db.engine.dispose()


def test_calendar_uses_tag_colors_for_booked_and_planned(app, configured, ids):
    configured.post(
        "/transacties/",
        data=tx_form(ids, date="05-03-2026", description="Camping", tags="vakantie"),
    )
    with app.app_context():
        color = db.session.query(Tag).filter_by(name="vakantie").one().color
        tx = db.session.query(Transaction).one()
        tag_id = db.session.query(Tag).one().id
        db.session.add(
            RecurringRule(
                household_id=1, name="Vakantiepot", type="expense", amount_cents=5000, account_id=ids["acc"]["Betaal Admin"],
                category_id=ids["cat"]["Boodschappen"], frequency="monthly", interval=1, next_date=date(2026, 4, 5),
                anchor_day=5, auto_create=True, tag_ids_json=json.dumps([tag_id]),
            )
        )  # fmt: skip
        db.session.commit()
        from app.models import User

        admin = db.session.query(User).filter_by(username="admin").one()
        march = agenda.month_view(2026, 3, HOUSEHOLD, admin)
        assert (
            march.entries[0].tags == (("vakantie", color),) and march.entries[0].tag_color == color
        )
        april = agenda.month_view(2026, 4, HOUSEHOLD, admin, today=date(2026, 3, 25))
        planned = [e for e in april.entries if e.planned][0]
        assert planned.tags == (("vakantie", color),) and tx.id
        assert march.tag_legend == [("vakantie", color)]
    html = configured.get("/kalender/?maand=2026-03").get_data(as_text=True)
    assert (
        f"--tag: {color}" in html
        and "tag-chip" in html
        and "#vakantie" in html
        and "Kleur = eerste tag" in html
    )
    april_html = configured.get("/kalender/?maand=2026-04").get_data(as_text=True)
    assert f"--tag: {color}" in april_html and "Vakantiepot" in april_html


def test_entries_without_tags_keep_recurring_or_other_style(configured, ids):
    configured.post("/transacties/", data=tx_form(ids, date="05-03-2026", description="Zonder tag"))
    html = configured.get("/kalender/?maand=2026-03").get_data(as_text=True)
    assert "Zonder tag" in html and "Kleur = eerste tag" not in html
