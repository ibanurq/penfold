"""The icon and the name of each annotation type, the same in the annotation bar and in the Annotations view.

They come from Adwaita or, when it has none, from GNOME's icon collection or drawn for Penfold (data/icons, prefixed
"penfold-"). Stamps also have the name of the stamp each is, as the Annotations view shows it, and Penfold's are
chosen in a menu of their names. Highlighters (rectangles and freehand drawings of other programs made with a
highlighter pen) show as highlights, and polygons with a cloudy line as clouds.
"""

from dataclasses import replace
from gettext import gettext as _

from gi.repository import Gio, GLib, Gtk

from penfold.document.annotations import Annotation, Kind
from penfold.document.attachments import Attachment
from penfold.document.stamps import STAMP_GROUPS

SELECT_TEXT_ICON = "font-select-symbolic"
# A closed lock, for what is locked and for a PDF whose permissions deny something; an open one, while they are ignored.
LOCK_ICON = "changes-prevent-symbolic"
OPEN_LOCK_ICON = "penfold-padlock-open-symbolic"
KIND_ICONS = {
    Kind.HIGHLIGHT: "penfold-type-highlight-symbolic",
    Kind.UNDERLINE: "format-text-underline-symbolic",
    Kind.SQUIGGLY: "penfold-type-squiggly-symbolic",
    Kind.STRIKE_OUT: "format-text-strikethrough-symbolic",
    Kind.COMMENT: "penfold-type-comment-symbolic",
    Kind.TEXT_BOX: "penfold-type-text-box-symbolic",
    Kind.CALLOUT: "penfold-type-callout-symbolic",
    Kind.RECTANGLE: "penfold-type-rectangle-symbolic",
    Kind.CIRCLE: "penfold-type-circle-symbolic",
    Kind.POLYGON: "penfold-type-polygon-symbolic",
    Kind.CLOUD: "penfold-type-cloud-symbolic",
    Kind.ARROW: "penfold-type-arrow-symbolic",
    Kind.POLYLINE: "penfold-type-polyline-symbolic",
    Kind.FREEHAND: "penfold-type-freehand-symbolic",
    Kind.IMAGE: "image-x-generic-symbolic",
    Kind.STAMP: "penfold-type-stamp-symbolic",
    Kind.FILE_ATTACHMENT: "mail-attachment-symbolic",
    Kind.VIDEO: "camera-video-symbolic",
    Kind.SOUND: "audio-x-generic-symbolic",
    Kind.OBJECT_3D: "penfold-type-3d-object-symbolic",
    Kind.FLASH: "applications-multimedia-symbolic",
    Kind.OTHER: "penfold-type-other-symbolic",
}


def lock_image() -> Gtk.Image:
    """The closed lock of a locked annotation, which says why what it keeps from being done is grayed out."""
    image = Gtk.Image(icon_name=LOCK_ICON)
    image.update_property([Gtk.AccessibleProperty.LABEL], [_("Locked")])
    return image


def kind_names() -> dict[Kind, str]:
    """The name of each annotation type, for tooltips and screen readers (translated when called)."""
    return {
        Kind.HIGHLIGHT: _("Highlight"),
        Kind.UNDERLINE: _("Underline"),
        Kind.SQUIGGLY: _("Squiggly Underline"),
        Kind.STRIKE_OUT: _("Strike Through"),
        Kind.COMMENT: _("Comment"),
        Kind.TEXT_BOX: _("Text Box"),
        Kind.CALLOUT: _("Callout"),
        Kind.RECTANGLE: _("Rectangle"),
        Kind.CIRCLE: _("Circle"),
        Kind.POLYGON: _("Polygon"),
        Kind.CLOUD: _("Cloud"),
        Kind.ARROW: _("Arrow"),
        Kind.POLYLINE: _("Polyline"),
        Kind.FREEHAND: _("Freehand"),
        Kind.IMAGE: _("Image"),
        Kind.STAMP: _("Stamp"),
        Kind.FILE_ATTACHMENT: _("File Attachment"),
        Kind.VIDEO: _("Video"),
        Kind.SOUND: _("Sound"),
        Kind.OBJECT_3D: _("3D Object"),
        Kind.FLASH: _("Flash Animation"),
        Kind.OTHER: _("Other Annotation"),
    }


