"""The "Protection and Initial View" dialogue: what the PDF asks of whoever opens it, changed as one edit.

Its blocks are listed on the left, as in GNOME's Settings, and the one chosen is shown on the right: General, a summary
of what Apply leaves, Opening Password, Access Permissions and Initial View. Nothing changes until Apply, which makes it
an edit that can be undone; Cancel or Esc leave the document as it was.

Changing the protection needs the permissions password: if the document was opened without it, both protection blocks
are greyed out under a banner whose Unlock asks for it.
"""

import dataclasses
from collections.abc import Callable
from gettext import gettext as _
from gettext import pgettext

from gi.repository import Adw, Gtk, Pango

from penfold.document.commands.protection import ChangeProtectionAndView
from penfold.document.document import OpenDocument
from penfold.document.initial_view import (
    PERCENTAGE_RANGE,
    TWO_PAGE_LAYOUTS,
    InitialView,
    Layout,
    Panel,
    Zoom,
)
from penfold.document.protection import Protection
from penfold.ui.dialogs.password_question import permissions_password_question
from penfold.ui.dialogs.protection_pages import OpeningPasswordPage, PermissionsPage, allowed_names

# As in the sketches the user approved; a smaller window makes it smaller.
CONTENT_WIDTH = 860
CONTENT_HEIGHT = 790
SIDEBAR_WIDTH = (230, 260)
# The least it can shrink to, which libadwaita needs to fold it (its own advice for dialogues).
MINIMUM_SIZE = (360, 294)
# Narrower than this, the blocks and their content are shown one after the other.
COLLAPSE_CONDITION = "max-width: 600sp"
PERCENTAGE_STEP = 5
# The choices of each list, in the order they are shown.
PANELS = (Panel.NONE, Panel.BOOKMARKS, Panel.THUMBNAILS, Panel.LAYERS, Panel.ATTACHMENTS)
ZOOMS = (Zoom.NOT_SET, Zoom.WHOLE_PAGE, Zoom.FIT_WIDTH, Zoom.PERCENTAGE)
LAYOUTS = (Layout.NOT_SET, Layout.SINGLE_PAGE, Layout.CONTINUOUS, Layout.TWO_PAGES, Layout.TWO_PAGES_CONTINUOUS)
GENERAL = "general"
OPENING_PASSWORD = "opening-password"
PERMISSIONS = "permissions"
INITIAL_VIEW = "initial-view"
BLOCK_ICONS = {
    GENERAL: "view-list-bullet-symbolic",
    OPENING_PASSWORD: "dialog-password-symbolic",
    PERMISSIONS: "changes-prevent-symbolic",
    INITIAL_VIEW: "view-dual-symbolic",
}
PROTECTION_BLOCKS = (OPENING_PASSWORD, PERMISSIONS)


