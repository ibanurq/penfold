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

The signature bytes come from the PDF, so they are untrusted. Their reader (asn1.py) stops at anything that is not as it
should be (Unreadable): that part is then left empty, and nothing else is raised. Only the fields that hold a signature
are read (forms.signed_fields, which also decides that a PDF is signed).
"""

import dataclasses
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import pikepdf

from penfold.document.asn1 import (
    BUILT_0,
    BUILT_1,
    BUILT_3,
    GENERALIZED_TIME,
    INTEGER,
    MAX_DEPTH,
    OCTET_STRING,
    PLAIN_0,
    SEQUENCE,
    SET,
    Element,
    Unreadable,
    check,
    children_of,
    object_identifier,
    octets,
    parse,
    text_of,
    time_of,
    unsigned,
)
from penfold.document.forms import signed_fields
from penfold.document.pdf_values import date, text

# Object identifiers (OIDs) of what is read.
SIGNED_DATA = "1.2.840.113549.1.7.2"  # RFC 5652, 5.1
MESSAGE_DIGEST = "1.2.840.113549.1.9.4"  # RFC 5652, 11.2
SIGNING_TIME = "1.2.840.113549.1.9.5"  # RFC 5652, 11.3
TIMESTAMP_TOKEN = "1.2.840.113549.1.9.16.2.14"  # RFC 3161, appendix A
TIMESTAMP_INFO = "1.2.840.113549.1.9.16.1.4"  # RFC 3161, 2.4.2
# Which certificate signs, as a timestamp has to say (RFC 3161, 2.4.2), with SHA-1 or with another hash (RFC 5816).
SIGNING_CERTIFICATE = frozenset({"1.2.840.113549.1.9.16.2.12", "1.2.840.113549.1.9.16.2.47"})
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

# Elements a SignedData has at least: version, digestAlgorithms, encapContentInfo and signerInfos.
SIGNED_DATA_PARTS = 4
# Fields a TBSCertificate has at least, after its version: serialNumber, signature, issuer, validity, subject and
# subjectPublicKeyInfo; then come the optional ones.
TBS_PARTS = 6
# Where genTime is in a TSTInfo: after version, policy, messageImprint and serialNumber.
GEN_TIME_POSITION = 4
MESSAGE_IMPRINT_POSITION = 2
TIMESTAMP_VERSION = b"\x01"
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
class Stamped:
    """What a timestamp token says it is the timestamp of.

    Attributes:
        algorithm: the name in hashlib of the hash; "" if it is not known here.
        hashed: the hash of what is stamped.
        nonce: the number of the query it answers, as it is written; None if it says none.
    """

    algorithm: str
    hashed: bytes
    nonce: bytes | None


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
    return _optional(lambda: _certificate(parse(encoded)))


def read_stamped(token: bytes) -> Stamped | None:
    """What a timestamp token says it is the timestamp of; None if it is not one as RFC 3161 asks."""
    return _optional(lambda: _stamped(_signed_data(parse(token))))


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
        signed_data = _signed_data(parse(bytes(contents)))
        signer = _signer_info(signed_data)
    except Unreadable:
        return None, None, None
    certificate = _optional(lambda: _certificate(_signer_certificate(signed_data, signer)))
    signed_attributes = _optional(lambda: _attributes(signer, BUILT_0)) or {}
    time_attribute = signed_attributes.get(SIGNING_TIME)
    signing_time = None if time_attribute is None else time_of(time_attribute)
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
    except Unreadable:
        return None


# CMS (RFC 5652) and timestamps (RFC 3161).


def _signed_data(content_info: Element) -> Element:
    """The SignedData of a ContentInfo (RFC 5652, 3): SEQUENCE { contentType OID, [0] EXPLICIT content }."""
    content_type, wrapped = children_of(content_info, SEQUENCE, 2)
    if object_identifier(content_type) != SIGNED_DATA:
        raise Unreadable
    (signed_data,) = children_of(wrapped, BUILT_0, 1)
    children_of(signed_data, SEQUENCE, SIGNED_DATA_PARTS)
    return signed_data


def _signer_info(signed_data: Element) -> Element:
    """The first SignerInfo of a SignedData (RFC 5652, 5.1): signerInfos is the SET that ends it."""
    (signer,) = children_of(signed_data.children[-1], SET, 1)
    children_of(signer, SEQUENCE, 2)  # version, sid…
    return signer


def _signer_certificate(signed_data: Element, signer: Element) -> Element:
    """The certificate of whoever made a SignerInfo, among those its SignedData comes with (RFC 5652, 5.1 and 5.3).

    The SignerInfo names it (sid) by its issuer and serial number, or by its subject key identifier ([0]). A certificate
    it does not name is never taken, even alone: it might be another's.
    """
    sid = signer.children[1]
    for certificate in _certificates(signed_data):
        try:
            if _names_certificate(sid, certificate):
                return certificate
        except Unreadable:
            continue  # One that cannot be read cannot be told to be the signer's.
    raise Unreadable


def _certificates(signed_data: Element) -> list[Element]:
    """The X.509 certificates a SignedData comes with: [0] IMPLICIT SET, after encapContentInfo; others are left out."""
    for child in signed_data.children[3:-1]:
        if child.tag == BUILT_0:
            return [certificate for certificate in child.children if certificate.tag == SEQUENCE]
    return []


def _names_certificate(sid: Element, certificate: Element) -> bool:
    """Whether a SignerIdentifier names this certificate."""
    fields = _tbs_fields(certificate)
    if sid.tag == SEQUENCE:  # IssuerAndSerialNumber ::= SEQUENCE { issuer Name, serialNumber INTEGER }
        issuer, serial = children_of(sid, SEQUENCE, 2)
        return issuer.raw == fields.issuer.raw and check(serial, INTEGER).content == fields.serial.content
    if sid.tag == PLAIN_0:  # [0] IMPLICIT SubjectKeyIdentifier, an OCTET STRING
        return sid.content == _subject_key_identifier(fields)
    return False


def _attributes(signer: Element, tag: int) -> dict[str, Element]:
    """The signed ([0]) or unsigned ([1]) attributes of a SignerInfo, by type, each with its first value.

    Attribute ::= SEQUENCE { attrType OID, attrValues SET OF value } (RFC 5652, 5.3).
    """
    for child in signer.children[2:]:
        if child.tag == tag:
            attributes: dict[str, Element] = {}
            for attribute in child.children:
                kind, values = children_of(attribute, SEQUENCE, 2)
                if check(values, SET).children:
                    attributes.setdefault(object_identifier(kind), values.children[0])
            return attributes
    return {}


def _stated_hash(contents: bytes, kind: str) -> tuple[str, bytes]:
    """The hash of what was signed, as a signature of this kind (/SubFilter) states it, after its algorithm's name.

    It cannot be read (Unreadable) if the signature does not state it apart from its own value (it has no signed
    attributes), nor with an algorithm or a kind not known here.
    """
    signed_data = _signed_data(parse(contents))
    signer = _signer_info(signed_data)
    if kind in DETACHED:  # The attribute message-digest, with the digestAlgorithm of the SignerInfo (RFC 5652, 11.2).
        stated = _attributes(signer, BUILT_0).get(MESSAGE_DIGEST)
        if stated is None:
            raise Unreadable
        (algorithm,) = children_of(children_of(signer, SEQUENCE, 3)[2], SEQUENCE, 1)
        digest = octets(stated)
    elif kind == SHA1_INSIDE:  # The content signed is the SHA-1 of the bytes covered.
        return "sha1", octets(_encapsulated(signed_data))
    elif kind == DOCUMENT_TIMESTAMP:  # MessageImprint ::= SEQUENCE { hashAlgorithm, hashedMessage } (RFC 3161, 2.4.1)
        info = children_of(parse(octets(_encapsulated(signed_data))), SEQUENCE, MESSAGE_IMPRINT_POSITION + 1)
        identifier, hashed = children_of(info[MESSAGE_IMPRINT_POSITION], SEQUENCE, 2)
        (algorithm,) = children_of(identifier, SEQUENCE, 1)
        digest = octets(hashed)
    else:
        raise Unreadable
    name = HASH_ALGORITHMS.get(object_identifier(algorithm))
    if name is None:
        raise Unreadable
    return name, digest


def _encapsulated(signed_data: Element) -> Element:
    """What a SignedData holds: encapContentInfo ::= SEQUENCE { eContentType OID, [0] EXPLICIT OCTET STRING }."""
    _content_type, wrapped = children_of(signed_data.children[2], SEQUENCE, 2)
    (content,) = children_of(wrapped, BUILT_0, 1)
    return content


def _timestamp_of(signed_data: Element, signer: Element) -> Timestamp | None:
    """The timestamp a SignedData is, if it is a timestamp token; None if it holds something else.

    What it holds is then a TSTInfo ::= SEQUENCE { version, policy, messageImprint, serialNumber,
    genTime GeneralizedTime, … } (RFC 3161, 2.4.2).
    """
    (content_type,) = children_of(signed_data.children[2], SEQUENCE, 1)
    if object_identifier(content_type) != TIMESTAMP_INFO:
        return None
    info = children_of(parse(octets(_encapsulated(signed_data))), SEQUENCE, GEN_TIME_POSITION + 1)
    generated = time_of(info[GEN_TIME_POSITION])
    if generated is None:
        raise Unreadable
    authority = _optional(lambda: _certificate(_signer_certificate(signed_data, signer)))
    return Timestamp(generated, authority.holder if authority is not None else "")


def _stamped(signed_data: Element) -> Stamped:
    """What the timestamp token that a SignedData is says it stamps: of its TSTInfo, messageImprint and nonce.

    messageImprint ::= SEQUENCE { AlgorithmIdentifier, OCTET STRING }; nonce is the only INTEGER behind genTime.

    The timestamp of a signature already made is read as far as it can be (_timestamp_of). This one is about to go in
    one, and other programs would not take it if it is not as the standard asks (RFC 3161, 2.4.2): with one signature
    only, which says which certificate makes it, of the version there is, and with a time.
    """
    (content_type,) = children_of(signed_data.children[2], SEQUENCE, 1)
    signers = check(signed_data.children[-1], SET).children
    if object_identifier(content_type) != TIMESTAMP_INFO or len(signers) != 1:
        raise Unreadable
    if SIGNING_CERTIFICATE.isdisjoint(_attributes(signers[0], BUILT_0)):
        raise Unreadable
    info = parse(octets(_encapsulated(signed_data)))
    parts = children_of(info, SEQUENCE, GEN_TIME_POSITION + 1)
    if check(parts[0], INTEGER).content != TIMESTAMP_VERSION:
        raise Unreadable
    if time_of(check(parts[GEN_TIME_POSITION], GENERALIZED_TIME)) is None:
        raise Unreadable
    algorithm, hashed = children_of(parts[MESSAGE_IMPRINT_POSITION], SEQUENCE, 2)
    (named,) = children_of(algorithm, SEQUENCE, 1)
    nonces = [each.content for each in info.children[GEN_TIME_POSITION + 1 :] if each.tag == INTEGER]
    return Stamped(HASH_ALGORITHMS.get(object_identifier(named), ""), octets(hashed), nonces[0] if nonces else None)


def _timestamp_token(token: Element) -> Timestamp:
    """The timestamp a timestamp token gives: a ContentInfo holding a SignedData (RFC 3161, 2.4.2)."""
    signed_data = _signed_data(token)
    timestamp = _timestamp_of(signed_data, _signer_info(signed_data))
    if timestamp is None:
        raise Unreadable
    return timestamp


# X.509 certificates (RFC 5280).


@dataclass(frozen=True)
class _TbsFields:
    """The parts of a certificate's TBSCertificate that are read (RFC 5280, 4.1)."""

    serial: Element
    issuer: Element
    validity: Element
    subject: Element
    extensions: Element | None


