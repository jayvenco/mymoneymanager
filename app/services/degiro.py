"""Import van het DEGIRO-portefeuilleoverzicht (CSV).

DEGIRO biedt geen officiële API voor klanten, dus we lezen de export. Kolommen worden op naam
gezocht (Nederlands of Engels), zodat de volgorde niet uitmaakt.
"""

import csv
import io
import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select

from ..extensions import db
from ..models import PortfolioSnapshot
from .household import household_id

SOURCE = "degiro"
MAX_BYTES = 1024 * 1024
COLUMNS = {
    "name": ("product",),
    "isin": ("symbool/isin", "symbol/isin", "isin"),
    "quantity": ("aantal", "amount", "quantity"),
    "price": ("slotkoers", "closing", "closing price", "koers", "price"),
    "local": ("lokale waarde", "local value"),
    "value": ("waarde in eur", "value in eur", "waarde eur", "value eur"),
}


class DegiroError(ValueError):
    """Het bestand kan niet worden gelezen; de melding is geschikt om te tonen."""


def parse_number(text: str) -> Decimal | None:
    """'1.234,56', '1,234.56', '1234,5' of '-3' naar Decimal; None als het geen getal is."""
    raw = (text or "").replace("€", "").replace("\xa0", "").replace(" ", "").strip()
    if not raw:
        return None
    comma, dot = raw.rfind(","), raw.rfind(".")
    # Het laatste scheidingsteken is het decimaalteken.
    raw = raw.replace(".", "").replace(",", ".") if comma > dot else raw.replace(",", "")
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _cents(value: Decimal) -> int:
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _rows(data: bytes) -> list[list[str]]:
    if len(data) > MAX_BYTES:
        raise DegiroError("Het bestand is groter dan 1 MB; dit lijkt geen portefeuilleoverzicht.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    header = text.split("\n", 1)[0]
    delimiter = max((",", ";", "\t"), key=header.count)
    try:
        return [row for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(row)]
    except csv.Error:
        raise DegiroError("Dit is geen geldig CSV-bestand.") from None


def parse(data: bytes) -> tuple[list[dict], int]:
    """(posities, kassaldo in centen) uit een Portfolio-export."""
    rows = _rows(data)
    header = [cell.strip().lower() for cell in rows[0]] if rows else []
    index = {
        key: next((header.index(n) for n in names if n in header), None)
        for key, names in COLUMNS.items()
    }
    if index["name"] is None or index["value"] is None:
        raise DegiroError(
            "Kolommen ‘Product’ en ‘Waarde in EUR’ niet gevonden. Exporteer het overzicht "
            "‘Portefeuille’ als CSV (niet Transacties of Rekeningoverzicht). Gevonden kolommen: "
            + (", ".join(h for h in header if h)[:200] or "geen")
        )

    def cell(row, key, offset=0):
        at = index[key]
        return row[at + offset].strip() if at is not None and at + offset < len(row) else ""

    positions, cash = [], 0
    for row in rows[1:]:
        name = cell(row, "name")
        value = parse_number(cell(row, "value"))
        if not name or value is None:
            continue
        quantity = parse_number(cell(row, "quantity"))
        if quantity is None and "cash" in name.lower():
            cash += _cents(value)
            continue
        price = parse_number(cell(row, "price"))
        # 'Lokale waarde' beslaat twee kolommen: valuta en bedrag.
        currency = cell(row, "local")
        positions.append(
            {
                "name": name[:120],
                "isin": cell(row, "isin")[:20],
                "quantity": str(quantity) if quantity is not None else "",
                "price": str(price) if price is not None else "",
                "currency": currency if len(currency) == 3 and currency.isalpha() else "",
                "value_cents": _cents(value),
            }
        )
    if not positions and not cash:
        raise DegiroError("Er staan geen posities in dit bestand.")
    positions.sort(key=lambda p: -p["value_cents"])
    return positions, cash


def snapshots() -> list[PortfolioSnapshot]:
    """Alle imports, nieuwste peildatum eerst."""
    stmt = select(PortfolioSnapshot).where(
        PortfolioSnapshot.household_id == household_id(), PortfolioSnapshot.source == SOURCE
    )
    return list(db.session.execute(stmt.order_by(PortfolioSnapshot.date.desc())).scalars())


def save(data: bytes, day: date) -> PortfolioSnapshot:
    """Slaat de export op als stand van `day`; een eerdere import van die dag wordt vervangen."""
    positions, cash = parse(data)
    snapshot = next((s for s in snapshots() if s.date == day), None)
    if snapshot is None:
        snapshot = PortfolioSnapshot(household_id=household_id(), source=SOURCE, date=day)
        db.session.add(snapshot)
    snapshot.positions_json = json.dumps(positions, ensure_ascii=False)
    snapshot.cash_cents = cash
    snapshot.total_cents = cash + sum(p["value_cents"] for p in positions)
    db.session.commit()
    return snapshot


def delete(snapshot_id: int) -> bool:
    snapshot = next((s for s in snapshots() if s.id == snapshot_id), None)
    if snapshot is None:
        return False
    db.session.delete(snapshot)
    db.session.commit()
    return True
