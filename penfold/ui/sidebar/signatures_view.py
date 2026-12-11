"""The Signatures view of the side panel: one row per digital signature of the document, in the order they were made.

It is shown only for a signed document. Each row has a certificate in a grey circle, who says they signed, who issued
their certificate in grey under it, and an arrow: a click (or Enter) opens what the signature says. Nothing is
checked, so nothing is coloured as good or bad.
"""

from gettext import gettext as _
from typing import ClassVar

from gi.repository import GObject, Gtk

from penfold.document.signatures import Signature
from penfold.ui.shortened_label import shortened_label
from penfold.ui.sidebar.view_header import view_header

SIGNATURE_ICON = "penfold-certificate-symbolic"


def signature_name(signature: Signature) -> str:
    """Who says they signed, or a name for a signature that does not say."""
    return signature.name or _("Signature without a name")


def signature_issuer(signature: Signature) -> str:
    """Who issued the signer's certificate, or "" if that is not known."""
    return "" if signature.certificate is None else signature.certificate.issuer


class SignatureRow(Gtk.ListBoxRow):
    """A row: the certificate icon in a grey circle, the signer's name, the issuer in grey under it, and an arrow."""

    __gtype_name__ = "PenfoldSignatureRow"

    def __init__(self, signature: Signature) -> None:
        """Create the row of a signature."""
        super().__init__()
        self.signature = signature
        content = Gtk.Box(spacing=12)
        content.add_css_class("attachment-row")
        icon = Gtk.Image(icon_name=SIGNATURE_ICON, valign=Gtk.Align.CENTER)
        icon.add_css_class("attachment-icon")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        texts.append(shortened_label(signature_name(signature)))
        issuer = shortened_label(signature_issuer(signature))
        issuer.add_css_class("dim-label")
        issuer.add_css_class("caption")
        issuer.set_visible(bool(signature_issuer(signature)))
        texts.append(issuer)
        content.append(icon)
        content.append(texts)
        content.append(Gtk.Image(icon_name="go-next-symbolic", valign=Gtk.Align.CENTER))
        self.set_child(content)
        # What screen readers say of the row: GTK does not make it from the row's labels.
        self.spoken = ", ".join(part for part in (signature_name(signature), signature_issuer(signature)) if part)
        self.update_property([Gtk.AccessibleProperty.LABEL], [self.spoken])


class SignaturesView(Gtk.Box):
    """The signatures of the document; "signature-activated" asks to show what one says."""

    __gtype_name__ = "PenfoldSignaturesView"
    __gsignals__: ClassVar = {
        "signature-activated": (GObject.SignalFlags.RUN_FIRST, None, (GObject.TYPE_PYOBJECT,)),
    }

    def __init__(self) -> None:
        """Create the view, empty until set_signatures."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.append(view_header(_("Signatures")))
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.add_css_class("navigation-sidebar")
        self.list.connect("row-activated", self._on_row_activated)
        self.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))

    def set_signatures(self, signatures: list[Signature]) -> None:
        """List these signatures, in this order."""
        self.list.remove_all()
        for signature in signatures:
            self.list.append(SignatureRow(signature))

    def rows(self) -> list[SignatureRow]:
        """The rows, in order."""
        rows = []
        index = 0
        while (row := self.list.get_row_at_index(index)) is not None:
            assert isinstance(row, SignatureRow)
            rows.append(row)
            index += 1
        return rows

    def _on_row_activated(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        if isinstance(row, SignatureRow):
            self.emit("signature-activated", row.signature)
