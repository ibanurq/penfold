"""The fonts of a document: which its pages use, of what kind, and whether the PDF has them inside."""

from pathlib import Path

import pikepdf

from penfold.document.commands.pages import DeletePages
from penfold.document.document import OpenDocument
from penfold.document.fonts import Embedding, Font, FontSource, read_fonts
from tests.sample_pdfs import make_pdf


def simple_font(pdf: pikepdf.Pdf, name: str, subtype: str = "/TrueType", program: str | None = None) -> pikepdf.Object:
    """A font dictionary, with its program inside the PDF under this key of its descriptor, if given."""
    descriptor = pikepdf.Dictionary(Type=pikepdf.Name.FontDescriptor, FontName=pikepdf.Name("/" + name))
    if program is not None:
        descriptor[program] = pdf.make_stream(b"not a real font")
    return pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name(subtype),
            BaseFont=pikepdf.Name("/" + name),
            FontDescriptor=pdf.make_indirect(descriptor),
        )
    )


def using(pdf: pikepdf.Pdf, page: int, **fonts: pikepdf.Object) -> None:
    """Make a page use these fonts, by their resource names."""
    pdf.pages[page].obj.Resources = pikepdf.Dictionary(
        Font=pikepdf.Dictionary({f"/{key}": font for key, font in fonts.items()})
    )


def test_fonts_are_named_with_their_kind_and_embedding(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "fonts.pdf", page_count=3)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        subset = simple_font(pdf, "ABCDEF+Calibri", program="/FontFile2")
        composite_descendant = simple_font(pdf, "Aptos", "/CIDFontType0", program="/FontFile3")
        composite_descendant.FontDescriptor.FontFile3.Subtype = pikepdf.Name.OpenType
        composite = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type0,
                BaseFont=pikepdf.Name("/Aptos"),
                DescendantFonts=pikepdf.Array([composite_descendant]),
            )
        )
        drawn = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type3))
        using(pdf, 0, F1=subset, F2=simple_font(pdf, "Helvetica", "/Type1"))
        using(pdf, 1, F1=subset, F3=composite, F4=drawn)  # Calibri again: listed once.
        using(pdf, 2, F5=simple_font(pdf, "Times-Roman", "/Type1", program="/FontFile"))
        pdf.save(path)
    assert read_fonts([FontSource(path, (0, 1, 2))]) == [
        Font("", "Type 3", Embedding.FULL),  # Without a name; its characters are drawn by the PDF.
        Font("Aptos", "OpenType", Embedding.FULL),
        Font("Calibri", "TrueType", Embedding.SUBSET),
        Font("Helvetica", "Type 1", Embedding.NONE),
        Font("Times-Roman", "Type 1", Embedding.FULL),
    ]
    assert read_fonts([FontSource(path, (2,))]) == [Font("Times-Roman", "Type 1", Embedding.FULL)]


def test_fonts_of_forms_are_found_even_in_a_form_that_holds_itself(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "forms.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        form = pdf.make_stream(b"", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form)
        form.Resources = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(F1=simple_font(pdf, "Courier", "/Type1")),
            XObject=pikepdf.Dictionary(Self=form),
        )
        pdf.pages[0].obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Fm1=form))
        pdf.save(path)
    assert read_fonts([FontSource(path, (0,))]) == [Font("Courier", "Type 1", Embedding.NONE)]


def test_the_fonts_are_those_of_the_pages_as_they_are_now(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "fonts.pdf", page_count=2)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        using(pdf, 1, F1=simple_font(pdf, "Helvetica", "/Type1"))
        pdf.save(path)
    document = OpenDocument.open(path)
    assert read_fonts(document.font_sources()) == [Font("Helvetica", "Type 1", Embedding.NONE)]
    document.execute(DeletePages(document, [1]))
    assert read_fonts(document.font_sources()) == []
