"""What signing adds to a PDF: a signature field, not seen on the page, with room for the signature itself.

The signature goes in a new field of the first page (ISO 32000-1, 12.7.4.5), also if the PDF has another left to sign:
that one stays as it is, for whoever it is for. Its dictionary (12.8.1) says that it is a PAdES signature (ETSI EN
319 142-1), when it was made and what bytes of the file it covers: all but itself. If it is the first of the PDF, it may
limit what others can change afterwards (a certification, 12.8.2.2).

Neither what it covers nor the signature are known until the rest is written. In their place goes something made up at
random (Blank), of the same length, so that it cannot be taken for anything else the file has.
"""

import itertools
import secrets
from dataclasses import dataclass, field
from datetime import datetime

import pikepdf

from penfold.document.forms import field_names, form_of
from penfold.document.pdf_values import name, number

# The bytes left for the signature: it takes about 2,000, some 7,000 with a timestamp, and more with long certificates.
SIGNATURE_ROOM = 16_384
# How many digits have the numbers left for what the signature covers: those of the largest file (appending.py).
PLACE_DIGITS = 10
FIELD_NAME = "Signature"
# Flags of the form (/SigFlags, table 219): it has signatures, and it has to be changed only by adding to it.
SIGNED_AND_ONLY_ADDED_TO = 1 << 0 | 1 << 1
# Flags of the field on the page (/F, table 165): printed, and locked, as those that cannot be moved are.
PRINTED_AND_LOCKED = 1 << 2 | 1 << 7
# The extension that adds the signatures of PAdES to PDF 1.7 (ETSI EN 319 142-1, 5.6); PDF 2.0 already has them.
PADES_EXTENSION = "/ESIC"
PADES_EXTENSION_LEVEL = 2


@dataclass(frozen=True)
class Blank:
    """What goes in the file in place of what a signature covers and of the signature, until they are known.

    Attributes:
        places: the numbers of the three last places of what it covers (/ByteRange); the first is 0.
        contents: the bytes of the signature (/Contents).
    """

    places: tuple[int, ...] = field(
        default_factory=lambda: tuple(10 ** (PLACE_DIGITS - 1) + secrets.randbelow(10**9) for _place in range(3))
    )
    # None is a letter or a sign, so that they are written in hexadecimal, as the signature has to be.
    contents: bytes = field(
        default_factory=lambda: bytes(byte | 0x80 for byte in secrets.token_bytes(SIGNATURE_ROOM)), repr=False
    )

    @property
    def written_places(self) -> bytes:
        """What the signature covers, as it is in the file."""
        return pikepdf.Array([0, *self.places]).unparse()

    @property
    def written_contents(self) -> bytes:
        """The signature, as it is in the file."""
        return b"<" + self.contents.hex().encode() + b">"


def add_signature(pdf: pikepdf.Pdf, blank: Blank, moment: datetime, limit: int | None = None) -> None:
    """Add to a PDF a signature field, signed at a moment (with its time zone), with blanks where the signature goes.

    With a limit (signature_limits.py), it certifies the PDF: only the first signature of a PDF may.
    """
    signature = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Sig,
            Filter=pikepdf.Name("/Adobe.PPKLite"),
            SubFilter=pikepdf.Name("/ETSI.CAdES.detached"),
            M=_local_date(moment),
            ByteRange=pikepdf.Array([0, *blank.places]),
            Contents=pikepdf.String(blank.contents),
        )
    )
    if limit is not None:
        _certify(pdf, signature, limit)
    form = form_of(pdf)
    page = pdf.pages[0].obj
    # Without a size, it is not seen. It has a drawing, though empty: PDF/A asks every field on a page to have one.
    drawing = pdf.make_stream(b"", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form)
    drawing.BBox = pikepdf.Array([0, 0, 0, 0])
    drawing.Resources = pikepdf.Dictionary()
    widget = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.Widget,
            FT=pikepdf.Name.Sig,
            T=pikepdf.String(_free_field_name(form)),
            F=PRINTED_AND_LOCKED,
            Rect=pikepdf.Array([0, 0, 0, 0]),
            AP=pikepdf.Dictionary(N=drawing),
            P=page,
            V=signature,
        )
    )
    form.Fields.append(widget)
    form.SigFlags = int(number(form.get("/SigFlags")) or 0) | SIGNED_AND_ONLY_ADDED_TO
    if not isinstance(page.get("/Annots"), pikepdf.Array):
        page.Annots = pikepdf.Array()
    page.Annots.append(widget)
    _declare_pades(pdf)


def _certify(pdf: pikepdf.Pdf, signature: pikepdf.Object, limit: int) -> None:
    """Have a signature limit what may be changed after it (DocMDP); what else the catalog allows (/Perms) stays."""
    reference = pikepdf.Dictionary(Type=pikepdf.Name.SigRef, TransformMethod=pikepdf.Name.DocMDP)
    reference.TransformParams = pikepdf.Dictionary(Type=pikepdf.Name.TransformParams, P=limit, V=pikepdf.Name("/1.2"))
    signature.Reference = pikepdf.Array([reference])
    if not isinstance(pdf.Root.get("/Perms"), pikepdf.Dictionary):
        pdf.Root.Perms = pikepdf.Dictionary()
    pdf.Root.Perms.DocMDP = signature


def _free_field_name(form: pikepdf.Dictionary) -> str:
    """A name that no field of the form has: "Signature1", or else "Signature2", and so on."""
    taken = set(field_names(form))
    return next(name for count in itertools.count(1) if (name := f"{FIELD_NAME}{count}") not in taken)


def _declare_pades(pdf: pikepdf.Pdf) -> None:
    """Say in the catalog that the PDF uses the signatures of PAdES (/Extensions, 7.12), as they ask before PDF 2.0."""
    if any(version.startswith("2") for version in (pdf.pdf_version, name(pdf.Root.get("/Version")))):
        return
    extensions = pdf.Root.get("/Extensions")
    if not isinstance(extensions, pikepdf.Dictionary):
        extensions = pdf.Root.Extensions = pikepdf.Dictionary()
    declared = extensions.get(PADES_EXTENSION)
    level = number(declared.get("/ExtensionLevel")) if isinstance(declared, pikepdf.Dictionary) else None
    if level is None or level < PADES_EXTENSION_LEVEL:
        extensions[PADES_EXTENSION] = pikepdf.Dictionary(
            BaseVersion=pikepdf.Name("/1.7"), ExtensionLevel=PADES_EXTENSION_LEVEL
        )


def _local_date(moment: datetime) -> pikepdf.String:
    """A PDF date (7.9.4) in the time of its zone, with its difference from UTC: "D:20261228103000+01'00'"."""
    zone = f"{moment:%z}"
    return pikepdf.String(f"D:{moment:%Y%m%d%H%M%S}{zone[:3]}'{zone[3:5]}'")
