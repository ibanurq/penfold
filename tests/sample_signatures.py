"""Made-up CMS signatures for the tests, built from ASN.1 pieces, and PDFs that hold them.

Nothing here is signed for real: the certificates and signatures have the right shape but no valid cryptography, which
is all Penfold needs, as it reads what signatures say without checking them. Lengths are definite (DER) unless a
piece is built with indefinite=True (BER), as some signing services write them.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from tests.sample_pdfs import A4

DATA = "1.2.840.113549.1.7.1"
SIGNED_DATA = "1.2.840.113549.1.7.2"
SIGNING_TIME = "1.2.840.113549.1.9.5"
TIMESTAMP_TOKEN = "1.2.840.113549.1.9.16.2.14"
TIMESTAMP_INFO = "1.2.840.113549.1.9.16.1.4"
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


def timestamp_token(gen_time: bytes, *, indefinite: bool = False, with_certificate: bool = True) -> bytes:
    """A timestamp token (RFC 3161) saying the signature existed at gen_time, made by AUTHORITY, with its certificate.

    With indefinite, the TSTInfo's OCTET STRING is split in two pieces inside a built one, as BER allows.
    """
    info = sequence(
        integer(b"\x01"),
        oid("1.2.3.4"),
        sequence(sequence(oid(SHA256)), octets(bytes(32))),
        integer(b"\x2a"),
        gen_time,
    )
    wrapped = element(0x24, octets(info[:5]), octets(info[5:]), indefinite=True) if indefinite else octets(info)
    return signed_data(
        certificates=[AUTHORITY.encoded()] if with_certificate else [],
        signer=signer_info(AUTHORITY.issuer_and_serial(), indefinite=indefinite),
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
