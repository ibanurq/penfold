"""Files attached to the document as a whole: reading, adding, renaming, deleting and saving them."""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pikepdf
import pytest

from penfold.document.attachments import (
    UNKNOWN_TYPE,
    AddedFiles,
    Attachment,
    AttachmentError,
    in_order,
    is_program,
    read_attachments,
    with_free_names,
)
from penfold.document.commands.attachments import AddAttachments, DeleteAttachments, RenameAttachment, name_taken
from penfold.document.commands.pages import AddPages
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.history import Change
from penfold.document.saving import save
from penfold.errors import PasswordRequiredError
from tests.sample_pdfs import make_pdf, make_pdf_with_attachments, make_pdf_with_encrypted_attachment

FILES = {"notes.txt": b"Some notes", "Photo.png": b"\x89PNG data", "ábaco.csv": b"a,b"}


@pytest.fixture
def attached(tmp_path: Path) -> Path:
    return make_pdf_with_attachments(tmp_path / "attached.pdf", FILES, outside=("far away.doc",), associated=True)


@pytest.fixture
def document(attached: Path) -> Iterator[OpenDocument]:
    opened = OpenDocument.open(attached)
    yield opened
    opened.close()


def names(document: OpenDocument) -> list[str]:
    return [attachment.name for attachment in document.attachments]


def saved_tree(path: Path) -> dict[str, dict[str, str]]:
    """The file specifications of a saved PDF by their key, with their texts (/F, /UF, /Desc)."""
    with pikepdf.open(path) as pdf:
        names = pdf.Root.get("/Names")
        if not isinstance(names, pikepdf.Dictionary) or "/EmbeddedFiles" not in names:
            return {}
        return {
            str(key): {entry: str(item) for entry, item in value.items() if isinstance(item, pikepdf.String)}
            for key, value in pikepdf.NameTree(names.EmbeddedFiles).items()
        }


def associated_names(path: Path) -> list[str]:
    """The names of the document's associated files (/AF) of a saved PDF."""
    with pikepdf.open(path) as pdf:
        return sorted(str(item.UF) for item in pdf.Root.AF.as_list())


def saved_files(path: Path, password: str = "") -> dict[str, bytes]:
    with pikepdf.open(path, password=password) as pdf:
        return {name: spec.get_file().read_bytes() for name, spec in pdf.attachments.items() if "/EF" in spec.obj}


def a_file(tmp_path: Path, name: str, data: bytes = b"content") -> Path:
    path = tmp_path / "files" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return path


# Reading.


def test_the_files_of_a_pdf_are_read_in_the_order_of_their_names(document: OpenDocument) -> None:
    assert names(document) == ["ábaco.csv", "far away.doc", "notes.txt", "Photo.png"]  # no capitals nor accents count
    notes = document.attachments[2]
    assert (notes.key, notes.source, notes.tree_key, notes.embedded) == ("0:notes.txt", 0, "notes.txt", True)
    assert notes.mime_type == "text/plain"  # guessed from the name when the PDF does not say it
    assert not document.attachments[1].embedded  # only named


def test_a_pdf_without_files_has_none(tmp_path: Path) -> None:
    with pikepdf.open(make_pdf(tmp_path / "plain.pdf")) as pdf:
        assert read_attachments(pdf, 0) == []


def test_the_name_comes_from_the_unicode_name_then_the_file_name_then_the_key() -> None:
    pdf = pikepdf.new()
    tree = pikepdf.NameTree.new(pdf)
    tree["a"] = pikepdf.Dictionary(F=pikepdf.String("folder\\old.txt"), UF=pikepdf.String("über.txt"))
    tree["b"] = pikepdf.Dictionary(F=pikepdf.String("some/folder/plain.txt"))
    tree["c"] = pikepdf.Dictionary()
    tree["d"] = pikepdf.String("just a string.pdf")
    pdf.Root.Names = pikepdf.Dictionary(EmbeddedFiles=tree.obj)
    assert {attachment.tree_key: attachment.name for attachment in read_attachments(pdf, 0)} == {
        "a": "über.txt",
        "b": "plain.txt",
        "c": "c",
        "d": "just a string.pdf",
    }


