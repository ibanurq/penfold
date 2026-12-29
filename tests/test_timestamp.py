"""The timestamp of a signature: what is asked, what is answered, and signing with it."""

import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from penfold.document.signatures import Stamped, read_stamped
from penfold.errors import InvalidTimestampError, NoTimestampAnswerError, SigningError
from penfold.signing.cms import is_timestamp_good
from penfold.signing.signer import Signer, open_certificate_file
from penfold.signing.timestamp import TimestampQuery, try_server
from tests.sample_certificates import MadeCertificate, authority, certificate, gnutls, plain_file
from tests.sample_signatures import (
    AUTHORITY,
    SHA256,
    SIGNING_CERTIFICATE,
    SIGNING_TIME,
    TIMESTAMP_INFO,
    context,
    element,
    generalized_time,
    integer,
    octets,
    sequence,
    signed_data,
    signer_info,
    timestamp_token,
    utc_time,
    utf8,
)
from tests.test_signer import BEFORE, BEHIND, file_to_sign, put
from tests.timestamp_server import HAS_OPENSSL, TIME_STAMPING, TimestampAuthority, timestamp_authority

needs_openssl = pytest.mark.skipif(not HAS_OPENSSL, reason="openssl is not installed")

MOMENT = generalized_time("20261229103000Z")
VALUE = b"the value of a signature"
QUERY = TimestampQuery.of(VALUE)
GRANTED = sequence(integer(b"\0"))
# What a certificate may say that it is for (RFC 5280, 4.2.1.12).
MAIL = "1.3.6.1.5.5.7.3.4"
ANYTHING = "2.5.29.37.0"


def token(
    query: TimestampQuery = QUERY,
    algorithm: str = SHA256,
    nonce: bytes | None = QUERY.nonce,
    moment: bytes = MOMENT,
    **more: Any,
) -> bytes:
    """A timestamp that says it is that asked for in a query, though no one signs it; more, as in timestamp_token."""
    # Between the time and the nonce may come how exact it is and whether it says an order, and behind, who gives it.
    behind = [sequence(integer(b"\x01")), element(0x01, b"\xff")]
    if nonce is not None:
        behind.append(integer(nonce))
    behind.append(context(0, utf8("TSA")))
    return timestamp_token(moment, hashed=query.hashed, algorithm=algorithm, behind=behind, **more)


@pytest.fixture(scope="module")
def stamping(tmp_path_factory: pytest.TempPathFactory) -> TimestampAuthority:
    """What gives good timestamps."""
    return TimestampAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture
def ana(tmp_path: Path) -> Iterator[Signer]:
    """Ana Pérez's certificate, opened."""
    with open_certificate_file(plain_file(tmp_path / "ana.p12")) as opened:
        yield opened


# What is asked.


@needs_openssl
@pytest.mark.parametrize("first", [0x01, 0x0A, 0x7F])
def test_another_program_reads_the_query(tmp_path: Path, first: int) -> None:
    query = TimestampQuery(QUERY.hashed, bytes([first]) + QUERY.nonce[1:])
    (tmp_path / "query").write_bytes(query.encoded())
    command = ("openssl", "ts", "-query", "-in", "query", "-text")
    said = subprocess.run(command, cwd=tmp_path, check=True, capture_output=True, text=True).stdout
    assert "Hash Algorithm: sha256" in said
    assert "Certificate required: yes" in said
    # It writes the two digits of every byte, also when the first is a zero.
    assert f"Nonce: 0x{query.nonce.hex().upper()}" in said


def test_each_query_has_its_number() -> None:
    queries = [TimestampQuery.of(VALUE) for _count in range(1000)]
    assert len({query.nonce for query in queries}) == 1000
    assert all(0 < query.nonce[0] < 128 and len(query.encoded()) == 69 for query in queries)
    assert {query.hashed for query in queries} == {QUERY.hashed}


# What is answered.


