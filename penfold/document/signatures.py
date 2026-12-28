"""What the digital signatures of a PDF say, read without checking them: all Penfold reads of a signature is here.

Penfold does not validate signatures. It shows what each one claims: who signed, when, why and where, the timestamp
it carries and the certificate it comes with. Anyone can make a certificate in anyone's name, so nothing read here is
proof of anything, and nothing here decides whether a signature is good: a value that cannot be read is left out,
never guessed.

Where each value comes from:

- The signature dictionary of the field (PDF 2.0, 12.8.1): the time of signing (/M), the reason (/Reason), the
  location (/Location), the signer's name (/Name), and the bytes the signature covers (/ByteRange), which tell the order
  in which the signatures were made and the file each one was made in (signed_file.py).
- The signature itself (/Contents): a CMS SignedData (RFC 5652), encoded in ASN.1 BER or DER (ITU-T X.690). From it
  come the signer's certificate (X.509, RFC 5280), the signing time it states (used if /M gives none) and the
  timestamp token it carries (RFC 3161), if any. A document timestamp (/SubFilter /ETSI.RFC3161) is itself a token.
  Also the hash it states of the bytes it covers: whether it is theirs is no proof of anything either.

The signature bytes come from the PDF, so they are untrusted. The reader checks every length against the data, limits
how deep it goes, and stops at anything that is not as it should be (_Unreadable): that part is then left empty, and
nothing else is raised. Only the fields that hold a signature are read (forms.signed_fields, which also decides that a
PDF is signed).
"""

import dataclasses
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

import pikepdf

from penfold.document.forms import signed_fields
from penfold.document.pdf_values import date, text

# Object identifiers (OIDs) of what is read.
SIGNED_DATA = "1.2.840.113549.1.7.2"  # RFC 5652, 5.1
MESSAGE_DIGEST = "1.2.840.113549.1.9.4"  # RFC 5652, 11.2
SIGNING_TIME = "1.2.840.113549.1.9.5"  # RFC 5652, 11.3
TIMESTAMP_TOKEN = "1.2.840.113549.1.9.16.2.14"  # RFC 3161, appendix A
TIMESTAMP_INFO = "1.2.840.113549.1.9.16.1.4"  # RFC 3161, 2.4.2
COMMON_NAME = "2.5.4.3"  # RFC 5280, appendix A
ORGANIZATION = "2.5.4.10"
# The hash algorithms whose name in hashlib is known here (RFC 5754, 2; RFC 3370, 2.1 for SHA-1).
HASH_ALGORITHMS = {
    "1.3.14.3.2.26": "sha1",
    "2.16.840.1.101.3.4.2.1": "sha256",
    "2.16.840.1.101.3.4.2.2": "sha384",
    "2.16.840.1.101.3.4.2.3": "sha512",
}
SUBJECT_KEY_IDENTIFIER = "2.5.29.14"  # RFC 5280, 4.2.1.2

# ASN.1 tags (X.690, 8.1.2): the first byte of each element, with its class and whether it is built of others.
INTEGER = 0x02
OCTET_STRING = 0x04
OBJECT_IDENTIFIER = 0x06
UTC_TIME = 0x17
GENERALIZED_TIME = 0x18
SEQUENCE = 0x30
SET = 0x31
BUILT = 0x20
BUILT_OCTET_STRING = OCTET_STRING | BUILT
# Context-specific tags, [0], [1] and [3], built of others or not.
BUILT_0 = 0xA0
BUILT_1 = 0xA1
BUILT_3 = 0xA3
PLAIN_0 = 0x80
# The tag number that says the real one follows in more bytes (above 30, never used by CMS).
LONG_TAG_NUMBER = 0x1F
# The first length byte: below 0x80, the length; 0x80, an indefinite length (BER); above, how many bytes say it.
INDEFINITE_LENGTH = 0x80
END_OF_CONTENTS = b"\x00\x00"
# Text strings (X.680, 41) and how each is decoded.
STRING_ENCODINGS = {
    0x0C: "utf-8",  # UTF8String
    0x12: "ascii",  # NumericString
    0x13: "ascii",  # PrintableString
    0x14: "latin-1",  # TeletexString, as it is used in practice
    0x16: "ascii",  # IA5String
    0x1A: "ascii",  # VisibleString
    0x1C: "utf-32-be",  # UniversalString
    0x1E: "utf-16-be",  # BMPString
}
# How deep elements may be nested: real signatures need about fifteen levels.
MAX_DEPTH = 64
# The most bytes a length may take: four, up to 4 GiB, more than any signature in a PDF.
MAX_LENGTH_BYTES = 4
# UTCTime has two digits for the year: from 50 they are 19xx, below, 20xx (RFC 5280, 4.1.2.5.1).
UTC_TIME_PIVOT = 50
# Digits a time needs at least (up to the hour) and those of a time zone offset (HHMM).
MIN_TIME_DIGITS = 10
ZONE_DIGITS = 4
# Elements a SignedData has at least: version, digestAlgorithms, encapContentInfo and signerInfos.
SIGNED_DATA_PARTS = 4
# Fields a TBSCertificate has at least, after its version: serialNumber, signature, issuer, validity, subject and
# subjectPublicKeyInfo; then come the optional ones.
TBS_PARTS = 6
# Where genTime is in a TSTInfo: after version, policy, messageImprint and serialNumber.
GEN_TIME_POSITION = 4
MESSAGE_IMPRINT_POSITION = 2
# How each kind of signature (/SubFilter) says the hash of what was signed (PDF 2.0, 12.8.3).
DETACHED = frozenset({"/adbe.pkcs7.detached", "/ETSI.CAdES.detached"})
SHA1_INSIDE = "/adbe.pkcs7.sha1"
DOCUMENT_TIMESTAMP = "/ETSI.RFC3161"


