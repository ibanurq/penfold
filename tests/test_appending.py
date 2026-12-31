"""Changing a PDF by only adding to its file: what it had stays, what is added is read, and what is not safe is told."""

import itertools
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pikepdf
import pytest
from gi.repository import Poppler

from penfold.document import appending
from penfold.document.appending import append_changes, can_append, check_appended
from penfold.errors import AppendError
from tests.sample_pdfs import (
    make_linearized_pdf,
    make_pdf,
    make_pdf_with_password,
    write_by_hand,
    write_hybrid,
)

CATALOG = "<< /Type /Catalog /Pages 2 0 R >>"
TREE = "<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
PAGE = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << >> >>"


def with_table(folder: Path, *, linearized: bool = False) -> Path:
    """A PDF of three pages whose cross-reference sections are tables."""
    return written(folder / "table.pdf", pikepdf.ObjectStreamMode.disable, linearized=linearized)


def with_streams(folder: Path, *, linearized: bool = False) -> Path:
    """A PDF of three pages whose cross-reference sections are streams, with its objects compressed together."""
    return written(folder / "streams.pdf", pikepdf.ObjectStreamMode.generate, linearized=linearized)


def written(path: Path, mode: pikepdf.ObjectStreamMode, *, linearized: bool) -> Path:
    make_pdf(path, page_count=3)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, object_stream_mode=mode, linearize=linearized)
    return path


