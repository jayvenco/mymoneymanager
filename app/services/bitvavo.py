"""Alleen-lezen koppeling met Bitvavo: saldo en koersen ophalen.

Er worden uitsluitend GET-verzoeken gedaan; gebruik een API-key met alleen leesrechten.
De sleutels komen uit de omgeving (BITVAVO_API_KEY / BITVAVO_API_SECRET) en worden niet
opgeslagen of gelogd.
"""

import hashlib
import hmac
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from flask import current_app

BASE_URL = "https://api.bitvavo.com"
TIMEOUT = 8
CACHE_SECONDS = 30
log = logging.getLogger(__name__)

_lock = threading.Lock()
_cache: tuple[float, str, "Portfolio"] | None = None


class BitvavoError(RuntimeError):
    """Ophalen mislukt; de melding is geschikt om te tonen."""


@dataclass
class Asset:
    symbol: str
    amount: Decimal
    staked: Decimal
    price: Decimal | None  # in euro; None = geen EUR-markt
    value_cents: int | None


@dataclass
class Portfolio:
    assets: list[Asset] = field(default_factory=list)
    euro_cents: int = 0
    total_cents: int = 0
    fetched_at: datetime | None = None
    warning: str | None = None


def is_configured() -> bool:
    cfg = current_app.config
    return bool(cfg.get("BITVAVO_API_KEY") and cfg.get("BITVAVO_API_SECRET"))


def sign(secret: str, timestamp: int, method: str, path: str, body: str = "") -> str:
    message = f"{timestamp}{method}{path}{body}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def _get(path: str, *, private: bool):
    headers = {"Accept": "application/json", "User-Agent": "MyMoneyManager"}
    if private:
        cfg = current_app.config
        timestamp = int(time.time() * 1000)
        headers |= {
            "Bitvavo-Access-Key": cfg["BITVAVO_API_KEY"],
            "Bitvavo-Access-Timestamp": str(timestamp),
            "Bitvavo-Access-Signature": sign(cfg["BITVAVO_API_SECRET"], timestamp, "GET", path),
            "Bitvavo-Access-Window": "10000",
        }
    request = urllib.request.Request(BASE_URL + path, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - vaste https-URL
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            detail = str(json.load(exc).get("error", ""))[:200]
        except (ValueError, AttributeError):
            detail = ""
        log.warning("Bitvavo %s gaf HTTP %s %s", path, exc.code, detail)
        if exc.code in {401, 403}:
            raise BitvavoError(
                f"Bitvavo weigert de API-key ({detail or exc.code}). Controleer de sleutel, "
                "het leesrecht, de IP-whitelist en de klok van de server."
            ) from None
        if exc.code == 429:
            raise BitvavoError("Te veel verzoeken bij Bitvavo; probeer het zo weer.") from None
        raise BitvavoError(f"Bitvavo gaf een fout ({exc.code}).") from None
    except (OSError, ValueError) as exc:
        log.warning("Bitvavo %s niet bereikbaar: %s", path, type(exc).__name__)
        raise BitvavoError("Bitvavo is niet bereikbaar. Probeer het later opnieuw.") from None


def _decimal(value) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return Decimal(0)
    return number if number.is_finite() else Decimal(0)


def _cents(value: Decimal) -> int:
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _fetch() -> Portfolio:
    balance = _get("/v2/balance", private=True)
    warning = None
    try:
        staking = _get("/v2/stakingBalance", private=True)
    except BitvavoError:
        staking = []
        warning = "Gestakete munten konden niet worden opgehaald en tellen niet mee."
    prices = {
        row["market"]: _decimal(row.get("price"))
        for row in _get("/v2/ticker/price", private=False)
        if "market" in row
    }

    free: dict[str, Decimal] = {}
    for row in balance:
        free[row["symbol"]] = _decimal(row.get("available")) + _decimal(row.get("inOrder"))
    staked = {row["symbol"]: _decimal(row.get("amount")) for row in staking}

    portfolio = Portfolio(fetched_at=datetime.now(), warning=warning)
    for symbol in sorted(set(free) | set(staked)):
        amount = free.get(symbol, Decimal(0))
        locked = staked.get(symbol, Decimal(0))
        if symbol == "EUR":
            portfolio.euro_cents = _cents(amount + locked)
            continue
        if not amount + locked:
            continue
        price = prices.get(f"{symbol}-EUR") or None
        value = _cents((amount + locked) * price) if price else None
        portfolio.assets.append(Asset(symbol, amount, locked, price, value))
    portfolio.assets.sort(key=lambda a: -(a.value_cents or 0))
    portfolio.total_cents = portfolio.euro_cents + sum(a.value_cents or 0 for a in portfolio.assets)
    return portfolio


def portfolio() -> Portfolio:
    """Huidig saldo; hooguit eens per `CACHE_SECONDS` echt bij Bitvavo opgehaald."""
    global _cache
    key = current_app.config["BITVAVO_API_KEY"]
    with _lock:
        if _cache and _cache[1] == key and time.monotonic() - _cache[0] < CACHE_SECONDS:
            return _cache[2]
        result = _fetch()
        _cache = (time.monotonic(), key, result)
        return result


def clear_cache() -> None:
    global _cache
    _cache = None