def test_the_type_the_pdf_gives_is_kept() -> None:
    pdf = pikepdf.new()
    stream = pikepdf.Stream(pdf, b"x")
    stream.Subtype = pikepdf.Name("/image/x-png")
    tree = pikepdf.NameTree.new(pdf)
    tree["shot"] = pikepdf.Dictionary(F=pikepdf.String("shot"), EF=pikepdf.Dictionary(F=stream))
    pdf.Root.Names = pikepdf.Dictionary(EmbeddedFiles=tree.obj)
    [shot] = read_attachments(pdf, 3)
    assert (shot.mime_type, shot.key, shot.source) == ("image/x-png", "3:shot", 3)


def test_a_broken_tree_counts_as_no_files() -> None:
    pdf = pikepdf.new()
    pdf.Root.Names = pikepdf.Dictionary(EmbeddedFiles=pikepdf.Dictionary(Kids=pikepdf.Array([3])))
    assert read_attachments(pdf, 0) == []


def test_the_content_of_a_file_is_read_from_the_pdf(document: OpenDocument, tmp_path: Path) -> None:
    notes = document.attachments[2]
    assert document.attachment_data(notes) == b"Some notes"
    document.write_attachment(notes, tmp_path / "out.txt")
    assert (tmp_path / "out.txt").read_bytes() == b"Some notes"


def test_a_file_outside_the_pdf_cannot_be_read(document: OpenDocument, tmp_path: Path) -> None:
    with pytest.raises(AttachmentError, match="not inside"):
        document.attachment_data(document.attachments[1])
    with pytest.raises(AttachmentError):
        document.write_attachment(document.attachments[1], tmp_path / "far.doc")


# Names and programs.


def test_free_names_are_given_to_files_whose_name_is_taken() -> None:
    present = [Attachment("photo.png", "0:a")]
    added = [Attachment("photo.png", "added:1"), Attachment("photo.png", "added:2"), Attachment("other", "added:3")]
    assert [item.name for item in with_free_names(added, present)] == ["photo (2).png", "photo (3).png", "other"]


def test_attachments_go_in_the_order_of_their_names() -> None:
    attachments = [Attachment(name, name) for name in ("b", "Á", "a", "B")]
    assert [item.name for item in in_order(attachments)] == ["a", "Á", "B", "b"]


@pytest.mark.parametrize(
    ("name", "start", "program"),
    [
        ("setup.exe", b"", True),
        ("Install.MSI", b"", True),
        ("run.sh", b"", True),
        ("app.desktop", b"", True),
        ("Tool.AppImage", b"", True),
        ("library.jar", b"", True),
        ("report.pdf", b"%PDF", False),
        ("notes.txt", b"#!/bin/sh", True),  # a script, whatever its name
        ("a program", b"\x7fELF", True),
        ("windows.dat", b"MZ\x90\x00", True),
        ("photo.png", b"\x89PNG", False),
        (".sh", b"", False),  # a hidden file with no extension
        ("leeme.txt                    .exe", b"", True),  # spaces to hide the extension
        ("leeme.txt", b"MZ\x90\x00", True),  # a program named as text
        ("virus.exe .", b"", True),  # Windows drops dots and spaces at the end
        ("photo\u202egnp.exe", b"", True),  # shown backwards from the mark: "photoexe.png"
    ],
)
def test_programs_and_scripts_are_known_by_extension_or_start(name: str, start: bytes, program: bool) -> None:
    assert is_program(name, start) is program


# Added files.


def test_an_added_file_is_copied_at_once(tmp_path: Path) -> None:
    original = a_file(tmp_path, "sheet.xlsx", b"first")
    files = AddedFiles()
    attachment = files.take(original)
    original.write_bytes(b"changed afterwards")
    assert attachment.name == "sheet.xlsx"
    assert attachment.key == "added:1"
    assert attachment.mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert attachment.file is not None
    assert attachment.file.read_bytes() == b"first"
    assert files.take(original).key == "added:2"
    files.close()
    assert not attachment.file.exists()


def test_a_file_of_an_unknown_type_has_the_generic_type(tmp_path: Path) -> None:
    files = AddedFiles()
    assert files.take(a_file(tmp_path, "data.zzzunknown")).mime_type == UNKNOWN_TYPE
    files.close()


