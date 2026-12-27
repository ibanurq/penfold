"""Saving: the PDF changed in place, nothing lost, never a damaged file."""

import copy
import dataclasses
import stat
import sys
from pathlib import Path

import pikepdf
import pytest

from penfold.document.annotations import AnnotationGroup, Kind, managed_copy, new_annotation
from penfold.document.commands.annotations import AddAnnotations, ChangeAnnotation, DeleteAnnotations
from penfold.document.commands.pages import DeletePages, MovePages, RotatePages
from penfold.document.conversations import with_replies
from penfold.document.document import OpenDocument
from penfold.document.pages import Page
from penfold.document.pdf_values import numbers
from penfold.document.saving import save
from penfold.document.sources import SourceFile
from penfold.errors import FileInUseError, SaveError
from penfold.system import files
from tests.sample_pdfs import make_pdf, make_pdf_with_odd_annotations, make_pdf_with_permissions, syntax_problems

PAGE_WIDTHS = [100, 101, 102, 103, 104]
URI = "https://example.org/"


def make_rich_pdf(path: Path) -> Path:
    """Five pages told apart by their width, with labels, an outline, a form and a note from another program."""
    pdf = pikepdf.new()
    for width in PAGE_WIDTHS:
        pdf.add_blank_page(page_size=(width, 200))
    pages = pdf.pages
    pages[3].obj.Rotate = 90
    pdf.Root.PageLabels = pikepdf.Dictionary(
        Nums=pikepdf.Array([0, pikepdf.Dictionary(S=pikepdf.Name.r), 2, pikepdf.Dictionary(S=pikepdf.Name.D)])
    )
    _add_outline(pdf)
    _add_form(pdf)
    note = pikepdf.Dictionary(
        Type=pikepdf.Name.Annot,
        Subtype=pikepdf.Name.Text,
        Rect=[10, 10, 30, 30],
        Contents=pikepdf.String("Hello"),
        T=pikepdf.String("Someone"),
    )
    pages[4].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(note)]))
    pdf.save(path)
    return path


def _add_outline(pdf: pikepdf.Pdf) -> None:
    pages = pdf.pages
    with pdf.open_outline() as outline:
        chapter = pikepdf.OutlineItem("Chapter", pikepdf.Array([pages[2].obj, pikepdf.Name.FitH, 150]))
        chapter.children.append(pikepdf.OutlineItem("Section", pikepdf.Array([pages[3].obj, pikepdf.Name.Fit])))
        chapter.children.append(pikepdf.OutlineItem("Deleted", pikepdf.Array([pages[1].obj, pikepdf.Name.Fit])))
        chapter.is_closed = True
        cover = pikepdf.OutlineItem("Cover", pikepdf.Array([pages[0].obj, pikepdf.Name.XYZ, 0, 180, 2]))
        web = pikepdf.OutlineItem("Web", action=pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String(URI)))
        outline.root.extend([cover, chapter, web])
    pdf.Root.Outlines.First.C = pikepdf.Array([1, 0, 0])
    pdf.Root.Outlines.First.F = 2  # Bold.


def _add_form(pdf: pikepdf.Pdf) -> None:
    fields = []
    for name, page in (("kept", pdf.pages[0]), ("gone", pdf.pages[1])):
        widget = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Widget,
                FT=pikepdf.Name.Tx,
                T=pikepdf.String(name),
                Rect=[0, 0, 50, 20],
                P=page.obj,
            )
        )
        page.obj.Annots = pdf.make_indirect(pikepdf.Array([widget]))
        fields.append(widget)
    pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array(fields)))


@pytest.fixture
def document(tmp_path: Path) -> OpenDocument:
    return OpenDocument.open(make_rich_pdf(tmp_path / "rich.pdf"))


def save_over(document: OpenDocument, target: Path | None = None) -> pikepdf.Pdf:
    """Save the document and open the result to look at it."""
    plan = document.save_plan(target)
    save(plan)
    document.mark_saved(plan)
    return pikepdf.open(plan.target)


