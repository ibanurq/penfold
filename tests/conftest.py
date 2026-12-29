"""Shared fixtures (a Meson build of the project, the application running from it) and the tests each system runs."""

import gettext
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gio

from penfold import config, main

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from tests.model_files import FakeDownload

PROJECT_DIRECTORY = Path(__file__).parent.parent
ON_WINDOWS = sys.platform == "win32"

# The tests of one system's own code (penfold/system/linux/, penfold/system/windows/) only run on that system.
collect_ignore = ["linux" if ON_WINDOWS else "windows"]

# Before any test module imports GTK or libadwaita.
main.require_library_versions()


def pytest_report_header() -> list[str]:
    """Say, on Windows, which tests are left out and why: on Linux, Windows' own are not even mentioned."""
    return ["tests/linux/ left out: they test Linux's own code"] if ON_WINDOWS else []


@pytest.fixture(scope="session")
def build_directory(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the project with Meson, as for installing it, and return the build folder."""
    directory = tmp_path_factory.mktemp("build")
    for command in (["meson", "setup", str(directory)], ["meson", "compile", "-C", str(directory)]):
        subprocess.run(command, cwd=PROJECT_DIRECTORY, check=True, capture_output=True)
    return directory


@pytest.fixture(scope="session")
def settings_schemas(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Compile the settings schema and keep the settings in memory, so the tests never touch the user's ones."""
    directory = tmp_path_factory.mktemp("schemas")
    subprocess.run(
        ["glib-compile-schemas", "--strict", f"--targetdir={directory}", str(PROJECT_DIRECTORY / "data")], check=True
    )
    previous = {name: os.environ.get(name) for name in ("GSETTINGS_SCHEMA_DIR", "GSETTINGS_BACKEND")}
    os.environ.update(GSETTINGS_SCHEMA_DIR=str(directory), GSETTINGS_BACKEND="memory")
    yield directory
    for name, value in previous.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@pytest.fixture(scope="session", autouse=True)
def history_file(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Keep the history of documents in a folder of the tests', never in the user's data folder."""
    from penfold.ui import recent_documents

    path = tmp_path_factory.mktemp("data") / recent_documents.FILE_NAME
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recent_documents, "history_file", lambda: path)
        yield path


@pytest.fixture(autouse=True)
def presets_folder(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep the presets in an empty folder of each test's, never in the user's data folder."""
    from penfold.ui import presets

    path = tmp_path_factory.mktemp("presets")
    monkeypatch.setattr(presets, "presets_folder", lambda: path)
    return path


@pytest.fixture(autouse=True)
def models_folder(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep the languages downloaded in an empty folder of each test's, never in the user's data folder."""
    from penfold.recognition import models

    path = tmp_path_factory.mktemp("tessdata")
    monkeypatch.setattr(models, "default_folder", lambda: path)
    return path


@pytest.fixture(autouse=True)
def no_stored_certificates(monkeypatch: pytest.MonkeyPatch) -> None:
    """No certificates kept by the system: never the user's own, which no test may look at."""
    from penfold.signing import signer

    monkeypatch.setattr(signer, "certificate_stores", list)


@pytest.fixture
def fake_downloads(monkeypatch: pytest.MonkeyPatch) -> list["FakeDownload"]:
    """Downloads of languages that the test moves on by hand, never connecting; returns those made, in order."""
    from penfold.ui import language_downloads
    from tests.model_files import FakeDownload

    FakeDownload.made = []
    monkeypatch.setattr(language_downloads, "Download", FakeDownload)
    return FakeDownload.made


@pytest.fixture
def without_home_access(monkeypatch: pytest.MonkeyPatch) -> None:
    """As in the Flatpak without access to the home folder: for what is made afterwards (windows, Preferences)."""
    from penfold.ui import recent_documents

    monkeypatch.setattr(recent_documents, "can_reopen_documents", lambda: False)


@pytest.fixture
def time_zone() -> Iterator[Callable[[str], None]]:
    """Set the local time zone, as TZ ("CET-1": an hour east of UTC, all year); the one before again afterwards."""
    if sys.platform == "win32":
        pytest.skip("Python cannot change the local time zone on Windows while it runs (it has no time.tzset)")
    else:
        before = os.environ.get("TZ")

        def set_zone(zone: str) -> None:
            os.environ["TZ"] = zone
            time.tzset()

        yield set_zone
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


@pytest.fixture
def penfold_translations(build_directory: Path) -> Iterator[Path]:
    """Penfold's translations, from the build, for the texts of its Python code, as it sets them up when it starts.

    The tests choose the language with LANGUAGE. Returns the folder of the translations.
    """
    folder = build_directory / "po"
    previous_folder, previous_domain = gettext.bindtextdomain(config.GETTEXT_DOMAIN), gettext.textdomain()
    gettext.bindtextdomain(config.GETTEXT_DOMAIN, str(folder))
    gettext.textdomain(config.GETTEXT_DOMAIN)
    yield folder
    gettext.textdomain(previous_domain)
    gettext.bindtextdomain(config.GETTEXT_DOMAIN, previous_folder)


@pytest.fixture(scope="session")
def application(build_directory: Path, settings_schemas: Path) -> Iterator["PenfoldApplication"]:  # noqa: ARG001
    """Return Penfold's application, registered but not running, with the interface files of the build."""
    main.load_resources(str(build_directory / "data"))
    # Imported here because the window templates need the resources loaded first (see penfold.main).
    from penfold.application import PenfoldApplication

    penfold_application = PenfoldApplication()
    # Not unique, so that a Penfold already open on the desktop does not receive the tests' windows.
    penfold_application.set_flags(penfold_application.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    penfold_application.register(None)
    # The tests' windows show many documents, and the settings are shared: no test window opens the last of them unless
    # the test asks for it.
    Gio.Settings(schema_id=config.APP_ID).set_boolean("open-last-document", False)
    # The app's own icons are installed with it; the tests run it from the source code, so tell GTK where they are.
    from gi.repository import Gdk, Gtk

    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.IconTheme.get_for_display(display).add_search_path(str(PROJECT_DIRECTORY / "data" / "icons"))
    yield penfold_application
    for window in penfold_application.get_windows():
        window.destroy()


@pytest.fixture
def remembered_size(settings_schemas: Path) -> Iterator[Gio.Settings]:  # noqa: ARG001
    """The settings, with the size every window starts at back to its default afterwards (settings are shared)."""
    settings = Gio.Settings(schema_id=config.APP_ID)
    yield settings
    for key in ("window-width", "window-height", "window-maximized"):
        settings.reset(key)
