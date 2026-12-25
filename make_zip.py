"""Builds dist/RitualPriceCheck-<version>.zip: unpack and start, nothing to install.

    .venv\\Scripts\\python.exe make_zip.py

The zip holds the program, the signed Python files of this computer's installation and the few
Qt files the program needs. Prices, settings and the log (data/) are never included.
"""

import shutil
import sys
import zipfile
from pathlib import Path

from ritual_price import __version__

HERE = Path(__file__).resolve().parent
BASE = Path(sys.base_prefix)
SITE = HERE / ".venv" / "Lib" / "site-packages"
NAME = "RitualPriceCheck"

SKIP_LIB = {"site-packages", "test", "idlelib", "tkinter", "ensurepip", "lib2to3", "turtledemo", "venv",
            "pydoc_data", "__pycache__"}
SKIP_DLL = ("_test", "_tkinter", "tcl", "tk8", "tk9", "_ctypes_test", "sqlite", "_sqlite")
QT = ["__init__.py", "_config.py", "_git_pyside_version.py", "pyside6.abi3.dll",
      "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll",
      "plugins/platforms/qwindows.dll", "plugins/imageformats/qwebp.dll", "plugins/imageformats/qjpeg.dll"]
QT_GLOBS = ["msvcp*.dll", "vcruntime*.dll", "concrt*.dll", "plugins/styles/*.dll"]

START = """@echo off\r
cd /d "%~dp0"\r
if not exist "python\\pythonw.exe" (\r
    echo Unpack the whole zip into a folder first, then open this file again.\r
    pause\r
    exit /b 1\r
)\r
start "" "python\\pythonw.exe" -m ritual_price\r
"""

README = """Ritual Price Check - ดูราคาทั้งหน้าต่าง Ritual ใน Path of Exile 2

วิธีใช้
1. แตก zip ทั้งโฟลเดอร์ออกมาก่อน (อย่าเปิดจากในไฟล์ zip) ไม่ต้องติดตั้งอะไรเพิ่ม
2. ดับเบิลคลิก Start.bat รอจนขึ้นว่า "พร้อม!" ครั้งแรกจะโหลดราคาและรูปไอเทมก่อน
3. เช็กว่าช่อง "ลีก" ตรงกับลีกที่เล่น
4. ตั้งเกมเป็น Windowed Fullscreen
5. ในเกม เปิดหน้า Ritual เลื่อนเมาส์ออกจากไอเทม แล้วกด F7
   รีโรลแล้วกด F7 ซ้ำได้เลย ส่วน Shift+F7 คือซ่อนราคา

ป้ายราคา
d = Divine, c = Chaos, ex = Exalted
กรอบเหลือง = 1 Div ขึ้นไป, กรอบชมพู = 10 Div ขึ้นไป
+ = รูปนี้เป็นได้หลายอย่าง ราคาอย่างน้อยเท่านี้

ข้อจำกัด
- ของแรร์และเมจิกไม่มีราคา ช่องที่จำรูปไม่ได้จะเว้นว่าง
- ยูนีคเป็นราคาคร่าว ๆ ไม่ได้ดูค่าที่สุ่มได้
- ราคาเป็นของ 1 ชิ้น ไม่ได้คูณจำนวนในกอง

โปรแกรมทำอะไรบ้าง
- อ่านภาพหน้าจอเฉพาะตอนกดปุ่ม ไม่บันทึกและไม่ส่งภาพออกไปไหน
- ไม่อ่าน memory ของเกม และไม่กดปุ่มหรือเมาส์แทน
- ต่อเน็ตแค่ poe.ninja, assets.poe.ninja และ web.poecdn.com เพื่อโหลดราคาและรูป
- เป็นเครื่องมือที่ไม่ใช่ของทางการ ไม่เกี่ยวข้องกับ Grinding Gear Games หรือ poe.ninja

ลบโปรแกรม: ลบทั้งโฟลเดอร์ทิ้งได้เลย
"""


def build(root: Path) -> None:
    python = root / "python"
    python.mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        shutil.copy2(BASE / name, python)
    shutil.copytree(BASE / "Lib", python / "Lib", ignore=lambda folder, names: [
        n for n in names if n == "__pycache__" or (Path(folder) == BASE / "Lib" and n in SKIP_LIB)])
    shutil.copytree(BASE / "DLLs", python / "DLLs", ignore=lambda _, names: [
        n for n in names if n.lower().startswith(SKIP_DLL)])
    # Makes this Python ignore every other Python, setting and package on the computer.
    (python / "python312._pth").write_text("Lib\nDLLs\nLib\\site-packages\n..\n", encoding="utf-8")

    site = python / "Lib" / "site-packages"
    source = SITE / "PySide6"
    files = [source / f for f in QT if (source / f).exists() or not f.startswith("_git")]
    for pattern in QT_GLOBS:
        files += source.glob(pattern)
    for file in files:
        target = site / "PySide6" / file.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, target)
    no_cache = shutil.ignore_patterns("__pycache__", "*.pyi", "*.lib")
    shutil.copytree(SITE / "shiboken6", site / "shiboken6", ignore=no_cache)
    shutil.copytree(HERE / "licenses", root / "licenses")   # LGPL 3 for Qt, with the GPL 3 it refers to

    shutil.copytree(HERE / "ritual_price", root / "ritual_price", ignore=no_cache)
    (root / "Start.bat").write_bytes(START.encode("ascii"))
    (root / "อ่านก่อนใช้.txt").write_text(README, encoding="utf-8-sig")
    licences = (HERE / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    (root / "THIRD_PARTY_LICENSES.txt").write_text(
        licences.rstrip() + "\n\n\nPython: see python/LICENSE.txt (PSF License).\n\n"
        "Qt and PySide6 (The Qt Company) are used under the GNU LGPL v3, as unmodified DLLs that may be\n"
        "replaced. Licence: see licenses/LGPL-3.0.txt. Source code: https://doc.qt.io/qtforpython-6/licenses.html and\n"
        "https://download.qt.io/official_releases/QtForPython/\n", encoding="utf-8")


def main() -> None:
    dist = HERE / "dist"
    work = dist / NAME
    if work.exists():
        shutil.rmtree(work)
    build(work)
    target = dist / f"{NAME}-{__version__}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for file in sorted(work.rglob("*")):
            if file.is_file():
                z.write(file, file.relative_to(dist))
    unpacked = sum(f.stat().st_size for f in work.rglob("*") if f.is_file())
    shutil.rmtree(work)
    print(f"{target}  {target.stat().st_size / 1e6:.1f} MB, unpacked {unpacked / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
