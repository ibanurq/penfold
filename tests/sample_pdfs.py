"""Small PDFs built on the fly for the tests, so the repository needs no binary test files for these cases."""

import hashlib
import io
import re
import sys
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Literal

import pikepdf

from penfold.document.sources import SourceSpan, Spans

if sys.platform == "win32":
    from penfold.system.windows.fonts import font_file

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


def declare_pdf_a(path: Path, part: str = "2", conformance: str | None = "B") -> Path:
    """Make a PDF declare itself as PDF/A, as a PDF/A does, though it is not one, and return its path."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as metadata:
            metadata["pdfaid:part"] = part
            if conformance is not None:
                metadata["pdfaid:conformance"] = conformance
        pdf.save(path)
    return path


def write_by_hand(path: Path, objects: Sequence[str]) -> Path:
    """Write a PDF of these objects as they are, numbered from 1 (the first, its catalog), and return its path.

    For what pikepdf cannot write, or would write otherwise. A page to be signed must have its /Resources, even if empty
    (ISO 32000-1, 7.7.3.3): qpdf 12.4 repairs one without them, and a PDF that has to be repaired is not annotated.
    """
    written = b"%PDF-1.7\n"
    offsets = []
    for number, text in enumerate(objects, start=1):
        offsets.append(len(written))
        written += f"{number} 0 obj\n{text}\nendobj\n".encode()
    table = len(written)
    size = len(objects) + 1  # With the object 0, always free.
    written += f"xref\n0 {size}\n0000000000 65535 f \n".encode()
    written += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    written += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF\n".encode()
    path.write_bytes(written)
    return path


def write_hybrid(path: Path, objects: Sequence[str], hidden: Collection[int]) -> Path:
    """Write a PDF of these objects, as write_by_hand does, some of them hidden from old readers (ISO 32000-1, 7.5.8.4).

    As some office programs do: a table that says that those are free, and behind it an update whose table names a
    cross-reference stream too, that says they are compressed together.
    """
    count = len(objects) + 1
    holder, section = count, count + 1
    size = section + 1
    out = bytearray(b"%PDF-1.5\n")
    places = {}
    for number, text in enumerate(objects, start=1):
        if number not in hidden:
            places[number] = len(out)
            out += f"{number} 0 obj\n{text}\nendobj\n".encode()
    first = len(out)
    out += f"xref\n0 {size}\n".encode()
    for number in range(size):
        out += (f"{places[number]:010d} 00000 n \n" if number in places else "0000000000 65535 f \n").encode()
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{first}\n%%EOF\n".encode()
    held, numbers = b"", ""
    for number in sorted(hidden):
        numbers += f"{number} {len(held)} "
        held += objects[number - 1].encode() + b"\n"
    rows = {number: (2, holder, place) for place, number in enumerate(sorted(hidden))}
    rows[holder] = (1, len(out), 0)
    entries = f"/Type /ObjStm /N {len(hidden)} /First {len(numbers)} /Length {len(numbers) + len(held)}"
    out += f"{holder} 0 obj\n<< {entries} >>\nstream\n{numbers}".encode() + held + b"\nendstream\nendobj\n"
    rows[section] = (1, len(out), 0)
    table = b"".join(
        bytes([kind]) + place.to_bytes(4) + last.to_bytes(2) for _number, (kind, place, last) in sorted(rows.items())
    )
    index = " ".join(f"{number} 1" for number in sorted(rows))
    entries = f"/Type /XRef /Size {size} /Root 1 0 R /W [1 4 2] /Index [{index}] /Length {len(table)}"
    stream = len(out)
    out += f"{section} 0 obj\n<< {entries} >>\nstream\n".encode() + table + b"\nendstream\nendobj\n"
    last = len(out)
    out += f"xref\n0 0\ntrailer\n<< /Size {size} /Root 1 0 R /Prev {first} /XRefStm {stream} >>\n".encode()
    out += f"startxref\n{last}\n%%EOF\n".encode()
    path.write_bytes(out)
    return path


def make_miscounted_pdf(path: Path, page_count: int = 3, counted: int = 2) -> Path:
    """Write a PDF of blank A4 pages whose page tree counts another number (/Count), and return its path.

    pikepdf finds every page; Poppler believes the count. It is written by hand: pikepdf, with qpdf 12.4, saves the
    right count.
    """
    kids = " ".join(f"{number} 0 R" for number in range(3, 3 + page_count))
    page = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {A4[0]} {A4[1]}] >>"
    tree = f"<< /Type /Pages /Kids [{kids}] /Count {counted} >>"
    return write_by_hand(path, ["<< /Type /Catalog /Pages 2 0 R >>", tree, *[page] * page_count])


# The objects of make_pdf_with_odd_annotations, from 1: catalog, page tree, two pages, a note on the first page, a
# reply to it, and the widget of the form's only field on the second page. Besides them, each page lists (/Annots) what
# other programs may leave there on taking an annotation out: null, a number, a reference to an object that does not
# exist (99 0 R).
ODD_ANNOTATIONS_OBJECTS = (
    "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [7 0 R] >> >>",
    "<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << >> /Annots [null 5 0 R 99 0 R 6 0 R 42] >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << >> /Annots [7 0 R null 99 0 R] >>",
    "<< /Type /Annot /Subtype /Text /Rect [10 10 30 30] /Contents (Hello) >>",
    "<< /Type /Annot /Subtype /Text /Rect [40 10 60 30] /Contents (Hi) /IRT 5 0 R >>",
    "<< /Type /Annot /Subtype /Widget /FT /Tx /T (name) /Rect [0 100 50 120] >>",
)


def make_pdf_with_odd_annotations(path: Path) -> Path:
    """Write a two-page A4 PDF whose pages list more than annotations (ODD_ANNOTATIONS_OBJECTS); return its path.

    It is written by hand: pikepdf cannot write a reference to an object that does not exist.
    """
    return write_by_hand(path, ODD_ANNOTATIONS_OBJECTS)


# A text marked as UTF-8 that is not all UTF-8, as some programs write them: "café" in Latin-1 after the mark.
BROKEN_TEXT = b"\xef\xbb\xbfcaf\xe9"
# How Penfold reads it: what cannot be read, as U+FFFD.
BROKEN_TEXT_READ = "caf\ufffd"


def make_pdf_with_broken_texts(path: Path) -> Path:
    """Write a two-page PDF whose every text is BROKEN_TEXT, and return its path.

    Its texts are its title, its language, the prefix of its page labels, a note on its first page, the name, the value
    and the only choice of its form's field, and the title of its bookmark and the name of the destination it leads to.
    """
    make_pdf(path, page_count=2)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        text = pikepdf.String(BROKEN_TEXT)
        pdf.docinfo["/Title"] = text
        pdf.Root.Lang = text
        pdf.Root.PageLabels = pikepdf.Dictionary(Nums=pikepdf.Array([0, pikepdf.Dictionary(S=pikepdf.Name.D, P=text)]))
        page = pdf.pages[0].obj
        note = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[10, 10, 30, 30], Contents=text
        )
        field = pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=pikepdf.Name.Ch, P=page)
        field.Rect, field.T, field.V, field.Opt = pikepdf.Array([0, 100, 50, 120]), text, text, pikepdf.Array([text])
        field = pdf.make_indirect(field)
        page.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(note), field]))
        pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array([field])))
        bookmark = pdf.make_indirect(pikepdf.Dictionary(Title=text, Dest=text))
        pdf.Root.Outlines = pdf.make_indirect(pikepdf.Dictionary(First=bookmark, Last=bookmark, Count=1))
        bookmark.Parent = pdf.Root.Outlines
        pdf.save(path)
    return path


def source_spans(*paths: Path) -> Spans:
    """The sources of a document made of these PDFs, numbered one after another, read from the files themselves."""
    spans: list[SourceSpan] = []
    for path in paths:
        with pikepdf.open(path) as pdf:
            start = spans[-1].start + spans[-1].page_count if spans else 0
            spans.append(SourceSpan(path, start, len(pdf.pages)))
    return tuple(spans)


def syntax_problems(pdf: pikepdf.Pdf) -> list[str]:
    """What qpdf finds wrong in the syntax and structure of the PDF, as `qpdf --check` does: an empty list if nothing.

    pikepdf 9.10 deprecated check() for check_pdf_syntax(), and 10 dropped it: Debian 13 has 9.5, with only check();
    MSYS2, on Windows, has 10.
    """
    problems: list[str] = pdf.check_pdf_syntax() if hasattr(pdf, "check_pdf_syntax") else pdf.check()
    return problems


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


def make_linearized_pdf(
    path: Path, page_count: int = 4, *, broken: bool = False, password: str = "", metadata: bytes | None = None
) -> Path:
    """Write a PDF prepared for fast web viewing (linearized) and return its path.

    Args:
        path: where to write it.
        page_count: number of pages.
        broken: make its linearization data wrong, as some PDFs found in the wild have it: the hint stream says its
            shared object table starts past its end.
        password: encrypt it with this as both its passwords, allowing everything.
        metadata: XMP metadata to give it, written as it is.
    """
    make_pdf(path, page_count=page_count)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        encryption = pikepdf.Encryption(owner=password, user=password) if password else False
        if metadata is not None:
            pdf.Root.Metadata = pikepdf.Stream(pdf, metadata)
        pdf.save(path, linearize=True, encryption=encryption, fix_metadata_version=metadata is None)
    if broken:
        _break_linearization(path)
    return path


def _break_linearization(path: Path) -> None:
    """Make the linearization data of a PDF wrong: its hint stream says its shared object table starts past its end."""
    data = path.read_bytes()
    hints = re.search(rb"/H \[ (\d+)", data)
    assert hints is not None
    table = re.compile(rb"/S (\d+)").search(data, int(hints[1]))
    assert table is not None
    past_the_end = b"9" * len(table[1])  # the same length, so that no offset in the file moves
    path.write_bytes(data[: table.start(1)] + past_the_end + data[table.end(1) :])


SIGNER = "Ana Pérez"
# Where the drawing of a visible signature is, on the first page.
SIGNATURE_RECT = (10, 10, 590, 80)


def make_signed_pdf(
    path: Path,
    page_count: int = 2,
    *,
    visible: bool = True,
    empty: bool = False,
    broken_linearization: bool = False,
) -> Path:
    """Write a PDF whose form has a signature field on its first page and return its path.

    The signature is made up: what it signs and its certificate are not real, which is all Penfold needs, as it does
    not check signatures.

    Args:
        path: where to write it.
        page_count: number of pages.
        visible: the signature is drawn on the page (at SIGNATURE_RECT); else its widget has no size, as many have.
        empty: the field is a place left to sign, holding no signature.
        broken_linearization: prepare it for fast web viewing, with that data wrong (see make_linearized_pdf).
    """
    pdf = pikepdf.new()
    for _ in range(page_count):
        pdf.add_blank_page(page_size=A4)
    page = pdf.pages[0].obj
    field = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.Widget,
            FT=pikepdf.Name.Sig,
            T=pikepdf.String("Signature1"),
            F=4,
            P=page,
            Rect=pikepdf.Array(SIGNATURE_RECT if visible else (0, 0, 0, 0)),
        )
    )
    if visible:
        drawing = pdf.make_stream(b"0 0 1 rg 0 0 580 70 re f", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form)
        drawing.BBox = pikepdf.Array([0, 0, 580, 70])
        field.AP = pikepdf.Dictionary(N=drawing)
    if not empty:
        field.V = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Sig,
                Filter=pikepdf.Name("/Adobe.PPKLite"),
                SubFilter=pikepdf.Name("/ETSI.CAdES.detached"),
                ByteRange=pikepdf.Array([0, 0, 0, 0]),
                Contents=pikepdf.String(bytes(64)),
                Name=pikepdf.String(SIGNER),
                M=pikepdf.String("D:20261211090500+01'00'"),
            )
        )
    page.Annots = pdf.make_indirect(pikepdf.Array([field]))
    pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array([field]), SigFlags=3))
    pdf.save(path, linearize=broken_linearization)
    if broken_linearization:
        _break_linearization(path)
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


def make_pdf_with_page_attachment(
    path: Path,
    name: str = "figures.xlsx",
    data: bytes = b"cells",
    *,
    page_count: int = 1,
    file: Literal["inside", "outside", "missing"] = "inside",
) -> Path:
    """Write a PDF with a file attached to its first page as an icon, as another program does; return its path.

    The file attachment annotation is a green push pin, with its text, author, drawing and a pop-up window; its file
    specification has a description.

    Args:
        path: where to write it.
        name: the file's name.
        data: the file's content, embedded in the PDF.
        page_count: number of pages.
        file: whether the file is inside the PDF, only named by it ("outside"), or the annotation has no file
            specification at all ("missing").
    """
    pdf = pikepdf.new()
    for _ in range(page_count):
        pdf.add_blank_page(page_size=A4)
    specification = pikepdf.Dictionary(
        Type=pikepdf.Name.Filespec, F=pikepdf.String(name), UF=pikepdf.String(name), Desc=pikepdf.String("Figures")
    )
    if file == "inside":
        stream = pikepdf.Stream(pdf, data)
        stream.Type = pikepdf.Name.EmbeddedFile
        stream.Subtype = pikepdf.Name("/application/vnd.ms-excel")
        specification.EF = pikepdf.Dictionary(F=stream)
    drawing = pikepdf.Stream(pdf, b"0 1 0 rg 0 0 20 20 re f")
    drawing.Type, drawing.Subtype = pikepdf.Name.XObject, pikepdf.Name.Form
    drawing.BBox = pikepdf.Array([0, 0, 20, 20])
    annotation = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.FileAttachment,
            Rect=pikepdf.Array([100, 700, 120, 720]),
            Name=pikepdf.Name.PushPin,
            C=pikepdf.Array([0, 1, 0]),
            Contents=pikepdf.String("See the figures"),
            T=pikepdf.String("Ana"),
            F=4,
            AP=pikepdf.Dictionary(N=drawing),
        )
    )
    if file != "missing":
        annotation.FS = pdf.make_indirect(specification)
    popup = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.Popup,
            Rect=pikepdf.Array([130, 600, 300, 720]),
            Parent=annotation,
        )
    )
    annotation.Popup = popup
    pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([annotation, popup]))
    pdf.save(path)
    return path


def make_pdf_with_video(
    path: Path,
    name: str = "clip.mp4",
    data: bytes = b"frames",
    *,
    file: Literal["inside", "outside"] = "inside",
    content: Literal["Video", "Sound", "3D", "Flash", "untyped video", "Unknown"] = "Video",
) -> Path:
    """Write a PDF with a video on its first page, as another program does; return its path.

    It is a rich media annotation (with_media); its content has the file (in its assets, and as the asset of the
    instance of its configuration).

    Args:
        path: where to write it.
        name: the video's file name.
        data: the video's content, embedded in the PDF.
        file: whether the file is inside the PDF, or only named by it ("outside").
        content: the type of the configuration: a video, a sound, a 3D object, a Flash animation, one without a type
            whose instance is a video, or one of a type of no rich media.
    """
    pdf = pikepdf.new()
    specification = _file_specification(pdf, name, data, "video/mp4", file)
    kind = pikepdf.Name.Video if content == "untyped video" else pikepdf.Name(f"/{content}")
    configuration = pikepdf.Dictionary(
        Type=pikepdf.Name.RichMediaConfiguration,
        Instances=pikepdf.Array(
            [pikepdf.Dictionary(Type=pikepdf.Name.RichMediaInstance, Subtype=kind, Asset=specification)]
        ),
    )
    if content != "untyped video":
        configuration.Subtype = kind
    annotation = pikepdf.Dictionary(
        Subtype=pikepdf.Name.RichMedia,
        RichMediaContent=pikepdf.Dictionary(
            Assets=pikepdf.Dictionary(Names=pikepdf.Array([pikepdf.String(name), specification])),
            Configurations=pikepdf.Array([pdf.make_indirect(configuration)]),
        ),
        RichMediaSettings=pikepdf.Dictionary(),
    )
    return with_media(pdf, annotation, path)


def make_pdf_with_screen(  # noqa: PLR0913 (the ways a screen annotation plays its file)
    path: Path,
    name: str = "talk.mp4",
    data: bytes = b"frames",
    *,
    file: Literal["inside", "outside", "web"] = "inside",
    content_type: str = "video/mp4",
    selector: bool = False,
    additional: bool = False,
) -> Path:
    """Write a PDF with a screen annotation that plays a file, as PDF 2.0 says; return its path (with_media).

    Args:
        path: where to write it.
        name: the file's name; a web address if file is "web".
        data: the file's content, embedded in the PDF.
        file: whether the file is inside the PDF, only named by it ("outside"), or at a web address ("web").
        content_type: the type the media clip says its file is (/CT); "" for none.
        selector: whether a selector rendition chooses the media rendition (after one that plays no file).
        additional: whether the rendition action is one of its additional actions (/AA), rather than its action (/A).
    """
    pdf = pikepdf.new()
    specification = _file_specification(pdf, name, data, content_type, file)
    clip = pikepdf.Dictionary(Type=pikepdf.Name.MediaClip, S=pikepdf.Name.MCD, D=specification)
    if content_type:
        clip.CT = pikepdf.String(content_type)
    rendition = pikepdf.Dictionary(Type=pikepdf.Name.Rendition, S=pikepdf.Name.MR, C=clip)
    if selector:
        nothing = pikepdf.Dictionary(Type=pikepdf.Name.Rendition, S=pikepdf.Name.MR)
        rendition = pikepdf.Dictionary(
            Type=pikepdf.Name.Rendition, S=pikepdf.Name.SR, R=pikepdf.Array([nothing, rendition])
        )
    action = pikepdf.Dictionary(S=pikepdf.Name.Rendition, OP=0, R=rendition)
    annotation = pikepdf.Dictionary(Subtype=pikepdf.Name.Screen)
    if additional:
        annotation.AA = pikepdf.Dictionary(PO=action)
    else:
        annotation.A = action
    return with_media(pdf, annotation, path)


def make_pdf_with_sound(  # noqa: PLR0913 (what a sound says of its samples)
    path: Path,
    samples: bytes = bytes([0, 1, 0, 2, 0, 3, 0, 4]),
    *,
    rate: int = 22050,
    channels: int = 2,
    bits: int = 16,
    encoding: str = "Signed",
) -> Path:
    """Write a PDF with a sound annotation, as word processors still make, with its samples; return its path.

    Args:
        path: where to write it.
        samples: the sound's samples, as the PDF has them (from the highest byte of each).
        rate: samples a second, of each channel (/R).
        channels: how many (/C).
        bits: of each sample (/B).
        encoding: of the samples (/E): Raw, Signed, muLaw or ALaw; "" for none.
    """
    pdf = pikepdf.new()
    sound = pikepdf.Stream(pdf, samples)
    sound.Type, sound.R, sound.C, sound.B = pikepdf.Name.Sound, rate, channels, bits
    if encoding:
        sound.E = pikepdf.Name(f"/{encoding}")
    annotation = pikepdf.Dictionary(Subtype=pikepdf.Name.Sound, Sound=sound, Name=pikepdf.Name.Speaker)
    return with_media(pdf, annotation, path)


def make_pdf_with_3d(path: Path, data: bytes = b"U3D\x00model", *, file_format: str = "U3D") -> Path:
    """Write a PDF with a 3D annotation, with its 3D stream in a format (/Subtype: U3D or PRC); return its path."""
    pdf = pikepdf.new()
    model = pikepdf.Stream(pdf, data)
    model.Type, model.Subtype = pikepdf.Name("/3D"), pikepdf.Name(f"/{file_format}")
    annotation = pikepdf.Dictionary({"/Subtype": pikepdf.Name("/3D"), "/3DD": model})
    return with_media(pdf, annotation, path)


def with_media(pdf: pikepdf.Pdf, annotation: pikepdf.Dictionary, path: Path) -> Path:
    """Put an annotation on the first page of a new PDF, write it, and return its path.

    It is from (100, 500) to (300, 600) from the bottom left corner, with a picture (a grey rectangle) and a text, "The
    experiment".
    """
    pdf.add_blank_page(page_size=A4)
    drawing = pikepdf.Stream(pdf, b"0.5 g 0 0 200 100 re f")
    drawing.Type, drawing.Subtype = pikepdf.Name.XObject, pikepdf.Name.Form
    drawing.BBox = pikepdf.Array([0, 0, 200, 100])
    annotation.Type = pikepdf.Name.Annot
    annotation.Rect = pikepdf.Array([100, 500, 300, 600])
    annotation.Contents = pikepdf.String("The experiment")
    annotation.F = 4
    annotation.AP = pikepdf.Dictionary(N=drawing)
    pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(annotation)]))
    pdf.save(path)
    return path


def _file_specification(
    pdf: pikepdf.Pdf, name: str, data: bytes, mime_type: str, file: Literal["inside", "outside", "web"]
) -> pikepdf.Dictionary:
    """A file specification: of a file inside the PDF, of a file outside it, or of a web address."""
    if file == "web":
        return pdf.make_indirect(pikepdf.Dictionary(FS=pikepdf.Name.URL, F=pikepdf.String(name)))
    specification = pikepdf.Dictionary(Type=pikepdf.Name.Filespec, F=pikepdf.String(name), UF=pikepdf.String(name))
    if file == "inside":
        stream = pikepdf.Stream(pdf, data)
        stream.Type = pikepdf.Name.EmbeddedFile
        if mime_type:
            stream.Subtype = pikepdf.Name(f"/{mime_type}")
        specification.EF = pikepdf.Dictionary(F=stream)
    return pdf.make_indirect(specification)


# A PDF that encrypts only its attached files (the EFF crypt filter of the standard security handler, revision 4).
# Neither qpdf nor pikepdf writes one, so it is written here byte by byte: RC4 with a 128-bit key, as the standard says.

_PASSWORD_PADDING = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")


def _rc4(key: bytes, data: bytes) -> bytes:
    box = list(range(256))
    j = 0
    for i in range(256):
        j = (j + box[i] + key[i % len(key)]) % 256
        box[i], box[j] = box[j], box[i]
    i = j = 0
    out = bytearray()
    for byte in data:
        i = (i + 1) % 256
        j = (j + box[i]) % 256
        box[i], box[j] = box[j], box[i]
        out.append(byte ^ box[(box[i] + box[j]) % 256])
    return bytes(out)


def _rc4_rounds(key: bytes, data: bytes) -> bytes:
    """RC4 with the key, then 19 more times with the key changed by each round's number (algorithms 3 and 5)."""
    for round_number in range(20):
        data = _rc4(bytes(byte ^ round_number for byte in key), data)
    return data


