"""Header of the document."""

from gettext import gettext as _

from gi.repository import Adw, Gtk

from penfold import config
from penfold.document.access_permissions import AccessPermissions
from penfold.document.document import OpenDocument
from penfold.ui.annotation_icons import LOCK_ICON
from penfold.ui.menus import attach_main_menu

# The template uses this widget by name: importing it also registers its type with GTK.
from penfold.ui.page_entry import PenfoldPageEntry

# In front of the title while the document has unsaved changes.
UNSAVED_MARK = "• "
# The lock in front of the title of a PDF with permissions that deny something: (icon, style class).
RESPECTED_LOCK = (LOCK_ICON, "error")
IGNORED_LOCK = ("changes-allow-symbolic", "dim-label")


@Gtk.Template(resource_path=f"{config.RESOURCE_BASE_PATH}/ui/document_header.ui")
class PenfoldDocumentHeader(Adw.Bin):
    """Panel, pencil, undo and redo on the left; the title in the centre; page box and menus on the right."""

    __gtype_name__ = "PenfoldDocumentHeader"

    title_widget: Adw.WindowTitle = Gtk.Template.Child()
    protected_icon: Gtk.Image = Gtk.Template.Child()
    page_entry: PenfoldPageEntry = Gtk.Template.Child()
    main_menu_button: Gtk.MenuButton = Gtk.Template.Child()

    def __init__(self) -> None:
        """Create the header with the shared main menu."""
        super().__init__()
        attach_main_menu(self.main_menu_button)

    def show_document(self, document: OpenDocument) -> None:
        """Show the title of the PDF and, under it, the file name; without a title, only the file name.

        With unsaved changes, the title starts with "• ". A PDF with permissions that deny something has a lock in
        front, whose tooltip says what they do not allow: red and closed while they are respected, gray and open while
        they are ignored.
        """
        ignored = document.ignores_permissions
        self.protected_icon.set_visible(document.denies_anything or ignored)
        icon_name, style = IGNORED_LOCK if ignored else RESPECTED_LOCK
        self.protected_icon.set_from_icon_name(icon_name)
        self.protected_icon.set_css_classes([style])
        self.protected_icon.set_tooltip_text(describe_denied_permissions(document.access_permissions, ignored=ignored))
        mark = UNSAVED_MARK if document.is_modified else ""
        if document.title:
            self.title_widget.set_title(mark + document.title)
            self.title_widget.set_subtitle(document.file_name)
        else:
            self.title_widget.set_title(mark + document.file_name)
            self.title_widget.set_subtitle("")


def describe_denied_permissions(permissions: AccessPermissions, *, ignored: bool) -> str:
    """Say what the user access permissions of a PDF do not allow, one line each (the tooltip of the lock)."""
    lines = [f"• {sentence}" for sentence in denied_sentences(permissions.denied)]
    heading = _("This document has the following access permissions:")
    ending = _("They have been ignored as set in Preferences.") if ignored else _("They can be ignored in Preferences.")
    # An empty line on each side of the list.
    return "\n".join([heading, "", *lines, "", ending])


def denied_sentences(denied: list[str]) -> list[str]:
    """One sentence for each user access permission denied (AccessPermissions.denied), in the same order."""
    sentences = {
        "print": _("It cannot be printed"),
        "fill_forms": _("Its forms cannot be filled in"),
        "annotate": _("It cannot be annotated"),
        "assemble": _("Its pages and bookmarks cannot be changed"),
        "copy": _("Its text cannot be copied"),
        "modify": _("Its form cannot be flattened"),
    }
    return [sentences[name] for name in denied]
