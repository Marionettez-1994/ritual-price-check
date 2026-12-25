"""Prices from poe.ninja, indexed by item icon.

A table always carries the league it belongs to, so prices of one league can
never be shown for another. Results are kept on disk for 30 minutes.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import __version__

API = "https://poe.ninja/poe2/api/"
USER_AGENT = f"RitualPriceCheck/{__version__}"
CACHE_SECONDS = 30 * 60

EXCHANGE_TYPES = (
    "Currency", "Fragments", "UncutGems", "LineageSupportGems", "Essences", "SoulCores",
    "Idols", "Runes", "Expedition", "Verisium", "Ritual", "Abyss", "Breach", "Delirium",
    "Forgemarks",
)
UNIQUE_TYPES = (
    "UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueCharms",
    "UniqueJewels", "UniqueSanctumRelics", "UniqueTablets",
)


@dataclass(frozen=True)
class Price:
    name: str
    icon: str
    divine: float | None      # None = known item without trades
    exalted: float | None
    chaos: float | None

    def format(self, unit: str = "auto") -> str:
        if self.divine is None:
            return "-"
        if unit == "divine":
            return f"{_short(self.divine)}d"
        if unit == "chaos":
            return f"{_short(self.chaos)}c"
        if unit == "exalted":
            return f"{_short(self.exalted)}ex"
        if self.divine >= 1:
            return f"{_short(self.divine)}d"
        if self.chaos >= 1:
            return f"{_short(self.chaos)}c"
        return f"{_short(self.exalted)}ex"


def _short(value: float) -> str:
    if value >= 10_000:
        return f"{value / 1000:.0f}k"
    if value >= 100:
        return f"{value:.0f}"
    if value >= 10:
        return f"{value:.1f}".removesuffix(".0")
    if value >= 0.1:
        return f"{value:.2g}"
    return "<0.01" if value < 0.01 else f"{value:.1g}"


@dataclass
class PriceTable:
    league: str
    fetched_at: float = 0.0
    prices: list[Price] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def by_icon(self) -> dict[str, list[Price]]:
        index: dict[str, list[Price]] = {}
        for price in self.prices:
            index.setdefault(price.icon, []).append(price)
        return index


def _get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.loads(response.read())


def fetch_leagues(get=_get_json) -> list[str]:
    """Names of the running leagues, softcore first."""
    leagues = get(API + "data/index-state").get("economyLeagues") or []
    return [l["name"] for l in sorted(leagues, key=lambda l: bool(l.get("hardcore")))]


def _converter(core: dict):
    """primaryValue -> (divine, exalted, chaos), using the rates of that response."""
    primary = core.get("primary") or "divine"
    rates = {**(core.get("rates") or {}), primary: 1.0}

    def convert(value):
        if value is None or any(not rates.get(u) for u in ("divine", "exalted", "chaos")):
            return None, None, None
        return tuple(float(value) * float(rates[u]) for u in ("divine", "exalted", "chaos"))

    return convert


def parse_exchange(data: dict) -> list[Price]:
    convert = _converter(data.get("core") or {})
    items = {i["id"]: i for i in data.get("items") or [] if i.get("id") and i.get("name") and i.get("image")}
    return [Price(items[l["id"]]["name"], items[l["id"]]["image"], *convert(l.get("primaryValue")))
            for l in data.get("lines") or [] if l.get("id") in items]


def parse_uniques(data: dict) -> list[Price]:
    """One price per (name, base): prefer uncorrupted, then priced, then most listed."""
    convert = _converter(data.get("core") or {})
    best: dict[tuple[str, str], tuple[tuple, dict]] = {}
    for line in data.get("lines") or []:
        if not line.get("name") or not line.get("icon"):
            continue
        key = (line["name"], line.get("baseType") or "")
        rank = (not line.get("corrupted"), line.get("primaryValue") is not None, line.get("listingCount") or 0)
        if key not in best or rank > best[key][0]:
            best[key] = (rank, line)
    return [Price(f"{name} ({base})" if base else name, line["icon"], *convert(line.get("primaryValue")))
            for (name, base), (_, line) in best.items()]


def fetch_prices(league: str, get=_get_json) -> PriceTable:
    def one(kind: str) -> list[Price] | None:
        unique = kind in UNIQUE_TYPES
        path = "stash/current/item/overview" if unique else "exchange/current/overview"
        url = f"{API}economy/{path}?{urllib.parse.urlencode({'league': league, 'type': kind})}"
        try:
            return (parse_uniques if unique else parse_exchange)(get(url))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    kinds = EXCHANGE_TYPES + UNIQUE_TYPES
    with ThreadPoolExecutor(max_workers=3) as pool:   # gentle on poe.ninja
        results = list(pool.map(one, kinds))
    table = PriceTable(league, time.time())
    seen = set()
    for kind, prices in zip(kinds, results):
        if prices is None:
            table.failed.append(kind)
            continue
        for price in prices:
            if (price.name, price.icon) not in seen:
                seen.add((price.name, price.icon))
                table.prices.append(price)
    return table


class PriceStore:
    def __init__(self, folder: Path, fetch=fetch_prices) -> None:
        self.folder = folder
        self._fetch = fetch

    def _path(self, league: str) -> Path:
        return self.folder / f"prices-{hashlib.sha1(league.encode()).hexdigest()[:12]}.json"

    def load(self, league: str, force: bool = False) -> PriceTable:
        path = self._path(league)
        saved = None if force else self._read(path, league)
        if saved and time.time() - saved.fetched_at < CACHE_SECONDS and not saved.failed:
            return saved
        table = self._fetch(league)
        if not table.prices:
            raise RuntimeError("ดึงราคาจาก poe.ninja ไม่ได้")
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(table), ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
        return table

    @staticmethod
    def _read(path: Path, league: str) -> PriceTable | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["league"] != league:
                return None
            data["prices"] = [Price(**p) for p in data["prices"]]
            return PriceTable(**data)
        except (OSError, ValueError, KeyError, TypeError):
            return None