def widths(pdf: pikepdf.Pdf) -> list[int]:
    return [int(page.mediabox[2]) for page in pdf.pages]


def outline_titles(pdf: pikepdf.Pdf) -> list[str]:
    with pdf.open_outline() as outline:
        return [item.title for item in outline.root] + [item.title for item in outline.root[1].children]


def test_pages_are_saved_in_their_order_and_turn(document: OpenDocument) -> None:
    document.execute(RotatePages(document, [3], 90))
    document.execute(MovePages(document, [3], 0))
    document.execute(DeletePages(document, [2]))
    with save_over(document) as pdf:
        assert widths(pdf) == [103, 100, 102, 104]
        assert [page.obj.get("/Rotate") for page in pdf.pages] == [180, None, None, None]
        assert not syntax_problems(pdf)
    assert not document.is_modified


def test_each_page_keeps_its_label(document: OpenDocument) -> None:
    document.execute(MovePages(document, [0, 1], 5))
    document.execute(DeletePages(document, [0]))
    with save_over(document) as pdf:
        assert pdf.Root.PageLabels.Nums == pikepdf.Array(
            [0, pikepdf.Dictionary(S=pikepdf.Name.D, St=2), 2, pikepdf.Dictionary(S=pikepdf.Name.r)]
        )
    reopened = OpenDocument.open(document.path)
    assert [reopened.page_label(position) for position in range(4)] == ["2", "3", "i", "ii"]


