"""The system's file chooser, set up for PDFs, for images, for both, for certificates or for any file."""

from collections.abc import Callable
from gettext import gettext as _
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

PDF_MIME_TYPE = "application/pdf"
# The images that are read (document/image_files.py).
IMAGE_MIME_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif", "image/bmp", "image/tiff")

# The endings of the files with a certificate and its key (PKCS #12): Windows gives them the second.
CERTIFICATE_SUFFIXES = ("p12", "pfx")


def pdf_file_dialog(title: str, initial_file: Gio.File | None = None) -> Gtk.FileDialog:
    """Return a file chooser that shows PDFs; for saving, initial_file proposes the folder and the name."""
    pdf_filter = Gtk.FileFilter(name=_("PDF Documents"))
    pdf_filter.add_mime_type(PDF_MIME_TYPE)
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(pdf_filter)
    dialog = Gtk.FileDialog(title=title, filters=filters, default_filter=pdf_filter)
    if initial_file is not None:
        dialog.set_initial_file(initial_file)
    return dialog


def pdf_or_image_file_dialog(title: str) -> Gtk.FileDialog:
    """Return a file chooser that shows PDFs and the images that pages can be made of."""
    both_filter = Gtk.FileFilter(name=_("PDFs and Images"))
    for mime_type in (PDF_MIME_TYPE, *IMAGE_MIME_TYPES):
        both_filter.add_mime_type(mime_type)
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(both_filter)
    return Gtk.FileDialog(title=title, filters=filters, default_filter=both_filter)


def file_dialog(title: str, initial_name: str | None = None) -> Gtk.FileDialog:
    """The system's file chooser, for any file; for saving, initial_name proposes the file's name."""
    dialog = Gtk.FileDialog(title=title)
    if initial_name is not None:
        dialog.set_initial_name(initial_name)
    return dialog


def image_file_dialog() -> Gtk.FileDialog:
    """Return a file chooser, "Insert Image", that shows the images that can be inserted."""
    image_filter = Gtk.FileFilter(name=_("Images"))
    for mime_type in IMAGE_MIME_TYPES:
        image_filter.add_mime_type(mime_type)
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(image_filter)
    return Gtk.FileDialog(title=_("Insert Image"), filters=filters, default_filter=image_filter)


def png_file_dialog(title: str, initial_file: Gio.File) -> Gtk.FileDialog:
    """Return a file chooser to save a PNG; initial_file proposes the folder and the name."""
    image_filter = Gtk.FileFilter(name=_("Images"))
    image_filter.add_mime_type("image/png")
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(image_filter)
    return Gtk.FileDialog(title=title, filters=filters, default_filter=image_filter, initial_file=initial_file)


def certificate_file_dialog() -> Gtk.FileDialog:
    """Return a file chooser, "Select Certificate", that shows the files with a certificate and its key."""
    certificate_filter = Gtk.FileFilter(name=_("Certificates"))
    # By their endings, in capitals too: some systems know no type for them, or give them another.
    for suffix in CERTIFICATE_SUFFIXES:
        certificate_filter.add_suffix(suffix)
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(certificate_filter)
    return Gtk.FileDialog(title=_("Select Certificate"), filters=filters, default_filter=certificate_filter)


def chosen_path(finish: Callable[[], Gio.File | None]) -> Path | None:
    """The file chosen in a file chooser, from what ends asking for it; None if it was cancelled."""
    try:
        file = finish()
    except GLib.Error:
        return None
    path = file.get_path() if file is not None else None
    return None if path is None else Path(path)