@dataclass(frozen=True)
class Certificate:
    """What a certificate says of itself; none of it is checked.

    Attributes:
        holder: whom it was given to: the common name of its subject, or else its organization; "" if neither.
        issuer: who gave it: the organization of its issuer, or else its common name; "" if neither.
        authority: the same, by the name the issuer has among those of its organization: its common name, or else its
            organization; "" if neither.
        valid_from: when it starts to be valid, if that can be read.
        valid_until: when it stops being valid, if that can be read.
        serial_number: its serial number in hexadecimal, in pairs ("5A 3F 0C").
        fingerprint: the SHA-256 hash of the certificate as it is in the signature, in pairs ("9C:21:4E").
    """

    holder: str
    issuer: str
    authority: str
    valid_from: datetime | None
    valid_until: datetime | None
    serial_number: str
    fingerprint: str


@dataclass(frozen=True)
class Timestamp:
    """When a timestamp says the signature existed, and who issued it: the holder of its certificate ("" if unknown)."""

    time: datetime
    issuer: str


@dataclass(frozen=True)
class Covered:
    """The bytes of the file a signature covers, and the hash it states of them; to find the file as it was signed.

    Attributes:
        ranges: its /ByteRange: where each piece it covers starts and its length, in turn; empty if it is not numbers.
        contents: the signature itself (/Contents), which is what those pieces leave out.
        algorithm: the name in hashlib of the algorithm of the hash; "" if it does not say or it is not known here.
        digest: the hash of the bytes covered, as the signature states it; empty as the algorithm.
    """

    ranges: tuple[int, ...] = ()
    contents: bytes = b""
    algorithm: str = ""
    digest: bytes = b""

    @property
    def end(self) -> float:
        """Where the bytes covered end; infinite if it does not say."""
        return float(sum(self.ranges[-2:])) if self.ranges else float("inf")


@dataclass(frozen=True)
class Signature:
    """What a signature of the PDF says, as it says it; a value it does not give, or that cannot be read, is empty.

    Attributes:
        name: who signed: the holder of its certificate, or else the name in the signature dictionary.
        signed_at: when it was signed, by the clock of the program that made it: /M, or else the time inside it.
        timestamp: the timestamp it carries, if any.
        reason: why it was signed, as the signer wrote it.
        location: where it was signed, as the signer wrote it.
        certificate: the signer's certificate, if it comes with one that can be read.
        covered: the bytes of the file it covers; it is not part of what it says, so two are not told apart by it.
    """

    name: str
    signed_at: datetime | None
    timestamp: Timestamp | None
    reason: str
    location: str
    certificate: Certificate | None
    covered: Covered = dataclasses.field(default=Covered(), repr=False, compare=False)