def test_the_timestamp_asked_for_is_taken_as_it_is() -> None:
    for status in (b"\0", b"\1"):
        assert QUERY.token_in(sequence(sequence(integer(status)), token())) == token()


@pytest.mark.parametrize(
    "answer",
    [
        b"",
        b"<html>Sign in to this network</html>",
        integer(b"\0"),
        sequence(),
        GRANTED,
        sequence(GRANTED),
        sequence(sequence(integer(b"\2")), token()),
        sequence(sequence(integer(b"\2"))),
        sequence(GRANTED, sequence(integer(b"\0"))),
        sequence(GRANTED, token(TimestampQuery.of(b"another value"))),
        sequence(GRANTED, token(nonce=TimestampQuery.of(VALUE).nonce)),
        sequence(GRANTED, token(nonce=None)),
        sequence(GRANTED, token(algorithm="2.16.840.1.101.3.4.2.2")),
        sequence(GRANTED, token(algorithm="1.2.3")),
        # A signature of something that is not a timestamp.
        sequence(
            GRANTED, signed_data(certificates=[], signer=signer_info(AUTHORITY.issuer_and_serial()), content=token())
        ),
        sequence(GRANTED, token())[:-1],
        # An object identifier without end.
        sequence(GRANTED, sequence(element(0x06, b"\x81" * 5_000 + b"\x01"), context(0, sequence()))),
    ],
)
def test_what_is_not_the_timestamp_asked_for_is_not_taken(answer: bytes) -> None:
    with pytest.raises(InvalidTimestampError):
        QUERY.token_in(answer)


@pytest.mark.parametrize(
    "wrong",
    [
        {"version": b"\x02"},
        {"moment": generalized_time("20261329103000Z")},  # A 13th month.
        {"moment": utc_time("261229103000Z")},
        {"moment": octets(b"now")},
        {"says_certificate": None},
        {"says_certificate": SIGNING_TIME},
        {"signatures": 0},
        {"signatures": 2},
    ],
)
def test_a_timestamp_not_as_the_standard_asks_is_not_taken(wrong: dict[str, Any]) -> None:
    """Other programs would not take it in the signature."""
    with pytest.raises(InvalidTimestampError, match="standard"):
        QUERY.token_in(sequence(GRANTED, token(**wrong)))


def test_what_a_timestamp_says_it_is_of() -> None:
    assert read_stamped(token()) == Stamped("sha256", QUERY.hashed, QUERY.nonce)
    assert read_stamped(token(says_certificate=SIGNING_CERTIFICATE)) == read_stamped(token())
    assert read_stamped(timestamp_token(MOMENT, indefinite=True)) == Stamped("sha256", bytes(32), None)
    assert read_stamped(b"nothing") is None


# Who signs it.


@needs_openssl
@pytest.mark.parametrize("kind", ["rsa", "p-256"])
def test_a_timestamp_has_to_be_signed(tmp_path: Path, kind: str) -> None:
    authority_of_timestamps = TimestampAuthority(tmp_path, timestamp_authority(kind=kind))
    made = QUERY.token_in(authority_of_timestamps.answer(QUERY.encoded()))
    assert is_timestamp_good(gnutls(), made)
    # Changing a byte of what it says, or of the signature, which is at the end.
    for place in (made.index(QUERY.hashed), len(made) - 5):
        changed = bytearray(made)
        changed[place] ^= 1
        assert not is_timestamp_good(gnutls(), bytes(changed))
    assert not is_timestamp_good(gnutls(), token())
    assert not is_timestamp_good(gnutls(), b"nothing")


