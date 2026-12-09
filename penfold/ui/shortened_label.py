"""A label for a name that may not fit: shortened in the middle, whole on hovering it."""

from gi.repository import Gtk, Pango


def shortened_label(text: str = "") -> Gtk.Label:
    """A label that takes the width it is given: what does not fit is shortened in the middle, whole on hovering it."""
    label = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=1)
    label.set_has_tooltip(True)
    label.connect("query-tooltip", _on_shortened_tooltip)
    return label


def _on_shortened_tooltip(label: Gtk.Label, _x: int, _y: int, _keyboard: bool, tooltip: Gtk.Tooltip) -> bool:
    """The whole text, only if it is shortened."""
    if not label.get_layout().is_ellipsized():
        return False
    tooltip.set_text(label.get_label())
    return True
