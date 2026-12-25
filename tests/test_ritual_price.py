"""Offline tests: no network, no game, no screen."""

import random

import pytest
from PySide6.QtGui import QColor, QImage

from ritual_price.app import DEFAULTS, load_config
from ritual_price.grey import GreyLibrary, to_grey
from ritual_price.icon_match import CELL, CELL_PER_HEIGHT, IconLibrary, IconTemplate
from ritual_price.icons import IconStore, allowed, cell_shape, download
from ritual_price.prices import (Price, PriceStore, PriceTable, fetch_leagues, fetch_prices,
                                 parse_exchange, parse_uniques)
from ritual_price.scan import full_height, scan
from ritual_price.win import parse_hotkey

CORE = {"primary": "divine", "rates": {"exalted": 300.0, "chaos": 25.0}}


def price(name="a", icon="i", divine=1.0):
    return Price(name, icon, divine, None if divine is None else divine * 300,
                 None if divine is None else divine * 25)


def test_exchange_prices_are_converted():
    data = {"core": CORE, "items": [{"id": "o", "name": "Omen", "image": "u"}, {"id": "x", "name": "X", "image": "v"}],
            "lines": [{"id": "o", "primaryValue": 2}, {"id": "x"}, {"id": "gone", "primaryValue": 1}]}
    assert parse_exchange(data) == [Price("Omen", "u", 2.0, 600.0, 50.0), Price("X", "v", None, None, None)]


def test_exalted_primary_league():
    data = {"core": {"primary": "exalted", "rates": {"divine": 0.01, "chaos": 0.1}},
            "items": [{"id": "o", "name": "O", "image": "u"}], "lines": [{"id": "o", "primaryValue": 200}]}
    assert parse_exchange(data) == [Price("O", "u", 2.0, 200.0, 20.0)]


def test_unique_prefers_uncorrupted_and_keeps_bases_apart():
    line = {"name": "Mageblood", "baseType": "Utility Belt", "icon": "m"}
    prices = parse_uniques({"core": CORE, "lines": [
        {**line, "primaryValue": 900, "corrupted": True, "listingCount": 99},
        {**line, "primaryValue": 400, "corrupted": False, "listingCount": 5},
        {**line, "baseType": "Other Belt", "primaryValue": 500}]})
    assert [(p.name, p.divine) for p in prices] == [("Mageblood (Utility Belt)", 400), ("Mageblood (Other Belt)", 500)]


@pytest.mark.parametrize("divine, unit, text", [
    (4.6, "auto", "4.6d"), (0.5, "auto", "12.5c"), (0.01, "auto", "3ex"), (410, "auto", "410d"),
    (1, "chaos", "25c"), (2, "exalted", "600ex"), (0.0001, "divine", "<0.01d"), (None, "auto", "-")])
def test_format(divine, unit, text):
    assert price(divine=divine).format(unit) == text


def test_running_leagues_softcore_first():
    data = {"economyLeagues": [{"name": "HC X", "hardcore": True}, {"name": "X", "hardcore": False}]}
    assert fetch_leagues(lambda url: data) == ["X", "HC X"]


def test_failed_category_is_reported():
    def get(url):
        if "type=Ritual" in url:
            raise OSError("offline")
        return {"core": CORE, "items": [], "lines": []}

    assert fetch_prices("X", get).failed == ["Ritual"]


def test_store_caches_per_league(tmp_path):
    calls = []

    def fetch(league):
        import time
        calls.append(league)
        return PriceTable(league, time.time(), [price(name=league)])

    store = PriceStore(tmp_path, fetch)
    for league in ("A", "A", "B", "A"):
        table = store.load(league)
        assert (table.league, table.prices[0].name) == (league, league)
    assert calls == ["A", "B"]
    store.load("A", force=True)
    assert calls == ["A", "B", "A"]


def test_only_known_icon_hosts():
    assert allowed("https://assets.poe.ninja/a.webp") and allowed("https://web.poecdn.com/a.png")
    for bad in ("http://web.poecdn.com/a.png", "https://web.poecdn.com.evil.com/a", "https://web.poecdn.com@evil.com/a"):
        with pytest.raises(ValueError):
            download(bad)


