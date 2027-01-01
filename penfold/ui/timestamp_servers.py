"""The servers that a timestamp can be asked of: those Penfold comes with, and those the user adds, in the settings.

One is only added if it gives a timestamp when it is tried (ServerTrial). Penfold connects to a server only then, and
when the user signs with a timestamp.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

from gi.repository import Gio, GLib

from penfold import config
from penfold.errors import SigningError
from penfold.network.timestamp_request import TimestampRequest
from penfold.signing.timestamp import try_server

logger = logging.getLogger(__name__)

SETTING = "timestamp-servers"
LAST_USED_SETTING = "last-timestamp-server"


@dataclass(frozen=True)
class TimestampServer:
    """A server, by the name the user knows it by, and its address."""

    name: str
    url: str


# The first is the one proposed until another is used: its timestamps are qualified in the European Union.
INCLUDED = (
    TimestampServer("Sectigo", "http://timestamp.sectigo.com/qualified"),
    TimestampServer("DigiCert", "http://timestamp.digicert.com"),
)


class TimestampServers:
    """Those there are, in order: first those Penfold comes with."""

    def __init__(self) -> None:
        """Take those added from the settings."""
        self._settings = Gio.Settings(schema_id=config.APP_ID)

    @property
    def added(self) -> list[TimestampServer]:
        """Those the user added."""
        return [TimestampServer(name, url) for name, url in self._settings.get_value(SETTING).unpack()]

    @property
    def all(self) -> list[TimestampServer]:
        """All of them."""
        return [*INCLUDED, *self.added]

    @property
    def proposed(self) -> TimestampServer:
        """The one that gave the last timestamp, if it is still there; if not, the first."""
        last_used = self._settings.get_string(LAST_USED_SETTING)
        return next((server for server in self.all if server.url == last_used), INCLUDED[0])

    def propose(self, server: TimestampServer) -> None:
        """Propose this one from now on: it has given a timestamp."""
        self._settings.set_string(LAST_USED_SETTING, server.url)

    def has(self, url: str) -> bool:
        """Whether one has this address."""
        return any(server.url == url for server in self.all)

    def add(self, server: TimestampServer) -> None:
        """Add one, behind the others."""
        self._keep([*self.added, server])

    def remove(self, server: TimestampServer) -> None:
        """Remove one that the user added."""
        self._keep([each for each in self.added if each != server])

    def _keep(self, added: list[TimestampServer]) -> None:
        self._settings.set_value(SETTING, GLib.Variant("a(ss)", [(server.name, server.url) for server in added]))


class ServerTrial:
    """Seeing whether a server gives timestamps, by asking it for one, in the background."""

    def __init__(self, server: TimestampServer, finished: Callable[[bool], None]) -> None:
        """Prepare it; finished is called in the main thread with whether it does, unless cancelled."""
        self._server = server
        self._finished = finished
        self._request = TimestampRequest(server.url)
        self._is_cancelled = False

    def start(self) -> None:
        """Ask it."""
        threading.Thread(target=self._work, name="penfold-server-trial", daemon=True).start()

    def cancel(self) -> None:
        """Stop: nothing is said."""
        self._is_cancelled = True
        self._request.cancel()

    def _work(self) -> None:
        does = False
        try:
            try_server(self._request.send)
            does = True
        except SigningError as error:
            if not self._is_cancelled:
                logger.warning("The server does not give timestamps: %s: %s", type(error).__name__, error)
        finally:
            GLib.idle_add(self._tell, does)

    def _tell(self, does: bool) -> bool:
        if not self._is_cancelled:
            self._finished(does)
        return GLib.SOURCE_REMOVE
