"""The About Penfold dialog."""

from gettext import gettext as _

from gi.repository import Adw, Gtk

from penfold import config, session_log
from penfold.ui import debug_info

WEBSITE = "https://github.com/ibanurq/penfold"
ISSUE_URL = f"{WEBSITE}/issues"
DONATION_URL = "https://ko-fi.com/ibanurq"
COPYRIGHT = "© 2026 ibanurq"


def library_licenses() -> tuple[tuple[str, Gtk.License, str | None], ...]:
    """The libraries Penfold uses, those the Flatpak brings along with them, and the models of Tesseract it includes.

    Also the fonts it draws text boxes with, and iso-codes, which names the languages. THIRD-PARTY-NOTICES.md writes
    the same names in bold (a test checks it). Each with its license, and the name of those GTK has no name for. GTK's
    "or later" licenses also stand for "or later" ones of an earlier version (Pango is LGPL-2.0 or later), and the
    first of two to choose from (cairo: LGPL-2.1 or MPL-1.1).
    """
    return (
        ("GTK", Gtk.License.LGPL_2_1, None),
        ("libadwaita", Gtk.License.LGPL_2_1, None),
        ("PyGObject", Gtk.License.LGPL_2_1, None),
        ("Pango", Gtk.License.LGPL_2_1, None),
        ("cairo · pycairo", Gtk.License.LGPL_2_1, None),
        ("GnuTLS", Gtk.License.LGPL_2_1, None),
        ("NSS", Gtk.License.MPL_2_0, None),
        ("iso-codes", Gtk.License.LGPL_2_1, None),
        ("Poppler", Gtk.License.GPL_2_0, None),
        ("poppler-data", Gtk.License.CUSTOM, _("Adobe’s BSD-style license and GPL-2.0 or later.")),
        ("pikepdf", Gtk.License.MPL_2_0, None),
        ("qpdf", Gtk.License.APACHE_2_0, None),
        ("pybind11", Gtk.License.BSD_3, None),
        ("lxml", Gtk.License.BSD_3, None),
        ("Pillow", Gtk.License.CUSTOM, _("MIT-CMU license (Historical Permission Notice and Disclaimer).")),
        ("Deprecated", Gtk.License.MIT_X11, None),
        ("wrapt", Gtk.License.BSD, None),
        ("Tesseract", Gtk.License.APACHE_2_0, None),
        ("Leptonica", Gtk.License.BSD, None),
        # Those of English and Spanish, and the one that tells how a page is turned.
        (_("Tesseract’s models"), Gtk.License.APACHE_2_0, None),
        ("Liberation Sans · Liberation Mono", Gtk.License.CUSTOM, _("SIL Open Font License 1.1.")),
    )


# The icons of GNOME's design team that Penfold uses (THIRD-PARTY-NOTICES.md).
ICON_AUTHORS = ("Jakub Steiner https://gitlab.gnome.org/Teams/Design/icon-development-kit",)


def present_about_dialog(parent: Gtk.Window | None) -> None:
    """Show the About Penfold dialog over a window.

    Without comments, so that its first row is the website itself, not a Details page leading to it. With the
    debugging information, which libadwaita shows in Troubleshooting, under it.
    """
    dialog = Adw.AboutDialog(
        application_icon=config.APP_ID,
        application_name="Penfold",
        version=config.VERSION,
        developer_name="ibanurq",
        website=WEBSITE,
        issue_url=ISSUE_URL,
        copyright=COPYRIGHT,
        license_type=Gtk.License.GPL_3_0_ONLY,
        debug_info=debug_info.debug_info(parent, session_log.current()),
        debug_info_filename=debug_info.FILE_NAME,
    )
    dialog.add_acknowledgement_section(_("Icons"), ICON_AUTHORS)
    for library, license_type, license_text in library_licenses():
        dialog.add_legal_section(library, None, license_type, license_text)
    dialog.present(parent)
