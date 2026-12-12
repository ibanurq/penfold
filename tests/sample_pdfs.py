"""Small PDFs built on the fly for the tests, so the repository needs no binary test files for these cases."""

import hashlib
import re
from pathlib import Path
from typing import Literal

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
    content: Literal["Video", "Sound", "untyped video"] = "Video",
) -> Path:
    """Write a PDF with a video on its first page, as another program does; return its path.

    It is a rich media annotation, from (100, 500) to (300, 600) from the bottom left corner, with its picture (a grey
    rectangle) and a text; its content has the file (in its assets, and as the asset of the instance of its
    configuration).

    Args:
        path: where to write it.
        name: the video's file name.
        data: the video's content, embedded in the PDF.
        file: whether the file is inside the PDF, or only named by it ("outside").
        content: the type of the configuration: a video, a sound, or one without a type whose instance is a video.
    """
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=A4)
    specification = pikepdf.Dictionary(Type=pikepdf.Name.Filespec, F=pikepdf.String(name), UF=pikepdf.String(name))
    if file == "inside":
        stream = pikepdf.Stream(pdf, data)
        stream.Type = pikepdf.Name.EmbeddedFile
        stream.Subtype = pikepdf.Name("/video/mp4")
        specification.EF = pikepdf.Dictionary(F=stream)
    specification = pdf.make_indirect(specification)
    kind = pikepdf.Name("/Sound") if content == "Sound" else pikepdf.Name.Video
    configuration = pikepdf.Dictionary(
        Type=pikepdf.Name.RichMediaConfiguration,
        Instances=pikepdf.Array(
            [pikepdf.Dictionary(Type=pikepdf.Name.RichMediaInstance, Subtype=kind, Asset=specification)]
        ),
    )
    if content != "untyped video":
        configuration.Subtype = kind
    drawing = pikepdf.Stream(pdf, b"0.5 g 0 0 200 100 re f")
    drawing.Type, drawing.Subtype = pikepdf.Name.XObject, pikepdf.Name.Form
    drawing.BBox = pikepdf.Array([0, 0, 200, 100])
    annotation = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.RichMedia,
            Rect=pikepdf.Array([100, 500, 300, 600]),
            Contents=pikepdf.String("The experiment"),
            F=4,
            AP=pikepdf.Dictionary(N=drawing),
            RichMediaContent=pikepdf.Dictionary(
                Assets=pikepdf.Dictionary(Names=pikepdf.Array([pikepdf.String(name), specification])),
                Configurations=pikepdf.Array([pdf.make_indirect(configuration)]),
            ),
            RichMediaSettings=pikepdf.Dictionary(),
        )
    )
    pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([annotation]))
    pdf.save(path)
    return path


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
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>",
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
