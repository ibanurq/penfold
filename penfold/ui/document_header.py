"""Header of the document."""

from gettext import gettext as _

from gi.repository import Adw, Gtk

from penfold import config
from penfold.document.access_permissions import AccessPermissions
from penfold.document.document import OpenDocument
from penfold.ui.annotation_icons import LOCK_ICON
from penfold.ui.dialogs.protection_pages import permission_titles
from penfold.ui.menus import attach_main_menu

# The template uses this widget by name: importing it also registers its type with GTK.
from penfold.ui.page_entry import PenfoldPageEntry
from penfold.ui.signed_document import shown_file_name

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
    signature_icon: Gtk.Image = Gtk.Template.Child()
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
            self.title_widget.set_subtitle(shown_file_name(document))
        else:
            self.title_widget.set_title(mark + shown_file_name(document))
            self.title_widget.set_subtitle("")

    def show_signed(self, notice: str) -> None:
        """Show an icon in front of the title of a signed PDF, whose tooltip is a notice; without one, hide it."""
        self.signature_icon.set_visible(bool(notice))
        self.signature_icon.set_tooltip_text(notice or None)


def describe_denied_permissions(permissions: AccessPermissions, *, ignored: bool) -> str:
    """Say what the user access permissions of a PDF do not allow, one name a line (the tooltip of the lock)."""
    lines = [f"• {name}" for name in denied_names(permissions.denied)]
    heading = _("This document does not allow:")
    ending = _("They have been ignored as set in Preferences.") if ignored else _("They can be ignored in Preferences.")
    # An empty line on each side of the list.
    return "\n".join([heading, "", *lines, "", ending])


def denied_names(denied: list[str]) -> list[str]:
    """The names of the user access permissions denied (AccessPermissions.denied), as the Protection window has them.

    In the order of its switches. Printing in high quality is never among them: Penfold does not respect it.
    """
    return [title for name, title in permission_titles().items() if name in denied]