def _padded(password: bytes) -> bytes:
    return (password + _PASSWORD_PADDING)[:32]


def _md5_50(data: bytes) -> bytes:
    digest = hashlib.md5(data).digest()
    for _ in range(50):
        digest = hashlib.md5(digest[:16]).digest()
    return digest[:16]


def make_pdf_with_encrypted_attachment(path: Path, name: str, data: bytes, password: str) -> Path:
    """Write a one-page PDF whose only encrypted part is the file attached to it, and return its path."""
    user, owner = password.encode(), b"owner"
    first_id = hashlib.md5(path.name.encode()).digest()
    permissions = -4  # everything allowed
    owner_entry = _rc4_rounds(_md5_50(_padded(owner)), _padded(user))
    key = _md5_50(_padded(user) + owner_entry + permissions.to_bytes(4, "little", signed=True) + first_id)
    user_entry = _rc4_rounds(key, hashlib.md5(_PASSWORD_PADDING + first_id).digest()) + bytes(16)
    stream_number = 6
    object_key = hashlib.md5(key + stream_number.to_bytes(3, "little") + bytes(2)).digest()
    encrypted = _rc4(object_key, data)
    literal = name.encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /Names << /EmbeddedFiles 4 0 R >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << >> >>",
        b"<< /Names [(" + literal + b") 5 0 R] >>",
        b"<< /Type /Filespec /F (" + literal + b") /UF (" + literal + b") /EF << /F 6 0 R >> >>",
        b"<< /Type /EmbeddedFile /Length %d >>\nstream\n" % len(encrypted) + encrypted + b"\nendstream",
        b"<< /Filter /Standard /V 4 /R 4 /Length 128 /P %d /O <%s> /U <%s>"
        b" /CF << /StdCF << /CFM /V2 /AuthEvent /EFOpen /Length 16 >> >>"
        b" /StmF /Identity /StrF /Identity /EFF /StdCF >>"
        % (permissions, owner_entry.hex().encode(), user_entry.hex().encode()),
    ]
    out = bytearray(b"%PDF-1.6\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    identifier = first_id.hex().encode()
    out += b"trailer\n<< /Size %d /Root 1 0 R /Encrypt 7 0 R /ID [<%s> <%s>] >>\n" % (
        len(objects) + 1,
        identifier,
        identifier,
    )
    out += b"startxref\n%d\n%%%%EOF\n" % table
    path.write_bytes(bytes(out))
    return path


def make_text_only_pdf(path: Path, size: tuple[float, float], text: str, at: tuple[float, float]) -> Path:
    """Write a PDF of one page with invisible text, as Tesseract's text-only PDF has it; at is from the top left corner.

    The text is in Helvetica at 12 points, its baseline 12 points below at; each line of it (split at line breaks) 16
    points below the one before.
    """
    width, height = size
    x, y = at
    lines = " T* ".join(f"({line}) Tj" for line in text.split("\n"))
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=size)
        page = pdf.pages[0]
        font = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)
        page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
        page.Contents = pdf.make_stream(f"BT /F1 12 Tf 3 Tr 16 TL {x} {height - y - 12} Td {lines} ET".encode())
        assert width > 0
        pdf.save(path)
    return path