def test_a_pdf_without_labels_gets_none(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    document.execute(MovePages(document, [0], 3))
    with save_over(document) as pdf:
        assert "/PageLabels" not in pdf.Root


def test_the_outline_keeps_destinations_actions_and_style(document: OpenDocument) -> None:
    document.execute(MovePages(document, [0], 5))
    with save_over(document) as pdf, pdf.open_outline() as outline:
        cover, chapter, web = outline.root
        assert (cover.title, int(cover.obj.F), list(cover.obj.C)) == ("Cover", 2, [1, 0, 0])
        assert list(cover.destination)[1:] == [pikepdf.Name.XYZ, 0, 180, 2]
        assert cover.destination[0].objgen == pdf.pages[4].obj.objgen
        assert list(chapter.destination)[1:] == [pikepdf.Name.FitH, 150]
        assert (chapter.is_closed, int(chapter.obj.Count)) == (True, -2)
        assert web.action.URI == URI
        assert "/PageMode" not in pdf.Root  # Only chosen in Protection and Initial View.
        assert not syntax_problems(pdf)


def test_bookmarks_of_deleted_pages_are_left_out(document: OpenDocument) -> None:
    document.execute(DeletePages(document, [1]))
    with save_over(document) as pdf:
        assert outline_titles(pdf) == ["Cover", "Chapter", "Web", "Section"]
        assert int(pdf.Root.Outlines.Count) == 3


def test_notes_of_other_programs_are_kept_as_they_were(document: OpenDocument) -> None:
    document.execute(MovePages(document, [4], 0))
    with save_over(document) as pdf:
        note = pdf.pages[0].obj.Annots[0]
        assert (note.Subtype, str(note.Contents), str(note.T)) == (pikepdf.Name.Text, "Hello", "Someone")


def add_popup(path: Path) -> None:
    """Give the note of the rich PDF a pop-up window, after a link, as other programs do."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[4].obj
        note = page.Annots[0]
        popup = pdf.make_indirect(
            pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Popup, Rect=[30, 30, 90, 60], Parent=note)
        )
        note.Popup = popup
        link = pdf.make_indirect(
            pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=[0, 0, 5, 5])
        )
        page.Annots = pdf.make_indirect(pikepdf.Array([link, note, popup]))
        pdf.save(path)


def test_a_deleted_note_of_another_program_is_taken_out_with_its_popup(tmp_path: Path) -> None:
    path = make_rich_pdf(tmp_path / "rich.pdf")
    add_popup(path)
    document = OpenDocument.open(path)
    note = document.annotations[0]
    assert (note.text, note.origin) == ("Hello", 1)
    document.execute(MovePages(document, [4], 0))
    document.execute(DeleteAnnotations(document, [note]))
    with save_over(document) as pdf:
        annots = pdf.pages[0].obj.Annots
        assert [annots[index].Subtype for index in range(len(annots))] == [pikepdf.Name.Link]
    assert OpenDocument.open(path).annotations == []


@pytest.mark.parametrize("without", ["parent", "number", "number of its own"])
def test_a_popup_goes_with_its_note_whichever_names_the_other(tmp_path: Path, without: str) -> None:
    """Its /Parent is optional, and a note without a number (a direct object) cannot be named in it.

    Nor can a popup without one be named by its note: then it is its /Parent that says it.
    """
    path = make_rich_pdf(tmp_path / "rich.pdf")
    add_popup(path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        annots = pdf.pages[4].obj.Annots
        if without == "number of its own":
            annots[2] = copy.copy(annots[2])
        else:
            del annots[2].Parent
        if without == "number":
            annots[1] = copy.copy(annots[1])
        other = pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Popup, Rect=[90, 30, 150, 60])
        annots.append(pdf.make_indirect(other))  # That of no note: it is left as it was.
        pdf.save(path)
    document = OpenDocument.open(path)
    [note] = document.annotations
    document.execute(DeleteAnnotations(document, [note]))
    with save_over(document) as pdf:
        annots = pdf.pages[4].obj.Annots
        left = [annots[index] for index in range(len(annots))]
        assert [item.Subtype for item in left] == [pikepdf.Name.Link, pikepdf.Name.Popup]
        assert left[1].Rect[0] == 90


def test_undoing_a_deletion_keeps_the_note_in_the_pdf(document: OpenDocument) -> None:
    document.execute(DeleteAnnotations(document, document.annotations))
    document.undo()
    with save_over(document) as pdf:
        assert str(pdf.pages[4].obj.Annots[0].Contents) == "Hello"


def test_a_changed_note_of_another_program_is_written_again(document: OpenDocument) -> None:
    note = document.annotations[0]
    changed = dataclasses.replace(note, text="Bye", color=(0.4, 0.6, 1.0), managed=True)
    document.execute(ChangeAnnotation(document, note, changed))
    with save_over(document) as pdf:
        annots = pdf.pages[4].obj.Annots
        assert [str(annots[index].Subtype) for index in range(len(annots))] == ["/Text", "/Popup"]
        assert (str(annots[0].Contents), str(annots[0].T)) == ("Bye", "Someone")


def test_annotations_made_and_deleted_are_not_written(document: OpenDocument) -> None:
    made = new_annotation(Kind.RECTANGLE, 0, (10, 10, 50, 50), (1.0, 0.0, 0.0), "Alex")
    document.execute(AddAnnotations(document, [made]))
    document.execute(DeleteAnnotations(document, [made]))
    with save_over(document) as pdf:
        assert [str(page.obj.Annots[0].Subtype) for page in pdf.pages if "/Annots" in page.obj] == [
            "/Widget",
            "/Widget",
            "/Text",
        ]


def test_printing_leaves_out_deleted_annotations(document: OpenDocument, tmp_path: Path) -> None:
    document.execute(DeleteAnnotations(document, document.annotations))
    plan = document.print_plan(tmp_path / "print.pdf", frozenset())
    save(plan)
    with pikepdf.open(plan.target) as pdf:
        assert len(pdf.pages[4].obj.Annots) == 0


def test_form_fields_of_deleted_pages_are_removed(document: OpenDocument) -> None:
    document.execute(DeletePages(document, [1]))
    with save_over(document) as pdf:
        fields = pdf.Root.AcroForm.Fields
        assert [str(fields[index].T) for index in range(len(fields))] == ["kept"]
        assert not syntax_problems(pdf)


def test_saving_again_starts_from_the_pdf_as_it_was_opened(document: OpenDocument) -> None:
    document.execute(DeletePages(document, [0]))
    save_over(document).close()
    document.undo()
    document.execute(DeletePages(document, [4]))
    assert document.is_modified
    with save_over(document) as pdf:
        assert widths(pdf) == [100, 101, 102, 103]


def test_undoing_after_saving_brings_back_the_changes_to_save(document: OpenDocument) -> None:
    document.execute(DeletePages(document, [0]))
    save_over(document).close()
    document.undo()
    assert document.is_modified
    document.redo()
    assert not document.is_modified


def test_save_as_writes_another_file_that_becomes_the_document(document: OpenDocument, tmp_path: Path) -> None:
    original = document.path
    before = original.read_bytes()
    document.execute(DeletePages(document, [0]))
    with save_over(document, tmp_path / "copy.pdf") as pdf:
        assert len(pdf.pages) == 4
    assert document.path == tmp_path / "copy.pdf"
    assert document.file_name == "copy.pdf"
    assert original.read_bytes() == before


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no permission bits: chmod only makes a file read-only")
def test_saving_over_a_file_keeps_its_permissions(document: OpenDocument) -> None:
    document.path.chmod(0o640)
    save_over(document).close()
    assert stat.S_IMODE(document.path.stat().st_mode) == 0o640


def test_a_failed_save_leaves_the_file_as_it_was(document: OpenDocument, monkeypatch: pytest.MonkeyPatch) -> None:
    before = document.path.read_bytes()
    document.execute(DeletePages(document, [0]))

    def broken_check(path: Path, page_count: int, _password: str) -> None:
        raise SaveError(f"{path} has no {page_count} pages")

    monkeypatch.setattr("penfold.document.saving._check", broken_check)
    with pytest.raises(SaveError):
        save(document.save_plan())
    assert document.path.read_bytes() == before
    assert [path.name for path in document.path.parent.iterdir()] == [document.path.name]
    assert document.is_modified


def test_a_file_another_program_has_open_is_left_as_it_was_and_said_so(
    document: OpenDocument, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As the system tells (on Windows, penfold/system/windows/files.py): whoever saves can tell the user."""
    before = document.path.read_bytes()
    document.execute(DeletePages(document, [0]))

    def in_use(_new: Path, target: Path) -> None:
        raise FileInUseError(str(target))

    monkeypatch.setattr(files, "replace_file", in_use)
    with pytest.raises(FileInUseError):
        save(document.save_plan())
    assert document.path.read_bytes() == before
    assert [path.name for path in document.path.parent.iterdir()] == [document.path.name]


@pytest.mark.parametrize(
    ("step", "error"),
    [
        ("penfold.document.saving._write_labels", RuntimeError("/Count is wrong after flattening pages tree")),
        # Not a pikepdf.PdfError in every version of pikepdf.
        ("penfold.document.saving._check", pikepdf.PasswordError("invalid password")),
    ],
)
def test_anything_unexpected_is_a_failed_save_that_leaves_the_file_as_it_was(
    document: OpenDocument, monkeypatch: pytest.MonkeyPatch, step: str, error: Exception
) -> None:
    """Whoever saves then says that it could not, and can try again."""
    before = document.path.read_bytes()
    document.execute(DeletePages(document, [0]))

    def broken(*_arguments: object) -> None:
        raise error

    monkeypatch.setattr(step, broken)
    with pytest.raises(SaveError) as raised:
        save(document.save_plan())
    assert raised.value.__cause__ is error
    assert document.path.read_bytes() == before
    assert [path.name for path in document.path.parent.iterdir()] == [document.path.name]


def test_a_folder_that_cannot_be_written_is_reported(document: OpenDocument, tmp_path: Path) -> None:
    with pytest.raises(SaveError):
        save(document.save_plan(tmp_path / "missing" / "copy.pdf"))


def test_pdfs_with_permissions_are_saved_keeping_them(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_permissions(tmp_path / "locked.pdf", "modify_form"))
    target = tmp_path / "saved.pdf"
    save(document.save_plan(target))
    with pikepdf.open(target) as pdf:
        assert pdf.is_encrypted
        assert (pdf.allow.modify_form, pdf.allow.print_highres, pdf.allow.modify_assembly) == (True, False, False)
    with pytest.raises(ValueError, match="flatten"):
        document.save_plan(target, flatten=True)
    with pytest.raises(ValueError, match="printing"):
        document.print_plan(target, frozenset())


def test_fields_with_kids_lose_only_the_kids_of_deleted_pages(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    for _ in range(3):
        pdf.add_blank_page()
    parent = pdf.make_indirect(pikepdf.Dictionary(T=pikepdf.String("group"), FT=pikepdf.Name.Btn))
    kids = []
    for page in pdf.pages[:2]:
        widget = pdf.make_indirect(
            pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, Rect=[0, 0, 9, 9], Parent=parent)
        )
        page.obj.Annots = pdf.make_indirect(pikepdf.Array([widget]))
        kids.append(widget)
    parent.Kids = pikepdf.Array(kids)
    only_on_two = pdf.make_indirect(
        pikepdf.Dictionary(T=pikepdf.String("solo"), Kids=pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary())]))
    )
    pdf.pages[2].obj.Annots = pdf.make_indirect(pikepdf.Array([only_on_two.Kids[0]]))
    pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=pikepdf.Array([parent, only_on_two, 7])))
    path = tmp_path / "form.pdf"
    pdf.save(path)
    document = OpenDocument.open(path)
    document.execute(DeletePages(document, [1, 2]))
    with save_over(document) as saved:
        fields = saved.Root.AcroForm.Fields
        assert len(fields) == 2  # the group with one kid left, and a stray number kept as it was
        assert len(fields[0].Kids) == 1