def read_signatures(pdf: pikepdf.Pdf) -> list[Signature]:
    """Return the signatures of a PDF in the order they were made: one per field that holds a signature.

    A signature made later covers more of the file: its /ByteRange ends further on. Those that do not say where theirs
    ends come last, in the order of the form.
    """
    found = []
    for position, field in enumerate(signed_fields(pdf)):
        dictionary = signature_dictionary(field)
        if dictionary is not None:
            signature = _read_signature(dictionary)
            found.append((signature.covered.end, position, signature))
    found.sort(key=lambda entry: entry[:2])
    return [signature for _end, _position, signature in found]


def read_certificate(encoded: bytes) -> Certificate | None:
    """What a certificate on its own (DER) says of itself; None if it cannot be read."""
    return _optional(lambda: _certificate(_parse(encoded)))


def signature_dictionary(field: pikepdf.Dictionary) -> pikepdf.Dictionary | None:
    """The signature dictionary of a field: its /V, or that of the nearest ancestor that has one (12.7.4.5)."""
    node: object = field
    for _ in range(MAX_DEPTH):
        if not isinstance(node, pikepdf.Dictionary):
            return None
        value = node.get("/V")
        if isinstance(value, pikepdf.Dictionary):
            return value
        node = node.get("/Parent")
    return None


def _read_covered(dictionary: pikepdf.Dictionary) -> Covered:
    """The bytes a signature covers, and the hash it states of them if it can be read."""
    ranges, contents, kind = dictionary.get("/ByteRange"), dictionary.get("/Contents"), dictionary.get("/SubFilter")
    numbers = [ranges[index] for index in range(len(ranges))] if isinstance(ranges, pikepdf.Array) else []
    whole = tuple(number for number in numbers if isinstance(number, int))
    held = bytes(contents) if isinstance(contents, pikepdf.String) else b""
    algorithm, digest = _optional(lambda: _stated_hash(held, str(kind))) or ("", b"")
    return Covered(whole if len(whole) == len(numbers) and len(whole) % 2 == 0 else (), held, algorithm, digest)


def _read_signature(dictionary: pikepdf.Dictionary) -> Signature:
    """Read what a signature dictionary and the signature it holds say."""
    certificate, signing_time, timestamp = _read_contents(dictionary.get("/Contents"))
    return Signature(
        name=(certificate.holder if certificate is not None else "") or text(dictionary.get("/Name")),
        signed_at=date(dictionary.get("/M")) or signing_time,
        timestamp=timestamp,
        reason=text(dictionary.get("/Reason")),
        location=text(dictionary.get("/Location")),
        certificate=certificate,
        covered=_read_covered(dictionary),
    )


def _read_contents(contents: object) -> tuple[Certificate | None, datetime | None, Timestamp | None]:
    """The signer's certificate, the signing time and the timestamp of a signature's CMS, each if it can be read."""
    if not isinstance(contents, pikepdf.String):
        return None, None, None
    try:
        signed_data = _signed_data(_parse(bytes(contents)))
        signer = _signer_info(signed_data)
    except _Unreadable:
        return None, None, None
    certificate = _optional(lambda: _certificate(_signer_certificate(signed_data, signer)))
    signed_attributes = _optional(lambda: _attributes(signer, BUILT_0)) or {}
    time_attribute = signed_attributes.get(SIGNING_TIME)
    signing_time = None if time_attribute is None else _time(time_attribute)
    # A document timestamp is a token itself; a signature carries its token among its unsigned attributes.
    timestamp = _optional(lambda: _timestamp_of(signed_data, signer))
    if timestamp is None:
        unsigned_attributes = _optional(lambda: _attributes(signer, BUILT_1)) or {}
        token = unsigned_attributes.get(TIMESTAMP_TOKEN)
        timestamp = None if token is None else _optional(lambda: _timestamp_token(token))
    return certificate, signing_time, timestamp


def _optional[T](read: Callable[[], T]) -> T | None:
    """Read one value, or None if it cannot be read: one unreadable part does not lose the others."""
    try:
        return read()
    except _Unreadable:
        return None


# CMS (RFC 5652) and timestamps (RFC 3161).


def _signed_data(content_info: "_Element") -> "_Element":
    """The SignedData of a ContentInfo (RFC 5652, 3): SEQUENCE { contentType OID, [0] EXPLICIT content }."""
    content_type, wrapped = _children(content_info, SEQUENCE, 2)
    if _oid(content_type) != SIGNED_DATA:
        raise _Unreadable
    (signed_data,) = _children(wrapped, BUILT_0, 1)
    _children(signed_data, SEQUENCE, SIGNED_DATA_PARTS)
    return signed_data


