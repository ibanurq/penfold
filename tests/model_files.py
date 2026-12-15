"""Files of languages for Tesseract, like those Penfold downloads, made from those it has (the tests never download)."""

import subprocess
from pathlib import Path

from penfold.recognition.tesseract import find_program


def english_as(folder: Path, language: str) -> Path:
    """Put Tesseract's English in a folder as the file of another language; return the folder."""
    listed = subprocess.run([find_program(), "--list-langs"], capture_output=True, text=True, check=True)
    # Its first line says where Tesseract's own files are: List of available languages in "/usr/share/…/tessdata/".
    own_folder = Path(listed.stdout.splitlines()[0].split('"')[1])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{language}.traineddata").write_bytes((own_folder / "eng.traineddata").read_bytes())
    return folder
