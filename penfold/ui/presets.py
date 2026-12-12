"""Presets: a protection and an initial view kept under a name, to give the same ones to many documents.

Each preset is a file of its own, named after it, in Penfold's data folder (in the Flatpak, the app's own one), so
that it can be passed to another computer by copying the file, and taken out by deleting it. The file is JSON, with
the number of its format: a later format (one whose passwords are encrypted, say) can then be told apart.

The passwords are kept as they are, unencrypted: whoever has the file can read them. The page to open at is kept as a
number (1 for the first), since a preset is given to documents with other pages.

A preset's name cannot be what a file name cannot be on Windows (where a preset may be taken): have certain
characters, be the name of a device (CON, NUL, COM1…), even with something after a period, or end in a period. Names
that differ only in capitals are the same preset, as their files are there.
"""

import enum
import json
import logging
import tempfile
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TypeGuard

from gi.repository import GLib

from penfold.document.initial_view import PERCENTAGE_RANGE, InitialView, Layout, Panel, Zoom
from penfold.document.names import plain
from penfold.document.protection import Allowed, Protection

logger = logging.getLogger(__name__)

FORMAT = 1
"""The format Penfold writes; it reads this one and the ones before."""
SUFFIX = ".json"
FORBIDDEN_CHARACTERS = '/\\:*?"<>|'
"""What a name cannot have: Windows does not allow them in a file name."""
RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"{port}{number}" for port in ("COM", "LPT") for number in range(1, 10))}
)
"""The names of devices, which Windows does not allow as a file name, in any capitals, even with an extension."""


class NameProblem(enum.Enum):
    """Why a name, not empty, cannot be a preset's."""

    CHARACTERS = "characters"
    """It has a character of FORBIDDEN_CHARACTERS."""
    RESERVED = "reserved"
    """It is one of RESERVED_NAMES, alone or with something after a period."""
    ENDS_IN_PERIOD = "ends-in-period"
    """It ends in a period."""


class PresetError(Exception):
    """A preset that cannot be loaded: missing, unreadable, damaged, or of a later format."""


@dataclass(frozen=True)
class Preset:
    """A protection and an initial view, as kept.

    Attributes:
        protection: the passwords, both known, and the permissions.
        view: the initial view; its page is not used (see page).
        page: the page to open at, by its number (1 for the first); None for the first page.
    """

    protection: Protection = field(default_factory=Protection)
    view: InitialView = field(default_factory=InitialView)
    page: int | None = None


def presets_folder() -> Path:
    """The folder with the presets, in the user's data folder (in the Flatpak, the app's own one)."""
    return Path(GLib.get_user_data_dir()) / "penfold" / "presets"


def is_valid_name(name: str) -> bool:
    """Whether a name, without spaces around it, can be a preset's: not empty, and with no problem (name_problem)."""
    return bool(name.strip()) and name_problem(name) is None


def name_problem(name: str) -> NameProblem | None:
    """Why a name, without spaces around it, cannot be a preset's on Windows, if it cannot; None for an empty one.

    The first problem it has, in the order of NameProblem.
    """
    name = name.strip()
    if any(character in FORBIDDEN_CHARACTERS for character in name):
        return NameProblem.CHARACTERS
    # Windows takes what comes before the first period, without the spaces at its end, as the device.
    if name.split(".", 1)[0].rstrip().upper() in RESERVED_NAMES:
        return NameProblem.RESERVED
    if name.endswith("."):
        return NameProblem.ENDS_IN_PERIOD
    return None


class Presets:
    """The presets kept in a folder."""

    def __init__(self, folder: Path | None = None) -> None:
        """Keep the presets in folder; by default, in presets_folder()."""
        self._folder = folder

    @property
    def folder(self) -> Path:
        """The folder with the presets, which may not exist yet."""
        return self._folder or presets_folder()

    def make_folder(self) -> Path:
        """Make the folder if it is not there yet, and return it.

        Raises:
            OSError: it cannot be made.
        """
        self.folder.mkdir(parents=True, exist_ok=True)
        return self.folder

    def names(self) -> list[str]:
        """The names of the presets, in alphabetical order; none if the folder cannot be read."""
        try:
            paths = [path for path in self.folder.iterdir() if path.suffix == SUFFIX and path.is_file()]
        except FileNotFoundError:
            return []
        except OSError:
            logger.warning("Could not read the presets in %s", self.folder, exc_info=True)
            return []
        names = [path.name.removesuffix(SUFFIX) for path in paths]
        return sorted(names, key=lambda name: (plain(name), name))

    def same_name(self, name: str) -> str | None:
        """The name of the preset that a new one with this name would replace (capitals do not count), if any."""
        wanted = name.strip().casefold()
        return next((existing for existing in self.names() if existing.casefold() == wanted), None)

    def load(self, name: str) -> Preset:
        """Read a preset by its name.

        Raises:
            PresetError: it cannot be read, or what it has is not a preset Penfold knows.
        """
        try:
            content = json.loads(self._path(name).read_text(encoding="utf-8"))
            return _preset(content)
        except (OSError, ValueError) as error:
            raise PresetError(name) from error

    def save(self, name: str, preset: Preset) -> None:
        """Keep a preset under a name, without spaces around it, replacing the one with the same name.

        Raises:
            ValueError: the name is not valid, or a password of the preset is not known.
            OSError: it cannot be written.
        """
        if not is_valid_name(name):
            message = f"not a valid name for a preset: {name!r}"
            raise ValueError(message)
        if not preset.protection.is_known:
            message = "a preset is kept only with both passwords known"
            raise ValueError(message)
        name = name.strip()
        replaced = self.same_name(name)
        path = self._path(name)
        self.make_folder()
        # Written aside and then put in place, so that a file cut halfway never replaces the good one.
        written = tempfile.NamedTemporaryFile(  # noqa: SIM115 (closed below, before it is put in place)
            "w", encoding="utf-8", dir=self.folder, prefix=".preset-", suffix=".part", delete=False
        )
        aside = Path(written.name)
        try:
            with written:
                json.dump(_written(preset), written, ensure_ascii=False, indent=2)
            aside.replace(path)
        except BaseException:
            aside.unlink(missing_ok=True)
            raise
        if replaced is not None and replaced != name:
            # The same preset with other capitals: on Windows, the very file just written.
            old = self._path(replaced)
            if old.exists() and not old.samefile(path):
                old.unlink()

    def _path(self, name: str) -> Path:
        return self.folder / f"{name}{SUFFIX}"


