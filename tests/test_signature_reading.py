"""Reading what the digital signatures of a PDF say (signatures.py), without checking them."""

import hashlib
import random
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pikepdf
import pytest

from penfold.document import signatures
from penfold.document.asn1 import Unreadable, object_identifier, parse
from penfold.document.document import OpenDocument
from penfold.document.signatures import Certificate, Signature, Timestamp, read_signatures
from tests.sample_pdfs import make_pdf, make_signed_pdf
from tests.sample_signatures import (
    SIGNING_TIME,
    TIMESTAMP_TOKEN,
    SampleCertificate,
    attribute,
    bmp,
    context,
    element,
    generalized_time,
    integer,
    make_pdf_with_signatures,
    name,
    oid,
    sequence,
    set_of,
    signed_data,
    signer_info,
    simple_signature,
    timestamp_token,
    utc_time,
    utf8,
)

ONE_HOUR = timezone(timedelta(hours=1))


def read(tmp_path: Path, *dictionaries: Mapping[str, pikepdf.Object]) -> list[Signature]:
    """The signatures of a PDF with these signature dictionaries."""
    with pikepdf.open(make_pdf_with_signatures(tmp_path / "signed.pdf", *dictionaries)) as pdf:
        return read_signatures(pdf)


def read_one(tmp_path: Path, contents: bytes, **entries: pikepdf.Object) -> Signature:
    """The signature of a PDF with one, whose /Contents are these bytes, padded with zeros as signers leave them."""
    [signature] = read(tmp_path, {"Contents": pikepdf.String(contents + bytes(64)), **entries})
    return signature


def test_a_signature_says_who_signed_when_why_and_where(tmp_path: Path) -> None:
    signature = read_one(
        tmp_path,
        simple_signature(),
        M=pikepdf.String("D:20261211090514+01'00'"),
        Reason=pikepdf.String("Conformidad"),
        Location=pikepdf.String("Vitoria-Gasteiz"),
    )
    assert signature.name == "Ana Pérez"
    assert signature.signed_at == datetime(2026, 12, 11, 9, 5, 14, tzinfo=ONE_HOUR)
    assert signature.reason == "Conformidad"
    assert signature.location == "Vitoria-Gasteiz"
    assert signature.timestamp is None


def test_the_certificate_says_whom_it_was_given_to_and_by_whom(tmp_path: Path) -> None:
    certificate = SampleCertificate()
    signature = read_one(tmp_path, simple_signature(certificate))
    assert signature.certificate == Certificate(
        holder="Ana Pérez",
        issuer="Entidad de prueba",  # its organization, rather than its common name
        authority="CA de prueba",  # its common name, rather than its organization
        valid_from=datetime(2025, 3, 3, tzinfo=UTC),
        valid_until=datetime(2029, 3, 3, tzinfo=UTC),
        serial_number="5A 3F 0C",
        fingerprint=":".join(f"{byte:02X}" for byte in hashlib.sha256(certificate.encoded()).digest()),
    )


def test_without_an_organization_the_issuer_is_its_common_name(tmp_path: Path) -> None:
    certificate = SampleCertificate(issuer=name(utf8("CA de prueba")))
    certificate_read = read_one(tmp_path, simple_signature(certificate)).certificate
    assert certificate_read is not None
    assert certificate_read.issuer == "CA de prueba"


def test_without_a_common_name_the_holder_is_its_organization(tmp_path: Path) -> None:
    certificate = SampleCertificate(subject=name(organization=utf8("Ayuntamiento")))
    assert read_one(tmp_path, simple_signature(certificate)).name == "Ayuntamiento"


def test_names_in_two_byte_characters_are_read(tmp_path: Path) -> None:
    certificate = SampleCertificate(subject=name(bmp("Iñaki Ibáñez")))
    assert read_one(tmp_path, simple_signature(certificate)).name == "Iñaki Ibáñez"


def test_the_zero_that_keeps_a_serial_number_positive_is_not_shown(tmp_path: Path) -> None:
    certificate = SampleCertificate(serial=b"\x00\x9c\x21")
    certificate_read = read_one(tmp_path, simple_signature(certificate)).certificate
    assert certificate_read is not None
    assert certificate_read.serial_number == "9C 21"


