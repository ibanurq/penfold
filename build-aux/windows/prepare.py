#!/usr/bin/env python3
"""Make what Penfold's installer for Windows needs besides what Meson installs and what MSYS2 has.

In a folder: the icons, as Windows wants them; the picture of the installer; Penfold's version, for Penfold.exe and for
the installer; and the languages of Tesseract, those of the Flatpak. build-installer.sh runs it:

    python build-aux/windows/prepare.py FOLDER
"""

import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

import cairo
import gi
from PIL import Image, ImageFilter

PROJECT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT))

from penfold import config  # noqa: E402 (once Python knows where it is)

MANIFEST = PROJECT / "build-aux" / "flatpak" / f"{config.APP_ID}.json"
# The part of the Flatpak's manifest that brings the languages of Tesseract.
MODELS_MODULE = "tesseract-models"
# The drawing of each icon: Penfold's, and that of the PDF documents it opens.
ICONS = {
    "penfold.ico": PROJECT / "data" / "icons" / "hicolor" / "scalable" / "apps" / f"{config.APP_ID}.svg",
    "document.ico": PROJECT / "build-aux" / "windows" / "pdf-document.svg",
}
# The sizes Windows shows them at, in pixels, on screens of any scale.
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
# The picture at the left of the first and the last windows of the installer: Penfold's icon in the middle, on the gray
# of the strip with the buttons. In pixels, on a screen at 100 %.
PICTURE = "picture.bmp"
PICTURE_SIZE = (164, 314)
PICTURE_ICON_SIZE = 120
PICTURE_BACKGROUND = "#f0f0f0"
# It is made bigger, for the screens with a larger scale.
PICTURE_SCALE = 2
# The version of Penfold.exe, as PyInstaller reads it. Windows shows FileDescription as the name of the program (in
# "Open with", in the Task Manager). 0x0409 is English; 1200, Unicode.
VERSION_RESOURCE = """\
VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1),
  kids=[
    StringFileInfo([
      StringTable("040904B0", [
        StringStruct("CompanyName", "ibanurq"),
        StringStruct("FileDescription", "Penfold"),
        StringStruct("FileVersion", "{version}"),
        StringStruct("LegalCopyright", "© 2026 ibanurq"),
        StringStruct("OriginalFilename", "Penfold.exe"),
        StringStruct("ProductName", "Penfold"),
        StringStruct("ProductVersion", "{version}"),
      ])
    ]),
    VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
  ]
)
"""
# The version, for the installer (installer.nsi includes it).
INSTALLER_VALUES = '!define VERSION "{version}"\n!define VERSION_NUMBERS "{dotted}"\n'


def version_numbers(version: str) -> tuple[int, int, int, int]:
    """A version as Windows wants it, four numbers: "1.9-alpha.1" is (1, 9, 0, 0), as "1.9"."""
    found = re.match(r"\d+(?:\.\d+)*", version)
    if found is None:
        raise ValueError(version)
    major, minor, micro, build = ([*map(int, found.group().split(".")), 0, 0, 0])[:4]
    return major, minor, micro, build


def write_version(folder: Path, version: str) -> None:
    """Write Penfold's version for PyInstaller (version.txt) and for the installer (values.nsh)."""
    numbers = version_numbers(version)
    resource = VERSION_RESOURCE.format(numbers=numbers, version=version)
    (folder / "version.txt").write_text(resource, encoding="utf-8")
    values = INSTALLER_VALUES.format(version=version, dotted=".".join(map(str, numbers)))
    (folder / "values.nsh").write_text(values, encoding="utf-8")


def drawn(svg: Path, size: int) -> Image.Image:
    """A drawing as a square picture of a size, in pixels."""
    # Only here: the tests, which draw nothing, do without it.
    gi.require_version("Rsvg", "2.0")
    from gi.repository import Rsvg  # noqa: PLC0415

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    place = Rsvg.Rectangle()
    place.x, place.y, place.width, place.height = 0, 0, size, size
    Rsvg.Handle.new_from_file(str(svg)).render_document(cairo.Context(surface), place)
    surface.flush()
    # cairo has the colors multiplied by how opaque they are, and blue first.
    picture = Image.frombuffer("RGBa", (size, size), bytes(surface.get_data()), "raw", "BGRa", surface.get_stride(), 1)
    return picture.convert("RGBA")


def write_icon(svg: Path, icon: Path) -> None:
    """Write a drawing as an icon of Windows, drawn anew at each size (one made smaller is blurred)."""
    *smaller, largest = [drawn(svg, size) for size in ICON_SIZES]
    sizes = [(size, size) for size in ICON_SIZES]
    # Not compressed, as Pillow would have it: not everything that shows icons in Windows reads the small ones so.
    largest.save(icon, sizes=sizes, append_images=smaller, bitmap_format="bmp")


def write_picture(file: Path) -> None:
    """Write the picture of the installer.

    NSIS fits it to the scale of the screen by leaving out pixels, or repeating them, which makes edges jagged. So each
    pixel is mixed with those around it: at 100 %, where half of them are left out, it is as if drawn at that size.
    """
    width, height = (PICTURE_SCALE * side for side in PICTURE_SIZE)
    icon = drawn(ICONS["penfold.ico"], PICTURE_SCALE * PICTURE_ICON_SIZE)
    picture = Image.new("RGB", (width, height), PICTURE_BACKGROUND)
    picture.paste(icon, ((width - icon.width) // 2, (height - icon.height) // 2), icon)
    picture.filter(ImageFilter.BoxBlur((PICTURE_SCALE - 1) / 2)).save(file)


def download_models(folder: Path) -> None:
    """Download the languages of Tesseract that come with Penfold, and check them, as the Flatpak's manifest says."""
    modules = json.loads(MANIFEST.read_text(encoding="utf-8"))["modules"]
    sources = next(module["sources"] for module in modules if module["name"] == MODELS_MODULE)
    folder.mkdir(exist_ok=True)
    for source in sources:
        with urllib.request.urlopen(source["url"], timeout=60) as answer:
            content = answer.read()
        if hashlib.sha256(content).hexdigest() != source["sha256"]:
            raise SystemExit(f"Not the file expected: {source['url']}")
        (folder / source["url"].rpartition("/")[2]).write_bytes(content)


def main() -> None:
    """Make everything in the folder given."""
    if len(sys.argv) != 2:  # noqa: PLR2004 (the program and the folder)
        raise SystemExit(__doc__)
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    write_version(folder, config.VERSION)
    for name, svg in ICONS.items():
        write_icon(svg, folder / name)
    write_picture(folder / PICTURE)
    download_models(folder / "tessdata")


if __name__ == "__main__":
    main()
