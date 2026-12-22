# PyInstaller's recipe for the folder that Penfold's installer for Windows carries: Penfold.exe, with Python, GTK and
# everything else it needs, taken from MSYS2. build-installer.sh runs it:
#
#     pyinstaller penfold.spec -- --stage STAGE --prepared PREPARED
#
# STAGE is where Meson installed Penfold; PREPARED, what prepare.py made. Next to Penfold.exe there is another program,
# penfold-check.exe (check.py), which looks for what is missing in the folder; the installer leaves it out.
import argparse
import json
import sys
from pathlib import Path

import PyInstaller
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

parser = argparse.ArgumentParser()
parser.add_argument("--stage", type=Path, required=True)
parser.add_argument("--prepared", type=Path, required=True)
arguments = parser.parse_args()
prepared = arguments.prepared
staged_data = arguments.stage / "share"
own_code = staged_data / "penfold"

here = Path(SPECPATH)
project = here.parent.parent
msys2 = Path(sys.prefix)
msys2_data = msys2 / "share"

# The languages of the interface: those Penfold is translated to (and English). GTK's own texts in another language,
# within Penfold's in English, would be a mixture.
languages = (project / "po" / "LINGUAS").read_text(encoding="utf-8").split()

# Every module Meson installs: PyInstaller would not see those Penfold imports only while it runs.
own_modules = sorted(
    ".".join(module.relative_to(own_code).with_suffix("").parts).removesuffix(".__init__")
    for module in (own_code / "penfold").rglob("*.py")
)

# What PyInstaller does not find by itself: the files Penfold and its libraries read while they run, each with its
# folder in Penfold's.
fonts = "share/fonts/truetype"
datas = [
    (own_code / "penfold.gresource", "share/penfold"),
    (own_code / "penfold/recognition/models.json", "penfold/recognition"),
    (staged_data / "locale", "share/locale"),
    (staged_data / "icons", "share/icons"),
    (prepared / "tessdata", "share/tessdata"),
    # The fonts Penfold draws with, and that of its interface (penfold/system/windows/fonts.py), and where to look for
    # the others.
    *(
        (msys2 / fonts / folder / name, f"{fonts}/{folder}")
        for folder, names in (
            ("liberation", ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationMono-Regular.ttf")),
            ("adwaita", tuple(f"AdwaitaSans-{style}.ttf" for style in ("Regular", "Bold", "Italic", "BoldItalic"))),
        )
        for name in names
    ),
    (here / "fonts.conf", "etc/fonts"),
    (msys2 / "etc/fonts/conf.d", "etc/fonts/conf.d"),
    # The names of the languages, in those of the interface.
    (msys2_data / "iso-codes/json/iso_639-3.json", "share/iso-codes/json"),
    *(
        (msys2_data / f"locale/{language}/LC_MESSAGES/iso_639-3.mo", f"share/locale/{language}/LC_MESSAGES")
        for language in languages
    ),
    # The icon of each type of file (penfold/system/windows/file_types.py).
    (msys2_data / "mime/aliases", "share/mime"),
    (msys2_data / "mime/generic-icons", "share/mime"),
    # The encodings of the PDFs in Chinese, Japanese and Korean whose fonts are not in them.
    (msys2_data / "poppler", "share/poppler"),
    (msys2 / "lib/girepository-1.0/Poppler-0.18.typelib", "gi_typelibs"),
]
binaries = [
    (msys2 / "bin/libpoppler-glib-8.dll", "."),
    (msys2 / "bin/tesseract.exe", "."),
    # GLib starts them: the bus that takes a document to the Penfold already open, and its helpers to start programs.
    (msys2 / "bin/gdbus.exe", "."),
    (msys2 / "bin/gspawn-win64-helper.exe", "."),
    (msys2 / "bin/gspawn-win64-helper-console.exe", "."),
]

analysis = Analysis(
    [here / "start.py", here / "check.py"],
    pathex=[str(own_code)],
    datas=[(str(source), folder) for source, folder in datas] + copy_metadata("pikepdf"),
    binaries=[(str(source), folder) for source, folder in binaries],
    # Of the libraries, what their C code imports.
    hiddenimports=[*own_modules, *collect_submodules("pikepdf"), "cairo", "gi._gi_cairo", "lxml._elementpath"],
    hooksconfig={
        "gi": {
            "icons": ["Adwaita", "hicolor"],
            "languages": languages,
            "module-versions": {"Gdk": "4.0", "Gtk": "4.0"},
        }
    },
    excludes=["tkinter"],
)

# The settings of GTK and Penfold together, compiled by build-installer.sh, in place of GTK's alone. And no list of the
# icons of a theme: made in MSYS2, it does not have Penfold's. Nor the icons of MSYS2's own programs (its terminal),
# which PyInstaller finds in their folder, next to that of the packages Penfold uses.
left_out = {"gschemas.compiled", "icon-theme.cache"}
own_programs = msys2.parent / "usr"
analysis.datas = [
    entry
    for entry in analysis.datas
    if Path(entry[0]).name not in left_out and not Path(entry[1]).is_relative_to(own_programs)
]
schemas = "glib-2.0/schemas/gschemas.compiled"
analysis.datas.append((f"share/{schemas}", str(staged_data / schemas), "DATA"))


def program(name, script, **options):
    """A program that runs one of the two scripts, with the folder's files next to it."""
    other = {"start", "check"} - {script}
    return EXE(
        modules,
        [entry for entry in analysis.scripts if entry[0] not in other],
        exclude_binaries=True,
        name=name,
        manifest=str(here / "penfold.manifest"),
        contents_directory=".",
        upx=False,
        **options,
    )


modules = PYZ(analysis.pure)
penfold = program(
    "Penfold", "start", console=False, icon=str(prepared / "penfold.ico"), version=str(prepared / "version.txt")
)
check = program("penfold-check", "check", console=True)
COLLECT(penfold, check, analysis.binaries, analysis.datas, name="Penfold", upx=False)

# Where everything came from, for the licenses (licenses.py): also PyInstaller, whose program starts Penfold.
taken = [entry[1] for part in (analysis.pure, analysis.binaries, analysis.datas) for entry in part if entry[1]]
(prepared / "taken.json").write_text(json.dumps([*taken, PyInstaller.__file__]), encoding="utf-8")