def test_the_signers_certificate_is_the_one_it_names_among_others(tmp_path: Path) -> None:
    signer = SampleCertificate()
    authority = SampleCertificate(subject=name(utf8("CA de prueba")), serial=b"\x01")
    contents = signed_data(
        certificates=[authority.encoded(), signer.encoded()], signer=signer_info(signer.issuer_and_serial())
    )
    assert read_one(tmp_path, contents).name == "Ana Pérez"


def test_the_signers_certificate_may_be_named_by_its_key_identifier(tmp_path: Path) -> None:
    signer = SampleCertificate(key_identifier=b"\x11\x22\x33")
    other = SampleCertificate(subject=name(utf8("Otra persona")), key_identifier=b"\x44\x55\x66")
    signers_key = b"\x80\x03\x11\x22\x33"  # [0] IMPLICIT SubjectKeyIdentifier
    contents = signed_data(certificates=[other.encoded(), signer.encoded()], signer=signer_info(signers_key))
    assert read_one(tmp_path, contents).name == "Ana Pérez"


def test_a_certificate_the_signature_does_not_name_is_not_taken_even_alone(tmp_path: Path) -> None:
    contents = signed_data(certificates=[SampleCertificate().encoded()], signer=signer_info(b"\x80\x01\x99"))
    signature = read_one(tmp_path, contents, Name=pikepdf.String("Según el PDF"))
    assert signature.certificate is None
    assert signature.name == "Según el PDF"


def test_without_a_certificate_the_name_is_the_one_in_the_pdf(tmp_path: Path) -> None:
    signature = read_one(tmp_path, b"not a signature", Name=pikepdf.String("Ana Pérez"))
    assert signature == Signature(
        name="Ana Pérez", signed_at=None, timestamp=None, reason="", location="", certificate=None
    )


def test_without_m_the_signing_time_inside_the_signature_is_taken(tmp_path: Path) -> None:
    contents = simple_signature(signed_attributes=[attribute(SIGNING_TIME, utc_time("261211080514Z"))])
    assert read_one(tmp_path, contents).signed_at == datetime(2026, 12, 11, 8, 5, 14, tzinfo=UTC)


def test_m_comes_before_the_signing_time_inside_the_signature(tmp_path: Path) -> None:
    contents = simple_signature(signed_attributes=[attribute(SIGNING_TIME, utc_time("261211080514Z"))])
    signature = read_one(tmp_path, contents, M=pikepdf.String("D:20261211090000+01'00'"))
    assert signature.signed_at == datetime(2026, 12, 11, 9, tzinfo=ONE_HOUR)


def test_the_timestamp_says_when_and_who_issued_it(tmp_path: Path) -> None:
    token = timestamp_token(generalized_time("20261211080526.539Z"))
    signature = read_one(tmp_path, simple_signature(unsigned_attributes=[attribute(TIMESTAMP_TOKEN, token)]))
    # The holder of its certificate: whoever gave them that certificate did not issue the timestamp.
    assert signature.timestamp == Timestamp(datetime(2026, 12, 11, 8, 5, 26, tzinfo=UTC), "tsa.example")


def test_a_timestamp_whose_certificate_is_not_there_has_no_issuer(tmp_path: Path) -> None:
    token = timestamp_token(generalized_time("20261211080526Z"), with_certificate=False)
    contents = simple_signature(unsigned_attributes=[attribute(TIMESTAMP_TOKEN, token)])
    assert read_one(tmp_path, contents).timestamp == Timestamp(datetime(2026, 12, 11, 8, 5, 26, tzinfo=UTC), "")


def test_a_document_timestamp_is_a_timestamp(tmp_path: Path) -> None:
    contents = timestamp_token(generalized_time("20261211080526Z"))
    signature = read_one(tmp_path, contents, SubFilter=pikepdf.Name("/ETSI.RFC3161"))
    assert signature.timestamp == Timestamp(datetime(2026, 12, 11, 8, 5, 26, tzinfo=UTC), "tsa.example")
    assert signature.name == "tsa.example"


