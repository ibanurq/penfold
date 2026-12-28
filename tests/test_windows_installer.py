"""What builds the installer for Windows (build-aux/windows/), as far as it can be tried on any system."""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image

from penfold import config
from penfold.recognition import models
from penfold.recognition.tesseract import MODEL_SUFFIX, ORIENTATION_DATA
from penfold.system.windows import installation

SCRIPTS = Path(__file__).parent.parent / "build-aux" / "windows"
PREFIX = "mingw-w64-ucrt-x86_64-"


def script(name: str) -> ModuleType:
    """One of the scripts, as a module: its folder is not a package."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("version", "numbers"),
    [
        ("1.9", (1, 9, 0, 0)),
        ("1.8.2", (1, 8, 2, 0)),
        ("1.9-alpha.1", (1, 9, 0, 0)),
        ("2.0-rc.12", (2, 0, 0, 0)),
    ],
)
def test_the_version_for_windows_is_four_numbers(version: str, numbers: tuple[int, ...]) -> None:
    assert script("prepare").version_numbers(version) == numbers


def test_the_version_is_written_for_penfold_and_for_its_installer(tmp_path: Path) -> None:
    script("prepare").write_version(tmp_path, "1.9-alpha.1")
    values = (tmp_path / "values.nsh").read_text(encoding="utf-8")
    assert values == '!define VERSION "1.9-alpha.1"\n!define VERSION_NUMBERS "1.9.0.0"\n'
    resource = (tmp_path / "version.txt").read_text(encoding="utf-8")
    assert "filevers=(1, 9, 0, 0)" in resource
    assert 'StringStruct("ProductVersion", "1.9-alpha.1")' in resource


def test_the_picture_of_the_installer_is_the_icon_in_the_middle_of_its_gray(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a red square in place of the icon: what draws it is not on every computer that runs the tests."""
    prepare = script("prepare")
    monkeypatch.setattr(prepare, "drawn", lambda _svg, size: Image.new("RGBA", (size, size), "red"))
    prepare.write_picture(tmp_path / prepare.PICTURE)
    with Image.open(tmp_path / prepare.PICTURE) as picture:
        assert (picture.format, picture.mode, picture.size) == ("BMP", "RGB", (328, 628))
        gray, red = (240, 240, 240), (255, 0, 0)
        # The icon takes from 44 to 284 across, and from 194 to 434 down; its edges are mixed with the gray.
        for corner in ((0, 0), (327, 627), (42, 314), (285, 314), (164, 192), (164, 435)):
            assert picture.getpixel(corner) == gray, corner
        for inside in ((164, 314), (45, 195), (282, 432)):
            assert picture.getpixel(inside) == red, inside


def test_the_installer_brings_the_languages_penfold_counts_on() -> None:
    """Those of the Flatpak's manifest, which the installer takes too."""
    prepare = script("prepare")
    modules = json.loads(prepare.MANIFEST.read_text(encoding="utf-8"))["modules"]
    sources = next(module["sources"] for module in modules if module["name"] == prepare.MODELS_MODULE)
    names = {source["url"].rpartition("/")[2] for source in sources}
    assert names == {f"{language}{MODEL_SUFFIX}" for language in (*models.BUILT_IN, ORIENTATION_DATA)}


def test_the_program_installed_runs_a_module_in_place_of_penfold(monkeypatch: pytest.MonkeyPatch) -> None:
    """As it runs what signs apart (penfold/system/windows/own_processes.py): there is no Python to run it with."""
    start = script("start")
    module = ModuleType("penfold.made_up")
    monkeypatch.setattr(module, "main", lambda: 7, raising=False)
    monkeypatch.setitem(sys.modules, "penfold.made_up", module)
    monkeypatch.setattr(start, "set_up", lambda: Path("share"))
    monkeypatch.setattr(sys, "argv", ["Penfold.exe", installation.RUN_MODULE, "penfold.made_up"])
    monkeypatch.delenv("MSYSTEM", raising=False)
    assert start.start() == 7


def install_package(
    root: Path, name: str, files: dict[str, str], *, version: str = "1.0-1", described: bool = True
) -> None:
    """Put a package in a folder as MSYS2 has it: its files, and what pacman keeps of it.

    Not described, it does not say what it is built from, and has nothing in the fields for its website and licenses.
    """
    for file, content in files.items():
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        (root / file).write_text(content, encoding="utf-8")
    # Windows does not allow the ":" of some versions in the name of a folder (MSYS2 writes another character).
    entry = root / "var" / f"{PREFIX}{name}-{version}".replace(":", "")
    entry.mkdir(parents=True)
    base_field = f"%BASE%\nmingw-w64-{name}\n\n" if described else ""
    website, licenses = (f"https://{name}.example", "spdx:MIT\nspdx:Zlib") if described else ("", "")
    (entry / "desc").write_text(
        f"%NAME%\n{PREFIX}{name}\n\n%VERSION%\n{version}\n\n{base_field}%URL%\n{website}\n\n"
        f"%LICENSE%\n{licenses}\n\n%VALIDATION%\npgp\n\n",
        encoding="utf-8",
    )
    folders = sorted({f"{parent.as_posix()}/" for file in files for parent in Path(file).parents if parent.name})
    listed = "\n".join([*folders, *files])
    (entry / "files").write_text(f"%FILES%\n{listed}\n\n", encoding="utf-8")