@pytest.mark.parametrize("name", ["missing.txt", ""])
def test_what_cannot_be_read_is_not_taken(tmp_path: Path, name: str) -> None:
    files = AddedFiles()
    with pytest.raises(AttachmentError):
        files.take(tmp_path / name)  # a missing file, or a folder
    files.close()


# Edits.


def test_files_are_added_as_one_edit_with_free_names(document: OpenDocument, tmp_path: Path) -> None:
    taken = [document.take_file(a_file(tmp_path, "notes.txt")), document.take_file(a_file(tmp_path, "zz.bin"))]
    command = AddAttachments(document, taken)
    assert command.changes == Change.ATTACHMENTS
    changes: list[Change] = []
    document.add_listener(changes.append)
    document.execute(command)
    assert names(document) == ["ábaco.csv", "far away.doc", "notes (2).txt", "notes.txt", "Photo.png", "zz.bin"]
    assert changes == [Change.ATTACHMENTS]
    assert document.attachment_data(document.attachments[2]) == b"content"
    document.undo()
    assert names(document) == ["ábaco.csv", "far away.doc", "notes.txt", "Photo.png"]
    assert not document.is_modified


def test_adding_nothing_is_refused(document: OpenDocument) -> None:
    with pytest.raises(ValueError, match="no attachments"):
        AddAttachments(document, [])


def test_an_attachment_is_renamed_and_put_in_order(document: OpenDocument) -> None:
    notes = document.attachments[2]
    command = RenameAttachment(document, notes, "a list.txt")
    document.execute(command)
    assert names(document) == ["a list.txt", "ábaco.csv", "far away.doc", "Photo.png"]
    assert document.attachments[0].key == notes.key
    assert command.attachment == document.attachments[0]
    document.undo()
    assert document.attachments[2] == notes


def test_a_name_another_attachment_has_is_taken(document: OpenDocument) -> None:
    notes = document.attachments[2]
    assert name_taken(document, notes, "Photo.png")
    assert not name_taken(document, notes, "photo.png")  # names differ in capitals, as files do
    assert not name_taken(document, notes, "notes.txt")  # its own
    with pytest.raises(ValueError, match="cannot rename"):
        RenameAttachment(document, notes, "Photo.png")
    with pytest.raises(ValueError, match="cannot rename"):
        RenameAttachment(document, notes, "  ")


def test_renaming_what_is_not_attached_is_refused(document: OpenDocument) -> None:
    with pytest.raises(ValueError, match="not attached"):
        RenameAttachment(document, Attachment("other", "added:9"), "new")


def test_attachments_are_deleted_as_one_edit(document: OpenDocument) -> None:
    document.execute(DeleteAttachments(document, document.attachments[:2]))
    assert names(document) == ["notes.txt", "Photo.png"]
    document.undo()
    assert names(document) == ["ábaco.csv", "far away.doc", "notes.txt", "Photo.png"]


def test_deleting_nothing_or_what_is_not_attached_is_refused(document: OpenDocument) -> None:
    with pytest.raises(ValueError, match="no attachments"):
        DeleteAttachments(document, [])
    with pytest.raises(ValueError, match="not in the document"):
        DeleteAttachments(document, [Attachment("other", "added:9")])


# Saving.


def test_files_left_alone_are_saved_as_they_were(document: OpenDocument, attached: Path, tmp_path: Path) -> None:
    plan = document.save_plan(tmp_path / "saved.pdf")
    assert plan.attachments is None
    save(plan)
    assert saved_tree(tmp_path / "saved.pdf").keys() == saved_tree(attached).keys()
    assert saved_tree(tmp_path / "saved.pdf")["notes.txt"]["/Desc"] == "About notes.txt"