def test_a_signature_with_indefinite_lengths_is_read_as_one_with_definite_lengths(tmp_path: Path) -> None:
    def signature(*, indefinite: bool) -> bytes:
        token = timestamp_token(generalized_time("20261211080526Z"), indefinite=indefinite)
        return simple_signature(unsigned_attributes=[attribute(TIMESTAMP_TOKEN, token)], indefinite=indefinite)

    assert signature(indefinite=True) != signature(indefinite=False)
    assert read_one(tmp_path, signature(indefinite=True)) == read_one(tmp_path, signature(indefinite=False))


def test_an_unreadable_timestamp_loses_only_the_timestamp(tmp_path: Path) -> None:
    contents = simple_signature(unsigned_attributes=[attribute(TIMESTAMP_TOKEN, sequence(integer(b"\x01")))])
    signature = read_one(tmp_path, contents)
    assert signature.timestamp is None
    assert signature.name == "Ana Pérez"


@pytest.mark.parametrize(
    ("written", "read_as"),
    [
        (utc_time("491231235959Z"), datetime(2049, 12, 31, 23, 59, 59, tzinfo=UTC)),
        (utc_time("500101000000Z"), datetime(1950, 1, 1, tzinfo=UTC)),
        (utc_time("2612110805Z"), datetime(2026, 12, 11, 8, 5, tzinfo=UTC)),
        (generalized_time("20261211090526+0100"), datetime(2026, 12, 11, 9, 5, 26, tzinfo=ONE_HOUR)),
        (generalized_time("20261211080526,25"), datetime(2026, 12, 11, 8, 5, 26, tzinfo=UTC)),
        (generalized_time("20261311080526Z"), None),  # a 13th month
        (generalized_time("20261211080526+25"), None),  # a zone cut short
        (generalized_time("20261211080526+2500"), None),  # a zone a day or more away
        (generalized_time("2026121108"), datetime(2026, 12, 11, 8, tzinfo=UTC)),
        (generalized_time("20261211"), None),  # no hour
        (utf8("20261211080526Z"), None),  # not a time
    ],
)
def test_certificate_times_are_read_as_written(tmp_path: Path, written: bytes, read_as: datetime | None) -> None:
    certificate = SampleCertificate(not_before=written)
    certificate_read = read_one(tmp_path, simple_signature(certificate)).certificate
    assert certificate_read is not None
    assert certificate_read.valid_from == read_as


def test_signatures_come_in_the_order_they_were_made(tmp_path: Path) -> None:
    def dictionary(signer: str, covered_end: int) -> dict[str, pikepdf.Object]:
        certificate = SampleCertificate(subject=name(utf8(signer)))
        return {
            "Contents": pikepdf.String(simple_signature(certificate)),
            "ByteRange": pikepdf.Array([0, 100, 200, covered_end - 200]),
        }

    second, first = dictionary("Segunda", 9000), dictionary("Primera", 5000)
    unknown = {"Contents": pikepdf.String(b""), "Name": pikepdf.String("Sin rango")}
    assert [signature.name for signature in read(tmp_path, unknown, second, first)] == [
        "Primera",
        "Segunda",
        "Sin rango",
    ]


def test_signatures_that_do_not_say_where_they_end_keep_the_order_of_the_form(tmp_path: Path) -> None:
    def dictionary(signer: str, byte_range: list[object]) -> dict[str, pikepdf.Object]:
        return {"Name": pikepdf.String(signer), "ByteRange": pikepdf.Array(byte_range)}

    names = [
        signature.name
        for signature in read(
            tmp_path,
            dictionary("Primera", [0, 10, 20, pikepdf.String("30")]),
            dictionary("Segunda", [0, 10, 20]),
            dictionary("Tercera", [0, 10, 20, 30]),
        )
    ]
    assert names == ["Tercera", "Primera", "Segunda"]


def test_a_signature_without_contents_says_only_what_its_dictionary_says(tmp_path: Path) -> None:
    [signature] = read(tmp_path, {"Name": pikepdf.String("Ana Pérez"), "M": pikepdf.String("D:20261211")})
    assert signature.name == "Ana Pérez"
    assert signature.signed_at == datetime(2026, 12, 11, tzinfo=UTC)
    assert signature.certificate is None


def test_a_name_that_cannot_be_decoded_is_left_out(tmp_path: Path) -> None:
    certificate = SampleCertificate(subject=name(b"\x0c\x02\xff\xfe", utf8("Ayuntamiento")))
    assert read_one(tmp_path, simple_signature(certificate)).name == "Ayuntamiento"