def _tbs_fields(certificate: Element) -> _TbsFields:
    """Certificate ::= SEQUENCE { TBSCertificate, … }; TBSCertificate ::= SEQUENCE { [0] version OPTIONAL,
    serialNumber, signature, issuer, validity, subject, subjectPublicKeyInfo, …, [3] extensions OPTIONAL }.
    """  # noqa: D205 — the summary is the structure, too long for one line
    (tbs,) = children_of(certificate, SEQUENCE, 1)
    check(tbs, SEQUENCE)
    fields = tbs.children[1:] if tbs.children and tbs.children[0].tag == BUILT_0 else tbs.children
    if len(fields) < TBS_PARTS:
        raise Unreadable
    return _TbsFields(
        serial=check(fields[0], INTEGER),
        issuer=check(fields[2], SEQUENCE),
        validity=check(fields[3], SEQUENCE),
        subject=check(fields[4], SEQUENCE),
        extensions=next((child for child in fields[TBS_PARTS:] if child.tag == BUILT_3), None),
    )


def _certificate(certificate: Element) -> Certificate:
    """What a certificate says of itself."""
    fields = _tbs_fields(certificate)
    subject, issuer = _name(fields.subject), _name(fields.issuer)
    starts, ends = children_of(fields.validity, SEQUENCE, 2)  # Validity ::= SEQUENCE { notBefore, notAfter }
    return Certificate(
        holder=subject.get(COMMON_NAME) or subject.get(ORGANIZATION, ""),
        issuer=issuer.get(ORGANIZATION) or issuer.get(COMMON_NAME, ""),
        authority=issuer.get(COMMON_NAME) or issuer.get(ORGANIZATION, ""),
        valid_from=time_of(starts),
        valid_until=time_of(ends),
        serial_number=" ".join(f"{byte:02X}" for byte in unsigned(fields.serial.content)),
        fingerprint=":".join(f"{byte:02X}" for byte in hashlib.sha256(certificate.raw).digest()),
    )


