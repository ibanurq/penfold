"""Made-up CMS signatures for the tests, built from ASN.1 pieces, and PDFs that hold them.

Nothing here is signed for real: the certificates and signatures have the right shape but no valid cryptography, which
is all Penfold needs, as it reads what signatures say without checking them. Lengths are definite (DER) unless a
piece is built with indefinite=True (BER), as some signing services write them. What sign_pdf signs does say which bytes
it covers and their hash.
"""

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from penfold.document.appending import append_changes
from penfold.document.encryption import AesCbc
from tests.sample_pdfs import A4

DATA = "1.2.840.113549.1.7.1"
SIGNED_DATA = "1.2.840.113549.1.7.2"
MESSAGE_DIGEST = "1.2.840.113549.1.9.4"
SIGNING_TIME = "1.2.840.113549.1.9.5"
TIMESTAMP_TOKEN = "1.2.840.113549.1.9.16.2.14"
TIMESTAMP_INFO = "1.2.840.113549.1.9.16.1.4"
SIGNING_CERTIFICATE = "1.2.840.113549.1.9.16.2.12"
SIGNING_CERTIFICATE_V2 = "1.2.840.113549.1.9.16.2.47"
COMMON_NAME = "2.5.4.3"
ORGANIZATION = "2.5.4.10"
COUNTRY = "2.5.4.6"
SUBJECT_KEY_IDENTIFIER = "2.5.29.14"
SHA256 = "2.16.840.1.101.3.4.2.1"
RSA = "1.2.840.113549.1.1.11"