def test_an_outline_without_bookmarks_left_is_removed(document: OpenDocument) -> None:
    document.execute(DeletePages(document, [0, 1, 2, 3]))
    document.bookmarks = [bookmark for bookmark in document.bookmarks if bookmark.page is not None]
    with save_over(document) as pdf:
        assert "/Outlines" not in pdf.Root


def test_bookmarks_keep_the_style_they_have_now(document: OpenDocument) -> None:
    cover = document.bookmarks[0]
    cover.bold, cover.color = False, None
    with save_over(document) as pdf:
        item = pdf.Root.Outlines.First
        assert ("/F" in item, "/C" in item) == (False, False)


def test_new_bookmarks_lead_to_their_page_and_height(document: OpenDocument) -> None:
    from penfold.document.bookmarks import Bookmark

    document.bookmarks = [Bookmark("Top", page=4, top=50), Bookmark("Whole", page=3)]
    with save_over(document) as pdf, pdf.open_outline() as outline:
        top, whole = outline.root
        assert list(top.destination)[1:] == [pikepdf.Name.XYZ, None, 150, None]
        assert top.destination[0].objgen == pdf.pages[4].obj.objgen
        assert list(whole.destination)[1:] == [pikepdf.Name.Fit]


def test_a_result_with_the_wrong_pages_is_not_put_in_place(
    document: OpenDocument, monkeypatch: pytest.MonkeyPatch
) -> None:
    from penfold.document import saving

    before = document.path.read_bytes()
    plan = document.save_plan()
    monkeypatch.setattr(saving, "_arrange_pages", lambda _pdf, _originals, _pages, _others: {})
    document.execute(DeletePages(document, [0]))
    with pytest.raises(SaveError):
        save(saving.SavePlan(plan.sources, plan.target, tuple(document.pages), (), None))
    assert document.path.read_bytes() == before


