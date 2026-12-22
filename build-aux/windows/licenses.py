#!/usr/bin/env python3
"""Gather the licenses of what Penfold's installer for Windows carries: of each package of MSYS2 it takes files from.

In a folder: the license files of each package, and PACKAGES.txt, which lists them with their versions, their licenses
and where their source code is. build-installer.sh runs it, after penfold.spec (which writes TAKEN, the files taken):

    python build-aux/windows/licenses.py TAKEN DATABASE FOLDER

DATABASE is where pacman, MSYS2's package manager, keeps what is installed (/var/lib/pacman/local).
"""

import json
import shutil
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent.parent
SOURCES = "https://repo.msys2.org/mingw/sources"
LICENSES_FOLDER = "/share/licenses/"
LIST_NAME = "PACKAGES.txt"
INTRODUCTION = """\
Penfold for Windows is Penfold, under the GNU General Public License v3.0 (LICENSE), with these packages of MSYS2
(https://www.msys2.org), unchanged, each under its own license, in the folder of its name. After each one, where its
source code is, with the changes MSYS2 makes to it and how it is built.

Besides them, the Liberation fonts and Adwaita Sans (SIL Open Font License 1.1, in liberation-fonts and adwaita-fonts)
and the languages of Tesseract (Apache License 2.0, as Tesseract): THIRD-PARTY-NOTICES.md says where they come from.
"""


@dataclass(frozen=True)
class Package:
    """A package of MSYS2: its name, that of its source code, its version, its licenses, its website and its files."""

    name: str
    base: str
    version: str
    licenses: tuple[str, ...]
    website: str
    files: tuple[str, ...]

    @property
    def short_name(self) -> str:
        """Its name without that of the environment: "gtk4", not "mingw-w64-ucrt-x86_64-gtk4"."""
        return self.name.removeprefix("mingw-w64-ucrt-x86_64-")

    @property
    def source(self) -> str:
        """Where its source code is."""
        return f"{SOURCES}/{self.base}-{self.version.replace(':', '~')}.src.tar.zst"


def read_fields(path: Path) -> dict[str, list[str]]:
    """A file of pacman's: "%NAME%", then its values, one a line, and an empty line."""
    fields: dict[str, list[str]] = {}
    for part in path.read_text(encoding="utf-8").split("\n\n"):
        title, *values = part.strip().split("\n")
        fields[title.strip("%")] = values
    return fields


def installed_packages(database: Path) -> Iterator[Package]:
    """The packages installed, as pacman has them."""
    for description in sorted(database.glob("*/desc")):
        fields = read_fields(description)
        name = fields["NAME"][0]
        # A field may be missing, or be there with nothing in it.
        yield Package(
            name=name,
            base=(fields.get("BASE") or [name])[0],
            version=fields["VERSION"][0],
            licenses=tuple(fields.get("LICENSE") or ["unknown"]),
            website=(fields.get("URL") or ["none"])[0],
            files=tuple(read_fields(description.with_name("files")).get("FILES", ())),
        )


def packages_of(files: Iterable[Path], packages: Iterable[Package], root: Path) -> list[Package]:
    """The packages that some files come from, by their names; the files not in the folder of MSYS2, root, left out."""
    owners = {file.lower(): package for package in packages for file in package.files}
    inside = (path.relative_to(root).as_posix().lower() for path in files if path.is_relative_to(root))
    return sorted({owners[file] for file in inside if file in owners}, key=lambda package: package.short_name)


def copy_licenses(package: Package, root: Path, folder: Path) -> bool:
    """Copy the license files of a package to a folder of its name; False if it has none."""
    found = [file for file in package.files if LICENSES_FOLDER in file and not file.endswith("/")]
    for file in found:
        # share/licenses/gtk4/COPYING goes to gtk4/COPYING.
        target = folder / package.short_name / file.partition(LICENSES_FOLDER)[2].partition("/")[2]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / file, target)
    return bool(found)


def package_list(packages: Iterable[Package], without_files: Iterable[Package]) -> str:
    """The text of PACKAGES.txt; it says which packages bring no license file."""
    bare = set(without_files)
    parts = [INTRODUCTION]
    for package in packages:
        note = " (the package brings no license file)" if package in bare else ""
        parts.append(
            f"{package.short_name} {package.version}\n"
            f"  License: {', '.join(package.licenses)}{note}\n"
            f"  Website: {package.website}\n"
            f"  Source code: {package.source}\n"
        )
    return "\n".join(parts)


def main() -> None:
    """Gather them in the folder given."""
    if len(sys.argv) != 4:  # noqa: PLR2004 (the program, and what it is given)
        raise SystemExit(__doc__)
    taken, database, folder = map(Path, sys.argv[1:])
    # Python is in MSYS2's own folder for the environment: ucrt64, as its packages write it.
    root = Path(sys.prefix).parent
    files = [Path(file) for file in json.loads(taken.read_text(encoding="utf-8"))]
    packages = packages_of(files, installed_packages(database), root)
    folder.mkdir(parents=True, exist_ok=True)
    without_files = [package for package in packages if not copy_licenses(package, root, folder)]
    text = package_list(packages, without_files)
    (folder / LIST_NAME).write_text(text, encoding="utf-8")
    for name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
        shutil.copyfile(PROJECT / name, folder / name)
    for name in ("liberation", "adwaita"):
        (folder / f"{name}-fonts").mkdir(exist_ok=True)
        font_license = Path(sys.prefix) / "share" / "fonts" / "truetype" / name / "LICENSE"
        shutil.copyfile(font_license, folder / f"{name}-fonts" / "LICENSE")
    print(text)


if __name__ == "__main__":
    main()