def shown_file(annotation: Annotation) -> Attachment | None:
    """The file of an annotation, named: one Penfold makes has no name of its own, and takes its type's (Sound.wav)."""
    file = annotation.file
    if file is None or file.made is None:
        return file
    return replace(file, name=kind_names()[annotation.kind] + file.made)


def only_downloaded(annotation: Annotation) -> bool:
    """Whether the file of an annotation is only downloaded, never opened: a 3D object in PRC (.prc).

    The system takes .prc files for e-books and gives them to an e-book reader, which fails. A U3D file is opened as
    any other: with no application for it, the system says so and offers to look for one.
    """
    file = shown_file(annotation)
    return annotation.kind is Kind.OBJECT_3D and file is not None and file.name.lower().endswith(".prc")


def shown_file_name(annotation: Annotation) -> str:
    """What the interface calls the file of an annotation: its name; one Penfold makes, by its type alone ("Sound")."""
    file = annotation.file
    if file is None:
        return ""
    return file.name if file.made is None else kind_names()[annotation.kind]


def comment_subject() -> str:
    """The title written in the comments and replies made (/Subj), which other programs show over them: "Comment".

    In the language of the interface, as the name of the type.
    """
    return kind_names()[Kind.COMMENT]


def shown_kind(annotation: Annotation) -> Kind:
    """The type an annotation shows as (icon and name): a highlighter's, a highlight; a cloudy polygon's, a cloud."""
    if annotation.highlighter:
        return Kind.HIGHLIGHT
    return Kind.CLOUD if annotation.kind is Kind.POLYGON and annotation.style.cloudy else annotation.kind


def stamp_name(stamp: str) -> str:
    """The name of a stamp (its /Name) to show: translated for those of the standard and Penfold's, else as it is."""
    names = {
        # Translators: the names of stamps, which say what state a document is in, as the annotation list shows them.
        "Approved": _("Approved"),
        "AsIs": _("As Is"),
        "Confidential": _("Confidential"),
        "Departmental": _("Departmental"),
        "Draft": _("Draft"),
        "Experimental": _("Experimental"),
        "Expired": _("Expired"),
        "Final": _("Final"),
        "ForComment": _("For Comment"),
        "ForPublicRelease": _("For Public Release"),
        "NotApproved": _("Not Approved"),
        "NotForPublicRelease": _("Not For Public Release"),
        "Paid": _("Paid"),
        "Received": _("Received"),
        "Sold": _("Sold"),
        "TopSecret": _("Top Secret"),
    }
    return names.get(stamp, stamp)


def stamp_menu(action_name: str, separators: tuple[str, ...] = ()) -> Gio.Menu:
    """A menu of Penfold's stamps, by their names, a section for each group of colour; each item is a text action.

    The action is given the stamp's name; with a state, the item of the stamp it names is marked. Inside a menu with
    widgets of its own, which GTK measures too short with several sections, the groups are one section instead,
    parted by the custom items named by separators (one fewer than the groups).
    """
    menu = Gio.Menu()
    flat = Gio.Menu() if separators else None
    for index, group in enumerate(STAMP_GROUPS):
        section = flat if flat is not None else Gio.Menu()
        if flat is not None and index:
            custom = Gio.MenuItem()
            custom.set_attribute_value("custom", GLib.Variant.new_string(separators[index - 1]))
            flat.append_item(custom)
        for stamp in group:
            item = Gio.MenuItem.new(stamp_name(stamp.name), None)
            item.set_action_and_target_value(action_name, GLib.Variant.new_string(stamp.name))
            section.append_item(item)
        if flat is None:
            menu.append_section(None, section)
    if flat is not None:
        menu.append_section(None, flat)
    return menu