def test_pages_of_other_pdfs_are_copied_in_with_what_they_hold(document: OpenDocument, tmp_path: Path) -> None:
    other = pikepdf.new()
    other.add_blank_page(page_size=(300, 200))
    other.add_blank_page(page_size=(301, 200))
    link = pikepdf.Dictionary(
        Type=pikepdf.Name.Annot,
        Subtype=pikepdf.Name.Link,
        Rect=[0, 0, 10, 10],
        Dest=pikepdf.Array([other.pages[1].obj, pikepdf.Name.Fit]),
    )
    other.pages[0].obj.Annots = other.make_indirect(pikepdf.Array([other.make_indirect(link)]))
    other.save(tmp_path / "other.pdf")
    added = document.sources.add(SourceFile(tmp_path / "other.pdf"))
    document.pages = [document.pages[0], Page(added.start + 1, rotation=90), Page(added.start)]
    with save_over(document) as saved:
        assert widths(saved) == [100, 301, 300]
        assert saved.pages[1].obj.Rotate == 90
        saved_link = saved.pages[2].obj.Annots[0]
        assert saved_link.Dest[0].objgen == saved.pages[1].obj.objgen  # it still leads to its page
    reopened = OpenDocument.open(document.path)
    assert [reopened.page_label(position) for position in range(3)] == ["i", "2", "3"]


