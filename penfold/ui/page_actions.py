"""The actions on the pages of a window's document: turning, deleting, moving, adding and extracting them.

Most act on the pages selected in the Pages view, and each is on only while there is something for it to do and the
PDF allows it. Recognizing their text, reducing the size of the document and signing it start here too, each from its
dialogue.
"""

from dataclasses import replace
from gettext import gettext as _
from gettext import ngettext
from typing import TYPE_CHECKING

from gi.repository import Adw

from penfold.document.commands.pages import AddPages, DeletePages, MovePages, RotatePages
from penfold.document.document import OpenDocument
from penfold.document.image_pages import ImageToMerge
from penfold.document.pages import PaperSize
from penfold.errors import AssemblyNotAllowedError, DocumentOpenError, ImageOpenError
from penfold.rendering.renderer import measure
from penfold.ui.dialogs.add_pages_dialog import PagesToAdd, PenfoldAddPagesDialog
from penfold.ui.dialogs.extract_pages_dialog import PagesToExtract, PenfoldExtractPagesDialog
from penfold.ui.extraction import PageExtraction
from penfold.ui.image_converting import ImageConversion
from penfold.ui.open_failure import open_failure
from penfold.ui.sidebar.pages_view import PagesView
from penfold.ui.signing import DocumentSigning
from penfold.ui.size_reducing import SizeReducing
from penfold.ui.text_recognizing import TextRecognizing

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

QUARTER_TURN = 90
HALF_TURN = 180