class PenfoldProtectionDialog(Adw.Dialog):
    """Shows the document's protection and initial view, and makes what is chosen an edit of the document on Apply."""

    __gtype_name__ = "PenfoldProtectionDialog"

    def __init__(self, document: OpenDocument) -> None:
        """Create the dialogue for a document, showing its protection and initial view as they are now."""
        minimum_width, minimum_height = MINIMUM_SIZE
        super().__init__(
            title=_("Protection and Initial View"),
            content_width=CONTENT_WIDTH,
            content_height=CONTENT_HEIGHT,
            width_request=minimum_width,
            height_request=minimum_height,
        )
        self._document = document
        self.view = document.initial_view
        self.summary = _Summary()
        self.opening_page = OpeningPasswordPage(document.protection, self._on_protection_changed)
        self.permissions_page = PermissionsPage(document.protection, self._on_protection_changed)
        self.initial_view_page = _InitialViewPage(document, self._on_view_chosen)
        self.blocks = Gtk.Stack()
        self.blocks.add_named(self._general_page(), GENERAL)
        self.blocks.add_named(self.opening_page, OPENING_PASSWORD)
        self.blocks.add_named(self.permissions_page, PERMISSIONS)
        self.blocks.add_named(self.initial_view_page, INITIAL_VIEW)
        self._titles = {
            GENERAL: _("General"),
            OPENING_PASSWORD: _("Opening Password"),
            PERMISSIONS: _("Access Permissions"),
            INITIAL_VIEW: _("Initial View"),
        }
        self.banner = Adw.Banner(
            title=_("Changing the protection requires the permissions password"), button_label=_("_Unlock")
        )
        self.banner.connect("button-clicked", lambda _banner: self._ask_permissions_password())
        self.split_view = self._split_view()
        self.set_child(self.split_view)
        breakpoint_ = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(COLLAPSE_CONDITION))
        breakpoint_.add_setter(self.split_view, "collapsed", True)
        self.add_breakpoint(breakpoint_)
        self._grey_out()
        self.permissions_page.follow_opening_password(self.opening_page.opening_password)
        self.show_block(GENERAL)
        self._show_summary()

    def _split_view(self) -> Adw.NavigationSplitView:
        """The blocks on the left, under Cancel, and the one chosen on the right, under its title and Apply."""
        self.block_list = Gtk.ListBox()
        self.block_list.add_css_class("navigation-sidebar")
        for name, icon in BLOCK_ICONS.items():
            self.block_list.append(_block_row(name, self._titles[name], icon))
        self.block_list.connect("row-selected", self._on_block_chosen)
        cancel = Gtk.Button(label=_("_Cancel"), use_underline=True)
        cancel.connect("clicked", lambda _button: self.close())
        # With Cancel beside it, the dialogue's long title would be cut: the blocks need none.
        side_header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False, show_title=False)
        side_header.pack_start(cancel)
        side = Adw.ToolbarView(
            content=Gtk.ScrolledWindow(child=self.block_list, hscrollbar_policy=Gtk.PolicyType.NEVER)
        )
        side.add_top_bar(side_header)
        self.apply_button = Gtk.Button(label=_("_Apply"), use_underline=True)
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.connect("clicked", lambda _button: self.apply())
        content_header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        content_header.pack_end(self.apply_button)
        content = Adw.ToolbarView(content=self.blocks)
        content.add_top_bar(content_header)
        content.add_top_bar(self.banner)
        self.content_page = Adw.NavigationPage(title=self._titles[GENERAL], child=content)
        minimum, maximum = SIDEBAR_WIDTH
        return Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(title=_("Protection and Initial View"), child=side),
            content=self.content_page,
            min_sidebar_width=minimum,
            max_sidebar_width=maximum,
        )

    def _general_page(self) -> Adw.PreferencesPage:
        """General: how the document will be once applied."""
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title=_("When Applied"))
        for row in self.summary.rows:
            group.add(row)
        page.add(group)
        return page

    def show_block(self, name: str) -> None:
        """Show one of the blocks, by its name (GENERAL, OPENING_PASSWORD, PERMISSIONS, INITIAL_VIEW)."""
        names = list(self._titles)
        self.block_list.select_row(self.block_list.get_row_at_index(names.index(name)))

    def _on_block_chosen(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        name = list(self._titles)[row.get_index()]
        self.blocks.set_visible_child_name(name)
        self.content_page.set_title(self._titles[name])
        self.split_view.set_show_content(True)
        self._show_banner()

    def _show_banner(self) -> None:
        """The banner shows on the protection blocks while the permissions password is not known."""
        shown = self.blocks.get_visible_child_name() in PROTECTION_BLOCKS
        self.banner.set_revealed(shown and not self._document.can_change_protection)

    def _grey_out(self) -> None:
        """The protection needs the permissions password; the initial view, the PDF to allow modifying it.

        The initial view is a change to the document, as any other.
        """
        for page in (self.opening_page, self.permissions_page):
            page.set_sensitive(self._document.can_change_protection)
        self.initial_view_page.set_sensitive(self._document.permissions.modify)

    def _ask_permissions_password(self) -> None:
        permissions_password_question(self._unlock).present(self)

    def _unlock(self, password: str) -> bool:
        """Unlock the protection with the password typed, if it is the permissions password; return whether it was."""
        if not self._document.unlock_protection(password):
            return False
        self.permissions_page.show_password(password)
        self._grey_out()
        self._show_banner()
        return True

    @property
    def protection(self) -> Protection:
        """The protection chosen: the document's while it cannot be changed (see can_apply for unknown passwords)."""
        if not self._document.can_change_protection:
            return self._document.protection
        return Protection(
            self.opening_page.opening_password,
            self.permissions_page.permissions_password,
            self.permissions_page.allowed,
        )

    @property
    def can_apply(self) -> bool:
        """Whether what is chosen can be applied: the passwords match, and are known if the protection changes.

        An opening password Penfold does not know, or left empty with the switch on, can only stay as it is.
        """
        if not self.opening_page.is_valid or not self.permissions_page.is_valid:
            return False
        protection = self.protection
        return protection.is_known or protection == self._document.protection

    def _on_protection_changed(self) -> None:
        self.permissions_page.follow_opening_password(self.opening_page.opening_password)
        self._show_summary()

    def _on_view_chosen(self, view: InitialView) -> None:
        self.view = view
        self._show_summary()

    def _show_summary(self) -> None:
        self.summary.show(self.protection, view_summary(self.view, self._document))
        self.apply_button.set_sensitive(self.can_apply)

    def apply(self) -> None:
        """Make what was chosen an edit of the document, if it changes anything, and close; not while it cannot."""
        if not self.can_apply:
            return
        protection = self.protection
        if protection != self._document.protection or self.view != self._document.initial_view:
            self._document.execute(ChangeProtectionAndView(self._document, protection=protection, view=self.view))
        self.close()


class _Summary:
    """The rows of General that say how the document will be once applied: a value under each name."""

    def __init__(self) -> None:
        """Make the rows, empty until shown."""
        self.opening_row = _property_row(_("Opening Password"))
        self.password_row = _property_row(_("Permissions Password"))
        self.unrestricted_row = _property_row(_("Permissions"))
        self.unrestricted_row.set_subtitle(_("Unrestricted"))
        self.allowed_row = _property_row(_("Allowed"))
        self.denied_row = _property_row(_("Not Allowed"))
        self.view_row = _property_row(_("Initial View"))
        self.rows = (
            self.opening_row,
            self.password_row,
            self.unrestricted_row,
            self.allowed_row,
            self.denied_row,
            self.view_row,
        )

    def show(self, protection: Protection, view: list[str]) -> None:
        """Show a protection and the lines of an initial view; a row with nothing to say is hidden."""
        self.opening_row.set_subtitle(_yes_or_no(protection.has_opening_password))
        restricted = protection.has_permissions_password
        self.password_row.set_subtitle(_yes_or_no(restricted))
        allowed, denied = allowed_names(protection.allowed)
        self.unrestricted_row.set_visible(not restricted)
        self.allowed_row.set_visible(restricted and bool(allowed))
        self.allowed_row.set_subtitle("\n".join(allowed) if denied else _("Everything"))
        self.denied_row.set_visible(restricted and bool(denied))
        self.denied_row.set_subtitle("\n".join(denied))
        self.view_row.set_subtitle("\n".join(view))


class _InitialViewPage(Adw.PreferencesPage):
    """The Initial View block: what a reader should show when the PDF opens."""

    def __init__(self, document: OpenDocument, chosen: Callable[[InitialView], None]) -> None:
        """Show the document's initial view; every change made here is given to chosen, as a whole view."""
        super().__init__()
        self._document = document
        self._chosen = chosen
        self.view = document.initial_view
        view = self.view
        opening = Adw.PreferencesGroup(
            title=_("On Opening"), description=_("It is up to the program that opens the PDF whether to follow it.")
        )
        self.panel_row = _choice_row(
            _("Panel"),
            [pgettext("panel", "None"), _("Bookmarks"), _("Thumbnails"), _("Layers"), _("Attachments")],
            PANELS.index(view.panel),
        )
        self.full_screen_row = Adw.SwitchRow(title=_("Full Screen"), active=view.full_screen)
        self.page_row = Adw.SpinRow.new_with_range(1, max(document.page_count, 1), 1)
        self.page_row.set_title(_("Page"))
        self._first_shown = self._shown_page()
        self.page_row.set_value(self._first_shown + 1)
        self.zoom_row = _choice_row(
            _("Zoom"), [_("Not Set"), _("Whole Page"), _("Fit Width"), _("Percentage")], ZOOMS.index(view.zoom)
        )
        self.percentage_row = Adw.SpinRow.new_with_range(*PERCENTAGE_RANGE, PERCENTAGE_STEP)
        self.percentage_row.set_title(_("Percentage"))
        self.percentage_row.set_value(view.percentage)
        for row in (self.panel_row, self.full_screen_row, self.page_row, self.zoom_row, self.percentage_row):
            opening.add(row)
        pages = Adw.PreferencesGroup(title=_("Pages"))
        self.layout_row = _choice_row(
            _("Layout"),
            [_("Not Set"), _("Single Page"), _("Continuous"), _("Two Pages"), _("Two Pages, Continuous")],
            LAYOUTS.index(view.layout),
        )
        self.cover_row = Adw.SwitchRow(
            title=_("Separate Cover"), subtitle=_("Only with two pages"), active=view.separate_cover
        )
        pages.add(self.layout_row)
        pages.add(self.cover_row)
        window = Adw.PreferencesGroup(title=_("Reader Window"))
        self.hide_controls_row = Adw.SwitchRow(
            title=_("Hide Reader Controls"),
            subtitle=_("Toolbars, menus and window controls"),
            active=view.hide_reader_controls,
        )
        self.title_row = Adw.SwitchRow(title=_("Show Document Title Instead of File Name"), active=view.show_title)
        window.add(self.hide_controls_row)
        window.add(self.title_row)
        for group in (opening, pages, window):
            self.add(group)
        self._grey_out()
        self._connect_rows()

    def _shown_page(self) -> int:
        """The position of the page to open at; the first page if none is asked or it is no longer there."""
        page = self.view.page
        position = None if page is None else self._document.page_position(page)
        return position or 0

    def _connect_rows(self) -> None:
        """Follow each row from now on: only what is changed here changes the view (see initial_view.py)."""
        self.panel_row.connect("notify::selected", lambda row, _spec: self._choose(panel=PANELS[row.get_selected()]))
        self.full_screen_row.connect("notify::active", lambda row, _spec: self._choose(full_screen=row.get_active()))
        self.page_row.connect("notify::value", lambda row, _spec: self._choose(page=self._page_at(row.get_value())))
        self.zoom_row.connect("notify::selected", lambda row, _spec: self._choose(zoom=ZOOMS[row.get_selected()]))
        self.percentage_row.connect("notify::value", lambda row, _spec: self._choose(percentage=round(row.get_value())))
        self.layout_row.connect("notify::selected", lambda row, _spec: self._choose(layout=LAYOUTS[row.get_selected()]))
        self.cover_row.connect("notify::active", lambda row, _spec: self._choose(separate_cover=row.get_active()))
        self.hide_controls_row.connect(
            "notify::active", lambda row, _spec: self._choose(hide_reader_controls=row.get_active())
        )
        self.title_row.connect("notify::active", lambda row, _spec: self._choose(show_title=row.get_active()))

    def _page_at(self, number: float) -> int | None:
        """The source index of the page at a number (1 for the first); back at the page shown first, the one asked.

        So going back to it changes nothing, even when the PDF asked for none (the first page).
        """
        position = round(number) - 1
        if position == self._first_shown:
            return self._document.initial_view.page
        return self._document.pages[position].source_index

    def _choose(self, **changes: object) -> None:
        self.view = dataclasses.replace(self.view, **changes)  # type: ignore[arg-type]
        self._grey_out()
        self._chosen(self.view)

    def _grey_out(self) -> None:
        """The percentage counts only with that zoom, and the cover only with two pages side by side."""
        self.percentage_row.set_sensitive(self.view.zoom is Zoom.PERCENTAGE)
        self.cover_row.set_sensitive(self.view.layout in TWO_PAGE_LAYOUTS)


def view_summary(view: InitialView, document: OpenDocument) -> list[str]:
    """What an initial view asks for, one thing per line, as General shows it; the reader's choice if nothing."""
    panels = {
        Panel.BOOKMARKS: _("Panel: bookmarks"),
        Panel.THUMBNAILS: _("Panel: thumbnails"),
        Panel.LAYERS: _("Panel: layers"),
        Panel.ATTACHMENTS: _("Panel: attachments"),
    }
    layouts = {
        Layout.SINGLE_PAGE: _("Layout: single page"),
        Layout.CONTINUOUS: _("Layout: continuous"),
        Layout.TWO_PAGES: _("Layout: two pages"),
        Layout.TWO_PAGES_CONTINUOUS: _("Layout: two pages, continuous"),
    }
    position = None if view.page is None else document.page_position(view.page)
    lines = [
        panels.get(view.panel),
        _("Full screen") if view.full_screen else None,
        None if position is None else _("Initial page: {number}").format(number=position + 1),
        _zoom_summary(view),
        layouts.get(view.layout),
        _("Separate cover") if view.separate_cover and view.layout in TWO_PAGE_LAYOUTS else None,
        _("Reader controls hidden") if view.hide_reader_controls else None,
        _("Document title instead of file name") if view.show_title else None,
    ]
    shown = [line for line in lines if line is not None]
    return shown or [_("The Reader’s Choice")]


def _zoom_summary(view: InitialView) -> str | None:
    if view.zoom is Zoom.WHOLE_PAGE:
        return _("Zoom: whole page")
    if view.zoom is Zoom.FIT_WIDTH:
        return _("Zoom: fit width")
    if view.zoom is Zoom.PERCENTAGE:
        # Translators: the zoom a PDF opens at, such as "Zoom: 125%"; write the sign as your language does.
        return _("Zoom: {percentage}%").format(percentage=view.percentage)
    return None


def _yes_or_no(answer: bool) -> str:
    return _("Yes") if answer else _("No")


def _block_row(name: str, title: str, icon: str) -> Gtk.ListBoxRow:
    """A row of the list of blocks: its icon and its title."""
    box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
    box.append(Gtk.Image(icon_name=icon))
    box.append(Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END))
    return Gtk.ListBoxRow(child=box, name=name)


def _choice_row(title: str, choices: list[str], selected: int) -> Adw.ComboRow:
    return Adw.ComboRow(title=title, model=Gtk.StringList.new(choices), selected=selected)


def _property_row(name: str) -> Adw.ActionRow:
    """A row that shows a value under its name, as in Properties; the value can be selected."""
    row = Adw.ActionRow(title=name, use_markup=False, subtitle_selectable=True)
    row.add_css_class("property")
    return row