def _signer_info(signed_data: "_Element") -> "_Element":
    """The first SignerInfo of a SignedData (RFC 5652, 5.1): signerInfos is the SET that ends it."""
    (signer,) = _children(signed_data.children[-1], SET, 1)
    _children(signer, SEQUENCE, 2)  # version, sid…
    return signer


def _signer_certificate(signed_data: "_Element", signer: "_Element") -> "_Element":
    """The certificate of whoever made a SignerInfo, among those its SignedData comes with (RFC 5652, 5.1 and 5.3).

    The SignerInfo names it (sid) by its issuer and serial number, or by its subject key identifier ([0]). A certificate
    it does not name is never taken, even alone: it might be another's.
    """
    sid = signer.children[1]
    for certificate in _certificates(signed_data):
        try:
            if _names_certificate(sid, certificate):
                return certificate
        except _Unreadable:
            continue  # One that cannot be read cannot be told to be the signer's.
    raise _Unreadable


def _certificates(signed_data: "_Element") -> list["_Element"]:
    """The X.509 certificates a SignedData comes with: [0] IMPLICIT SET, after encapContentInfo; others are left out."""
    for child in signed_data.children[3:-1]:
        if child.tag == BUILT_0:
            return [certificate for certificate in child.children if certificate.tag == SEQUENCE]
    return []


def _names_certificate(sid: "_Element", certificate: "_Element") -> bool:
    """Whether a SignerIdentifier names this certificate."""
    fields = _tbs_fields(certificate)
    if sid.tag == SEQUENCE:  # IssuerAndSerialNumber ::= SEQUENCE { issuer Name, serialNumber INTEGER }
        issuer, serial = _children(sid, SEQUENCE, 2)
        return issuer.raw == fields.issuer.raw and _check(serial, INTEGER).content == fields.serial.content
    if sid.tag == PLAIN_0:  # [0] IMPLICIT SubjectKeyIdentifier, an OCTET STRING
        return sid.content == _subject_key_identifier(fields)
    return False


def _attributes(signer: "_Element", tag: int) -> dict[str, "_Element"]:
    """The signed ([0]) or unsigned ([1]) attributes of a SignerInfo, by type, each with its first value.

    Attribute ::= SEQUENCE { attrType OID, attrValues SET OF value } (RFC 5652, 5.3).
    """
    for child in signer.children[2:]:
        if child.tag == tag:
            attributes: dict[str, _Element] = {}
            for attribute in child.children:
                kind, values = _children(attribute, SEQUENCE, 2)
                if _check(values, SET).children:
                    attributes.setdefault(_oid(kind), values.children[0])
            return attributes
    return {}


def _stated_hash(contents: bytes, kind: str) -> tuple[str, bytes]:
    """The hash of what was signed, as a signature of this kind (/SubFilter) states it, after its algorithm's name.

    It cannot be read (_Unreadable) if the signature does not state it apart from its own value (it has no signed
    attributes), nor with an algorithm or a kind not known here.
    """
    signed_data = _signed_data(_parse(contents))
    signer = _signer_info(signed_data)
    if kind in DETACHED:  # The attribute message-digest, with the digestAlgorithm of the SignerInfo (RFC 5652, 11.2).
        stated = _attributes(signer, BUILT_0).get(MESSAGE_DIGEST)
        if stated is None:
            raise _Unreadable
        (algorithm,) = _children(_children(signer, SEQUENCE, 3)[2], SEQUENCE, 1)
        digest = _octets(stated)
    elif kind == SHA1_INSIDE:  # The content signed is the SHA-1 of the bytes covered.
        return "sha1", _octets(_encapsulated(signed_data))
    elif kind == DOCUMENT_TIMESTAMP:  # MessageImprint ::= SEQUENCE { hashAlgorithm, hashedMessage } (RFC 3161, 2.4.1)
        info = _children(_parse(_octets(_encapsulated(signed_data))), SEQUENCE, MESSAGE_IMPRINT_POSITION + 1)
        identifier, hashed = _children(info[MESSAGE_IMPRINT_POSITION], SEQUENCE, 2)
        (algorithm,) = _children(identifier, SEQUENCE, 1)
        digest = _octets(hashed)
    else:
        raise _Unreadable
    name = HASH_ALGORITHMS.get(_oid(algorithm))
    if name is None:
        raise _Unreadable
    return name, digest