@needs_openssl
@pytest.mark.parametrize(
    ("made", "is_good"),
    [
        (timestamp_authority, True),
        (lambda: timestamp_authority(MAIL), False),
        (lambda: timestamp_authority(ANYTHING), False),
        (lambda: timestamp_authority(TIME_STAMPING, MAIL), False),
        (lambda: timestamp_authority(is_critical=False), False),
        (lambda: timestamp_authority(says_purpose=False), False),
    ],
)
def test_only_a_certificate_for_that_stamps(tmp_path: Path, made: Callable[[], MadeCertificate], is_good: bool) -> None:
    """Not one for signing mail, for anything, also for mail, that says it as if it did not matter, or does not say."""
    (tmp_path / "certificate").write_bytes(made().as_text())
    (tmp_path / "said").write_bytes(sequence(integer(b"\1"), MOMENT))
    files = ("-in", "said", "-signer", "certificate", "-outform", "DER", "-out", "token")
    command = ("openssl", "cms", "-sign", "-binary", "-nodetach", "-econtent_type", TIMESTAMP_INFO, *files)
    subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)
    assert is_timestamp_good(gnutls(), (tmp_path / "token").read_bytes()) == is_good


# Signing with it.


@needs_openssl
@pytest.mark.parametrize("kind", ["rsa", "p-256"])
def test_a_signature_goes_with_its_timestamp(kind: str, tmp_path: Path, stamping: TimestampAuthority) -> None:
    room = file_to_sign(tmp_path / "file")
    with open_certificate_file(plain_file(tmp_path / "ana.p12", certificate(kind))) as opened:
        signature = opened.sign(room, stamping.answer)
        put(room, signature)
        assert opened.is_signed(room)
    top = authority().authorities[0].encoded()
    trusted = tmp_path / "trusted.pem"
    trusted.write_bytes(subprocess.run(["openssl", "x509"], input=top, capture_output=True, check=True).stdout)
    (tmp_path / "signature").write_bytes(signature)
    (tmp_path / "covered").write_bytes(BEFORE + BEHIND)
    files = ("-in", "signature", "-content", "covered", "-CAfile", trusted, "-out", "read")
    command = ("openssl", "cms", "-verify", "-cades", "-binary", "-inform", "DER", "-purpose", "any", *files)
    subprocess.run(command, cwd=tmp_path, capture_output=True, check=True)


@needs_openssl
def test_another_timestamp_is_not_put_in_a_signature(ana: Signer, tmp_path: Path, stamping: TimestampAuthority) -> None:
    """Neither one of something else, nor one that no one signs; the certificate can still sign."""
    room = file_to_sign(tmp_path / "file")

    def not_signed(query: bytes) -> bytes:
        answer = bytearray(stamping.answer(query))
        answer[-5] ^= 1
        return bytes(answer)

    def of_another(_query: bytes) -> bytes:
        return stamping.answer(TimestampQuery.of(b"another").encoded())

    for ask in (not_signed, of_another):
        with pytest.raises(InvalidTimestampError):
            ana.sign(room, ask)
    put(room, ana.sign(room))
    assert ana.is_signed(room)


def no_answer(_query: bytes) -> bytes:
    raise NoTimestampAnswerError


def test_without_an_answer_it_is_not_signed(ana: Signer, tmp_path: Path) -> None:
    room = file_to_sign(tmp_path / "file")
    with pytest.raises(NoTimestampAnswerError):
        ana.sign(room, no_answer)
    put(room, ana.sign(room))
    assert ana.is_signed(room)


# A server that is going to be added.


@needs_openssl
def test_a_server_is_tried(stamping: TimestampAuthority) -> None:
    asked: list[bytes] = []

    def ask(query: bytes) -> bytes:
        asked.append(query)
        return stamping.answer(query)

    try_server(ask)
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("ask", "error"),
    [
        (no_answer, NoTimestampAnswerError),
        (lambda _query: b"<html>", InvalidTimestampError),
        # What it says is right, but no one signs it.
        (
            lambda query: sequence(GRANTED, token(TimestampQuery(query[24:56], query[58:66]), nonce=query[58:66])),
            InvalidTimestampError,
        ),
    ],
)
def test_a_server_that_does_not_do_is_told(ask: Callable[[bytes], bytes], error: type[SigningError]) -> None:
    with pytest.raises(error):
        try_server(ask)