def test_the_licenses_are_those_of_the_packages_files_come_from(tmp_path: Path) -> None:
    licenses = script("licenses")
    license_file = "ucrt64/share/licenses/gtk4/COPYING"
    install_package(tmp_path, "gtk4", {"ucrt64/bin/libgtk-4-1.dll": "", license_file: "GTK's license"})
    install_package(tmp_path, "bare", {"ucrt64/bin/bare.dll": ""}, version="1:2.0-3")
    install_package(tmp_path, "unknown", {"ucrt64/bin/unknown.dll": ""}, described=False)
    install_package(tmp_path, "unused", {"ucrt64/bin/unused.dll": ""})
    taken = [
        tmp_path / "ucrt64" / "bin" / "LibGTK-4-1.dll",  # Windows does not mind the capitals.
        tmp_path / "ucrt64" / "bin" / "bare.dll",
        tmp_path / "ucrt64" / "bin" / "unknown.dll",
        tmp_path / "ucrt64" / "bin" / "made-while-building.dll",
        Path("elsewhere") / "penfold.gresource",
    ]
    packages = licenses.packages_of(taken, licenses.installed_packages(tmp_path / "var"), tmp_path)
    assert [package.short_name for package in packages] == ["bare", "gtk4", "unknown"]
    bare, gtk, unknown = packages
    folder = tmp_path / "licenses"
    assert licenses.copy_licenses(gtk, tmp_path, folder)
    assert (folder / "gtk4" / "COPYING").read_text(encoding="utf-8") == "GTK's license"
    assert not licenses.copy_licenses(bare, tmp_path, folder)
    text = licenses.package_list(packages, [bare, unknown])
    assert "gtk4 1.0-1\n  License: spdx:MIT, spdx:Zlib\n  Website: https://gtk4.example\n" in text
    assert "https://repo.msys2.org/mingw/sources/mingw-w64-gtk4-1.0-1.src.tar.zst\n" in text
    assert "spdx:Zlib (the package brings no license file)\n  Website: https://bare.example\n" in text
    assert "https://repo.msys2.org/mingw/sources/mingw-w64-bare-1~2.0-3.src.tar.zst\n" in text
    assert "License: unknown (the package brings no license file)\n  Website: none\n" in text
    assert f"https://repo.msys2.org/mingw/sources/{PREFIX}unknown-1.0-1.src.tar.zst\n" in text


def test_every_text_of_the_installer_is_in_english_and_in_spanish() -> None:
    source = (SCRIPTS / "installer.nsi").read_text(encoding="utf-8")
    texts: dict[str, set[str]] = {"ENGLISH": set(), "SPANISH": set()}
    for name, language in re.findall(r"^LangString (\w+) \$\{LANG_(\w+)\}", source, flags=re.MULTILINE):
        texts[language].add(name)
    assert texts["ENGLISH"] == texts["SPANISH"]
    used = set(re.findall(r"\$\((\w+)\)", source))
    assert used == texts["ENGLISH"]


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("makensis") is None,
    reason="NSIS is not there, or it is Windows, where GitHub Actions makes the whole installer",
)
def test_nsis_makes_the_installer_without_a_warning(tmp_path: Path) -> None:
    """With a program in place of Penfold's folder: a mistake in the script is seen before it gets to Windows."""
    folder = tmp_path / "Penfold"
    folder.mkdir()
    (folder / "Penfold.exe").write_bytes(b"a program")
    (folder / "penfold-check.exe").write_bytes(b"left out")
    prepare = script("prepare")
    prepare.write_version(tmp_path, config.VERSION)
    for name in prepare.ICONS:
        Image.new("RGBA", (32, 32)).save(tmp_path / name)
    Image.new("RGB", (32, 32)).save(tmp_path / prepare.PICTURE)
    installer = tmp_path / "penfold-setup.exe"
    defined = [f"-D{name}={path}" for name, path in (("FOLDER", folder), ("PREPARED", tmp_path), ("OUTPUT", installer))]
    made = subprocess.run(
        ["makensis", "-WX", "-V4", "-INPUTCHARSET", "UTF8", *defined, str(SCRIPTS / "installer.nsi")],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert made.returncode == 0, made.stdout + made.stderr
    assert installer.is_file()
    assert '"Penfold.exe"' in made.stdout
    assert prepare.PICTURE in made.stdout
    assert '"penfold-check.exe"' not in made.stdout


def test_the_check_and_the_recipe_name_penfolds_own_files() -> None:
    """What they write by hand is what Penfold is called now: they only run on Windows."""
    recipe = (SCRIPTS / "penfold.spec").read_text(encoding="utf-8")
    assert f'own_code / "{config.RESOURCE_FILE_NAME}"' in recipe
    assert f'own_code / "penfold/recognition/{models.LIST.name}"' in recipe
