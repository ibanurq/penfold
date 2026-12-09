"""Small PDFs built on the fly for the tests, so the repository needs no binary test files for these cases."""

import re
from pathlib import Path

import pikepdf

from penfold.document.sources import SourceSpan, Spans

A4 = (595, 842)
PERMISSIONS = (
    "accessibility",
    "extract",
    "modify_annotation",
    "modify_assembly",
    "modify_form",
    "modify_other",
    "print_lowres",
    "print_highres",
)


def make_pdf(
    path: Path,
    page_count: int = 3,
    *,
    title: str | None = None,
    label_ranges: list[tuple[int, pikepdf.Dictionary]] | None = None,
    passwords: tuple[str, str] | None = None,
) -> Path:
    """Write a PDF with blank A4 pages and return its path.

    Args:
        path: where to write it.
        page_count: number of pages.
        title: the /Title of its document information, if any.
        label_ranges: /PageLabels entries as (first page index, label dictionary).
        passwords: encrypt it with these (owner, user) passwords, allowing nothing (it denies everything); an
            empty user password opens without one.
    """
    pdf = pikepdf.new()
    for _ in range(page_count):
        pdf.add_blank_page(page_size=A4)
    if title is not None:
        pdf.docinfo["/Title"] = title
    if label_ranges is not None:
        numbers = pikepdf.Array([item for label_range in label_ranges for item in label_range])
        pdf.Root.PageLabels = pikepdf.Dictionary(Nums=numbers)
    encryption = pikepdf.Encryption(owner=passwords[0], user=passwords[1], allow=allowing()) if passwords else False
    pdf.save(path, encryption=encryption)
    return path


def source_spans(*paths: Path) -> Spans:
    """The sources of a document made of these PDFs, numbered one after another, read from the files themselves."""
    spans: list[SourceSpan] = []
    for path in paths:
        with pikepdf.open(path) as pdf:
            start = spans[-1].start + spans[-1].page_count if spans else 0
            spans.append(SourceSpan(path, start, len(pdf.pages)))
    return tuple(spans)


def allowing(*permissions: str) -> pikepdf.Permissions:
    """Permissions of an encrypted PDF that allow only these (pikepdf names, as in PERMISSIONS)."""
    return pikepdf.Permissions(**{name: name in permissions for name in PERMISSIONS})


def make_pdf_with_permissions(path: Path, *permissions: str) -> Path:
    """Write a PDF with permissions, which opens without a password and allows only these; return its path."""
    make_pdf(path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="", allow=allowing(*permissions)))
    return path


USER_PASSWORD = "secret"
OWNER_PASSWORD = "owner"


def make_linearized_pdf(path: Path, page_count: int = 4, *, broken: bool = False, password: str = "") -> Path:
    """Write a PDF prepared for fast web viewing (linearized) and return its path.

    Args:
        path: where to write it.
        page_count: number of pages.
        broken: make its linearization data wrong, as some PDFs found in the wild have it: the hint stream says its
            shared object table starts past its end.
        password: encrypt it with this as both its passwords, allowing everything.
    """
    make_pdf(path, page_count=page_count)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        encryption = pikepdf.Encryption(owner=password, user=password) if password else False
        pdf.save(path, linearize=True, encryption=encryption)
    if broken:
        data = path.read_bytes()
        hints = re.search(rb"/H \[ (\d+)", data)
        assert hints is not None
        table = re.compile(rb"/S (\d+)").search(data, int(hints[1]))
        assert table is not None
        past_the_end = b"9" * len(table[1])  # the same length, so that no offset in the file moves
        path.write_bytes(data[: table.start(1)] + past_the_end + data[table.end(1) :])
    return path


def make_pdf_with_password(path: Path, *permissions: str, page_count: int = 3) -> Path:
    """Write a PDF that opens with USER_PASSWORD or OWNER_PASSWORD and allows only these; return its path."""
    make_pdf(path, page_count=page_count)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        encryption = pikepdf.Encryption(owner=OWNER_PASSWORD, user=USER_PASSWORD, allow=allowing(*permissions))
        pdf.save(path, encryption=encryption)
    return path


def make_pdf_with_attachments(
    path: Path,
    files: dict[str, bytes],
    *,
    outside: tuple[str, ...] = (),
    associated: bool = False,
    page_count: int = 1,
) -> Path:
    """Write a PDF with files attached to it as a whole, each with a description, and return its path.

    Args:
        path: where to write it.
        files: the name and content of each file, embedded in the PDF.
        outside: names of files the PDF only names, without having them inside.
        associated: list them also as the document's associated files (/AF, PDF 2.0).
        page_count: number of pages.
    """
    pdf = pikepdf.new()
    for _ in range(page_count):
        pdf.add_blank_page(page_size=A4)
    tree = pikepdf.NameTree.new(pdf)
    specifications = []
    for name, data in files.items():
        stream = pikepdf.Stream(pdf, data)
        stream.Type = pikepdf.Name.EmbeddedFile
        specification = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Filespec,
                F=pikepdf.String(name),
                UF=pikepdf.String(name),
                Desc=pikepdf.String(f"About {name}"),
                EF=pikepdf.Dictionary(F=stream),
            )
        )
        tree[name] = specification
        specifications.append(specification)
    for name in outside:
        tree[name] = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Filespec, F=pikepdf.String(name)))
    pdf.Root.Names = pikepdf.Dictionary(EmbeddedFiles=tree.obj)
    if associated:
        pdf.Root.AF = pikepdf.Array(specifications)
    pdf.save(path)
    return path
