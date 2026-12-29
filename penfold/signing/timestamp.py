"""The timestamp of a signature (RFC 3161): what a server is asked, and reading and checking what it answers.

A timestamp says that something existed at a time: here, the value of a signature. A server signs it, given only the
hash of that value. What it answers is not trusted: it has to be a timestamp of that hash, made for this query, and
signed with a certificate that is for making timestamps. Whether to trust that certificate is not looked at, as with
any other: that is up to whoever checks the signature.

Penfold connects in penfold/network/: here, a server is only something that answers queries.
"""

import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Self

from penfold.document.asn1 import INTEGER, SEQUENCE, Unreadable, check, children_of, parse
from penfold.document.signatures import read_stamped
from penfold.errors import InvalidTimestampError
from penfold.signing.process import SigningProcess

# What sends a query to a server and gives its answer. It raises NoTimestampAnswerError or InvalidTimestampError.
AskServer = Callable[[bytes], bytes]

# The query (DER, ITU-T X.690), whose parts have always the same length: TimeStampReq ::= SEQUENCE { version 1,
# messageImprint SEQUENCE { SEQUENCE { SHA-256, NULL }, OCTET STRING }, nonce INTEGER, certReq TRUE }.
QUERY_START = bytes.fromhex("3043 020101 3031 300D 0609 608648016503040201 0500 0420")
QUERY_NONCE = bytes.fromhex("0208")
QUERY_END = bytes.fromhex("0101FF")
HASH_ALGORITHM = "sha256"
# The number that says which query is answered, in bytes. The first is from 1 to 127, so that it is written as a
# positive number, and with no byte too many.
NONCE_LENGTH = 8
HIGHEST_FIRST_BYTE = 127
# What an answer says of the query (PKIStatus): it was granted, as it was asked or with changes.
GRANTED = frozenset({0, 1})
# How long the process apart may take to check a timestamp, in seconds.
CHECKING_WAIT = 60


@dataclass(frozen=True)
class TimestampQuery:
    """The timestamp asked for: of what hash (SHA-256), and the number of this query, made up at random."""

    hashed: bytes
    nonce: bytes

    @classmethod
    def of(cls, value: bytes) -> Self:
        """Ask for the timestamp of a value."""
        first = 1 + secrets.randbelow(HIGHEST_FIRST_BYTE)
        return cls(hashlib.sha256(value).digest(), bytes([first]) + secrets.token_bytes(NONCE_LENGTH - 1))

    def encoded(self) -> bytes:
        """The query, as it is sent."""
        return QUERY_START + self.hashed + QUERY_NONCE + self.nonce + QUERY_END

    def token_in(self, answer: bytes) -> bytes:
        """The timestamp an answer brings (a TimeStampToken), if it is the one asked for; who signs it is not checked.

        Raises:
            InvalidTimestampError: it is not that, or there is none.
        """
        try:
            token = _token(answer)
        except Unreadable as error:
            message = "the server answers with something that is not a timestamp"
            raise InvalidTimestampError(message) from error
        stamped = read_stamped(token)
        if stamped is None:
            message = "the timestamp is not as the standard asks"
            raise InvalidTimestampError(message)
        if (stamped.algorithm, stamped.hashed) != (HASH_ALGORITHM, self.hashed):
            message = "the timestamp is not that of what was sent"
            raise InvalidTimestampError(message)
        if stamped.nonce != self.nonce:
            message = "the timestamp is not that of this query"
            raise InvalidTimestampError(message)
        return token


def _token(answer: bytes) -> bytes:
    """The timestamp in an answer: TimeStampResp ::= SEQUENCE { PKIStatusInfo, TimeStampToken OPTIONAL }, where
    PKIStatusInfo ::= SEQUENCE { status INTEGER, … }.

    Raises:
        InvalidTimestampError: the server does not give it.
        Unreadable: it is not such an answer.
    """  # noqa: D205 (the summary does not fit in one line)
    response = check(parse(answer), SEQUENCE)
    (status_info,) = children_of(response, SEQUENCE, 1)
    (status,) = children_of(status_info, SEQUENCE, 1)
    said = int.from_bytes(check(status, INTEGER).content)
    if said not in GRANTED:
        message = f"the server refuses to give a timestamp ({said})"
        raise InvalidTimestampError(message)
    _status_info, token = children_of(response, SEQUENCE, 2)
    return token.raw


def try_server(ask: AskServer) -> None:
    """Have a server give a timestamp, of something made up, to see whether it does: it is then thrown away.

    Raises:
        NoTimestampAnswerError: it does not answer.
        InvalidTimestampError: what it gives is not a good timestamp.
        SigningError: it could not be checked.
    """
    query = TimestampQuery.of(secrets.token_bytes(hashlib.sha256().digest_size))
    token = query.token_in(ask(query.encoded()))
    with SigningProcess() as process:
        answer = process.ask({"action": "check-timestamp", "token": token.hex()}, CHECKING_WAIT)
    if answer["good"] is not True:
        raise InvalidTimestampError