class PageActions:
    """The window's actions on the pages of its document, most of them on those selected in the Pages view."""

    def __init__(self, window: "PenfoldWindow") -> None:
        """Add the actions to the window, for the document it shows; they follow the selection of its Pages view."""
        self._window = window
        # Recognizing text, from its dialogue to the edit at the end; it stops if the document is closed meanwhile.
        self._text_recognizing: TextRecognizing | None = None
        # Reducing its size, in the same way.
        self._size_reducing: SizeReducing | None = None
        # And signing it.
        self._signing: DocumentSigning | None = None
        for name, edit in {
            "rotate-pages-left": lambda: self._rotate_selected(-QUARTER_TURN),
            "rotate-pages-right": lambda: self._rotate_selected(QUARTER_TURN),
            "rotate-pages-180": lambda: self._rotate_selected(HALF_TURN),
            "delete-pages": self._delete_selected,
            "add-pages": self._open_add_dialog,
            "extract-pages": self._open_extract_dialog,
            "reduce-size": self._open_reduce_dialog,
            "recognize-text": lambda: self._open_recognize_dialog(selected=False),
            "recognize-pages-text": lambda: self._open_recognize_dialog(selected=True),
            "sign": self._open_sign_dialog,
        }.items():
            window.add_editing_action(name, edit)
        window.pages_view.selection.connect("selection-changed", lambda *_arguments: self.update_actions())
        window.pages_view.connect("move-requested", self._on_move_requested)

    def update_actions(self) -> None:
        """Turning needs pages selected; deleting, too, and never all of them.

        A PDF that does not allow assembling it has all of them off. A signed PDF too, but for extracting. Recognizing
        text changes the content of the pages, and so does reducing the size: a PDF that does not allow it (and a signed
        one) has both off; recognizing from the thumbnails needs pages selected. Signing depends too on what those who
        signed it before allow (OpenDocument.can_be_signed).
        """
        window = self._window
        document = window.document
        assemble = document is not None and document.permissions.assemble
        selected = len(window.pages_view.selected_pages()) if assemble else 0
        page_count = document.page_count if document is not None else 0
        modify = document is not None and document.permissions.modify
        for name, enabled in (
            ("rotate-pages-left", selected > 0),
            ("rotate-pages-right", selected > 0),
            ("rotate-pages-180", selected > 0),
            ("delete-pages", 0 < selected < page_count),
            ("add-pages", assemble),
            ("extract-pages", document is not None and document.can_extract),
            ("reduce-size", modify),
            ("recognize-text", modify),
            ("recognize-pages-text", modify and bool(window.pages_view.selected_pages())),
            ("sign", document is not None and document.can_be_signed),
        ):
            window.enable_action(name, enabled)

    def _rotate_selected(self, degrees: int) -> None:
        document = self._window.document
        if document is not None:
            document.execute(RotatePages(document, self._window.pages_view.selected_pages(), degrees))

    def _on_move_requested(self, _view: PagesView, positions: list[int], before: int) -> None:
        """Move dragged thumbnails; dropping them where they already are changes nothing."""
        document = self._window.document
        if document is None or not document.permissions.assemble:
            return
        command = MovePages(document, positions, before)
        if command.moves_anything:
            document.execute(command)

    def _delete_selected(self) -> None:
        """Delete the selected pages at once, with a notice to undo it."""
        window = self._window
        document = window.document
        if document is None:
            return
        command = DeletePages(document, window.pages_view.selected_pages())
        had_focus = window.pages_view.has_focus_within
        document.execute(command)
        if had_focus:
            # GTK would give the focus to the first thumbnail, scrolling up to it: keep it where the pages were.
            window.pages_view.focus_page(min(*command.positions, document.page_count - 1))
        count = len(command.positions)
        window.show_undo_toast(ngettext("Page deleted", "{count} pages deleted", count).format(count=count), command)

    def _open_add_dialog(self) -> None:
        """Ask what pages to add and where."""
        window = self._window
        document = window.document
        if document is None:
            return
        dialog = PenfoldAddPagesDialog(
            document.page_count,
            window.document_view.current_page,
            window.pages_view.selected_pages(),
            document.page_label if document.has_page_labels else None,
        )
        dialog.connect("add-requested", self._on_add_requested)
        dialog.present(window)

    def _on_add_requested(self, dialog: PenfoldAddPagesDialog, choice: PagesToAdd) -> None:
        """Add what was chosen; an image, once its pages are made: the dialogue waits for them."""
        document = self._window.document
        if document is None or isinstance(choice.source, PaperSize) or not choice.is_image:
            dialog.finish()
            self.add_pages(choice)
            return
        ImageConversion(
            dialog,
            [ImageToMerge(choice.source)],
            before=document.size_before(choice.position),
            finished=lambda files: self.add_pages(replace(choice, source=files[0].path, is_image=False)),
            failed=self._cannot_add_image,
        ).start()

    def _cannot_add_image(self, error: Exception) -> None:
        if isinstance(error, ImageOpenError):
            self._window.show_message(*open_failure(error))
        else:
            self._window.show_message(_("Could not add the pages"))

    def add_pages(self, choice: PagesToAdd) -> None:
        """Add the pages chosen in the dialogue and go to the first of them; say so, or why they cannot be added.

        Those of an image come in a PDF already.
        """
        window = self._window
        document = window.document
        if document is None:
            return
        source = choice.source
        try:
            added = (
                document.add_blank_page(source)
                if isinstance(source, PaperSize)
                else document.add_source(source, choice.password, check=measure)
            )
        except AssemblyNotAllowedError:
            body = _("The user access permissions of “{name}” do not allow it.").format(name=source.name)
            window.show_message(_("Could not add the pages"), body)
            return
        except DocumentOpenError as error:
            window.show_message(*open_failure(error))
            return
        command = AddPages(document, added, choice.position)
        document.execute(command)
        window.document_view.go_to(choice.position)
        count = len(added.pages)
        if isinstance(source, PaperSize):
            message = _("Blank page added")
        else:
            message = ngettext("{count} page added", "{count} pages added", count)
        window.show_edit_toast(Adw.Toast(title=message.format(count=count)), command)

    def _open_extract_dialog(self) -> None:
        """Ask which pages to extract and how, starting with the selected ones."""
        window = self._window
        document = window.document
        if document is None:
            return
        dialog = PenfoldExtractPagesDialog(
            document.page_count,
            window.pages_view.selected_pages(),
            has_page_labels=document.has_page_labels,
            may_delete=document.permissions.assemble,
        )
        dialog.connect("extract-requested", lambda _dialog, request: self.extract_pages(request))
        dialog.present(window)

    def _open_recognize_dialog(self, *, selected: bool) -> None:
        """Ask which pages to recognize: from the thumbnails, the selected ones; from the document menu, all."""
        window = self._window
        if window.document is None:
            return
        self._text_recognizing = TextRecognizing(window, window.document, window.show_message, window.show_toast)
        self._text_recognizing.open_dialog(window.pages_view.selected_pages() if selected else None)

    def _open_reduce_dialog(self) -> None:
        """Ask how to reduce the size of the document."""
        window = self._window
        if window.document is None:
            return
        self._size_reducing = SizeReducing(window, window.document, window.show_message, window.show_toast)
        self._size_reducing.open_dialog()

    def _open_sign_dialog(self) -> None:
        """Ask how to sign the document."""
        window = self._window
        if window.document is None:
            return
        self._signing = DocumentSigning(window, window.document)
        self._signing.open_dialog()

    def stop_background_work(self) -> None:
        """Stop recognizing text, reducing the size or signing, if it is: the document is being closed."""
        if self._text_recognizing is not None:
            self._text_recognizing.stop()
            self._text_recognizing = None
        if self._size_reducing is not None:
            self._size_reducing.stop()
            self._size_reducing = None
        if self._signing is not None:
            self._signing.stop()
            self._signing = None

    def extract_pages(self, request: PagesToExtract) -> None:
        """Extract the pages chosen into a folder; then say so, and delete them if asked, with Undo."""
        window = self._window
        document = window.document
        if document is None:
            return
        # The pages to delete after, by source index: the document may change while the files are written.
        sources = [document.pages[position].source_index for position in request.positions]

        def finished(extracted: bool) -> None:
            if extracted and document is window.document:
                self._after_extracting(document, request, sources)

        PageExtraction(window, document, request, finished, writing=window.document_saving.background_write).start()

    def _after_extracting(self, document: OpenDocument, request: PagesToExtract, sources: list[int]) -> None:
        count = len(request.positions)
        if request.separate:
            message = ngettext(
                "{count} page extracted into its own file", "{count} pages extracted, one file each", count
            )
        else:
            message = ngettext("{count} page extracted", "{count} pages extracted", count)
        positions = [position for source in sources if (position := document.page_position(source)) is not None]
        if not request.delete_after or not positions or len(positions) == document.page_count:
            self._window.toast_overlay.add_toast(Adw.Toast(title=message.format(count=count)))
            return
        command = DeletePages(document, positions)
        document.execute(command)
        deleted = ngettext("{count} page extracted and deleted", "{count} pages extracted and deleted", count)
        self._window.show_undo_toast(deleted.format(count=count), command)