def _word(member: Panel | Zoom | Layout) -> str:
    """How a choice is written in the file: its name, in small letters and with hyphens (FIT_WIDTH, fit-width)."""
    return member.name.lower().replace("_", "-")


def _written(preset: Preset) -> dict[str, object]:
    protection = preset.protection
    view = preset.view
    allowed = protection.allowed
    return {
        "format": FORMAT,
        "protection": {
            "opening_password": protection.opening_password,
            "permissions_password": protection.permissions_password,
            "allowed": {item.name: getattr(allowed, item.name) for item in fields(allowed)},
        },
        "initial_view": {
            "panel": _word(view.panel),
            "full_screen": view.full_screen,
            "page": preset.page,
            "zoom": _word(view.zoom),
            "percentage": view.percentage,
            "layout": _word(view.layout),
            "separate_cover": view.separate_cover,
            "hide_reader_controls": view.hide_reader_controls,
            "show_title": view.show_title,
        },
    }


def _preset(content: object) -> Preset:
    """The preset written in a file: what is missing is as by default, and what is not known is left out.

    Raises:
        ValueError: it is not a preset, it is of a later format, or a value is not what it should be.
    """
    content = _section(content)
    version = content.get("format")
    if not _is_integer(version) or not 1 <= version <= FORMAT:
        message = f"not a preset of a format Penfold knows: {version!r}"
        raise ValueError(message)
    protection = _section(content.get("protection", {}))
    view = _section(content.get("initial_view", {}))
    allowed = _section(protection.get("allowed", {}))
    return Preset(
        protection=Protection(
            opening_password=_value(protection, "opening_password", "", str),
            permissions_password=_value(protection, "permissions_password", "", str),
            allowed=Allowed(**{item.name: _value(allowed, item.name, True, bool) for item in fields(Allowed)}),
        ),
        view=InitialView(
            panel=_choice(view, "panel", Panel.NOT_SET),
            full_screen=_value(view, "full_screen", False, bool),
            zoom=_choice(view, "zoom", Zoom.NOT_SET),
            percentage=_percentage(view),
            layout=_choice(view, "layout", Layout.NOT_SET),
            separate_cover=_value(view, "separate_cover", False, bool),
            hide_reader_controls=_value(view, "hide_reader_controls", False, bool),
            show_title=_value(view, "show_title", False, bool),
        ),
        page=_page(view),
    )


def _section(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        message = f"not a section of a preset: {value!r}"
        raise ValueError(message)
    return value


def _is_integer(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _page(view: dict[str, object]) -> int | None:
    page = view.get("page")
    if page is None:
        return None
    if not _is_integer(page) or page < 1:
        message = f"not a page number: {page!r}"
        raise ValueError(message)
    return page


def _percentage(view: dict[str, object]) -> int:
    percentage = view.get("percentage", InitialView.percentage)
    lowest, highest = PERCENTAGE_RANGE
    if not _is_integer(percentage) or not lowest <= percentage <= highest:
        message = f"not a percentage Penfold allows: {percentage!r}"
        raise ValueError(message)
    return percentage


def _value[T: (str, bool)](section: dict[str, object], key: str, default: T, kind: type[T]) -> T:
    """A text or a yes or no of a section, or the default if it is missing."""
    value = section.get(key, default)
    if not isinstance(value, kind):
        message = f"not a valid {key}: {value!r}"
        raise ValueError(message)
    return value


def _choice[C: (Panel, Zoom, Layout)](section: dict[str, object], key: str, default: C) -> C:
    """A choice of a section, by its word (see _word), or the default if it is missing."""
    word = section.get(key, _word(default))
    for member in type(default):
        if _word(member) == word:
            return member
    message = f"not a valid {key}: {word!r}"
    raise ValueError(message)