def with_both(folder: Path) -> Path:
    """A PDF of three pages with sections of both kinds (a hybrid): what its pages use is hidden from old readers."""
    pages = [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources {number} 0 R >>" for number in (6, 7, 6)]
    tree = "<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>"
    hidden = ["<< /ProcSet [/PDF] >>", "<< /ProcSet [/PDF /Text] >>"]
    return write_hybrid(folder / "hybrid.pdf", [CATALOG, tree, *pages, *hidden], hidden={6, 7})


KINDS: dict[str, Callable[[Path], Path]] = {
    "table": with_table,
    "streams": with_streams,
    "both": with_both,
    "linearized table": lambda folder: with_table(folder, linearized=True),
    "linearized streams": lambda folder: with_streams(folder, linearized=True),
}


@pytest.fixture(params=KINDS)
def opened(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    """A PDF of each kind, by how it says where its objects are."""
    return KINDS[request.param](tmp_path)


def add_note(text: str) -> Callable[[pikepdf.Pdf], None]:
    """A change that adds a note to the first page."""

    def change(pdf: pikepdf.Pdf) -> None:
        page = pdf.pages[0].obj
        note = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[10, 10, 30, 30], Contents=pikepdf.String(text)
        )
        note.AP = pikepdf.Dictionary(N=pdf.make_stream(b"0 0 20 20 re f " * 20))
        if "/Annots" not in page:
            page.Annots = pikepdf.Array()
        page.Annots.append(pdf.make_indirect(note))

    return change


def notes(path: Path) -> list[str]:
    """The texts of the notes of the first page; the PDF must be read without a warning."""
    with pikepdf.open(path) as pdf:
        annots = pdf.pages[0].obj.Annots
        read = [str(annots[index].Contents) for index in range(len(annots))]
        _ = list(pdf.objects)
        assert pdf.get_warnings() == []
        return read


def test_the_file_stays_as_it_was_with_the_changes_behind(opened: Path, tmp_path: Path) -> None:
    target = tmp_path / "noted.pdf"
    before = opened.read_bytes()
    rewritten = append_changes(opened, target, add_note("Hello"))
    check_appended(opened, target)
    assert opened.read_bytes() == before
    assert target.read_bytes().startswith(before)
    assert notes(target) == ["Hello"]
    with pikepdf.open(opened) as pdf:
        assert rewritten == {pdf.pages[0].obj.objgen}  # the page, to list the note; nothing else


def test_changes_go_behind_the_changes_before(opened: Path, tmp_path: Path) -> None:
    versions = [opened]
    for number in range(1, 4):
        versions.append(tmp_path / f"{number}.pdf")
        append_changes(versions[-2], versions[-1], add_note(f"Note {number}"))
        check_appended(versions[-2], versions[-1])
    assert notes(versions[-1]) == ["Note 1", "Note 2", "Note 3"]
    for before, after in itertools.pairwise(versions):
        assert after.read_bytes().startswith(before.read_bytes())


def test_the_new_section_is_of_the_same_kind_as_the_last(tmp_path: Path) -> None:
    """Of both kinds, a table, which stands before what the sections before it say, and does not name another."""
    table = rb"xref\n"
    for make, starts in ((with_table, table), (with_streams, rb"\d+ 0 obj\n<<.*/Type /XRef"), (with_both, table)):
        target = tmp_path / "noted.pdf"
        append_changes(make(tmp_path), target, add_note("Hello"))
        data = target.read_bytes()
        last = re.search(rb"startxref\n(\d+)\n%%EOF\n\Z", data)
        assert last is not None
        assert re.match(starts, data[int(last[1]) :]) is not None
        assert b"/XRefStm" not in data[int(last[1]) :]


def test_nothing_changed_is_an_exact_copy(opened: Path, tmp_path: Path) -> None:
    target = tmp_path / "copy.pdf"
    assert append_changes(opened, target, lambda pdf: None) == frozenset()  # noqa: ARG005 (it changes nothing)
    assert target.read_bytes() == opened.read_bytes()


def test_what_is_made_and_not_used_is_left_out(opened: Path, tmp_path: Path) -> None:
    def change(pdf: pikepdf.Pdf) -> None:
        pdf.make_indirect(pikepdf.Dictionary(Unused=pikepdf.String("Not here")))
        add_note("Hello")(pdf)

    target = tmp_path / "noted.pdf"
    append_changes(opened, target, change)
    assert b"Not here" not in target.read_bytes()
    assert notes(target) == ["Hello"]


def test_new_streams_are_compressed_and_the_others_stay_as_they_are(tmp_path: Path) -> None:
    path = with_table(tmp_path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.Root.Plain = pdf.make_stream(b"plain " * 50)
        pdf.save(path, compress_streams=False, object_stream_mode=pikepdf.ObjectStreamMode.disable)

    def change(pdf: pikepdf.Pdf) -> None:
        pdf.Root.Plain.Marked = True
        pdf.Root.Plain.Other = pdf.make_stream(b"other " * 50)

    target = tmp_path / "changed.pdf"
    append_changes(path, target, change)
    with pikepdf.open(target) as pdf:
        plain, other = pdf.Root.Plain, pdf.Root.Plain.Other
        assert ("/Filter" in plain, plain.read_bytes()) == (False, b"plain " * 50)
        assert (other.Filter, other.read_bytes()) == (pikepdf.Name.FlateDecode, b"other " * 50)


def test_the_entries_of_the_end_of_the_file_are_kept(opened: Path, tmp_path: Path) -> None:
    with pikepdf.open(opened, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = "Contract"
        pdf.save(opened)
    target = tmp_path / "noted.pdf"
    append_changes(opened, target, add_note("Hello"))
    with pikepdf.open(opened) as before, pikepdf.open(target) as after:
        assert after.docinfo["/Title"] == "Contract"
        assert after.trailer.Root.objgen == before.trailer.Root.objgen
        # The first identifier says which file it is; the second, which version of it.
        assert bytes(after.trailer.ID[0]) == bytes(before.trailer.ID[0])
        assert bytes(after.trailer.ID[1]) != bytes(before.trailer.ID[1])


def test_a_file_that_does_not_end_in_a_line_break_gets_one_before_the_changes(tmp_path: Path) -> None:
    path = with_table(tmp_path)
    path.write_bytes(path.read_bytes().rstrip())
    target = tmp_path / "noted.pdf"
    append_changes(path, target, add_note("Hello"))
    check_appended(path, target)
    assert target.read_bytes()[path.stat().st_size :].startswith(b"\n")


def page_with(entries: str) -> str:
    """The page, with more entries."""
    return PAGE.removesuffix(">>") + f"{entries} >>"


def by_hand(path: Path, *, named: str = "", rows: bytes = b"", end: bytes = b"") -> Path:
    """A PDF of one page written by hand: its page has more entries (named), its table more rows, its end more keys."""
    write_by_hand(path, [CATALOG, TREE, page_with(named)])
    data = path.read_bytes()
    size = 4 + rows.count(b"\n")
    data = data.replace(b"xref\n0 4\n", b"xref\n0 %d\n" % size, 1).replace(b"/Size 4", b"/Size %d " % size + end)
    path.write_bytes(data.replace(b"trailer", rows + b"trailer"))
    return path


def test_a_new_object_never_takes_a_number_the_file_names(tmp_path: Path) -> None:
    """The page names two objects that do not exist, which stand for null: pikepdf would give their numbers to notes."""
    path = by_hand(tmp_path / "dangling.pdf", named="/Missing 4 0 R /Other [6 0 R]")
    target = tmp_path / "noted.pdf"
    append_changes(path, target, add_note("Hello"))
    with pikepdf.open(target) as pdf:
        numbers = {item.objgen[0] for item in pdf.objects if isinstance(item, pikepdf.Object)}
    assert not numbers & {4, 6}
    assert notes(target) == ["Hello"]


def test_a_new_object_never_takes_a_number_named_among_compressed_objects(tmp_path: Path) -> None:
    path = by_hand(tmp_path / "dangling.pdf", named="/Missing 4 0 R")
    data = path.read_bytes()
    # The page, compressed, as pikepdf cannot write a reference to an object that does not exist.
    page = page_with("/Missing 6 0 R").encode()
    held = b"3 0 " + page
    offsets = [data.index(b"%d 0 obj" % number) for number in (1, 2)]
    start = data.index(b"3 0 obj")
    stream = b"<< /Type /ObjStm /N 1 /First 4 /Length %d >>\nstream\n%s\nendstream" % (len(held), held)
    data = data[:start] + b"4 0 obj\n" + stream + b"\nendobj\n"
    rows = [(0, 0, 0), (1, offsets[0], 0), (1, offsets[1], 0), (2, 4, 0), (1, start, 0), (1, len(data), 0)]
    table = b"".join(bytes([kind]) + place.to_bytes(2) + bytes([index]) for kind, place, index in rows)
    section = b"5 0 obj\n<< /Type /XRef /Size 6 /W [1 2 1] /Root 1 0 R /Length %d >>\nstream\n%s\nendstream\nendobj\n"
    path.write_bytes(data + section % (len(table), table) + b"startxref\n%d\n%%%%EOF\n" % len(data))
    target = tmp_path / "noted.pdf"
    append_changes(path, target, add_note("Hello"))
    check_appended(path, target)
    with pikepdf.open(target) as pdf:
        assert 6 not in {item.objgen[0] for item in pdf.objects if isinstance(item, pikepdf.Object)}


def test_a_number_that_was_used_and_freed_is_not_used_again(tmp_path: Path) -> None:
    for freed in (b"0000000000 00002 f\r\n", b"0000000000 65535 f\r\n"):
        path = by_hand(tmp_path / "freed.pdf", rows=freed)
        target = tmp_path / "noted.pdf"
        append_changes(path, target, add_note("Hello"))
        with pikepdf.open(target) as pdf:
            assert 4 not in {item.objgen[0] for item in pdf.objects if isinstance(item, pikepdf.Object)}
        assert notes(target) == ["Hello"]


def test_a_number_named_far_from_the_objects_does_not_matter_unless_it_is_reached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = by_hand(tmp_path / "far.pdf", named="/Missing 987654321 0 R")
    append_changes(path, tmp_path / "noted.pdf", add_note("Hello"))
    monkeypatch.setattr(appending, "MOST_NUMBERS_SKIPPED", 0)
    path = by_hand(tmp_path / "near.pdf", named="/Missing 5 0 R")
    with pytest.raises(AppendError, match="names objects"):
        append_changes(path, tmp_path / "noted.pdf", add_note("Hello"))


def test_the_zeros_after_a_signature_are_gone_through_at_once(tmp_path: Path) -> None:
    """A signature is followed by zeros up to the room left for it: trying from each would take minutes with these."""
    path = by_hand(tmp_path / "zeros.pdf", named=f"/Contents <{'0' * 1_000_000}>")
    append_changes(path, tmp_path / "noted.pdf", add_note("Hello"))


def with_a_password(folder: Path) -> Path:
    """Without its password, which is not given (see test_encryption.py)."""
    return make_pdf_with_password(folder / "encrypted.pdf")


def wrong_hybrid(folder: Path) -> Path:
    """Its table names a cross-reference stream that is not there."""
    return by_hand(folder / "hybrid.pdf", end=b"/XRefStm 9 ")


def wrong_hybrid_before(folder: Path) -> Path:
    """One with changes behind, whose last section is a plain table: the one before counts too."""
    path = by_hand(folder / "plain.pdf")
    append_changes(path, folder / "behind.pdf", add_note("Hello"))
    data = (folder / "behind.pdf").read_bytes()
    (folder / "behind.pdf").write_bytes(data.replace(b"/Size 4 ", b"/XRefStm", 1))
    return folder / "behind.pdf"


def something_after_the_end(folder: Path) -> Path:
    path = with_table(folder)
    path.write_bytes(path.read_bytes() + b"\nsomething else\n")
    return path


def zeros_after_the_end(folder: Path) -> Path:
    path = with_table(folder)
    path.write_bytes(path.read_bytes() + bytes(16))
    return path


def something_before_the_start(folder: Path) -> Path:
    path = with_table(folder)
    path.write_bytes(b"something else\n" + path.read_bytes())
    return path


def without_its_table(folder: Path) -> Path:
    """Pikepdf finds its objects by going through the whole file, and repairs it."""
    path = with_table(folder)
    path.write_bytes(path.read_bytes().replace(b"\nxref\n", b"\nxxxx\n"))
    return path


def damaged_inside(folder: Path) -> Path:
    """One of its objects is not where its table says: pikepdf only warns once it reads it."""
    path = by_hand(folder / "damaged.pdf", named="/Extra 2 0 R")
    data = path.read_bytes()
    place = data.index(b"3 0 obj")
    path.write_bytes(data.replace(b"%010d 00000 n" % place, b"%010d 00000 n" % (place + 2)))
    return path


def wrongly_sized(folder: Path) -> Path:
    path = by_hand(folder / "sized.pdf")
    path.write_bytes(path.read_bytes().replace(b"/Size 4", b"/Size 400000000"))
    return path


@pytest.mark.parametrize(
    "make",
    [
        with_a_password,
        wrong_hybrid,
        wrong_hybrid_before,
        something_after_the_end,
        zeros_after_the_end,
        something_before_the_start,
        without_its_table,
        damaged_inside,
        wrongly_sized,
    ],
)
def test_a_pdf_that_cannot_be_changed_safely_is_told_apart(make: Callable[[Path], Path], tmp_path: Path) -> None:
    path = make(tmp_path)
    assert not can_append(path)
    with pytest.raises((AppendError, pikepdf.PasswordError)):
        append_changes(path, tmp_path / "noted.pdf", add_note("Hello"))
    assert not (tmp_path / "noted.pdf").exists()


def test_a_pdf_that_cannot_be_looked_into_is_not_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever the reason, it may still be read."""

    def fail(*_arguments: object) -> None:
        message = "not foreseen"
        raise RuntimeError(message)

    monkeypatch.setattr(appending, "_last_section", fail)
    assert not can_append(with_table(tmp_path))


def test_a_pdf_that_can_be_changed_is_told_too(opened: Path, tmp_path: Path) -> None:
    assert can_append(opened)
    append_changes(opened, tmp_path / "noted.pdf", add_note("Hello"))
    assert can_append(tmp_path / "noted.pdf")
    assert not can_append(tmp_path / "missing.pdf")


def test_a_broken_linearization_does_not_matter(tmp_path: Path) -> None:
    """Its data is for what reads the file as it is downloaded, and stops being used once something is behind."""
    path = make_linearized_pdf(tmp_path / "linearized.pdf", broken=True)
    target = tmp_path / "noted.pdf"
    append_changes(path, target, add_note("Hello"))
    check_appended(path, target)
    with pikepdf.open(target) as pdf:
        assert not pdf.is_linearized


def test_a_file_that_would_be_too_large_is_not_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = with_table(tmp_path)
    monkeypatch.setattr(appending, "LARGEST_FILE", path.stat().st_size)
    assert can_append(path)
    with pytest.raises(AppendError, match="too large"):
        append_changes(path, tmp_path / "noted.pdf", add_note("Hello"))
    monkeypatch.setattr(appending, "LARGEST_FILE", path.stat().st_size - 1)
    assert not can_append(path)


def number_changed(data: bytes, start: int) -> bytes:
    """A file with the first digit from a place changed for another."""
    found = re.compile(rb"\d").search(data, start)
    assert found is not None
    return data[: found.start()] + (b"1" if found[0] != b"1" else b"2") + data[found.end() :]


@pytest.mark.parametrize("wrong", ["place of an object", "section before", "last section", "byte before", "cut"])
def test_a_wrong_result_is_seen(wrong: str, tmp_path: Path) -> None:
    """What the check is for: each of these is a file that pikepdf opens, or may open, repairing it."""
    path, target = with_table(tmp_path), tmp_path / "noted.pdf"
    append_changes(path, target, add_note("Hello"))
    check_appended(path, target)
    data = target.read_bytes()
    size = path.stat().st_size
    row = re.compile(rb"\n\d{10} \d{5} n").search(data, size)
    assert row is not None
    damaged = {
        "place of an object": lambda: number_changed(data, row.start() + 5),
        "section before": lambda: number_changed(data, data.index(b"/Prev", size)),
        "last section": lambda: number_changed(data, data.index(b"startxref", size)),
        "byte before": lambda: data[: size // 2] + bytes([data[size // 2] ^ 1]) + data[size // 2 + 1 :],
        "cut": lambda: data[:-30],
    }
    target.write_bytes(damaged[wrong]())
    with pytest.raises((AppendError, pikepdf.PdfError)):
        check_appended(path, target)


END_WITH = b"/Info 2 0 R /ID [<aa> <bb>] /Extra 1 "


@pytest.mark.parametrize(
    ("said", "instead"),
    [
        (b"/Info", b"/Infx"),
        (b"/ID", b"/IX"),
        (b"<aa>", b"<ab>"),
        (b"/Root 1", b"/Root 2"),
        (b"/Root", b"/Roox"),
        (b"/Extra", b"/Extrb"),
        (b"/Extra 1", b"/XRefStm"),
    ],
)
def test_an_end_that_does_not_say_what_it_did_of_the_whole_file_is_seen(
    said: bytes, instead: bytes, tmp_path: Path
) -> None:
    """Readers take the last one: without /Info, the document has no title any more, and pikepdf says nothing."""
    path, target = by_hand(tmp_path / "ended.pdf", end=END_WITH), tmp_path / "noted.pdf"
    append_changes(path, target, add_note("Hello"))
    check_appended(path, target)
    data = target.read_bytes()
    place = data.rindex(said)
    assert place > path.stat().st_size
    target.write_bytes(data[:place] + instead + data[place + len(said) :])
    with pytest.raises((AppendError, pikepdf.PdfError)):
        check_appended(path, target)


def test_what_a_hybrid_hides_from_old_readers_is_changed_too(tmp_path: Path) -> None:
    """Its table says that those objects are free; what is written behind says where they are now."""
    note = "<< /Type /Annot /Subtype /Text /Rect [50 50 70 70] /Contents (Before) >>"
    path = write_hybrid(tmp_path / "hybrid.pdf", [CATALOG, TREE, page_with("/Annots [4 0 R]"), note], hidden={3, 4})
    assert notes(path) == ["Before"]

    def change(pdf: pikepdf.Pdf) -> None:
        pdf.pages[0].obj.Annots[0].Contents = pikepdf.String("After")
        add_note("Hello")(pdf)

    target, again = tmp_path / "noted.pdf", tmp_path / "again.pdf"
    append_changes(path, target, change)
    check_appended(path, target)
    assert notes(target) == ["After", "Hello"]
    append_changes(target, again, add_note("And another"))
    check_appended(target, again)
    assert notes(again) == ["After", "Hello", "And another"]
    read = Poppler.Document.new_from_file(again.as_uri(), None).get_page(0).get_annot_mapping()
    assert sorted(found.annot.get_contents() for found in read) == ["After", "And another", "Hello"]


@pytest.mark.skipif(shutil.which("qpdf") is None, reason="qpdf is not installed")
def test_another_program_finds_nothing_wrong(opened: Path, tmp_path: Path) -> None:
    target = tmp_path / "noted.pdf"
    append_changes(opened, target, add_note("Hello"))
    done = subprocess.run(["qpdf", "--check", target], capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