def _encapsulated(signed_data: "_Element") -> "_Element":
    """What a SignedData holds: encapContentInfo ::= SEQUENCE { eContentType OID, [0] EXPLICIT OCTET STRING }."""
    _content_type, wrapped = _children(signed_data.children[2], SEQUENCE, 2)
    (octets,) = _children(wrapped, BUILT_0, 1)
    return octets


def _timestamp_of(signed_data: "_Element", signer: "_Element") -> Timestamp | None:
    """The timestamp a SignedData is, if it is a timestamp token; None if it holds something else.

    What it holds is then a TSTInfo ::= SEQUENCE { version, policy, messageImprint, serialNumber,
    genTime GeneralizedTime, … } (RFC 3161, 2.4.2).
    """
    (content_type,) = _children(signed_data.children[2], SEQUENCE, 1)
    if _oid(content_type) != TIMESTAMP_INFO:
        return None
    info = _children(_parse(_octets(_encapsulated(signed_data))), SEQUENCE, GEN_TIME_POSITION + 1)
    generated = _time(info[GEN_TIME_POSITION])
    if generated is None:
        raise _Unreadable
    authority = _optional(lambda: _certificate(_signer_certificate(signed_data, signer)))
    return Timestamp(generated, authority.holder if authority is not None else "")


def _timestamp_token(token: "_Element") -> Timestamp:
    """The timestamp a timestamp token gives: a ContentInfo holding a SignedData (RFC 3161, 2.4.2)."""
    signed_data = _signed_data(token)
    timestamp = _timestamp_of(signed_data, _signer_info(signed_data))
    if timestamp is None:
        raise _Unreadable
    return timestamp


# X.509 certificates (RFC 5280).


@dataclass(frozen=True)
class _TbsFields:
    """The parts of a certificate's TBSCertificate that are read (RFC 5280, 4.1)."""

    serial: "_Element"
    issuer: "_Element"
    validity: "_Element"
    subject: "_Element"
    extensions: "_Element | None"


def _tbs_fields(certificate: "_Element") -> _TbsFields:
    """Certificate ::= SEQUENCE { TBSCertificate, … }; TBSCertificate ::= SEQUENCE { [0] version OPTIONAL,
    serialNumber, signature, issuer, validity, subject, subjectPublicKeyInfo, …, [3] extensions OPTIONAL }.
    """  # noqa: D205 — the summary is the structure, too long for one line
    (tbs,) = _children(certificate, SEQUENCE, 1)
    _check(tbs, SEQUENCE)
    fields = tbs.children[1:] if tbs.children and tbs.children[0].tag == BUILT_0 else tbs.children
    if len(fields) < TBS_PARTS:
        raise _Unreadable
    return _TbsFields(
        serial=_check(fields[0], INTEGER),
        issuer=_check(fields[2], SEQUENCE),
        validity=_check(fields[3], SEQUENCE),
        subject=_check(fields[4], SEQUENCE),
        extensions=next((child for child in fields[TBS_PARTS:] if child.tag == BUILT_3), None),
    )


def _certificate(certificate: "_Element") -> Certificate:
    """What a certificate says of itself."""
    fields = _tbs_fields(certificate)
    subject, issuer = _name(fields.subject), _name(fields.issuer)
    starts, ends = _children(fields.validity, SEQUENCE, 2)  # Validity ::= SEQUENCE { notBefore, notAfter }
    return Certificate(
        holder=subject.get(COMMON_NAME) or subject.get(ORGANIZATION, ""),
        issuer=issuer.get(ORGANIZATION) or issuer.get(COMMON_NAME, ""),
        authority=issuer.get(COMMON_NAME) or issuer.get(ORGANIZATION, ""),
        valid_from=_time(starts),
        valid_until=_time(ends),
        serial_number=" ".join(f"{byte:02X}" for byte in _unsigned(fields.serial.content)),
        fingerprint=":".join(f"{byte:02X}" for byte in hashlib.sha256(certificate.raw).digest()),
    )


def _name(name: "_Element") -> dict[str, str]:
    """The attributes of a Name that are text, by type, the first of each (RFC 5280, 4.1.2.4).

    Name ::= SEQUENCE OF RelativeDistinguishedName; RelativeDistinguishedName ::= SET OF SEQUENCE { type OID, value }.
    """
    found: dict[str, str] = {}
    for relative in name.children:
        for pair in _check(relative, SET).children:
            kind, value = _children(pair, SEQUENCE, 2)
            read = _string(value)
            if read:
                found.setdefault(_oid(kind), read)
    return found


