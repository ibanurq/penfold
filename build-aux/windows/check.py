"""Check that the folder Penfold's installer for Windows carries has all Penfold needs.

penfold-check.exe runs it: made with Penfold.exe, from the same files (penfold.spec), with a console to say what it
finds. The installer leaves it out. What Penfold only reads when someone uses it (the languages of Tesseract, the
encodings of old PDFs…) would otherwise be missed only then. Run it with nothing of MSYS2 at hand (without its folders
in PATH), and from a folder with letters such as ñ, as the user's own may have.
"""

import importlib
import os
import pkgutil
import ssl
import sys
import tempfile
import traceback
from collections.abc import Callable
from gettext import gettext
from pathlib import Path

import start

SHARED_DATA = start.set_up()
FOLDER = SHARED_DATA.parent
# The interface in Spanish, whatever the language of Windows: that its translations are there is checked too.
os.environ["LANGUAGE"] = "es"

import cairo  # noqa: E402 (once the process is prepared for Penfold's libraries, from here on)
import pikepdf  # noqa: E402

import penfold  # noqa: E402
from penfold import config, main  # noqa: E402
from penfold.system.localization import set_up_translations  # noqa: E402

main.require_library_versions()
set_up_translations(str(SHARED_DATA / "locale"))
main.load_resources(str(SHARED_DATA / "penfold"))

from gi.repository import Gdk, Gio, GLib, Gtk, Pango, PangoCairo, Poppler  # noqa: E402

from penfold.recognition import tesseract  # noqa: E402
from penfold.system import fonts, localization, programs  # noqa: E402

SENTENCE = "Penfold reads scanned pages"
# A page with the two characters of "Japan", in Shift-JIS, with a font that is not in the PDF: Poppler needs
# poppler-data to know them.
JAPAN = "\u65e5\u672c"
JAPAN_CODES = b"BT /F1 24 Tf 20 40 Td <93FA967B> Tj ET"
PAGE_SIZE = (200, 100)
# What a scan of 150 pixels per inch has, and the size of its letters, in pixels.
RESOLUTION = 150
SCAN_SIZE = (1200, 400)
LETTER_SIZE = 50


def check_modules() -> None:
    """Every module of Penfold can be loaded, with the libraries it uses."""
    names = [module.name for module in pkgutil.walk_packages(penfold.__path__, "penfold.")]
    assert "penfold.ui.window" in names, names
    for name in names:
        importlib.import_module(name)


def check_translations() -> None:
    """Penfold's texts, GTK's, libadwaita's and the names of the languages are in Spanish."""
    assert gettext("Read, annotate and organize your PDFs") == "Lee, anota y organiza tus PDF"
    assert GLib.dgettext("gtk40", "_Cancel") == "_Cancelar"
    names = localization.language_translations() / "es" / "LC_MESSAGES" / "iso_639-3.mo"
    assert names.is_file(), names
    assert localization.language_list().is_relative_to(SHARED_DATA), localization.language_list()


def check_settings_and_icons() -> None:
    """GTK has Penfold's settings and its own, and the icons of both."""
    settings = Gio.SettingsSchemaSource.get_default()
    for name in (config.APP_ID, "org.gtk.gtk4.Settings.FileChooser"):
        assert settings is not None, name
        assert settings.lookup(name, True) is not None, name
    assert Gtk.init_check()
    display = Gdk.Display.get_default()
    assert display is not None
    icons = Gtk.IconTheme.get_for_display(display)
    for name in (config.APP_ID, "document-open-symbolic", "x-office-document-symbolic", "user-trash-symbolic"):
        assert icons.has_icon(name), name


def check_fonts() -> None:
    """Penfold's text is laid out with the fonts that come with it, and with Windows' for what they lack."""
    font_map = fonts.font_map()
    context = font_map.create_context()
    for family in ("Liberation Sans", "Liberation Mono"):
        font = font_map.load_font(context, Pango.FontDescription.from_string(f"{family} 12"))
        assert font is not None, family
        assert font.describe().get_family() == family, font.describe().to_string()
    assert "Arial" in {family.get_name() for family in font_map.list_families()}


def check_interface_font() -> None:
    """The interface is in GNOME's font, which comes with Penfold, also in bold and in italics."""
    font_map = PangoCairo.FontMap.get_default()
    before = {family.get_name() for family in font_map.list_families()}
    # Not used unless its bold letters are laid out as such: the interface would be in Windows' font.
    fonts.use_interface_font()
    # The names Windows gives it, which may not be its own ("Adwaita Sans Text"): if it fails, they say why.
    new = {family.get_name() for family in font_map.list_families()} - before
    print(f"  Families that come with it: {', '.join(sorted(new)) or 'none'}")
    settings = Gtk.Settings.get_default()
    assert settings is not None
    print(f"  {settings.get_property('gtk-font-name')}")
    for style in ("", "Bold ", "Italic ", "Bold Italic "):
        asked = Pango.FontDescription.from_string(settings.get_property("gtk-font-name"))
        asked.merge(Pango.FontDescription.from_string(style), True)
        font = font_map.load_font(font_map.create_context(), asked)
        assert font is not None, style
        found = font.describe()
        assert (found.get_family() or "").startswith("Adwaita Sans"), found.to_string()
        assert (found.get_weight(), found.get_style()) == (asked.get_weight(), asked.get_style()), found.to_string()