def make_conversation_pdf(path: Path) -> Path:
    """A PDF whose page has a conversation (a comment, a reply, a reply to it) and a mark on the comment."""
    make_pdf(path, page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:

        def note(text: str, **entries: object) -> pikepdf.Object:
            dictionary = pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Text,
                Rect=[100, 700, 120, 720],
                Contents=pikepdf.String(text),
                T=pikepdf.String("Ana"),
                F=28,
            )
            for key, value in entries.items():
                dictionary[f"/{key}"] = value
            return pdf.make_indirect(dictionary)

        first = note("Shall we check this?")
        reply = note("Yes.", IRT=first, F=156)  # Locked.
        answer = note("Thanks.", IRT=reply)
        mark = note("", IRT=first, State=pikepdf.String("Marked"), StateModel=pikepdf.String("Marked"))
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([first, reply, answer, mark]))
        pdf.save(path)
    return path


def annotations_of(pdf: pikepdf.Pdf) -> list[pikepdf.Object]:
    """The annotations of the first page."""
    annots = pdf.pages[0].obj.Annots
    return [annots[index] for index in range(len(annots))]


def contents(annotation: pikepdf.Object) -> str:
    return str(annotation.Contents) if "/Contents" in annotation else ""


def change_text(document: OpenDocument, text: str, new_text: str) -> None:
    (annotation,) = [item for item in document.annotations if item.text == text]
    changed = dataclasses.replace(managed_copy(annotation), text=new_text)
    document.execute(ChangeAnnotation(document, annotation, changed))


def answers(pdf: pikepdf.Pdf) -> dict[str, str]:
    """What each annotation of the first page answers, by their texts."""
    annots = [item for item in annotations_of(pdf) if item.Subtype != pikepdf.Name.Popup]
    return {contents(item) or str(item.get("/State")): contents(item.IRT) if "/IRT" in item else "" for item in annots}


def test_changing_a_message_keeps_its_conversation_whole(tmp_path: Path) -> None:
    document = OpenDocument.open(make_conversation_pdf(tmp_path / "conversation.pdf"))
    change_text(document, "Shall we check this?", "Shall we check this page?")
    with save_over(document) as pdf:
        assert answers(pdf) == {
            "Yes.": "Shall we check this page?",  # It answers what took its message's place.
            "Thanks.": "Yes.",
            "Marked": "Shall we check this page?",  # So does its mark.
            "Shall we check this page?": "",
        }
    read = OpenDocument.open(tmp_path / "conversation.pdf").annotations
    keys = {item.text: item.key for item in read}
    assert {item.text: item.in_reply_to for item in read} == {
        "Shall we check this page?": "",
        "Yes.": keys["Shall we check this page?"],
        "Thanks.": keys["Yes."],
    }


def test_the_states_that_answer_one_another_go_with_their_message(tmp_path: Path) -> None:
    """As the standard chains those given by the same person: only the first answers the message (12.5.6.3)."""
    path = make_conversation_pdf(tmp_path / "conversation.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        annots = pdf.pages[0].obj.Annots
        for state in ("Accepted", "Rejected", "Completed"):
            chained = pikepdf.Dictionary(
                Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[100, 700, 120, 720], IRT=annots[-1]
            )
            chained.State, chained.StateModel = pikepdf.String(state), pikepdf.String("Review")
            chained.Popup = pdf.make_indirect(
                pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Popup, Rect=[130, 600, 310, 720])
            )
            annots.append(chained.Popup)
            annots.append(pdf.make_indirect(chained))
        pdf.save(path)
    document = OpenDocument.open(path)
    first = next(item for item in document.annotations if not item.in_reply_to)
    document.execute(DeleteAnnotations(document, with_replies(document.annotations, [first])))
    with save_over(document) as pdf:
        assert annotations_of(pdf) == []


