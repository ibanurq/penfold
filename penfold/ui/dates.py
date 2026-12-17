"""Dates as the interface shows them: in the local time zone, or as written where they cannot be in it."""

import math
from datetime import datetime

from gi.repository import GLib


def local_moment(date: datetime) -> GLib.DateTime | None:
    """A date in the local time zone (a date without a time zone is in it already); as it is written if it cannot be.

    GLib and Python know only the years 1 to 9999, and a date on their edge may be out of them in the local time zone:
    the last moment of 9999 in UTC, written by some programs for "never", is in 10000 east of UTC. Such a date is given
    with the day and time it has where it is written, as its PDF writes it. None only if GLib cannot make even that.
    """
    try:
        local = GLib.DateTime.new_from_unix_local(math.floor(date.timestamp()))
    except (ValueError, OverflowError, TypeError):  # TypeError: PyGObject's, when GLib cannot make the date.
        local = None
    if local is None:
        local = GLib.DateTime.new_utc(date.year, date.month, date.day, date.hour, date.minute, date.second)
    return local