def test_a_signature_is_read_from_the_field_whose_parent_holds_it(tmp_path: Path) -> None:
    path = make_signed_pdf(tmp_path / "signed.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        widget = pdf.Root.AcroForm.Fields[0]
        parent = pdf.make_indirect(pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("Parent"), V=widget.V))
        widget.Parent = parent
        del widget.V, widget.T, widget.FT
        parent.Kids = pikepdf.Array([widget])
        pdf.Root.AcroForm.Fields = pikepdf.Array([parent])
        pdf.save(path)
    with pikepdf.open(path) as pdf:
        assert [signature.name for signature in read_signatures(pdf)] == ["Ana Pérez"]


def test_a_pdf_without_signatures_has_none(tmp_path: Path) -> None:
    with pikepdf.open(make_pdf(tmp_path / "plain.pdf")) as pdf:
        assert read_signatures(pdf) == []
    with pikepdf.open(make_signed_pdf(tmp_path / "to-sign.pdf", empty=True)) as pdf:
        assert read_signatures(pdf) == []


def test_an_open_document_knows_its_signatures(tmp_path: Path) -> None:
    contents = pikepdf.String(simple_signature())
    document = OpenDocument.open(make_pdf_with_signatures(tmp_path / "signed.pdf", {"Contents": contents}))
    assert [signature.name for signature in document.signatures] == ["Ana Pérez"]
    assert OpenDocument.open(make_pdf(tmp_path / "plain.pdf")).signatures == []


# Untrusted bytes: whatever a PDF holds, reading it raises nothing and leaves out what it cannot read.


def test_nesting_too_deep_is_not_read(tmp_path: Path) -> None:
    assert read_one(tmp_path, b"\x30\x80" * 10_000).certificate is None


@pytest.mark.parametrize(
    "contents",
    [
        b"",
        b"\x30",
        b"\x30\x85\xff\xff\xff\xff\xff",  # a length in five bytes
        b"\x30\x84\xff\xff\xff\xff",  # longer than the data
        b"\x04\x80\x00\x00",  # an indefinite length on what cannot hold others
        b"\x1f\x01\x00",  # a long tag number
        b"\x30\x80\x02\x01\x01",  # never ended
        sequence(context(0, b"\x06\x01\x80")),  # an object identifier cut short
    ],
)
def test_malformed_signatures_are_read_as_empty(tmp_path: Path, contents: bytes) -> None:
    signature = read_one(tmp_path, contents)
    assert signature.certificate is None
    assert signature.timestamp is None


@pytest.mark.parametrize("length", [100, 5_000, 1_000_000])
def test_an_object_identifier_without_end_is_not_read(tmp_path: Path, length: int) -> None:
    """Nor waited for: the longest would take minutes. What is not in its part of the signature is read."""
    endless = sequence(element(0x06, b"\x81" * length + b"\x01"), set_of(integer(b"\x01")))
    signed_at = attribute(SIGNING_TIME, utc_time("261211080514Z"))
    signature = read_one(tmp_path, simple_signature(signed_attributes=[endless, signed_at]))
    assert signature.certificate is not None
    assert signature.signed_at is None


def test_the_longest_object_identifiers_in_use_are_read() -> None:
    """Those made of a UUID."""
    longest = f"2.25.{(1 << 128) - 1}"
    assert object_identifier(parse(oid(longest))) == longest
    with pytest.raises(Unreadable):
        object_identifier(parse(oid(f"2.25.{1 << 256}")))


def test_damaged_signatures_never_raise() -> None:
    token = timestamp_token(generalized_time("20261211080526Z"), indefinite=True)
    whole = simple_signature(
        signed_attributes=[attribute(SIGNING_TIME, utc_time("261211080514Z"))],
        unsigned_attributes=[attribute(TIMESTAMP_TOKEN, token)],
        indefinite=True,
    )
    damaged = [whole[:length] for length in range(len(whole))]
    chance = random.Random(1711)
    for _ in range(3000):
        changed = bytearray(whole)
        for _ in range(chance.randint(1, 4)):
            changed[chance.randrange(len(changed))] = chance.randrange(256)
        damaged.append(bytes(changed))
    for contents in damaged:
        signatures._read_contents(pikepdf.String(contents))  # nothing but what it reads comes out of it