def element(tag: int, *parts: bytes, indefinite: bool = False) -> bytes:
    """An ASN.1 element with this tag and value, of definite (DER) or indefinite (BER) length."""
    value = b"".join(parts)
    if indefinite:
        return bytes([tag, 0x80]) + value + b"\x00\x00"
    if len(value) < 0x80:
        return bytes([tag, len(value)]) + value
    length = len(value).to_bytes((len(value).bit_length() + 7) // 8)
    return bytes([tag, 0x80 | len(length)]) + length + value


def sequence(*parts: bytes, indefinite: bool = False) -> bytes:
    return element(0x30, *parts, indefinite=indefinite)


def set_of(*parts: bytes, indefinite: bool = False) -> bytes:
    return element(0x31, *parts, indefinite=indefinite)


def context(number: int, *parts: bytes, indefinite: bool = False) -> bytes:
    """A built context-specific element, [number]."""
    return element(0xA0 | number, *parts, indefinite=indefinite)


def integer(value: bytes) -> bytes:
    return element(0x02, value)


def octets(value: bytes) -> bytes:
    return element(0x04, value)


def oid(dotted: str) -> bytes:
    """An OBJECT IDENTIFIER: the first two numbers joined, then each in base 128."""
    numbers = [int(number) for number in dotted.split(".")]
    return element(0x06, b"".join(base128(number) for number in [numbers[0] * 40 + numbers[1], *numbers[2:]]))


def base128(number: int) -> bytes:
    """A number in base 128, as object identifiers write each of theirs: all bytes but the last have their top bit."""
    digits = [number & 0x7F]
    while number := number >> 7:
        digits.insert(0, 0x80 | (number & 0x7F))
    return bytes(digits)


def utf8(text: str) -> bytes:
    return element(0x0C, text.encode())


def printable(text: str) -> bytes:
    return element(0x13, text.encode("ascii"))


def bmp(text: str) -> bytes:
    return element(0x1E, text.encode("utf-16-be"))


def utc_time(written: str) -> bytes:
    return element(0x17, written.encode())


def generalized_time(written: str) -> bytes:
    return element(0x18, written.encode())


def name(common_name: bytes | None = None, organization: bytes | None = None) -> bytes:
    """A Name with a country, then these encoded strings as organization and common name."""
    parts = [set_of(sequence(oid(COUNTRY), printable("ES")))]
    if organization is not None:
        parts.append(set_of(sequence(oid(ORGANIZATION), organization)))
    if common_name is not None:
        parts.append(set_of(sequence(oid(COMMON_NAME), common_name)))
    return sequence(*parts)


@dataclass(frozen=True)
class SampleCertificate:
    """A made-up X.509 certificate, its parts given as already encoded."""

    subject: bytes = field(default_factory=lambda: name(utf8("Ana Pérez")))
    issuer: bytes = field(default_factory=lambda: name(utf8("CA de prueba"), utf8("Entidad de prueba")))
    serial: bytes = b"\x5a\x3f\x0c"
    not_before: bytes = field(default_factory=lambda: utc_time("250303000000Z"))
    not_after: bytes = field(default_factory=lambda: generalized_time("20290303000000Z"))
    key_identifier: bytes | None = None

    def encoded(self) -> bytes:
        """Certificate ::= SEQUENCE { tbsCertificate, signatureAlgorithm, signatureValue }."""
        extensions = []
        if self.key_identifier is not None:
            extension = sequence(oid(SUBJECT_KEY_IDENTIFIER), octets(octets(self.key_identifier)))
            extensions.append(context(3, sequence(extension)))
        tbs = sequence(
            context(0, integer(b"\x02")),
            integer(self.serial),
            sequence(oid(RSA)),
            self.issuer,
            sequence(self.not_before, self.not_after),
            self.subject,
            sequence(sequence(oid(RSA)), element(0x03, b"\x00key")),
            *extensions,
        )
        return sequence(tbs, sequence(oid(RSA)), element(0x03, b"\x00signature"))

    def issuer_and_serial(self) -> bytes:
        """The SignerIdentifier that names this certificate by its issuer and serial number."""
        return sequence(self.issuer, integer(self.serial))


def attribute(kind: str, value: bytes) -> bytes:
    return sequence(oid(kind), set_of(value))


def signer_info(
    sid: bytes,
    *,
    signed_attributes: Sequence[bytes] = (),
    unsigned_attributes: Sequence[bytes] = (),
    indefinite: bool = False,
) -> bytes:
    """A SignerInfo made by whoever sid names, with these attributes."""
    parts = [integer(b"\x01"), sid, sequence(oid(SHA256))]
    if signed_attributes:
        parts.append(context(0, *signed_attributes))
    parts += [sequence(oid(RSA)), octets(b"signature")]
    if unsigned_attributes:
        parts.append(context(1, *unsigned_attributes, indefinite=indefinite))
    return sequence(*parts, indefinite=indefinite)


def signed_data(
    *,
    certificates: list[bytes],
    signer: bytes,
    content_type: str = DATA,
    content: bytes | None = None,
    indefinite: bool = False,
) -> bytes:
    """A ContentInfo holding a SignedData made by this signer, coming with these certificates."""
    encapsulated = [oid(content_type)]
    if content is not None:
        encapsulated.append(context(0, content, indefinite=indefinite))
    body = sequence(
        integer(b"\x01"),
        set_of(sequence(oid(SHA256))),
        sequence(*encapsulated, indefinite=indefinite),
        context(0, *certificates, indefinite=indefinite),
        set_of(signer, indefinite=indefinite),
        indefinite=indefinite,
    )
    return sequence(oid(SIGNED_DATA), context(0, body, indefinite=indefinite), indefinite=indefinite)


AUTHORITY = SampleCertificate(
    subject=name(utf8("tsa.example")),
    issuer=name(utf8("CA de sellos"), utf8("Sellos de prueba")),
    serial=b"\x07",
)


def timestamp_token(  # noqa: PLR0913 (each thing a timestamp may say)
    gen_time: bytes,
    *,
    hashed: bytes = bytes(32),
    behind: Sequence[bytes] = (),
    algorithm: str = SHA256,
    indefinite: bool = False,
    with_certificate: bool = True,
    version: bytes = b"\x01",
    says_certificate: str | None = SIGNING_CERTIFICATE_V2,
    signatures: int = 1,
) -> bytes:
    """A timestamp token (RFC 3161) saying the signature existed at gen_time, made by AUTHORITY, with its certificate.

    It is of a hash, made with an algorithm, and its TSTInfo may have more behind its time, such as a nonce. With
    indefinite, the TSTInfo's OCTET STRING is split in two pieces inside a built one, as BER allows. The attribute that
    says which certificate signs has a type, or is not there, and it may be signed several times.
    """
    said = [] if says_certificate is None else [attribute(says_certificate, sequence(sequence(octets(bytes(32)))))]
    signer = signer_info(AUTHORITY.issuer_and_serial(), signed_attributes=said, indefinite=indefinite)
    info = sequence(
        integer(version),
        oid("1.2.3.4"),
        sequence(sequence(oid(algorithm)), octets(hashed)),
        integer(b"\x2a"),
        gen_time,
        *behind,
    )
    wrapped = element(0x24, octets(info[:5]), octets(info[5:]), indefinite=True) if indefinite else octets(info)
    return signed_data(
        certificates=[AUTHORITY.encoded()] if with_certificate else [],
        signer=signer * signatures,
        content_type=TIMESTAMP_INFO,
        content=wrapped,
        indefinite=indefinite,
    )


def simple_signature(
    certificate: SampleCertificate | None = None,
    *,
    signed_attributes: Sequence[bytes] = (),
    unsigned_attributes: Sequence[bytes] = (),
    indefinite: bool = False,
) -> bytes:
    """A signature made by the holder of a certificate (Ana Pérez's by default), coming with it."""
    certificate = certificate or SampleCertificate()
    return signed_data(
        certificates=[certificate.encoded()],
        signer=signer_info(
            certificate.issuer_and_serial(),
            signed_attributes=signed_attributes,
            unsigned_attributes=unsigned_attributes,
            indefinite=indefinite,
        ),
        indefinite=indefinite,
    )


def make_pdf_with_signatures(path: Path, *dictionaries: Mapping[str, pikepdf.Object]) -> Path:
    """Write a one-page PDF with a signature field for each signature dictionary given, in order; return its path.

    Each dictionary has the entries of a signature dictionary, as pikepdf objects or plain values.
    """
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=A4)
    page = pdf.pages[0].obj
    fields = []
    for number, entries in enumerate(dictionaries, start=1):
        value = pdf.make_indirect(
            pikepdf.Dictionary({"/Type": pikepdf.Name.Sig} | {f"/{key}": item for key, item in entries.items()})
        )
        fields.append(
            pdf.make_indirect(
                pikepdf.Dictionary(
                    Type=pikepdf.Name.Annot,
                    Subtype=pikepdf.Name.Widget,
                    FT=pikepdf.Name.Sig,
                    T=pikepdf.String(f"Signature{number}"),
                    P=page,
                    Rect=pikepdf.Array([0, 0, 0, 0]),
                    V=value,
                )
            )
        )
    page.Annots = pdf.make_indirect(pikepdf.Array(fields))
    pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array(fields), SigFlags=3))
    pdf.save(path)
    return path


