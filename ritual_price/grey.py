"""Second look at items the game draws in grey, which colour matching cannot recognise.

Only cells the colour pass left open are tried, and only icons that are clearly more
colourful than the picture on screen: a colourful unknown item is never priced by shape alone.
"""

from __future__ import annotations

from .icon_match import CELL, Grid, IconHit, IconLibrary, IconTemplate, _background, _match_at

FADED = 0.65      # the screen must have less than this share of the icon's colourfulness
COLOURFUL = 0.5   # cells above this are drawn in colour, no need to try them in grey
_STEP = 3         # sample every third pixel when measuring colour


def to_grey(pixels: bytes) -> bytes:
    """Luminance in all three colour channels, alpha kept."""
    out = bytearray(pixels)
    grey = bytes([(b * 29 + g * 150 + r * 77) >> 8
                  for b, g, r in zip(pixels[0::4], pixels[1::4], pixels[2::4])])
    out[0::4] = out[1::4] = out[2::4] = grey
    return bytes(out)


def _colourfulness(patch: bytes, patch_width: int, icon: IconTemplate) -> float:
    """Mean (max-min) / max over the solid, not too dark pixels of the icon."""
    total = count = 0
    width = icon.w * CELL
    for y in range(4, icon.h * CELL - 4, _STEP):
        for x in range(4, width - 4, _STEP):
            k = (y * width + x) * 4
            if icon.pixels[k + 3] < 200 or max(icon.pixels[k:k + 3]) < 60:
                continue
            c = patch[(y * patch_width + x) * 4:(y * patch_width + x) * 4 + 3]
            top = max(c)
            if top >= 40:
                total += (top - min(c)) / top
                count += 1
    return total / count if count else 1.0


def _is_colourful(pixels: bytes, width: int, x: int, y: int) -> bool:
    """Median (max-min) / max of the pixels too bright to be cell background."""
    seen = []
    for b in range(4, CELL - 4, 2):
        for a in range(4, CELL - 4, 2):
            k = ((y + b) * width + x + a) * 4
            c = pixels[k:k + 3]
            if max(c) >= 70:
                seen.append((max(c) - min(c)) / max(c))
    return len(seen) >= 30 and sorted(seen)[len(seen) // 2] > COLOURFUL


class GreyLibrary:
    def __init__(self, library: IconLibrary) -> None:
        self.by_shape = {shape: [IconTemplate(i.key, i.w, i.h, to_grey(i.pixels)) for i in icons]
                         for shape, icons in library.by_shape.items()}
        self.original = {i.key: i for icons in library.by_shape.values() for i in icons}
        self._own = {}

    def faded(self, patch: bytes, key: str) -> bool:
        icon = self.original[key]
        if key not in self._own:
            self._own[key] = _colourfulness(icon.pixels, icon.w * CELL, icon)
        return _colourfulness(patch, icon.w * CELL, icon) < self._own[key] * FADED


def match_grey(pixels: bytes, width: int, height: int, grid: Grid, library: GreyLibrary,
               done: list[IconHit]) -> list[IconHit]:
    taken = set()
    for i in range(grid.cols):
        for j in range(grid.rows):
            x, y = grid.cell(i, j)
            if any(h.x - 8 <= x < h.x + h.w - 8 and h.y - 8 <= y < h.y + h.h - 8 for h in done):
                taken.add((i, j))
    todo = {}
    for j in range(grid.rows):
        for i in range(grid.cols):
            x, y = grid.cell(i, j)
            if (i, j) not in taken and x >= 0 and y >= 0 and x + CELL <= width and y + CELL <= height:
                back = _background(pixels, width, x, y)
                if back is not None and not _is_colourful(pixels, width, x, y):
                    todo[i, j] = back
    if not todo:
        return []
    grey = to_grey(pixels)
    hits = []
    for i, j in list(todo):
        if (i, j) not in todo:
            continue
        x, y = grid.cell(i, j)
        b, g, r = todo[i, j]
        back = ((b * 29 + g * 150 + r * 77) >> 8,) * 3
        best = None
        for shape, icons in library.by_shape.items():
            covered = [(i + a, j + c) for a in range(shape[0]) for c in range(shape[1])]
            if sum(c in todo for c in covered) * 2 < len(covered) or any(c in taken for c in covered) \
                    or i + shape[0] > grid.cols or j + shape[1] > grid.rows:
                continue
            match = _match_at(grey, width, height, x, y, shape, icons, back)
            if match is None or (best is not None and match[0] <= best[0]):
                continue
            w = shape[0] * CELL
            patch = b"".join(pixels[((y + k) * width + x) * 4:((y + k) * width + x + w) * 4]
                             for k in range(shape[1] * CELL))
            keys = tuple(k for k in match[1] if library.faded(patch, k))
            if keys and keys[0] == match[1][0]:   # the best looking icon itself must be faded
                best = (match[0], shape, keys, covered)
        if best is None:
            continue
        score, shape, keys, covered = best
        for cell in covered:
            todo.pop(cell, None)
            taken.add(cell)
        hits.append(IconHit(x, y, shape[0] * CELL, shape[1] * CELL, keys, score))
    return hits