def _name(name: Element) -> dict[str, str]:
    """The attributes of a Name that are text, by type, the first of each (RFC 5280, 4.1.2.4).

    Name ::= SEQUENCE OF RelativeDistinguishedName; RelativeDistinguishedName ::= SET OF SEQUENCE { type OID, value }.
    """
    found: dict[str, str] = {}
    for relative in name.children:
        for pair in check(relative, SET).children:
            kind, value = children_of(pair, SEQUENCE, 2)
            read = text_of(value)
            if read:
                found.setdefault(object_identifier(kind), read)
    return found


def _subject_key_identifier(fields: _TbsFields) -> bytes | None:
    """The subject key identifier of a certificate, if it has one (RFC 5280, 4.1 and 4.2.1.2).

    [3] EXPLICIT Extensions ::= SEQUENCE OF Extension; Extension ::= SEQUENCE { extnID OID, critical BOOLEAN DEFAULT
    FALSE, extnValue OCTET STRING }; the value of this one is itself an OCTET STRING.
    """
    if fields.extensions is None:
        return None
    (extensions,) = children_of(fields.extensions, BUILT_3, 1)
    for extension in check(extensions, SEQUENCE).children:
        (kind,) = children_of(extension, SEQUENCE, 1)
        if object_identifier(kind) == SUBJECT_KEY_IDENTIFIER:
            value = check(extension.children[-1], OCTET_STRING)
            return check(parse(value.content), OCTET_STRING).content
    return None