# Liberation Serif, given to Pillow by its file: the system's on Linux (Debian's fonts-liberation). Windows does not
# have it: the tests download it with the fonts that come with Penfold, among its shared data (windows.yml).
if sys.platform == "win32":
    SCAN_FONT = font_file("LiberationSerif-Regular.ttf")
else:
    SCAN_FONT = Path("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf")


def make_scanned_pdf(  # noqa: PLR0913 (what the pages say, and how they were scanned)
    path: Path,
    pages: list[list[str]],
    *,
    resolution: int = 150,
    turn: int = 0,
    tilt: float = 0.0,
    size: tuple[int, int] = (874, 620),
) -> Path:
    """Write a PDF of scanned pages: on each, a greyscale picture of its lines of text, filling the page.

    A picture has some pixels across and down (by default, half an A5 page at 150 pixels per inch) and is as sharp as
    the resolution says; with a tilt, its text is crooked, turned that many degrees counterclockwise about its centre
    (a page scanned crooked); with a turn, it is then turned clockwise (a page scanned on its side).
    """
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(SCAN_FONT), resolution * 20 // 72)  # 20 points.
    pictures = []
    for lines in pages:
        picture = Image.new("L", size, 255)
        draw = ImageDraw.Draw(picture)
        for number, line in enumerate(lines):
            draw.text((resolution // 2, resolution // 2 + number * resolution // 2), line, fill=0, font=font)
        if tilt:
            picture = picture.rotate(tilt, resample=Image.Resampling.BICUBIC, fillcolor=255)
        pictures.append(picture.rotate(-turn, expand=True) if turn else picture)
    pictures[0].save(path, "PDF", resolution=resolution, save_all=True, append_images=pictures[1:])
    return path


def make_pdf_with_photos(path: Path, page_count: int = 1, *, side: int = 600, drawn: int = 72) -> Path:
    """Write a PDF of A4 pages with a photo each, different, reddish and with the noise that makes a photo large.

    It has some pixels a side (by default, 600) and is drawn some points wide (an inch: 600 pixels per inch).
    """
    from PIL import Image

    with pikepdf.new() as pdf:
        for number in range(page_count):
            gray = Image.effect_noise((side, side), 30 + number)
            photo = Image.merge("RGB", (gray.point(lambda value: min(value + 90, 255)), gray, gray))
            written = io.BytesIO()
            photo.save(written, "JPEG", quality=92)
            image = pdf.make_stream(
                written.getvalue(),
                Type=pikepdf.Name.XObject,
                Subtype=pikepdf.Name.Image,
                Width=side,
                Height=side,
                BitsPerComponent=8,
                ColorSpace=pikepdf.Name.DeviceRGB,
                Filter=pikepdf.Name.DCTDecode,
            )
            page = pdf.add_blank_page(page_size=A4)
            page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Photo=image))
            page.Contents = pdf.make_stream(b"q %d 0 0 %d 100 400 cm /Photo Do Q" % (drawn, drawn))
        pdf.save(path)
    return path
