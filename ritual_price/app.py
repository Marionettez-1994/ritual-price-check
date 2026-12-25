"""Main window: league, unit, hotkey and the result list."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMainWindow, QPushButton, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from . import __version__
from .grey import GreyLibrary
from .icons import IconStore
from .overlay import Overlay, colour
from .prices import CACHE_SECONDS, PriceStore, fetch_leagues
from .scan import scan
from .win import Hotkeys, foreground_area, grab, parse_hotkey

log = logging.getLogger(__name__)

DATA = Path(__file__).resolve().parent.parent / "data"
UNITS = (("อัตโนมัติ", "auto"), ("Divine", "divine"), ("Chaos", "chaos"), ("Exalted", "exalted"))
DEFAULTS = {"league": "", "unit": "auto", "hotkey": "f7", "seconds": 30}

STYLE = """
QWidget { background: #17181c; color: #e6e6e6; font-family: 'Segoe UI'; font-size: 14px; }
QLineEdit, QComboBox, QSpinBox, QTableWidget { background: #22242a; border: 1px solid #3a3d46;
  border-radius: 4px; padding: 4px; }
QPushButton { background: #8c2f2f; border: 0; border-radius: 4px; padding: 7px 14px; }
QPushButton:hover { background: #a83a3a; }
QPushButton:disabled { background: #3a3d46; color: #999; }
QHeaderView::section { background: #22242a; border: 0; padding: 5px; }
QLabel#status { color: #ffd34d; }
"""


def load_config(path: Path) -> dict:
    config = dict(DEFAULTS)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        config.update({k: saved[k] for k in DEFAULTS if type(saved.get(k)) is type(DEFAULTS[k])})
    except (OSError, ValueError, AttributeError):
        pass
    return config


class MainWindow(QMainWindow):
    hotkey_scan = Signal()
    hotkey_hide = Signal()
    progress = Signal(str)
    leagues_ready = Signal(list)
    prices_ready = Signal(object, object, object, int)   # table, icons, grey icons, icons that failed
    prices_failed = Signal(str, str)             # league, message
    scan_done = Signal(object, int, object, float)

    def __init__(self, data: Path = DATA, online: bool = True) -> None:
        super().__init__()
        self.data = data
        self.config = load_config(data / "config.json")
        self.price_store, self.icon_store = PriceStore(data), IconStore(data / "icons")
        self.table_data = self.library = self.grey = None
        self.index: dict = {}
        self.loading = self.scanning = False
        self.hotkeys: Hotkeys | None = None
        self.overlay = Overlay()
        self._build()

        self.hotkey_scan.connect(self.start_scan)
        self.hotkey_hide.connect(self.overlay.hide)
        self.progress.connect(self.status.setText)
        self.leagues_ready.connect(self._set_leagues)
        self.prices_ready.connect(self._set_prices)
        self.prices_failed.connect(self._price_error)
        self.scan_done.connect(self._show_result)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.load_prices)
        if online:
            self.bind_hotkey()
            self.refresh_timer.start((CACHE_SECONDS + 5) * 1000)
            self.status.setText("กำลังดึงรายชื่อลีก…")
            threading.Thread(target=self._fetch_leagues, daemon=True).start()

    # ------------------------------------------------------------------ window
    def _build(self) -> None:
        self.setWindowTitle(f"Ritual Price Check {__version__}")
        self.resize(560, 620)
        self.status = QLabel(objectName="status", wordWrap=True)
        self.league = QComboBox()
        self.league.activated.connect(self._league_changed)
        self.unit = QComboBox()
        for text, value in UNITS:
            self.unit.addItem(text, value)
        self.unit.setCurrentIndex(max(0, self.unit.findData(self.config["unit"])))
        self.unit.currentIndexChanged.connect(self._unit_changed)
        self.hotkey = QLineEdit(self.config["hotkey"])
        self.hotkey.editingFinished.connect(self._hotkey_changed)
        self.seconds = QSpinBox(minimum=0, maximum=300, value=self.config["seconds"], suffix=" วินาที")
        self.seconds.setSpecialValueText("ไม่ซ่อนเอง")
        self.seconds.valueChanged.connect(lambda v: self._save(seconds=v))
        self.refresh = QPushButton("ดึงราคาใหม่")
        self.refresh.clicked.connect(lambda: self.load_prices(force=True))

        form = QFormLayout()
        form.addRow("ลีก", self.league)
        form.addRow("หน่วยราคา", self.unit)
        form.addRow("ปุ่มเช็กราคา", self.hotkey)
        form.addRow("ซ่อนราคาเองใน", self.seconds)
        self.hint = QLabel(wordWrap=True)
        self.results = QTableWidget(0, 4)
        self.results.setHorizontalHeaderLabels(["ไอเทม", "Divine", "Chaos", "Exalted"])
        self.results.verticalHeader().hide()
        self.results.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self.results.setColumnWidth(column, 80)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("ราคาจาก poe.ninja ต่อ 1 ชิ้น"), 1)
        bottom.addWidget(self.refresh)
        layout = QVBoxLayout()
        layout.addWidget(self.status)
        layout.addLayout(form)
        layout.addWidget(self.hint)
        layout.addWidget(self.results, 1)
        layout.addLayout(bottom)
        body = QWidget()
        body.setLayout(layout)
        self.setCentralWidget(body)
        self._update_hint()

    def _update_hint(self) -> None:
        key = self.config["hotkey"].upper()
        self.hint.setText(f"เปิดหน้าของใน Ritual เลื่อนเมาส์ออกจากไอเทม แล้วกด {key}\n"
                          f"รีโรลแล้วกด {key} ซ้ำได้เลย  ·  SHIFT+{key} = ซ่อนราคา  ·  "
                          "เครื่องหมาย + = รูปนี้เป็นได้หลายอย่าง ราคาอย่างน้อยเท่านี้")

    def _save(self, **changes) -> None:
        self.config.update(changes)
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "config.json").write_text(json.dumps(self.config, ensure_ascii=False, indent=2),
                                               encoding="utf-8")

    def _unit_changed(self) -> None:
        self._save(unit=self.unit.currentData())
        self.overlay.set_unit(self.config["unit"])

    def _hotkey_changed(self) -> None:
        spec = self.hotkey.text().strip().lower().replace(" ", "")
        if spec == self.config["hotkey"]:
            return
        try:
            parse_hotkey(spec)
        except ValueError as exc:
            self.status.setText(str(exc))
            self.hotkey.setText(self.config["hotkey"])
            return
        self._save(hotkey=spec)
        self._update_hint()
        self.status.setText(f"เปลี่ยนปุ่มเป็น {spec.upper()} แล้ว")
        self.bind_hotkey()

    def bind_hotkey(self) -> None:
        if self.hotkeys:
            self.hotkeys.stop()
        spec = self.config["hotkey"]
        try:
            bindings = {spec: self.hotkey_scan.emit}
            if "shift" not in spec.split("+"):
                bindings[f"shift+{spec}"] = self.hotkey_hide.emit
            self.hotkeys = Hotkeys(bindings)
        except ValueError:   # hand-edited config
            self._save(hotkey=DEFAULTS["hotkey"])
            self.hotkey.setText(DEFAULTS["hotkey"])
            return self.bind_hotkey()
        if spec in self.hotkeys.failed:
            self.hint.setText(f"ใช้ปุ่ม {spec.upper()} ไม่ได้ เพราะมีโปรแกรมอื่นใช้อยู่ ให้เปลี่ยนปุ่มด้านบน")

    # ------------------------------------------------------------------ prices
    def _fetch_leagues(self) -> None:
        try:
            self.leagues_ready.emit(fetch_leagues())
        except Exception as exc:
            log.warning("leagues: %r", exc)
            self.leagues_ready.emit([])

    def _set_leagues(self, names: list[str]) -> None:
        saved = self.config["league"]
        if not names:
            if not saved:
                self.status.setText("ดึงรายชื่อลีกไม่ได้ เช็กอินเทอร์เน็ต แล้วกด \"ดึงราคาใหม่\"")
                return
            names = [saved]
        self.league.clear()
        self.league.addItems(names)
        if saved not in names:   # first run, or the saved league has ended
            self._save(league=names[0])
        self.league.setCurrentText(self.config["league"])
        self.load_prices()

    def _league_changed(self) -> None:
        self._save(league=self.league.currentText())
        self.overlay.hide()
        self.load_prices()

    def load_prices(self, force: bool = False) -> None:
        league = self.config["league"]
        if self.loading:
            return   # _set_prices starts again if the league changed meanwhile
        if not self.league.count():
            self.status.setText("กำลังดึงรายชื่อลีก…")
            threading.Thread(target=self._fetch_leagues, daemon=True).start()
            return
        self.loading = True
        self.refresh.setEnabled(False)
        self.status.setText(f"กำลังดึงราคา {league}…")
        threading.Thread(target=self._load, args=(league, force), daemon=True).start()

    def _load(self, league: str, force: bool) -> None:
        try:
            table = self.price_store.load(league, force)
            library = self.icon_store.load(
                (p.icon for p in table.prices),
                lambda n, total: self.progress.emit(f"โหลดรูปไอเทม {n}/{total} (ครั้งแรกครั้งเดียว)"))
            self.prices_ready.emit(table, library, GreyLibrary(library), self.icon_store.failed)
        except Exception as exc:
            log.exception("prices")
            self.prices_failed.emit(league, str(exc))

    def _finish_loading(self, league: str) -> bool:
        self.loading = False
        self.refresh.setEnabled(True)
        if league != self.config["league"]:
            self.load_prices()
            return False
        return True

    def _set_prices(self, table, library, grey, icons_failed: int) -> None:
        if not self._finish_loading(table.league):
            return
        self.table_data, self.library, self.grey = table, library, grey
        self.index = table.by_icon()
        text = (f"พร้อม! {table.league} · {len(table.prices)} รายการ · "
                f"ราคาเมื่อ {time.strftime('%H:%M', time.localtime(table.fetched_at))}")
        if table.failed:
            text += f" · ดึงไม่ได้ {len(table.failed)} หมวด: {', '.join(table.failed)}"
        if icons_failed:
            text += f" · โหลดรูปไม่ได้ {icons_failed} รูป"
        self.status.setText(text)

    def _price_error(self, league: str, message: str) -> None:
        if self._finish_loading(league):
            old = self.table_data and self.table_data.league == league
            self.status.setText(f"{message}" + (" ใช้ราคารอบก่อนไปก่อน" if old else ""))

    # -------------------------------------------------------------------- scan
    def start_scan(self) -> None:
        area = foreground_area()
        if self.scanning or area is None:
            return
        if self.table_data is None or self.table_data.league != self.config["league"]:
            self.overlay.show_items(area, [], "auto", "ราคายังโหลดไม่เสร็จ รอสักครู่", 3)
            return
        self.scanning = True
        self.overlay.hide()
        QTimer.singleShot(60, lambda: self._capture(area))   # let the old prices leave the screen

    def _capture(self, area) -> None:
        try:
            image = grab(*area)
        except OSError:
            log.exception("capture")
            self.scan_done.emit(area, -1, [], 0.0)
            return
        self.overlay.show_items(area, [], "auto", "กำลังอ่านราคา…", 0)
        threading.Thread(target=self._scan, args=(area, image, self.library, self.index, self.grey), daemon=True).start()

    def _scan(self, area, image, library, index, grey) -> None:
        started = time.perf_counter()
        try:
            grids, items = scan(image, library, index, grey)
        except Exception:
            log.exception("scan")
            grids, items = -1, []
        self.scan_done.emit(area, grids, items, time.perf_counter() - started)

    def _show_result(self, area, grids: int, items: list, seconds: float) -> None:
        self.scanning = False
        log.info("scan: %d grids, %d items, %.2fs", grids, len(items), seconds)
        if grids < 0:
            message = "อ่านหน้าจอไม่ได้ ให้ตั้งเกมเป็น Windowed Fullscreen"
        elif not grids:
            message = "ไม่เจอช่องไอเทม เปิดหน้าของใน Ritual ก่อน"
        elif not items:
            message = "เจอช่องไอเทม แต่ไม่มีชิ้นที่รู้ราคา"
        else:
            message = ""
        self.overlay.show_items(area, items, self.config["unit"], message,
                                self.config["seconds"] if items else 4)
        self._fill(items)

    def _fill(self, items: list) -> None:
        rows = sorted(items, key=lambda i: i.cheapest.divine or 0, reverse=True)
        self.results.setRowCount(len(rows))
        for r, item in enumerate(rows):
            best = item.cheapest
            names = list(dict.fromkeys(p.name for p in item.options))
            name = best.name if len(names) == 1 else f"{best.name}  (หรืออีก {len(names) - 1} อย่าง)"
            for c, text in enumerate((name, *(best.format(u) for u in ("divine", "chaos", "exalted")))):
                cell = QTableWidgetItem(text)
                cell.setForeground(colour(best.divine))
                cell.setToolTip("\n".join(names))
                if c:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.results.setItem(r, c, cell)

    def closeEvent(self, event) -> None:
        if self.hotkeys:
            self.hotkeys.stop()
        self.overlay.close()
        super().closeEvent(event)
        QApplication.quit()


def run() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=DATA / "log.txt", filemode="w", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    app = QApplication([])
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    return app.exec()
