"""Destinations (ISO 32000-2, 12.3.2): a page of the PDF and how to show it, given as such or by a name.

Bookmarks lead to them, and a PDF may ask to be opened at one (its initial view).
"""

import pikepdf

from penfold.document.pdf_values import decoded, number

# Destinations whose arguments give the top of the area to show: [page /XYZ left top zoom], [page /FitH top]…
TOP_ARGUMENT = {"/XYZ": 1, "/FitH": 0, "/FitBH": 0, "/FitR": 3}
# The least a destination has: its page and how to show it.
DESTINATION_LENGTH = 2


def explicit_destination(pdf: pikepdf.Pdf, destination: object) -> pikepdf.Array | None:
    """The destination as a page and how to show it, looking a named one up; None if it leads nowhere."""
    destination = _look_up(pdf, destination)
    if isinstance(destination, pikepdf.Dictionary):
        destination = destination.get("/D")
    if isinstance(destination, pikepdf.Array) and len(destination) >= DESTINATION_LENGTH:
        return destination
    return None


def _look_up(pdf: pikepdf.Pdf, destination: object) -> object:
    """Look a named destination up in the catalog (/Names /Dests, or the older /Dests dictionary)."""
    if isinstance(destination, pikepdf.Name):
        destination = pikepdf.String(str(destination)[1:])
    if not isinstance(destination, pikepdf.String):
        return destination
    name = decoded(destination)
    names = pdf.Root.get("/Names")
    if isinstance(names, pikepdf.Dictionary) and isinstance(names.get("/Dests"), pikepdf.Dictionary):
        found = _in_name_tree(names.Dests, name)
        if found is not None:
            return found
    old_dests = pdf.Root.get("/Dests")
    if isinstance(old_dests, pikepdf.Dictionary):
        return old_dests.get(f"/{name}")
    return None


def _in_name_tree(tree: pikepdf.Object, name: str) -> object:
    """What a name tree (7.9.6) has under a name; None if it has nothing, or if it is written wrong, as some are."""
    try:
        return pikepdf.NameTree(tree).get(name)
    except pikepdf.PdfError:  # Such as names and values that do not pair up.
        return None


def destination_top(pdf: pikepdf.Pdf, destination: pikepdf.Array, page: int) -> float | None:
    """The height a destination shows at the top, in points from the top of its page (by its index); None if none."""
    kind = destination[1]
    index = TOP_ARGUMENT.get(str(kind)) if isinstance(kind, pikepdf.Name) else None
    if index is None or len(destination) <= index + DESTINATION_LENGTH:
        return None
    value = number(destination[index + DESTINATION_LENGTH])
    height = number(pdf.pages[page].mediabox[3])
    if value is None or height is None:
        return None
    return max(0.0, height - value)