def test_files_added_back_and_forth_leave_the_pdf_alone(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(DeleteAttachments(document, document.attachments[:1]))
    document.undo()
    assert document.save_plan(tmp_path / "saved.pdf").attachments is None


def test_an_added_file_is_saved_as_the_standard_asks(document: OpenDocument, tmp_path: Path) -> None:
    data = b"cell,cell\n" * 200
    document.execute(AddAttachments(document, [document.take_file(a_file(tmp_path, "table.csv", data))]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    assert saved_files(target)["table.csv"] == data
    with pikepdf.open(target) as pdf:
        specification = pdf.attachments["table.csv"].obj
        assert specification.Type == pikepdf.Name.Filespec
        assert specification.F == specification.UF == "table.csv"
        stream = specification.EF.F
        assert specification.EF.UF.objgen == stream.objgen
        assert stream.Type == pikepdf.Name.EmbeddedFile
        assert str(stream.Subtype) == "/text/csv"
        assert stream.Params.Size == len(data)
        assert bytes(stream.Params.CheckSum) == hashlib.md5(data, usedforsecurity=False).digest()
        assert str(stream.Params.CreationDate).endswith("Z")
        assert str(stream.Params.ModDate).startswith("D:")
        assert stream.Filter == pikepdf.Name.FlateDecode  # compressed
        keys = list(pikepdf.NameTree(pdf.Root.Names.EmbeddedFiles).keys())
        assert keys == sorted(keys)  # the tree keeps them in order (7.9.6)


def test_the_saved_file_is_the_one_added_not_the_one_on_disk(document: OpenDocument, tmp_path: Path) -> None:
    original = a_file(tmp_path, "draft.txt", b"as added")
    document.execute(AddAttachments(document, [document.take_file(original)]))
    original.unlink()
    save(document.save_plan(tmp_path / "saved.pdf"))
    assert saved_files(tmp_path / "saved.pdf")["draft.txt"] == b"as added"


def test_a_renamed_file_is_saved_with_its_new_name(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(RenameAttachment(document, document.attachments[2], "my notes.txt"))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    tree = saved_tree(target)
    assert sorted(tree) == ["Photo.png", "far away.doc", "my notes.txt", "ábaco.csv"]
    assert tree["my notes.txt"]["/F"] == tree["my notes.txt"]["/UF"] == "my notes.txt"
    assert tree["my notes.txt"]["/Desc"] == "About notes.txt"  # the rest is kept
    assert saved_files(target)["my notes.txt"] == b"Some notes"
    assert "my notes.txt" in associated_names(target)  # the associated file is the same one


def test_deleted_files_leave_the_pdf_and_its_associated_files(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(DeleteAttachments(document, [document.attachments[3]]))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    assert sorted(saved_tree(target)) == ["far away.doc", "notes.txt", "ábaco.csv"]
    assert associated_names(target) == ["notes.txt", "ábaco.csv"]


def test_without_files_the_tree_goes_and_the_other_names_stay(attached: Path, tmp_path: Path) -> None:
    with pikepdf.open(attached, allow_overwriting_input=True) as pdf:
        pdf.Root.Names.Dests = pikepdf.Dictionary(Names=pikepdf.Array())
        pdf.save(attached)
    document = OpenDocument.open(attached)
    document.execute(DeleteAttachments(document, document.attachments))
    save(document.save_plan(tmp_path / "saved.pdf"))
    with pikepdf.open(tmp_path / "saved.pdf") as pdf:
        assert list(pdf.Root.Names.keys()) == ["/Dests"]
    document.close()


def test_without_files_nor_other_names_the_names_go(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(DeleteAttachments(document, document.attachments))
    save(document.save_plan(tmp_path / "saved.pdf"))
    with pikepdf.open(tmp_path / "saved.pdf") as pdf:
        assert "/Names" not in pdf.Root


def test_extracted_pages_take_none_of_the_files(document: OpenDocument, tmp_path: Path) -> None:
    plan = document.extract_plan([0], tmp_path / "extracted.pdf")
    assert plan.attachments == ()
    save(plan)
    assert saved_tree(tmp_path / "extracted.pdf") == {}
    assert associated_names(tmp_path / "extracted.pdf") == []


# Other PDFs.


def test_added_pages_bring_their_files_and_take_them_away_on_undo(document: OpenDocument, tmp_path: Path) -> None:
    other = make_pdf_with_attachments(tmp_path / "other.pdf", {"notes.txt": b"Other notes", "new.txt": b"New"})
    added = document.add_source(other)
    command = AddPages(document, added, 1)
    assert Change.ATTACHMENTS in command.changes
    document.execute(command)
    assert names(document) == ["ábaco.csv", "far away.doc", "new.txt", "notes (2).txt", "notes.txt", "Photo.png"]
    assert document.attachment_data(document.attachments[3]) == b"Other notes"
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    assert saved_files(target)["notes (2).txt"] == b"Other notes"
    assert saved_tree(target)["notes (2).txt"]["/Desc"] == "About notes.txt"
    document.undo()
    assert names(document) == ["ábaco.csv", "far away.doc", "notes.txt", "Photo.png"]


def test_added_pages_without_files_do_not_change_them(document: OpenDocument, tmp_path: Path) -> None:
    command = AddPages(document, document.add_source(make_pdf(tmp_path / "plain.pdf")), 0)
    assert Change.ATTACHMENTS not in command.changes


def test_a_merged_document_has_the_files_of_every_pdf(tmp_path: Path) -> None:
    first = make_pdf_with_attachments(tmp_path / "first.pdf", {"a.txt": b"first a", "b.txt": b"b"})
    second = make_pdf_with_attachments(tmp_path / "second.pdf", {"a.txt": b"second a"})
    merged = OpenDocument.merge(
        [PdfToMerge(first), PdfToMerge(make_pdf(tmp_path / "plain.pdf")), PdfToMerge(second)],
        tmp_path / "merged.pdf",
        bookmark_per_file=False,
        keep_bookmarks=False,
        respect_permissions=True,
    )
    assert names(merged) == ["a (2).txt", "a.txt", "b.txt"]
    save(merged.save_plan())
    assert saved_files(tmp_path / "merged.pdf") == {"a.txt": b"first a", "a (2).txt": b"second a", "b.txt": b"b"}
    merged.close()


def test_closing_the_document_removes_the_files_added(document: OpenDocument, tmp_path: Path) -> None:
    attachment = document.take_file(a_file(tmp_path, "gone.txt"))
    assert attachment.file is not None
    document.close()
    assert not attachment.file.exists()


# Rare PDFs.


def test_a_pdf_that_encrypts_its_files_apart_has_them_locked(tmp_path: Path) -> None:
    path = make_pdf_with_encrypted_attachment(tmp_path / "secret.pdf", "secret.txt", b"Secret notes", "key")
    with pytest.raises(PasswordRequiredError):
        OpenDocument.open(path)  # qpdf asks for the password to open the whole PDF
    document = OpenDocument.open(path, "key")
    try:
        [secret] = document.attachments
        assert (secret.name, secret.embedded, secret.locked) == ("secret.txt", True, True)
        with pytest.raises(AttachmentError):
            document.attachment_data(secret)
    finally:
        document.close()


def test_the_files_of_an_encrypted_pdf_are_not_locked(tmp_path: Path) -> None:
    path = make_pdf_with_attachments(tmp_path / "attached.pdf", FILES)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="key"))
    document = OpenDocument.open(path, "key")
    try:
        assert not any(attachment.locked for attachment in document.attachments)
        assert document.attachment_data(document.attachments[1]) == b"Some notes"
    finally:
        document.close()


def test_the_files_of_a_portfolio_are_listed_and_kept(attached: Path, tmp_path: Path) -> None:
    with pikepdf.open(attached, allow_overwriting_input=True) as pdf:
        pdf.Root.Collection = pikepdf.Dictionary(Type=pikepdf.Name.Collection, View=pikepdf.Name.T)
        pdf.save(attached)
    document = OpenDocument.open(attached)
    try:
        assert names(document) == ["ábaco.csv", "far away.doc", "notes.txt", "Photo.png"]
        document.execute(RenameAttachment(document, document.attachments[2], "list.txt"))
        save(document.save_plan(tmp_path / "saved.pdf"))
    finally:
        document.close()
    with pikepdf.open(tmp_path / "saved.pdf") as pdf:
        assert pdf.Root.Collection.View == pikepdf.Name.T
    assert sorted(saved_files(tmp_path / "saved.pdf")) == ["Photo.png", "list.txt", "ábaco.csv"]
