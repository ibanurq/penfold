"""Plain values of a PDF (numbers, text, dates) that annotations, attachments and form fields share."""

import copy
import re
from collections.abc import Collection
from datetime import UTC, datetime, timedelta, timezone

import pikepdf

# What marks a text string as UTF-8 (PDF 2.0; ISO 32000-2, 7.9.2.2.1).
UTF8_MARK = b"\xef\xbb\xbf"
# A PDF date (7.9.4): D:YYYYMMDDHHmmSS, then Z or the offset from UTC (+HH'mm'); all but the year may be left out.
DATE = re.compile(r"(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(?:(Z)|([+-])(\d{2})'?(\d{2})?'?)?")


def number(value: object) -> float | None:
    """Return a PDF number as a float, or None if it is not a number."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def numbers(value: object) -> list[float] | None:
    """Return an array of numbers as floats, or None if it is not an array of numbers."""
    if not isinstance(value, pikepdf.Array):
        return None
    read = [number(value[index]) for index in range(len(value))]
    return None if None in read else [item or 0.0 for item in read]


def rectangle(value: object) -> tuple[float, float, float, float] | None:
    """Return a PDF rectangle (7.9.5) from its lowest corner to its highest, or None if it is not one."""
    read = numbers(value)
    if read is None or len(read) != 4:  # noqa: PLR2004 (two corners)
        return None
    left, bottom, right, top = read
    return (min(left, right), min(bottom, top), max(left, right), max(bottom, top))


def text(value: object) -> str:
    """Return a PDF text string without the spaces around it, or "" if it is not a string."""
    return decoded(value).strip() if isinstance(value, pikepdf.String) else ""


def decoded(value: pikepdf.String) -> str:
    """A PDF text string as it reads (7.9.2.2), with what cannot be read in it as U+FFFD, as pikepdf shows it.

    pikepdf fails on one that says it is UTF-8 and is not all UTF-8, as some programs write them: what can be read of
    it is read.
    """
    try:
        return str(value)
    except UnicodeDecodeError:
        return bytes(value).removeprefix(UTF8_MARK).decode("utf-8", errors="replace")


def date(value: object) -> datetime | None:
    """Return a PDF date (7.9.4), or None if it is not one; without an offset from UTC, it is taken as UTC."""
    found = DATE.match(text(value))
    if found is None:
        return None
    year, month, day, hour, minute, second, _z, sign, offset_hours, offset_minutes = found.groups()
    offset = timedelta(hours=int(offset_hours or 0), minutes=int(offset_minutes or 0))
    try:
        zone = timezone(-offset if sign == "-" else offset) if sign else UTC
        return datetime(
            int(year), int(month or 1), int(day or 1), int(hour or 0), int(minute or 0), int(second or 0), tzinfo=zone
        )
    except ValueError:  # Such as a 13th month, or an offset of a day or more.
        return None


def name(value: object) -> str:
    """Return a PDF name without its slash ("OpenArrow"), or "" if it is not a name."""
    return str(value)[1:] if isinstance(value, pikepdf.Name) else ""


def written_without(dictionary: pikepdf.Object, entries: Collection[str]) -> bytes:
    """A dictionary as it is written, but for some of its entries: what is an object apart in it, by its number."""
    kept = copy.copy(dictionary)
    for entry in entries:
        if entry in kept:
            del kept[entry]
    return kept.unparse(resolved=True)


def pdf_date(moment: datetime | None) -> pikepdf.String:
    """A PDF date (7.9.4) to write, in UTC; now if none is given."""
    return pikepdf.String(f"D:{(moment or datetime.now(UTC)).astimezone(UTC):%Y%m%d%H%M%S}Z")
