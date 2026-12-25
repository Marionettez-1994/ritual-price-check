"""python -m ritual_price                      -> the program
python -m ritual_price shot.png out.png     -> price a saved full-screen screenshot"""

import sys


def price_image(source: str, target: str) -> int:
    import time

    from PySide6.QtGui import QGuiApplication, QImage, QPainter

    from .app import DATA, load_config
    from .icons import IconStore
    from .overlay import draw
    from .prices import PriceStore, fetch_leagues
    from .grey import GreyLibrary
    from .scan import full_height, scan

    app = QGuiApplication([])  # noqa: F841  fonts need it
    sys.stdout.reconfigure(encoding="utf-8")
    image = QImage(source)
    if image.isNull():
        print("เปิดภาพไม่ได้:", source)
        return 1
    config = load_config(DATA / "config.json")
    table = PriceStore(DATA).load(config["league"] or fetch_leagues()[0])
    library = IconStore(DATA / "icons").load(p.icon for p in table.prices)
    started = time.perf_counter()
    height = full_height(image)
    grids, items = scan(image, library, table.by_icon(), GreyLibrary(library), height)
    print(f"game window height: {height} (picture: {image.height()})")
    print(f"{table.league}: {grids} grids, {len(items)} items, {len(library)} icons, "
          f"{time.perf_counter() - started:.2f}s")
    for item in sorted(items, key=lambda i: i.cheapest.divine or 0, reverse=True):
        print(f"{item.label('auto'):>8}  {item.score:.2f}  {item.cheapest.name}"
              + (f"  (+{len(item.options) - 1})" if len(item.options) > 1 else ""))
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    painter = QPainter(image)
    draw(painter, items, config["unit"])
    painter.end()
    image.save(target)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3:
        sys.exit(price_image(*sys.argv[1:]))
    from .app import run

    sys.exit(run())