def test_cell_shape():
    assert [cell_shape(*s) for s in ((94, 47), (47, 189), (108, 108), (212, 420))] == [(2, 1), (1, 4), (1, 1), (2, 4)]


def test_icon_store_downloads_once_and_retries_failures(tmp_path):
    url, calls = "https://assets.poe.ninja/x.png", []
    image = QImage(108, 108, QImage.Format.Format_ARGB32)
    image.fill(QColor("red"))
    image.save(str(tmp_path / "x.png"))

    def fetch(u):
        calls.append(u)
        if len(calls) == 1:
            raise OSError("offline")
        return (tmp_path / "x.png").read_bytes()

    first = IconStore(tmp_path / "icons", fetch)
    assert len(first.load([url])) == 0 and first.failed == 1
    assert len(first.load([url, url])) == 1
    assert len(IconStore(tmp_path / "icons", fetch).load([url])) == 1
    assert len(calls) == 2


def make_icon(key, w, h, seed):
    rnd, blocks, pixels = random.Random(seed), {}, bytearray()
    for y in range(h * CELL):
        for x in range(w * CELL):
            inside = 4 <= x < w * CELL - 4 and 4 <= y < h * CELL - 4
            pixels += bytes((*blocks.setdefault((x // 4, y // 4), [rnd.randrange(256) for _ in range(3)]), 255)) \
                if inside else bytes(4)
    return IconTemplate(key, w, h, bytes(pixels))


def test_scan_finds_items_and_their_place():
    """A game window whose cells are exactly CELL pixels, so nothing is resampled."""
    from PySide6.QtGui import QPainter

    icons = [make_icon("omen", 1, 1, 1), make_icon("belt", 2, 1, 2), make_icon("other", 1, 1, 3)]
    height = round(CELL / CELL_PER_HEIGHT)
    image = QImage(900, height, QImage.Format.Format_RGB32)
    image.fill(QColor(14, 12, 10))
    painter = QPainter(image)
    placed = [(icons[0], 0, 0), (icons[1], 3, 2)]
    for icon, i, j in placed:
        painter.fillRect(40 + i * CELL, 60 + j * CELL, icon.w * CELL, icon.h * CELL, QColor(6, 6, 52))
    for i in range(13):
        painter.fillRect(40 + i * CELL, 60, 1, 8 * CELL, QColor(62, 52, 30))
    for j in range(9):
        painter.fillRect(40, 60 + j * CELL, 12 * CELL, 1, QColor(62, 52, 30))
    for icon, i, j in placed:
        painter.drawImage(40 + i * CELL, 60 + j * CELL, QImage(
            icon.pixels, icon.w * CELL, icon.h * CELL, QImage.Format.Format_ARGB32_Premultiplied))
    painter.end()
    index = {"omen": [price("Omen", "omen", 4.6)], "belt": [price("Belt", "belt", 1), price("Belt+", "belt", 9)]}
    grids, items = scan(image, IconLibrary(icons), index)
    assert grids == 1
    found = {i.cheapest.name: i for i in items}
    assert set(found) == {"Omen", "Belt"}
    assert abs(found["Omen"].x - 40) < 3 and abs(found["Belt"].y - (60 + 2 * CELL)) < 3
    assert (found["Omen"].label("auto"), found["Belt"].label("auto")) == ("4.6d", "1d+")


def ritual_picture(placed, frame=False):
    """12x8 grid at (40, 60). placed = (icon, pixels to draw, column, row)."""
    from PySide6.QtGui import QPainter

    image = QImage(900, round(CELL / CELL_PER_HEIGHT), QImage.Format.Format_RGB32)
    image.fill(QColor(14, 12, 10))
    painter = QPainter(image)
    if frame:   # the glowing bar below the real window
        painter.fillRect(40 + CELL, 60 + 8 * CELL, 10 * CELL, CELL, QColor(49, 46, 75))
    for icon, _, i, j in placed:
        painter.fillRect(40 + i * CELL, 60 + j * CELL, icon.w * CELL, icon.h * CELL, QColor(6, 6, 52))
    for i in range(13):
        painter.fillRect(40 + i * CELL, 60, 1, 8 * CELL, QColor(62, 52, 30))
    for j in range(9):
        painter.fillRect(40, 60 + j * CELL, 12 * CELL, 1, QColor(62, 52, 30))
    for icon, pixels, i, j in placed:
        painter.drawImage(40 + i * CELL, 60 + j * CELL, QImage(
            pixels, icon.w * CELL, icon.h * CELL, QImage.Format.Format_ARGB32_Premultiplied))
    painter.end()
    return image


def test_item_drawn_in_grey_is_recognised():
    belt, omen = make_icon("belt", 2, 1, 2), make_icon("omen", 1, 1, 1)
    library = IconLibrary([belt, omen])
    index = {"belt": [price("Headhunter", "belt", 289)], "omen": [price("Omen", "omen", 4)]}
    image = ritual_picture([(belt, to_grey(belt.pixels), 0, 0), (omen, omen.pixels, 5, 3)])
    assert {i.cheapest.name for i in scan(image, library, index)[1]} == {"Omen"}
    found = {i.cheapest.name: (i.x, i.y) for i in scan(image, library, index, GreyLibrary(library))[1]}
    assert set(found) == {"Headhunter", "Omen"}
    assert abs(found["Headhunter"][0] - 40) < 3 and abs(found["Headhunter"][1] - 60) < 3


def test_colourful_unknown_item_is_not_priced_by_shape():
    """Same shape as a known omen but another colour."""
    omen = make_icon("omen", 1, 1, 1)
    other = bytearray(omen.pixels)
    other[0::4], other[2::4] = omen.pixels[2::4], omen.pixels[0::4]
    library = IconLibrary([omen])
    image = ritual_picture([(omen, bytes(other), 2, 2)])
    assert scan(image, library, {"omen": [price("Omen", "omen", 4)]}, GreyLibrary(library))[1] == []


def test_window_frame_below_the_grid_is_not_scanned():
    from ritual_price.icon_match import find_grids
    from ritual_price.icons import resized
    from ritual_price.scan import _trim

    omen = make_icon("omen", 1, 1, 1)
    image = ritual_picture([(omen, omen.pixels, 0, 0)], frame=True)
    w, h = image.width(), image.height()
    pixels = resized(image, w, h)
    (grid,) = find_grids(pixels, w, h)
    assert grid.rows > 8
    assert _trim(pixels, w, h, grid).rows == 8


def test_size_of_cropped_and_resized_picture():
    omen = make_icon("omen", 1, 1, 1)
    image = ritual_picture([(omen, omen.pixels, 0, 0)])
    assert full_height(image) == image.height()
    crop = image.copy(20, 30, 420, 320)
    assert abs(full_height(crop) / image.height() - 1) < 0.01
    assert abs(full_height(crop.scaledToWidth(630)) / (image.height() * 1.5) - 1) < 0.01


def test_shrink_averages_blocks():
    from ritual_price.icon_match import shrink

    rnd = random.Random(5)
    for w, h, step in ((32, 32, 2), (64, 96, 4)):
        px = bytes(rnd.randrange(256) for _ in range(w * h * 4))
        plain = bytes(sum(px[((y + j) * w + x + i) * 4 + c] for j in range(step) for i in range(step)) // step ** 2
                      for y in range(0, h, step) for x in range(0, w, step) for c in range(4))
        assert shrink(px, w, h, step) == plain


def test_scan_of_empty_screen():
    image = QImage(800, 600, QImage.Format.Format_RGB32)
    image.fill(QColor("black"))
    assert scan(image, IconLibrary(), {}) == (0, [])


def test_hotkeys():
    assert parse_hotkey("f7") == (0, 0x76)
    assert parse_hotkey("shift+F7") == (4, 0x76)
    assert parse_hotkey("ctrl+alt+d") == (3, ord("D"))
    for bad in ("", "d", "f99", "foo+f7"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def test_config_survives_bad_files(tmp_path):
    path = tmp_path / "config.json"
    assert load_config(path) == DEFAULTS
    path.write_text('{"unit": "chaos", "seconds": "x", "junk": 1}', encoding="utf-8")
    assert load_config(path) == {**DEFAULTS, "unit": "chaos"}
    path.write_text("[]", encoding="utf-8")
    assert load_config(path) == DEFAULTS
