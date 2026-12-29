"""Reading ASN.1 (ITU-T X.680), as signatures and certificates are written: BER and DER (X.690).

What is read comes from others: a PDF, a file or a server. The reader checks every length against the data, limits how
deep it goes, and stops at anything that is not as it should be (Unreadable).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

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
# The largest number read in an object identifier. The largest in use, those made of a UUID (X.667), take half its bits;
# one without end, made on purpose, would take minutes to read.
LARGEST_IDENTIFIER_NUMBER = (1 << 256) - 1


# The reader of ASN.1 BER and DER (X.690, 8.1).


class Unreadable(Exception):  # noqa: N818 — a reason to leave a value empty, never an error shown
    """What is being read is not what it should be, or does not fit in its data."""


@dataclass(frozen=True)
class Element:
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
    children: list["Element"]

    @property
    def raw(self) -> bytes:
        """The whole element as it is encoded, header included."""
        return self.data[self.start : self.end]

    @property
    def content(self) -> bytes:
        """The bytes of its value, if it is not built of others; empty if it is."""
        return b"" if self.children or self.tag & BUILT else self.data[self.value_start : self.end]


def parse(data: bytes) -> Element:
    """Read the first element of some data, with all it holds; what follows it (such as padding) is left out."""
    element, _end = _read_element(data, 0, len(data), 0)
    return element


def _read_element(data: bytes, start: int, limit: int, depth: int) -> tuple[Element, int]:
    """Read the element that starts at a position, which must end before a limit; return it and the position after it.

    Its length is definite, as in DER and BER, or, for one built of others, indefinite, as BER allows: its elements
    then end with two zero bytes.
    """
    if depth > MAX_DEPTH or start + 2 > limit:
        raise Unreadable
    tag = data[start]
    if tag & LONG_TAG_NUMBER == LONG_TAG_NUMBER:
        raise Unreadable
    built = bool(tag & BUILT)
    if data[start + 1] == INDEFINITE_LENGTH:
        if not built:
            raise Unreadable
        children, end = _read_until_end_of_contents(data, start + 2, limit, depth)
        return Element(tag, data, start, start + 2, end, children), end
    value_start, length = _read_length(data, start + 1, limit)
    end = value_start + length
    if end > limit:
        raise Unreadable
    children = []
    position = value_start
    while built and position < end:
        child, position = _read_element(data, position, end, depth + 1)
        children.append(child)
    return Element(tag, data, start, value_start, end, children), end


def _read_length(data: bytes, position: int, limit: int) -> tuple[int, int]:
    """Read a definite length (X.690, 8.1.3): one byte below 0x80, or 0x80 plus how many bytes follow to say it.

    Return where the value starts and its length.
    """
    first = data[position]
    if first < INDEFINITE_LENGTH:
        return position + 1, first
    count = first - INDEFINITE_LENGTH
    if count > MAX_LENGTH_BYTES or position + 1 + count > limit:
        raise Unreadable
    return position + 1 + count, int.from_bytes(data[position + 1 : position + 1 + count])


def _read_until_end_of_contents(data: bytes, position: int, limit: int, depth: int) -> tuple[list[Element], int]:
    """Read the elements of one with an indefinite length, up to the two zero bytes that end them (X.690, 8.1.3.6).

    Return them, and the position after those two bytes.
    """
    children: list[Element] = []
    while True:
        if position + len(END_OF_CONTENTS) > limit:
            raise Unreadable
        if data[position : position + len(END_OF_CONTENTS)] == END_OF_CONTENTS:
            return children, position + len(END_OF_CONTENTS)
        child, position = _read_element(data, position, limit, depth + 1)
        children.append(child)


def check(element: Element, tag: int) -> Element:
    """The element, if it has this tag."""
    if element.tag != tag:
        raise Unreadable
    return element


def children_of(element: Element, tag: int, count: int) -> list[Element]:
    """The first elements an element with this tag is built of, which must be at least this many."""
    if len(check(element, tag).children) < count:
        raise Unreadable
    return element.children[:count]


def octets(element: Element) -> bytes:
    """The bytes of an OCTET STRING, which BER may split into pieces inside a built one (X.690, 8.7)."""
    if element.tag == OCTET_STRING:
        return element.content
    if element.tag == BUILT_OCTET_STRING:
        return b"".join(octets(piece) for piece in element.children)
    raise Unreadable


# ASN.1 values (X.690, 8; X.680).


def object_identifier(element: "Element") -> str:
    """An OBJECT IDENTIFIER in its dotted form (X.690, 8.19): base-128 numbers, the first two joined in one."""
    content = check(element, OBJECT_IDENTIFIER).content
    if not content or content[-1] & 0x80:
        raise Unreadable
    numbers, value = [], 0
    for byte in content:
        value = (value << 7) | (byte & 0x7F)
        if value > LARGEST_IDENTIFIER_NUMBER:
            raise Unreadable
        if not byte & 0x80:
            numbers.append(value)
            value = 0
    first = min(numbers[0] // 40, 2)
    return ".".join(str(number) for number in (first, numbers[0] - 40 * first, *numbers[1:]))


def text_of(element: "Element") -> str:
    """A text string, without the spaces around it; "" if it is not one or cannot be decoded."""
    encoding = STRING_ENCODINGS.get(element.tag)
    if encoding is None:
        return ""
    try:
        return element.content.decode(encoding).strip()
    except UnicodeDecodeError:
        return ""


def time_of(element: "Element") -> datetime | None:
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


def _time_digits(element: "Element") -> tuple[str, timezone] | None:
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


def unsigned(integer: bytes) -> bytes:
    """An INTEGER's bytes without the zero that only keeps a large positive number from reading as negative."""
    return integer[1:] if len(integer) > 1 and integer[0] == 0 and integer[1] & 0x80 else integer