def test_a_changed_reply_still_answers_its_message_and_is_answered(tmp_path: Path) -> None:
    document = OpenDocument.open(make_conversation_pdf(tmp_path / "conversation.pdf"))
    change_text(document, "Yes.", "Yes, today.")
    with save_over(document) as pdf:
        assert answers(pdf) == {
            "Shall we check this?": "",
            "Thanks.": "Yes, today.",
            "Marked": "Shall we check this?",
            "Yes, today.": "Shall we check this?",
        }


def test_a_message_and_its_reply_both_changed_answer_each_other(tmp_path: Path) -> None:
    document = OpenDocument.open(make_conversation_pdf(tmp_path / "conversation.pdf"))
    change_text(document, "Shall we check this?", "Check it?")
    change_text(document, "Thanks.", "Thank you.")
    with save_over(document) as pdf:
        assert answers(pdf) == {
            "Yes.": "Check it?",
            "Marked": "Check it?",
            "Check it?": "",
            "Thank you.": "Yes.",
        }


def test_a_changed_annotation_keeps_its_lock(tmp_path: Path) -> None:
    document = OpenDocument.open(make_conversation_pdf(tmp_path / "conversation.pdf"))
    change_text(document, "Yes.", "Yes, today.")
    with save_over(document) as pdf:
        (reply,) = [item for item in annotations_of(pdf) if contents(item) == "Yes, today."]
        assert int(reply.F) == 4 | 16 | 128  # Penfold's own (printed, upright), and still locked.


def test_a_reply_s_popup_is_open_so_that_its_conversation_shows_it_unfolded(tmp_path: Path) -> None:
    document = OpenDocument.open(make_conversation_pdf(tmp_path / "conversation.pdf"))
    change_text(document, "Shall we check this?", "Check it?")
    change_text(document, "Yes.", "Yes, today.")
    with save_over(document) as pdf:
        popups = {
            str(item.Parent.Contents): bool(item.Open)
            for item in annotations_of(pdf)
            if item.Subtype == pikepdf.Name.Popup
        }
        assert popups == {"Check it?": False, "Yes, today.": True}


def test_a_comment_is_written_with_its_subject_and_one_read_keeps_its_own(tmp_path: Path) -> None:
    path = make_conversation_pdf(tmp_path / "conversation.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        annotations_of(pdf)[0].Subj = pikepdf.String("Nota rápida")  # As another program titles it.
        pdf.save(path)
    document = OpenDocument.open(path)
    assert [item.subject for item in document.annotations] == ["Nota rápida", "", ""]
    change_text(document, "Shall we check this?", "Check it?")
    change_text(document, "Yes.", "Yes, today.")
    made = new_annotation(Kind.COMMENT, 0, (300, 100, 320, 120), (1.0, 1.0, 0.0), "Ana", text="New", subject="Comment")
    document.execute(AddAnnotations(document, [made]))
    with save_over(document) as pdf:
        subjects = {
            contents(item): str(item.Subj) if "/Subj" in item else None
            for item in annotations_of(pdf)
            if item.Subtype == pikepdf.Name.Text and "/State" not in item
        }
        assert subjects == {"Check it?": "Nota rápida", "Yes, today.": None, "Thanks.": None, "New": "Comment"}


def test_a_comment_s_popup_is_beside_it_on_its_right(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "a4.pdf", page_count=1))
    comment = new_annotation(Kind.COMMENT, 0, (100, 100, 120, 120), (1.0, 1.0, 0.0), "Ana", text="Here")
    document.execute(AddAnnotations(document, [comment]))
    with save_over(document) as pdf:
        (popup,) = [item for item in annotations_of(pdf) if item.Subtype == pikepdf.Name.Popup]
        top = float(pdf.pages[0].mediabox[3]) - 100
        assert numbers(popup.Rect) == pytest.approx([130, top - 120, 310, top], abs=0.001)


