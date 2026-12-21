"""The icon of a file's type is the same on every system: GIO's on Linux."""

import pytest
from gi.repository import Gio

from penfold.system.file_types import symbolic_type_icon


def icons(own: str, generic: str) -> list[str]:
    """The names of the icon of a type, as GIO gives them on Linux: each first in its symbolic form."""
    return [f"{own}-symbolic", f"{generic}-symbolic", own, generic]


@pytest.mark.parametrize(
    ("mime_type", "name", "names"),
    [
        ("application/pdf", "report.pdf", icons("application-pdf", "x-office-document")),
        # Known by another name: the main one's.
        ("audio/x-wav", "sound.wav", icons("audio-vnd.wave", "audio-x-generic")),
        # Without a type: that of what its name says.
        (None, "Photo.png", icons("image-png", "image-x-generic")),
        (
            None,
            "a sheet.xlsx",
            icons("application-vnd.openxmlformats-officedocument.spreadsheetml.sheet", "x-office-spreadsheet"),
        ),
        # Unknown to the system: the generic icon of its kind.
        ("model/x-penfold-test", "model.bin", icons("model-x-penfold-test", "model-x-generic")),
        # Nothing known of it: any file's.
        (None, "notes", icons("application-octet-stream", "application-x-generic")),
    ],
)
def test_a_type_has_its_own_icon_and_then_the_generic_one_of_its_kind(
    mime_type: str | None, name: str, names: list[str]
) -> None:
    icon = symbolic_type_icon(mime_type, name)
    assert isinstance(icon, Gio.ThemedIcon)
    assert icon.get_names() == names
