#!/usr/bin/env python3
"""Write penfold/recognition/models.json: the languages Tesseract reads, and where to download them, from GitHub.

For each language, the size and the Git fingerprint of its files in Tesseract's official repositories, at a fixed commit
of each: tessdata_fast for normal accuracy, tessdata_best for high. GitHub says them without downloading the files, so
Penfold knows them without connecting, and checks what it downloads. Run it only to move to newer commits:

    build-aux/make-model-list.py
"""

import json
import urllib.request
from pathlib import Path
from typing import Any

# The repositories and the commit of each that Penfold downloads from.
COMMITS = {
    "fast": ("tessdata_fast", "87416418657359cb625c412a48b6e1d6d41c29bd"),
    "best": ("tessdata_best", "e12c65a915945e4c28e237a9b52bc4a8f39a0cec"),
}
TREE = "https://api.github.com/repos/tesseract-ocr/{repository}/git/trees/{commit}"
FILE = "https://raw.githubusercontent.com/tesseract-ocr/{repository}/{commit}/{{language}}.traineddata"
SUFFIX = ".traineddata"
# What is not a language to choose: how pages are turned (Penfold has it), mathematics, and German in Fraktur under an
# old name (only in tessdata_fast; deu_latf is the same).
LEFT_OUT = {"osd", "equ", "frk"}
OUTPUT = Path(__file__).parent.parent / "penfold" / "recognition" / "models.json"


def files(repository: str, commit: str) -> dict[str, list[object]]:
    """The size and the fingerprint of the file of each language in a repository at a commit, by language."""
    request = urllib.request.Request(
        TREE.format(repository=repository, commit=commit), headers={"Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(request, timeout=30) as answer:
        tree = json.load(answer)
    if tree.get("truncated"):
        raise SystemExit(f"GitHub did not list all of {repository}")
    return {
        entry["path"].removesuffix(SUFFIX): [entry["size"], entry["sha"]]
        for entry in tree["tree"]
        if entry["type"] == "blob" and entry["path"].endswith(SUFFIX) and "/" not in entry["path"]
        if entry["path"].removesuffix(SUFFIX) not in LEFT_OUT
    }


def _listed(models: dict[str, dict[str, Any]]) -> str:
    """The list as JSON, each language on a line of its own: a change shows as the lines of its languages."""
    parts = []
    for accuracy, model in models.items():
        lines = [f"   {json.dumps(language)}: {json.dumps(file)}" for language, file in model["files"].items()]
        parts.append(
            f' {json.dumps(accuracy)}: {{\n  "url": {json.dumps(model["url"])},\n  "files": {{\n'
            + ",\n".join(lines)
            + "\n  }\n }"
        )
    return "{\n" + ",\n".join(parts) + "\n}\n"


def main() -> None:
    """Write the list."""
    models: dict[str, dict[str, Any]] = {}
    for accuracy, (repository, commit) in COMMITS.items():
        models[accuracy] = {
            "url": FILE.format(repository=repository, commit=commit),
            "files": dict(sorted(files(repository, commit).items())),
        }
    if models["fast"]["files"].keys() != models["best"]["files"].keys():
        raise SystemExit("The two repositories do not have the same languages")
    OUTPUT.write_text(_listed(models), encoding="utf-8")
    print(f"{len(models['fast']['files'])} languages written to {OUTPUT}")


if __name__ == "__main__":
    main()