def test_a_comment_by_the_right_edge_has_its_popup_on_its_left(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "a4.pdf", page_count=1))
    width = 595.0  # An A4 page of make_pdf.
    comment = new_annotation(Kind.COMMENT, 0, (width - 30, 100, width - 10, 120), (1.0, 1.0, 0.0), "Ana", text="Edge")
    document.execute(AddAnnotations(document, [comment]))
    with save_over(document) as pdf:
        (popup,) = [item for item in annotations_of(pdf) if item.Subtype == pikepdf.Name.Popup]
        left, _bottom, right, _top = numbers(popup.Rect) or []
        assert (left, right) == pytest.approx((width - 30 - 10 - 180, width - 30 - 10), abs=0.001)


def test_deleting_a_message_takes_out_its_replies_and_marks(tmp_path: Path) -> None:
    document = OpenDocument.open(make_conversation_pdf(tmp_path / "conversation.pdf"))
    (first,) = [item for item in document.annotations if item.text == "Shall we check this?"]
    document.execute(DeleteAnnotations(document, with_replies(document.annotations, [first])))
    with save_over(document) as pdf:
        assert annotations_of(pdf) == []


def test_deleting_a_reply_keeps_the_marks_of_its_message(tmp_path: Path) -> None:
    document = OpenDocument.open(make_conversation_pdf(tmp_path / "conversation.pdf"))
    (reply,) = [item for item in document.annotations if item.text == "Yes."]
    document.execute(DeleteAnnotations(document, with_replies(document.annotations, [reply])))
    with save_over(document) as pdf:
        assert answers(pdf) == {"Shall we check this?": "", "Marked": "Shall we check this?"}


def open_odd(tmp_path: Path) -> OpenDocument:
    """A document whose pages list null, a number and a reference to nothing besides their annotations."""
    return OpenDocument.open(make_pdf_with_odd_annotations(tmp_path / "odd.pdf"))


def listed(pdf: pikepdf.Pdf, index: int) -> list[object]:
    """What a page lists as its annotations: the text or the name of each annotation, and anything else as it is."""
    annots = pdf.pages[index].obj.Annots
    items = [annots[position] for position in range(len(annots))]
    return [
        str(item.get("/Contents", item.get("/T"))) if isinstance(item, pikepdf.Dictionary) else item for item in items
    ]


def test_what_a_page_lists_besides_its_annotations_is_saved_as_it_was(tmp_path: Path) -> None:
    with save_over(open_odd(tmp_path)) as pdf:
        assert listed(pdf, 0) == [None, "Hello", None, "Hi", 42]
        assert listed(pdf, 1) == ["name", None, None]


def test_annotations_and_pages_are_deleted_beside_what_is_not_an_annotation(tmp_path: Path) -> None:
    document = open_odd(tmp_path)
    (reply,) = [item for item in document.annotations if item.text == "Hi"]
    document.execute(DeleteAnnotations(document, [reply]))
    document.execute(DeletePages(document, [1]))
    with save_over(document) as pdf:
        assert listed(pdf, 0) == [None, "Hello", None, 42]
        assert len(pdf.Root.AcroForm.Fields) == 0


def test_annotations_are_left_out_of_printing_beside_what_is_not_an_annotation(tmp_path: Path) -> None:
    document = open_odd(tmp_path)
    plan = document.print_plan(tmp_path / "print.pdf", frozenset({AnnotationGroup.TEXT_ELEMENTS}))
    save(plan)
    with pikepdf.open(plan.target) as pdf:
        assert listed(pdf, 0) == [None, None, 42]


def test_pages_are_extracted_beside_what_is_not_an_annotation(tmp_path: Path) -> None:
    document = open_odd(tmp_path)
    plan = document.extract_plan([0], tmp_path / "extracted.pdf")
    save(plan)
    with pikepdf.open(plan.target) as pdf:
        assert listed(pdf, 0) == [None, "Hello", None, "Hi", 42]
        assert len(pdf.Root.AcroForm.Fields) == 0
