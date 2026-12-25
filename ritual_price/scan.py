"""Screenshot -> item grids -> recognised icons -> prices.

Adapted from poe_price/icon_scan.py of PoE Price Check (c) 2026 Nokranger, MIT License,
see THIRD_PARTY_LICENSES.txt.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from PySide6.QtGui import QImage

from .grey import GreyLibrary, match_grey
from .icon_match import (CELL, CELL_PER_HEIGHT, CELL_SCALES, Grid, IconLibrary, _background, find_grids,
                         match_grid)
from .icons import resized
from .prices import Price

SAME_PRICE = 1.3   # icons shared by items whose prices differ less than this count as sure


@dataclass(frozen=True)
class Found:
    """One recognised item, in pixels of the scanned image."""

    x: float
    y: float
    w: float
    h: float
    options: tuple[Price, ...]   # several when the same picture is used by several items
    score: float
    cell: float = 52.67          # size of one inventory cell

    @property
    def cheapest(self) -> Price:
        priced = [p for p in self.options if p.divine is not None]
        return min(priced, key=lambda p: p.divine) if priced else self.options[0]

    @property
    def sure(self) -> bool:
        values = [p.divine for p in self.options if p.divine is not None]
        return len(values) == len(self.options) and max(values) <= min(values) * SAME_PRICE

    def label(self, unit: str) -> str:
        text = self.cheapest.format(unit)
        return text if self.sure or text == "-" else text + "+"


def _line_strength(grid: Grid, pixels: bytes, width: int, height: int) -> float:
    """How bright the cell borders are exactly where this grid says they are."""
    green = pixels[1::4]
    x0, y0 = max(0, round(grid.x)), max(0, round(grid.y))
    x1 = min(width, round(grid.x + grid.cols * grid.pitch_x))
    y1 = min(height, round(grid.y + grid.rows * grid.pitch_y))
    lines = [[green[y0 * width + at + d:y1 * width:width] for d in (-2, 0, 2)]
             for at in (round(grid.x + i * grid.pitch_x) for i in range(grid.cols + 1)) if 2 <= at < width - 2]
    lines += [[green[(at + d) * width + x0:(at + d) * width + x1] for d in (-2, 0, 2)]
              for at in (round(grid.y + j * grid.pitch_y) for j in range(grid.rows + 1)) if 2 <= at < height - 2]
    total = sum(max(0, min(40, 2 * b - a - c)) for line in lines for a, b, c in zip(*line))
    return total / max(1, sum(len(line[1]) for line in lines))


def _pick_grids(found):
    """found = [(grid, picture, scale, line strength)]. The same grid can be found at both cell
    sizes, one of them slightly misplaced: keep the one that lies on the real cell borders."""

    def rank(item):
        return -item[3]

    def box(item):
        g, _, scale, _ = item
        return (g.x / scale, g.y / scale,
                (g.x + g.cols * g.pitch_x) / scale, (g.y + g.rows * g.pitch_y) / scale)

    kept = []
    for item in sorted(found, key=rank):
        x0, y0, x1, y1 = box(item)
        if not any(x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1 for b in map(box, kept)):
            kept.append(item)
    return kept

def _is_decoration(pixels: bytes, width: int, height: int, grid: Grid, row: int) -> bool:
    """True for rows of the window frame that were mistaken for cells with items. Real items
    lie on a nearly black blue, green or red; the frame below the Ritual window is brighter."""
    colours = []
    for i in range(grid.cols):
        x, y = grid.cell(i, row)
        if 0 <= x <= width - CELL and 0 <= y <= height - CELL:
            back = _background(pixels, width, x, y)
            if back is not None:
                colours.append(back)
    return sum(min(c) > 24 for c in colours) * 2 > len(colours)


def _trim(pixels: bytes, width: int, height: int, grid: Grid) -> Grid:
    top, bottom = 0, grid.rows
    while bottom - top > 1 and _is_decoration(pixels, width, height, grid, bottom - 1):
        bottom -= 1
    while bottom - top > 1 and _is_decoration(pixels, width, height, grid, top):
        top += 1
    return replace(grid, y=grid.y + top * grid.pitch_y, rows=bottom - top)


def full_height(image: QImage) -> int:
    """Height of the whole game window a cropped or resized picture came from.

    A 12-column grid is found at cell sizes a few percent around the real one, so the middle
    of the longest run of sizes that work is the real size. Full screenshots return at once."""

    def has_grid(cell: float) -> bool:
        w, h = round(image.width() * CELL / cell), round(image.height() * CELL / cell)
        return any(g.cols == 12 and g.rows >= 4 for g in find_grids(resized(image, w, h), w, h))

    own = CELL_PER_HEIGHT * image.height()
    if any(has_grid(own * factor) for factor in CELL_SCALES):
        return image.height()
    runs: list[list[float]] = [[]]
    cell = own * 0.98   # the game window is never lower than the picture cut out of it
    while cell < min(112, image.width() / 11):
        if has_grid(cell):
            runs[-1].append(cell)
        elif runs[-1]:
            runs.append([])
        cell *= 1.01
    best = max(runs, key=len)
    return round((best[0] * best[-1]) ** 0.5 / CELL_PER_HEIGHT) if best else image.height()

def scan(image: QImage, library: IconLibrary, index: dict[str, list[Price]],
         grey: GreyLibrary | None = None, game_height: int = 0) -> tuple[int, list[Found]]:
    """image = the game's client area. Returns (number of grids, recognised items)."""
    candidates = []
    for factor in CELL_SCALES:
        scale = CELL / (CELL_PER_HEIGHT * (game_height or image.height()) * factor)
        w, h = max(1, round(image.width() * scale)), max(1, round(image.height() * scale))
        pixels = resized(image, w, h)
        for grid in find_grids(pixels, w, h):
            grid = _trim(pixels, w, h, grid)
            candidates.append((grid, (pixels, w, h), scale, _line_strength(grid, pixels, w, h)))
    grids = _pick_grids(candidates)
    items = []
    for grid, (pixels, w, h), scale, _ in grids:
        hits = match_grid(pixels, w, h, grid, library)
        if grey is not None:
            hits = hits + match_grey(pixels, w, h, grid, grey, hits)
        for hit in hits:
            options = tuple(p for icon in hit.icons for p in index.get(icon, ()))
            if options:
                items.append(Found(hit.x / scale, hit.y / scale, hit.w / scale, hit.h / scale,
                                   options, hit.score, CELL / scale))
    return len(grids), items
