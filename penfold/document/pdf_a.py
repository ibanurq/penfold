"""What a PDF declares of PDF/A, the standard for archiving documents (ISO 19005), and taking it out.

A PDF/A says so in its XMP metadata, in entries of a namespace of their own: the part of the standard it follows, how
far (its conformance)… Penfold takes its word: it does not check it. Telling which changes would break it takes checking
it, so any copy with changes leaves the declaration out: a file that says to be PDF/A and is not deceives whoever
archives it. Its color profile (/OutputIntents) stays, as without it the colors would change.

The entries are looked for in every description of the metadata: pikepdf only reads those about "", while some programs
write there an identifier of the document.
"""

import io
from typing import Any

import pikepdf
from lxml import etree

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
DECLARATION = "{http://www.aiim.org/pdfa/ns/id/}"


def read_pdf_a(pdf: pikepdf.Pdf) -> str | None:
    """The PDF/A conformance a PDF declares in its XMP metadata, such as "PDF/A-2b"; None if it declares none.

    Only read: what it declares is not checked, and metadata that cannot be read declares nothing.
    """
    declared: dict[str, str] = {}
    for description in _descriptions(_metadata(pdf)):
        for name in _attributes(description):
            declared.setdefault(name, description.get(name).strip())
        for entry in _entries(description):
            declared.setdefault(entry.tag, entry.xpath("string()").strip())
    part = declared.get(f"{DECLARATION}part")
    return f"PDF/A-{part}{declared.get(f'{DECLARATION}conformance', '').lower()}" if part else None


def remove_pdf_a(pdf: pikepdf.Pdf) -> None:
    """Take out of the XMP metadata of a PDF all that declares it as PDF/A; the rest stays as it is."""
    metadata = _metadata(pdf)
    for description in _descriptions(metadata):
        for name in _attributes(description):
            del description.attrib[name]
        for entry in _entries(description):
            description.remove(entry)
    if metadata is not None:
        pdf.Root.Metadata.write(etree.tostring(metadata, encoding="utf-8"))


def _metadata(pdf: pikepdf.Pdf) -> Any:
    """The XMP metadata of a PDF, as a tree; None if it has none, or if it cannot be read."""
    stream = pdf.Root.get("/Metadata")
    if not isinstance(stream, pikepdf.Stream):
        return None
    try:
        return etree.parse(io.BytesIO(stream.read_bytes()), etree.XMLParser(resolve_entities=False))
    except (etree.XMLSyntaxError, pikepdf.PdfError, pikepdf.DataDecodingError):
        return None


def _descriptions(metadata: Any) -> list[Any]:
    """The descriptions of the document in its metadata; not those inside them, which may be of other documents."""
    if metadata is None:
        return []
    return [description for rdf in metadata.iter(f"{RDF}RDF") for description in rdf.iterchildren(f"{RDF}Description")]


def _attributes(description: Any) -> list[str]:
    """The entries of the declaration that a description has as attributes, one of the two ways to write them."""
    return [name for name in description.attrib if name.startswith(DECLARATION)]


def _entries(description: Any) -> list[Any]:
    """The entries of the declaration that a description has inside, the other way."""
    return list(description.iterchildren(f"{DECLARATION}*"))
