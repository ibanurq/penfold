"""Presets: a protection and an initial view kept in a file of their own, under a name."""

import json
from pathlib import Path

import pytest

from penfold.document.initial_view import InitialView, Layout, Panel, Zoom
from penfold.document.protection import Allowed, Protection
from penfold.ui.presets import FORMAT, NameProblem, Preset, PresetError, Presets, is_valid_name, name_problem

CUSTOMERS = Preset(
    protection=Protection("abre", "oficina", Allowed(modify=False, copy=False, assemble=False)),
    view=InitialView(
        panel=Panel.BOOKMARKS,
        zoom=Zoom.PERCENTAGE,
        percentage=125,
        layout=Layout.TWO_PAGES,
        separate_cover=True,
        show_title=True,
    ),
    page=3,
)


@pytest.fixture
def presets(tmp_path: Path) -> Presets:
    return Presets(tmp_path / "presets")


def write(presets: Presets, name: str, content: object) -> None:
    presets.make_folder()
    (presets.folder / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")


def test_a_preset_is_kept_and_loaded_as_it_was(presets: Presets) -> None:
    assert presets.names() == []  # Not even the folder yet.
    name = "Clientes – solo lectura"  # noqa: RUF001 (a dash, as people write names)
    presets.save(name, CUSTOMERS)
    assert presets.names() == [name]
    assert presets.load(name) == CUSTOMERS


def test_the_file_is_json_with_its_format_and_readable_names(presets: Presets) -> None:
    presets.save("Clientes", CUSTOMERS)
    content = json.loads((presets.folder / "Clientes.json").read_text(encoding="utf-8"))
    assert content["format"] == FORMAT
    assert content["protection"] == {
        "opening_password": "abre",
        "permissions_password": "oficina",
        "allowed": {
            "print": True,
            "print_high_quality": True,
            "modify": False,
            "copy": False,
            "annotate": True,
            "fill_forms": True,
            "assemble": False,
        },
    }
    assert content["initial_view"] == {
        "panel": "bookmarks",
        "full_screen": False,
        "page": 3,
        "zoom": "percentage",
        "percentage": 125,
        "layout": "two-pages",
        "separate_cover": True,
        "hide_reader_controls": False,
        "show_title": True,
    }
    assert [path.name for path in presets.folder.iterdir()] == ["Clientes.json"]  # Nothing left aside.


def test_the_names_are_in_alphabetical_order_whatever_their_capitals(presets: Presets) -> None:
    for name in ("interno", "Clientes", "Área", "borrador"):
        presets.save(name, Preset())
    (presets.folder / "notes.txt").write_text("not a preset", encoding="utf-8")
    assert presets.names() == ["Área", "borrador", "Clientes", "interno"]


def test_names_that_differ_only_in_capitals_are_the_same_preset(presets: Presets) -> None:
    presets.save("Clientes", Preset())
    assert presets.same_name(" clientes ") == "Clientes"
    assert presets.same_name("Internos") is None
    presets.save("CLIENTES", CUSTOMERS)
    assert presets.names() == ["CLIENTES"]
    assert presets.load("CLIENTES") == CUSTOMERS


def test_a_name_is_kept_without_spaces_around_it(presets: Presets) -> None:
    presets.save("  Interno ", Preset())
    assert presets.names() == ["Interno"]


@pytest.mark.parametrize("name", ["", "   ", "a/b", "a\\b", "a:b", "a*b", "a?b", 'a"b', "a<b", "a>b", "a|b"])
def test_a_name_cannot_be_empty_nor_have_what_windows_does_not_allow(presets: Presets, name: str) -> None:
    assert not is_valid_name(name)
    with pytest.raises(ValueError, match="name"):
        presets.save(name, Preset())


@pytest.mark.parametrize(
    ("name", "problem"),
    [
        ("CON", NameProblem.RESERVED),
        ("nul", NameProblem.RESERVED),
        ("Aux", NameProblem.RESERVED),
        ("PRN", NameProblem.RESERVED),
        ("COM1", NameProblem.RESERVED),
        ("lpt9", NameProblem.RESERVED),
        ("nul.oficina", NameProblem.RESERVED),
        ("CON .txt", NameProblem.RESERVED),
        (" CON ", NameProblem.RESERVED),
        ("Oficina.", NameProblem.ENDS_IN_PERIOD),
        ("Oficina. ", NameProblem.ENDS_IN_PERIOD),
        ("Oficina:", NameProblem.CHARACTERS),
        ("CON:", NameProblem.CHARACTERS),
    ],
)
def test_a_name_cannot_be_what_windows_does_not_allow(presets: Presets, name: str, problem: NameProblem) -> None:
    assert name_problem(name) is problem
    assert not is_valid_name(name)
    with pytest.raises(ValueError, match="name"):
        presets.save(name, Preset())


@pytest.mark.parametrize(
    "name", ["CONTABILIDAD", "Consultas", "COM10", "COM0", "LPT", "Oficina.2", "Mi CON", "Nul y más"]
)
def test_names_like_those_of_devices_are_allowed(presets: Presets, name: str) -> None:
    assert name_problem(name) is None
    presets.save(name, Preset())
    assert presets.names() == [name]


def test_an_empty_name_has_no_problem_but_is_not_valid() -> None:
    assert name_problem("  ") is None
    assert not is_valid_name("  ")


def test_one_kept_with_a_name_windows_does_not_allow_still_loads(presets: Presets) -> None:
    write(presets, "CON", {"format": 1})
    assert presets.names() == ["CON"]
    assert presets.load("CON") == Preset()


def test_a_preset_is_kept_only_with_its_passwords_known(presets: Presets) -> None:
    with pytest.raises(ValueError, match="passwords"):
        presets.save("Bloqueado", Preset(Protection(permissions_password=None)))
    assert presets.names() == []


def test_what_is_missing_is_as_by_default_and_what_is_not_known_is_left_out(presets: Presets) -> None:
    write(presets, "Corta", {"format": 1, "initial_view": {"zoom": "fit-width", "colour": "red"}, "author": "Iban"})
    assert presets.load("Corta") == Preset(view=InitialView(zoom=Zoom.FIT_WIDTH))


@pytest.mark.parametrize(
    "content",
    [
        [],
        {},
        {"format": FORMAT + 1},
        {"format": "1"},
        {"format": 1, "protection": []},
        {"format": 1, "protection": {"opening_password": 1234}},
        {"format": 1, "protection": {"allowed": {"print": "no"}}},
        {"format": 1, "initial_view": {"panel": "sidebar"}},
        {"format": 1, "initial_view": {"page": 0}},
        {"format": 1, "initial_view": {"page": True}},
        {"format": 1, "initial_view": {"percentage": 5}},
        {"format": 1, "initial_view": {"full_screen": 1}},
    ],
)
def test_a_damaged_preset_or_of_a_later_format_cannot_be_loaded(presets: Presets, content: object) -> None:
    write(presets, "Rota", content)
    with pytest.raises(PresetError):
        presets.load("Rota")


def test_a_file_that_is_not_json_or_not_there_cannot_be_loaded(presets: Presets) -> None:
    presets.make_folder()
    (presets.folder / "Rota.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(PresetError):
        presets.load("Rota")
    with pytest.raises(PresetError):
        presets.load("Ninguna")


def test_a_preset_not_written_leaves_nothing_aside(presets: Presets, monkeypatch: pytest.MonkeyPatch) -> None:
    presets.save("Clientes", CUSTOMERS)

    def fail(*_arguments: object, **_options: object) -> None:
        raise OSError

    monkeypatch.setattr(json, "dump", fail)
    with pytest.raises(OSError):  # noqa: PT011 (any error of the disk)
        presets.save("Clientes", Preset())
    assert [path.name for path in presets.folder.iterdir()] == ["Clientes.json"]
    monkeypatch.undo()
    assert presets.load("Clientes") == CUSTOMERS  # The good one stays.