def check_pdfs() -> None:
    """An old encrypted PDF is read and written, and one in Japanese without its font is understood."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "old.pdf"
        with pikepdf.new() as pdf:
            pdf.add_blank_page(page_size=PAGE_SIZE)
            pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="user", R=3, aes=False, metadata=False))
        with pikepdf.open(path, password="user") as pdf:
            page = pdf.pages[0]
            page.Contents = pdf.make_stream(JAPAN_CODES)
            page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=japanese_font()))
            text = Path(folder) / "text.pdf"
            pdf.save(text, encryption=False)
        document = Poppler.Document.new_from_file(GLib.filename_to_uri(str(text), None), None)
        assert document.get_page(0).get_text().strip() == JAPAN, document.get_page(0).get_text()
        # Windows does not let a file still open be deleted.
        del document


def japanese_font() -> pikepdf.Object:
    """A font for Japanese in Shift-JIS, named and not included."""
    system = pikepdf.Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Japan1"), Supplement=2)
    descendant = pikepdf.Dictionary(
        Type=pikepdf.Name.Font,
        Subtype=pikepdf.Name.CIDFontType0,
        BaseFont=pikepdf.Name("/Ryumin-Light"),
        CIDSystemInfo=system,
    )
    return pikepdf.Dictionary(
        Type=pikepdf.Name.Font,
        Subtype=pikepdf.Name.Type0,
        BaseFont=pikepdf.Name("/Ryumin-Light"),
        Encoding=pikepdf.Name("/90ms-RKSJ-H"),
        DescendantFonts=[descendant],
    )


def check_recognition() -> None:
    """Tesseract, the one that comes with Penfold, reads a page, with its own languages."""
    program = tesseract.find_program()
    assert Path(program).parent == FOLDER, program
    assert programs.tessdata_folder() == SHARED_DATA / "tessdata"
    assert tesseract.installed_languages(program) == {"eng", "spa"}
    with tempfile.TemporaryDirectory(prefix="penfold-") as folder:
        image = Path(folder) / "page.png"
        draw_scan(image)
        orientation = tesseract.OrientationCheck(program, image, RESOLUTION).run()
        assert orientation is not None
        assert orientation.turn == 0
        read = tesseract.Reading(program, image, "eng", RESOLUTION).run()
        assert read is not None
        document = Poppler.Document.new_from_file(GLib.filename_to_uri(str(read), None), None)
        assert SENTENCE in document.get_page(0).get_text(), document.get_page(0).get_text()
        del document


def draw_scan(image: Path) -> None:
    """Draw a page with a sentence some times, as a scan of it, in a picture."""
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, *SCAN_SIZE)
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    context.set_source_rgb(0, 0, 0)
    layout = Pango.Layout.new(fonts.font_map().create_context())
    description = Pango.FontDescription.from_string("Liberation Sans")
    description.set_absolute_size(LETTER_SIZE * Pango.SCALE)
    layout.set_font_description(description)
    layout.set_text("\n".join([SENTENCE] * 5), -1)
    context.move_to(LETTER_SIZE, LETTER_SIZE)
    PangoCairo.show_layout(context, layout)
    surface.write_to_png(str(image))


def check_connection() -> None:
    """Who the servers Penfold downloads languages from are can be checked: Windows says whom to trust."""
    assert ssl.create_default_context().cert_store_stats()["x509_ca"] > 0


CHECKS: tuple[Callable[[], None], ...] = (
    # First, as it starts GTK, which then knows where its translations are.
    check_settings_and_icons,
    check_translations,
    check_fonts,
    check_interface_font,
    check_modules,
    check_pdfs,
    check_recognition,
    check_connection,
)


def run() -> int:
    """Run every check, also after one that fails; return how many did."""
    print(f"In {FOLDER}")
    for name, value in sorted(os.environ.items()):
        # What Penfold must not hand on to other programs (penfold/system/windows/installation.py).
        if str(FOLDER).lower() in value.lower():
            print(f"  {name}={value}")
    failed = 0
    for check in CHECKS:
        try:
            check()
        except Exception:  # noqa: BLE001 (whatever is missing, the other checks say more)
            failed += 1
            print(f"FAILED: {check.__doc__}")
            traceback.print_exc(file=sys.stdout)
        else:
            print(f"passed: {check.__doc__}")
    return failed


if __name__ == "__main__":
    sys.exit(run())