def _subject_key_identifier(fields: _TbsFields) -> bytes | None:
    """The subject key identifier of a certificate, if it has one (RFC 5280, 4.1 and 4.2.1.2).

    [3] EXPLICIT Extensions ::= SEQUENCE OF Extension; Extension ::= SEQUENCE { extnID OID, critical BOOLEAN DEFAULT
    FALSE, extnValue OCTET STRING }; the value of this one is itself an OCTET STRING.
    """
    if fields.extensions is None:
        return None
    (extensions,) = _children(fields.extensions, BUILT_3, 1)
    for extension in _check(extensions, SEQUENCE).children:
        (kind,) = _children(extension, SEQUENCE, 1)
        if _oid(kind) == SUBJECT_KEY_IDENTIFIER:
            value = _check(extension.children[-1], OCTET_STRING)
            return _check(_parse(value.content), OCTET_STRING).content
    return None


def _unsigned(integer: bytes) -> bytes:
    """An INTEGER's bytes without the zero that only keeps a large positive number from reading as negative."""
    return integer[1:] if len(integer) > 1 and integer[0] == 0 and integer[1] & 0x80 else integer


# ASN.1 values (X.690, 8; X.680).


def _oid(element: "_Element") -> str:
    """An OBJECT IDENTIFIER in its dotted form (X.690, 8.19): base-128 numbers, the first two joined in one."""
    content = _check(element, OBJECT_IDENTIFIER).content
    if not content or content[-1] & 0x80:
        raise _Unreadable
    numbers, value = [], 0
    for byte in content:
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            numbers.append(value)
            value = 0
    first = min(numbers[0] // 40, 2)
    return ".".join(str(number) for number in (first, numbers[0] - 40 * first, *numbers[1:]))


def _string(element: "_Element") -> str:
    """A text string, without the spaces around it; "" if it is not one or cannot be decoded."""
    encoding = STRING_ENCODINGS.get(element.tag)
    if encoding is None:
        return ""
    try:
        return element.content.decode(encoding).strip()
    except UnicodeDecodeError:
        return ""


def _time(element: "_Element") -> datetime | None:
    """A UTCTime or GeneralizedTime (X.680, 46 and 47) in its time zone; None if it is neither, or not a valid time.

    Without a time zone it is taken as UTC, as certificates and timestamps write it. Fractions of a second are left
    out.
    """
    written = _time_digits(element)
    if written is None:
        return None
    digits, zone = written
    try:
        return datetime(
            int(digits[0:4]),
            int(digits[4:6]),
            int(digits[6:8]),
            int(digits[8:10]),
            int(digits[10:12] or 0),
            int(digits[12:14] or 0),
            tzinfo=zone,
        )
    except ValueError:  # Such as a 13th month.
        return None


def _time_digits(element: "_Element") -> tuple[str, timezone] | None:
    """The digits of a time, from the year (YYYYMMDDHH[MM[SS]]), and its zone; None if it is not a time."""
    if element.tag not in {UTC_TIME, GENERALIZED_TIME}:
        return None
    try:
        split = _split_zone(element.content.decode("ascii"))
    except UnicodeDecodeError:
        return None
    if split is None:
        return None
    digits, zone = split
    digits = digits.split(".")[0].split(",")[0]
    if not digits.isdigit():
        return None
    if element.tag == UTC_TIME:
        year = int(digits[:2])
        digits = f"{1900 + year if year >= UTC_TIME_PIVOT else 2000 + year}{digits[2:]}"
    return (digits, zone) if len(digits) >= MIN_TIME_DIGITS else None


def _split_zone(written: str) -> tuple[str, timezone] | None:
    """Split a time into its digits and its zone (Z, +HHMM, -HHMM, or none for UTC); None if the zone is not valid."""
    if written.endswith("Z"):
        return written[:-1], UTC
    for sign in "+-":
        if sign in written:
            digits, offset = written.rsplit(sign, 1)
            if len(offset) != ZONE_DIGITS or not offset.isdigit():
                return None
            delta = timedelta(hours=int(offset[:2]), minutes=int(offset[2:]))
            if delta >= timedelta(days=1):
                return None
            return digits, timezone(-delta if sign == "-" else delta)
    return written, UTC


# The reader of ASN.1 BER and DER (X.690, 8.1).


class _Unreadable(Exception):  # noqa: N818 — a reason to leave a value empty, never an error shown
    """What is being read is not what it should be, or does not fit in its data."""


@dataclass(frozen=True)
class _Element:
    """An ASN.1 element, as a place in the data it was read from (so that reading it copies nothing).

    Attributes:
        tag: its identifier byte: its class, whether it is built of others, and its number.
        data: the data it was read from.
        start: where it starts, header included.
        value_start: where its value starts, after its header.
        end: where it ends, after its value (and, with an indefinite length, after the two zero bytes that end it).
        children: the elements it is built of, in order; none if it is not built of others.
    """

    tag: int
    data: bytes
    start: int
    value_start: int
    end: int
    children: list["_Element"]

    @property
    def raw(self) -> bytes:
        """The whole element as it is encoded, header included."""
        return self.data[self.start : self.end]

    @property
    def content(self) -> bytes:
        """The bytes of its value, if it is not built of others; empty if it is."""
        return b"" if self.children or self.tag & BUILT else self.data[self.value_start : self.end]


def _parse(data: bytes) -> _Element:
    """Read the first element of some data, with all it holds; what follows it (such as padding) is left out."""
    element, _end = _read_element(data, 0, len(data), 0)
    return element


def _read_element(data: bytes, start: int, limit: int, depth: int) -> tuple[_Element, int]:
    """Read the element that starts at a position, which must end before a limit; return it and the position after it.

    Its length is definite, as in DER and BER, or, for one built of others, indefinite, as BER allows: its elements
    then end with two zero bytes.
    """
    if depth > MAX_DEPTH or start + 2 > limit:
        raise _Unreadable
    tag = data[start]
    if tag & LONG_TAG_NUMBER == LONG_TAG_NUMBER:
        raise _Unreadable
    built = bool(tag & BUILT)
    if data[start + 1] == INDEFINITE_LENGTH:
        if not built:
            raise _Unreadable
        children, end = _read_until_end_of_contents(data, start + 2, limit, depth)
        return _Element(tag, data, start, start + 2, end, children), end
    value_start, length = _read_length(data, start + 1, limit)
    end = value_start + length
    if end > limit:
        raise _Unreadable
    children = []
    position = value_start
    while built and position < end:
        child, position = _read_element(data, position, end, depth + 1)
        children.append(child)
    return _Element(tag, data, start, value_start, end, children), end


def _read_length(data: bytes, position: int, limit: int) -> tuple[int, int]:
    """Read a definite length (X.690, 8.1.3): one byte below 0x80, or 0x80 plus how many bytes follow to say it.

    Return where the value starts and its length.
    """
    first = data[position]
    if first < INDEFINITE_LENGTH:
        return position + 1, first
    count = first - INDEFINITE_LENGTH
    if count > MAX_LENGTH_BYTES or position + 1 + count > limit:
        raise _Unreadable
    return position + 1 + count, int.from_bytes(data[position + 1 : position + 1 + count])


def _read_until_end_of_contents(data: bytes, position: int, limit: int, depth: int) -> tuple[list[_Element], int]:
    """Read the elements of one with an indefinite length, up to the two zero bytes that end them (X.690, 8.1.3.6).

    Return them, and the position after those two bytes.
    """
    children: list[_Element] = []
    while True:
        if position + len(END_OF_CONTENTS) > limit:
            raise _Unreadable
        if data[position : position + len(END_OF_CONTENTS)] == END_OF_CONTENTS:
            return children, position + len(END_OF_CONTENTS)
        child, position = _read_element(data, position, limit, depth + 1)
        children.append(child)


def _check(element: _Element, tag: int) -> _Element:
    """The element, if it has this tag."""
    if element.tag != tag:
        raise _Unreadable
    return element


def _children(element: _Element, tag: int, count: int) -> list[_Element]:
    """The first elements an element with this tag is built of, which must be at least this many."""
    if len(_check(element, tag).children) < count:
        raise _Unreadable
    return element.children[:count]


def _octets(element: _Element) -> bytes:
    """The bytes of an OCTET STRING, which BER may split into pieces inside a built one (X.690, 8.7)."""
    if element.tag == OCTET_STRING:
        return element.content
    if element.tag == BUILT_OCTET_STRING:
        return b"".join(_octets(piece) for piece in element.children)
    raise _Unreadable