# The bytes left in the file for a signature, and what sign_pdf writes first where it goes and where it says what it
# covers, as neither is known until the rest is written.
SIGNATURE_ROOM = 4000
_CONTENTS = b"<" + b"fe" * SIGNATURE_ROOM + b">"
_BYTE_RANGE = b"[ 0 1111111111 1111111111 1111111111 ]"


def signature_over(covered: bytes) -> bytes:
    """A signature by Ana Pérez that says the hash of what it covers, as they all do."""
    return simple_signature(signed_attributes=[attribute(MESSAGE_DIGEST, octets(hashlib.sha256(covered).digest()))])


def sign_pdf(  # noqa: PLR0913 (each thing a signature may say)
    path: Path,
    field: str = "Signature1",
    *,
    rect: tuple[float, float, float, float] = (0, 0, 0, 0),
    certification: int | None = None,
    lock: int | None = None,
    signature: Callable[[bytes], bytes] = signature_over,
    password: str = "",
    aes: AesCbc | None = None,
) -> Path:
    """Sign a PDF in its place, by adding to it as signing programs do: what it had stays, other signatures too.

    Args:
        path: the PDF; it is returned.
        field: the name of its new signature field, on the first page.
        rect: where the signature is drawn; without a size, as many have, it is not.
        certification: make it a certification, that allows this level of changes (DocMDP, 12.8.2.2).
        lock: the level of changes that the field allows once signed (/Lock with /P, PDF 2.0).
        signature: what makes the signature, from the bytes it covers.
        password: what opens the PDF, if it is encrypted.
        aes: what encrypts with AES what is added to one.
    """

    def add(pdf: pikepdf.Pdf) -> None:
        page = pdf.pages[0].obj
        value = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Sig,
                Filter=pikepdf.Name("/Adobe.PPKLite"),
                SubFilter=pikepdf.Name("/adbe.pkcs7.detached"),
                M=pikepdf.String("D:20261211090500+01'00'"),
                ByteRange=pikepdf.Array([0, 1111111111, 1111111111, 1111111111]),
                Contents=pikepdf.String(b"\xfe" * SIGNATURE_ROOM),
            )
        )
        widget = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=pikepdf.Name.Sig, T=pikepdf.String(field), F=132
        )
        widget.Rect, widget.V, widget.P = pikepdf.Array(rect), value, page
        if rect[2] > rect[0]:
            drawing = pdf.make_stream(b"0 0 1 rg 0 0 100 50 re f", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form)
            drawing.BBox = pikepdf.Array([0, 0, 100, 50])
            # Without its resources, some programs cannot check the signature.
            drawing.Resources = pikepdf.Dictionary(ProcSet=pikepdf.Array([pikepdf.Name.PDF]))
            widget.AP = pikepdf.Dictionary(N=drawing)
        if certification is not None:
            limits = pikepdf.Dictionary(Type=pikepdf.Name.TransformParams, P=certification, V=pikepdf.Name("/1.2"))
            reference = pikepdf.Dictionary(Type=pikepdf.Name.SigRef, TransformMethod=pikepdf.Name.DocMDP)
            reference.TransformParams = limits
            value.Reference = pikepdf.Array([reference])
            pdf.Root.Perms = pikepdf.Dictionary(DocMDP=value)
        if lock is not None:
            widget.Lock = pikepdf.Dictionary(Type=pikepdf.Name.SigFieldLock, Action=pikepdf.Name.All, P=lock)
        widget = pdf.make_indirect(widget)
        if "/AcroForm" not in pdf.Root:
            pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array()))
        pdf.Root.AcroForm.SigFlags = 3
        pdf.Root.AcroForm.Fields.append(widget)
        if "/Annots" not in page:
            page.Annots = pikepdf.Array()
        page.Annots.append(widget)

    unsigned = path.with_name(f"to-sign-{path.name}")
    append_changes(path, unsigned, add, password, aes)
    data = bytearray(unsigned.read_bytes())
    unsigned.unlink()
    start = data.rindex(_CONTENTS)
    end = start + len(_CONTENTS)
    place = data.rindex(_BYTE_RANGE)
    ranges = b"[ 0 %d %d %d ]" % (start, end, len(data) - end)
    data[place : place + len(_BYTE_RANGE)] = ranges.ljust(len(_BYTE_RANGE))
    made = signature(bytes(data[:start] + data[end:]))
    data[start + 1 : end - 1] = made.hex().encode().ljust(2 * SIGNATURE_ROOM, b"0")
    path.write_bytes(data)
    return path
