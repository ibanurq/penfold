# Penfold — specification

This document describes Penfold as it is today: what it does, how it looks and behaves, how it is built and which
design decisions have been taken, in enough detail for someone else to understand the app without reading the code
first. It is not a change history (see `CHANGELOG.md`). **The code is the source of truth**: if anything here
disagrees with the code, the code wins, and this document should be corrected.

How the app is developed with an AI assistant is described in [working-with-ai.md](working-with-ai.md).

## What it is

Penfold is a PDF reader for GNOME that also annotates documents, fills in forms and organizes their pages. It is a
native GTK 4 and libadwaita app, written in Python, distributed as a Flatpak for Linux and with an installer for
Windows 10 and 11: the same app, which looks and does the same on both. It can read PDFs and find text in them,
annotate them and edit those annotations, reorganize their pages, edit their bookmarks, merge PDFs and images, extract
pages, reduce their size, fill in forms, set their passwords, permissions and initial view, write their title and
author, manage their attached files, open and download their videos, sounds and 3D objects, sign them digitally, show
what their digital signatures say (without checking them), show them in full screen or as slides, and print.

Two principles guide what it does:

- **Faithful to the PDF.** Everything the PDF standard (ISO 32000) defines as visible is shown correctly: annotations
  of any type and from any program, page labels, links, forms, layers in their default state. Saving changes the PDF
  that was opened instead of rebuilding it, so whatever Penfold does not edit is kept intact.
- **Annotations look the same everywhere.** Annotations made or changed in Penfold are saved with **their own
  appearance stream (`/AP`)** and every entry the standard asks for, so other viewers show them exactly as Penfold
  does. Text written into the PDF is UTF-16, so emoji and any other character are kept.

Penfold connects to the internet only when the user asks for it, never on its own: to download a file for recognizing
text (a language, or the file for high accuracy; see “Recognizing text”), and to get the timestamp of a signature (see
“Signing”). It does not create annotation types beyond those listed below, nor convert other formats to PDF: only images
are made pages, as they are (see “Pages: adding, extracting and merging”).

## Name, version and license

- **Name: Penfold.** *Pen* + *fold* (a folded sheet of pages): the two halves of the app, annotating and organizing
  pages.
- **App ID:** `io.github.ibanurq.Penfold`. **Repository:** `https://github.com/ibanurq/penfold`.
- **Version:** in `meson.build` and `penfold/config.py` (a test checks that they match), following semantic
  versioning, with `-alpha.N`, `-beta.N` and `-rc.N` for pre-releases.
- **License: GPL-3.0-only.** Compatible with every library used (see “Platform and libraries”). The libraries and the
  third-party works the app uses, and those shown in the screenshots of its documentation, are listed in
  `THIRD-PARTY-NOTICES.md`. About lists the same libraries and fonts, and a test checks that both name the same ones.

## Platform and libraries

The minimum versions are those of **Debian 13**, so the app can run from the source code there; the Flatpak uses
newer ones. Anything only found in newer versions is used with a check and a fallback (for example the keyboard
shortcuts window, `AdwShortcutsDialog`, needs libadwaita 1.8; with 1.7, `GtkShortcutsWindow` is used).

| Component | Minimum | Debian 13 package | Use |
|---|---|---|---|
| Python | 3.13 | `python3` | The language |
| PyGObject | 3.50 | `python3-gi` | GTK, libadwaita and Poppler from Python |
| GTK | 4.18 | `gir1.2-gtk-4.0` | The interface |
| libadwaita | 1.7 | `gir1.2-adw-1` | GNOME’s widgets and style |
| Poppler (glib) | 25.03 | `gir1.2-poppler-0.18` | Reading and drawing pages, text, links, page labels |
| pikepdf (on qpdf 12) | 9.5 | `python3-pikepdf` | Reading the PDF’s objects and writing PDFs |
| lxml | 5.4 | `python3-lxml` (comes with pikepdf) | Reading and taking out what a PDF declares of PDF/A |
| Pillow | 11.1 | `python3-pil` (comes with pikepdf) | Reading the images to insert |
| PyCairo | 1.27 | `python3-cairo`, `python3-gi-cairo` | Drawing annotations |
| Tesseract | 5.5 | `tesseract-ocr`, `tesseract-ocr-spa` (English comes with it) | Recognizing the text of scanned pages |
| GnuTLS | 3.8 | `libgnutls30t64` (comes with GTK) | Signing: opening certificate files, making signatures |
| NSS (Linux only) | 3.110 | `libnss3` (comes with Poppler) | Signing with the certificates of the browsers |
| iso-codes | 4.18 | `iso-codes` | The names of languages in Properties, in the language of the interface (those Tesseract reads have names of Penfold’s own) |
| Meson | 1.7 | `meson` | Building and installing |
| Blueprint | 0.16 | `blueprint-compiler` | Describing the interface |

**Flatpak:** runtime `org.gnome.Platform` 51. The runtime does not include Poppler, qpdf, pikepdf or Tesseract, so the
manifest (`build-aux/flatpak/io.github.ibanurq.Penfold.json`) builds them from source: poppler-data, Poppler (only its
glib part), qpdf, pikepdf with its Python dependencies, Leptonica and Tesseract (without its training tools, and without
libcurl, so that it never reads addresses on the internet). It includes Tesseract’s models of English and Spanish
(`tessdata_fast`) and the one that tells how a page is turned (`osd`), at the same version as the languages downloaded.
GnuTLS and NSS come with the runtime.
Permissions: the network (`--share=network`), only for what the user asks for: downloading a file for recognizing text
(see “Recognizing text”) and getting the timestamp of a signature (see “Signing”); access to the home folder
(`--filesystem=home`), because otherwise a PDF opened with “Open With” could only be reopened until the next restart,
and the history could not remember it. Files outside the home folder arrive through GNOME’s portals (file chooser, “Open
With”, drag and drop), and are not remembered in the history (see “History”).

**Windows** (10 and 11, 64-bit): an installer for the user who runs it, without administrator rights, in Spanish if
Windows is, else in English. It carries Python and every library Penfold uses, from [MSYS2](https://www.msys2.org)
(newer versions than Debian’s), Tesseract with the same models as the Flatpak, iso-codes, Adwaita’s icons, the
Liberation fonts, and a list of the packages, with the license of each and where its source code is.

- **Installed** in `%LOCALAPPDATA%\Programs\Penfold`, always, with a shortcut in the Start menu. A new version is
  installed over the one there is; with Penfold open, it asks for it to be closed first, and if the installation fails
  the version there was stays. It is uninstalled from Windows’ Settings.
- **PDF documents:** Penfold is registered among the apps that open them (“Open with”, and the default apps in
  Settings), with an icon for them that is not the app’s. It never makes itself the default one: Windows leaves that to
  the user.
- **What Penfold keeps is elsewhere,** and stays when it is uninstalled: the history, the presets, the languages
  downloaded and the log in `%LOCALAPPDATA%\penfold`, and the settings in the registry (GSettings). Penfold writes
  nothing in its own folder.
- **What is Windows’ own there:** the dialogs to open, save and print, the font of the interface, the app that opens an
  attachment, the language and how dates are written.

## Code organization

```
penfold/
├── main.py, application.py   Start-up, the single application instance, its windows and global actions.
├── config.py, errors.py      Version and app ID (filled in by Meson); the errors explained to the user.
├── session_log.py            The log of the session, without the names of documents: for About and, on Windows, a file.
├── document/                 The PDF and its changes. No GTK, no Poppler: only pikepdf, lxml and Pillow.
│   ├── document.py           OpenDocument: an open PDF and everything that can be edited in it, with its history.
│   ├── sources.py            The source PDFs whose pages make up the document (the opened one and those added).
│   ├── pages.py, page_labels.py, page_frame.py, geometry.py
│   ├── annotations.py, appearance.py, reshaping.py, callouts.py, clouds.py, freehand.py, images.py, image_files.py, stamps.py
│   ├── bookmarks.py, destinations.py, forms.py, form_filling.py, access_permissions.py, properties.py, pdf_values.py
│   ├── fonts.py              The fonts the pages use, their kind and embedding: read on their own, in any thread.
│   ├── initial_view.py       What a PDF asks a reader to show when it is opened: read, written, and where to open it.
│   ├── attachments.py        The files attached to the document: reading them, their private copies, writing them.
│   ├── protection.py         The passwords and permissions of a PDF, as read, chosen and written.
│   ├── pdf_a.py              What a PDF declares of PDF/A in its metadata: reading it, and taking it out.
│   ├── signatures.py         What the digital signatures of a PDF say, unchecked: all their reading, on its own.
│   ├── signature_limits.py   What those who signed a PDF allow changing in it.
│   ├── appending.py          Writing what changed in a PDF behind what it had, which stays byte for byte.
│   ├── encryption.py         Encrypting what is written behind a PDF that has passwords or permissions.
│   ├── signed_checks.py      What is checked in a signed PDF just written, before it is put in place.
│   ├── signed_file.py        The file each signature was made in, got back from the PDF.
│   ├── multimedia.py         The multimedia on the pages (videos, sounds, 3D, Flash): what each plays, and its file.
│   ├── sounds.py             The samples of a sound annotation as a WAV file.
│   ├── text_layers.py        Putting recognized text on top of pages, in new versions of their source PDFs.
│   ├── smaller_images.py     An image of a PDF made smaller: with fewer pixels, and in color, grays or black and white.
│   ├── size_reduction.py     Reducing the size of a document, in new versions of its source PDFs; and telling it before.
│   ├── history.py, commands/ Undo and redo, and one command class per kind of change.
│   └── saving.py, extracting.py, names.py, page_images.py
├── rendering/                Drawing with Poppler and cairo: pages in worker threads, annotations, images, text boxes, stamps, search;
│                             and the picture of an area of a page.
├── recognition/              Recognizing the text of pages with Tesseract, a program run apart, in a thread of its own;
│                             the files of its languages (models.json: each with its size and fingerprint).
├── signing/                  Signing a document with a certificate: the signature field, the copy and its checks. The
│                             key is only in a process apart (worker.py), which opens the certificate and signs, with
│                             GnuTLS; signer.py starts it and talks to it.
├── network/                  All that connects to the internet (downloading a file, asking for a timestamp), and
│                             whether the Flatpak may.
├── system/                   All that depends on the system: the sandbox and its permissions, the language and the
│   │                         region, the fonts of Penfold's own text, how a folder is written (folders.py), putting a
│   │                         file in the place of another (files.py), the icon of a file's type, opening a file with
│   │                         its program, finding and starting a program (programs.py), running a module of
│   │                         Penfold in a process apart, the certificates of the user (certificate_stores.py),
│   │                         bringing a window to the front, the name of the system and the folder of the log.
│   ├── *.py                  What the rest of Penfold uses: the same functions on every system, picked here.
│   ├── linux/, windows/      Each system's own; linux/ has the Flatpak's too.
│   └── shared/               The little that is the same on both.
└── ui/                       The interface: window, headers, document view, side panel, dialogs. GTK 4 + libadwaita.
                              The window and the document view are split into pieces with one job each (saving,
                              opening, the page actions, the side panel; placing, drawing, the mouse and the keys).
data/
├── ui/                       The interface in Blueprint (.blp), one file per piece of ui/.
├── icons/                    The app icon and the symbolic icons Adwaita does not have.
├── style.css                 The few styles libadwaita does not give.
└── *.desktop.in, *.metainfo.xml.in, *.gschema.xml, penfold.gresource.xml
po/                           Translations (gettext).
tests/                        The tests, and a real form PDF they use (fixtures/form.pdf); in linux/ and windows/, those
                              of each system's own code, which only run there.
build-aux/                    The Flatpak manifest (flatpak/), what makes the Windows installer (windows/), scripts to
                              set up the tools and run from source, and the one that writes the list of Tesseract's
                              languages from GitHub (make-model-list.py).
```

- **Layers.** `ui` uses `network`, `signing`, `recognition`, `rendering` and `document`; `recognition` uses `rendering`
  and `document`; `rendering` and `signing` use `document`; **`document` uses none of them**, and neither does
  `network`; `system` uses only `errors` and `config`, and any of them may use it (a test, `tests/test_architecture.py`,
  checks it all, also through what each file imports of Penfold: `system` uses GTK). So the logic of the PDF, where data
  can be lost, is tested without windows, and could be reused elsewhere.
- **The internet, only in `network/`.** No other file uses anything that connects (a test,
  `tests/test_network_use.py`, reads every file to check it), and the tests never connect: they download from a server
  of their own on the computer, or not at all.
- **The system, only in `system/`.** No other file reads the Flatpak's description, uses fixed paths of the system
  (`/app`, `/usr`, `/run`, `/tmp`, `/etc`…), its environment's variables or which user runs it, or asks the system for
  its language, region or programs: a test, `tests/test_system_use.py`, lets the other files use, of Python's own
  modules and of the GNOME libraries, only a list of what does the same on every system. Inside it, only the files that
  pick look at which system it is; what only Windows has is only in `system/windows/`, and neither system's code uses
  the other's. So whoever works on Penfold on Linux does not come across anything made for Windows. The types are
  checked as on Windows too (`mypy --platform win32`), also on Linux: a function missing there is seen at once.
- **Penfold's own text** (text boxes, callouts and stamps, and the box where they are written) is laid out and drawn
  with FreeType and fontconfig on both systems, as Poppler draws it from the PDF saved: on Windows, with a font map of
  its own (`system/fonts.py`), given the Liberation fonts that come with Penfold, and not with the one GTK uses for the
  rest. So the screen shows what is saved, and a character those fonts lack is drawn with another font.
- **Interface in Blueprint.** Windows and dialogs are described in `.blp` files, compiled to GtkBuilder when building,
  and bound to Python classes with `@Gtk.Template`.
- **Actions.** Every command (open, save, undo, turn pages, delete…) is a `Gio.SimpleAction` (`app.open`, `win.undo`),
  with its shortcut and its enabled state. Buttons, menu items and shortcuts use the same action, so they cannot
  behave differently, and graying out a control means disabling its action.
- **Source index and position.** Each page of each source PDF has a **source index** that never changes: the pages of
  the opened PDF are 0 to n−1, those of each PDF added come after them. Bookmarks, annotations, links, selected
  thumbnails and search results name their page by its source index; the interface works with **positions** in the
  document. `OpenDocument.page_position` and `rendering/layout.py` translate between them.
- **Changes.** The interface never changes the document directly: every change is a command run through the history,
  and the document tells the interface what changed (`Change.PAGES`, `ANNOTATIONS`, `BOOKMARKS`, `FORM`, `FILE`,
  `PERMISSIONS`, `INITIAL_VIEW`, `PROTECTION`, `ATTACHMENTS`, `INFORMATION`).
- **Registration.** Each new `.py` goes into the `meson.build` of its folder; each `.blp` into `data/meson.build` and
  `data/penfold.gresource.xml`; each file with translatable text into `po/POTFILES.in`. The tests check all three.

## Interface

The interface follows the GNOME Human Interface Guidelines and uses libadwaita’s widgets as they are: sizes, colors
and type come from libadwaita, not from Penfold. Principles:

- **A clean window.** While reading, only the document and its headers are visible. Tools appear when asked for (the
  pencil, the right-click menus).
- **What cannot be used is grayed out**, never hidden or silent: every button, menu item or control that cannot act
  at that moment is shown disabled.
- **Undo rather than ask.** What can be undone is not confirmed: a toast says what was done, with “Undo”. A toast for
  an edit disappears as soon as that edit is undone, with its button or with Ctrl+Z. Only actions that cannot be
  undone ask: discarding unsaved changes and overwriting files when extracting.
- **The three list views of the side panel work alike**: a header with a title and its buttons, a list, and the
  actions on the selection in a right-click menu.
- **Menu texts are always aligned**, whether or not some row has a check mark.

### The window

- Two areas, in an `AdwOverlaySplitView`: the **side panel** on the left, with its own header, and the **document** on
  the right, with its header. In narrow windows the panel overlays the document.
- The side panel is shown or hidden with its button or F9, and opens by itself when a PDF is loaded (unless the PDF
  asks for none and its initial view is followed: see “Following the initial view”). Its width is set
  by dragging its edge (the edge line grows from 1 to 3 pixels in the accent color on hover and while dragging) and
  remembered. It never grows so wide that the document loses the room its header needs, or the room of the annotation
  bar, with a margin at each side (shown or not, so that showing the bar does not narrow the panel).
- **Size.** Every window starts at the size the last window closed had, with a document or without (1280 × 860 the
  first time), or maximized if it was; opening a PDF keeps it. The size and the maximized state are remembered
  (GSettings), not the position: on GNOME, apps do not choose where their windows go. The size is given before the
  window is shown: on Windows, GTK does not resize one already shown.
- **Window title** (Alt+Tab, Activities): “file.pdf — Penfold”, with “• ” in front while there are unsaved changes;
  “Penfold” without a document. A PDF that asks to show its title, opened with its initial view followed, gives
  “Title — Penfold” instead (its file name if it has no title).

### Welcome page

An `AdwStatusPage` with a gray drawing of a sheet with a marker pen, the title “Welcome to Penfold”, the line “Drag a
PDF here to open it, or several files to merge them”, and two rounded blue buttons, **Open…** and **Merge…**. The header
holds the recent documents (a clock, `document-open-recent-symbolic`, “Recent Documents” on hovering it) on the left,
“Penfold”, the main menu and the window buttons.

Behind it, a marker pen, a pencil, a paper clip and a sheet come in from the edges of the window, with hardly any detail
and very faint: white with a thin edge in light style, a little lighter than the page in dark style. They grow and
shrink with the window and, in a narrow one, go out through its edges instead of getting under the text. They are
painted right after the window, so as not to delay it, and not at all when Penfold starts with a PDF or the system asks
for more contrast.

Dropping one PDF on a window opens it; dropping two or more files, or an image, opens Merge with them in the list, and
also with a document already open. The same goes for several PDFs opened with “Open With → Penfold” in the file manager.

### Headers

**Side panel header:** Find (magnifier) on the left, “Penfold” in the center, the main menu ☰ on the right.

**Document header**, from left to right:

- show or hide the side panel (F9); the pencil, which shows or hides the annotation bar (grayed out when the PDF does
  not allow annotating); the button that selects an area of a page (see “Selecting an area”; grayed out when the PDF
  does not allow copying); Undo and Redo (grayed out when there is nothing to undo or redo);
- in the center, the document’s title and, under it, the file name; with only the file name when the PDF has no
  title. A “• ” in front of the title marks unsaved changes. For a PDF with user access permissions, a padlock goes in
  front: red and closed while they are respected, gray and open while they are ignored (see “Passwords and user access
  permissions”). For a signed PDF, a certificate goes in front of all, once its banner is gone (see “Signed PDFs”);
- the page box and, next to it, “of N” or “(n of N)”; the document menu ⋮; the window buttons.

There is no Save button: saving is Ctrl+S or the document menu. Under the header of a signed PDF, or of one
that declares itself as PDF/A, a banner says so (see “Signed PDFs” and “PDF/A documents”).

**Page box.** For a PDF without page labels it shows the page number and “of 113” next to it. For a PDF with page
labels it shows the label (“ix”) and the real position next to it, “(11 of 800)”. Either the label or the number can
be typed; Enter goes to that page; Ctrl+L puts the focus in the box.

### Menus

**Document menu ⋮:** Print… (Ctrl+P) · Save (Ctrl+S), Save As… (Shift+Ctrl+S) · Continuous, Two Pages, First Page Alone
(three ticks; see “Document and zoom”) · Full Screen (F11, with a tick), Present as Slides (F5) · Recognize Text…,
Reduce Size… · Protection and Initial View…, Sign Digitally… · Properties. Save, Save As…, Print, Recognize Text… and
Reduce Size… are grayed out when they cannot be used, for example Print for a PDF that does not allow printing, or
Recognize Text…, Reduce Size… and Protection and Initial View… for a signed PDF.

**Main menu ☰:** Open… (Ctrl+O), Recent (the recent documents; see “History”), Merge Files…, New Window ·
Night Mode (Ctrl+I), with a tick while it is on · Preferences (Ctrl+,), Keyboard Shortcuts (Ctrl+?), Donate (opens the Ko-fi
page), About Penfold.

### Document and zoom

- **Layout:** three ticks of the document menu, each on its own: **Continuous** (the pages one under the other; without
  it, one page or pair at a time), **Two Pages** (side by side, in pairs: 1-2, 3-4…) and **First Page Alone** (only with
  Two Pages, grayed out otherwise, keeping its tick: the first page alone on the right and the rest in pairs as on paper,
  2-3, 4-5…, for documents laid out as a book). Together they give one page at a time, continuous, two pages and two
  pages continuous. A new window is continuous; each window keeps its own layout, not remembered. In a pair, a page
  alone keeps its place, left or right, and the current page is the first of the pair. One page or pair at a time, Page
  Down / Page Up and the wheel at its edges go to the next or previous one, and so do the left and right arrows when it
  fits the width. The next one is seen from its top; going back with Page Up or the wheel, the previous one is seen
  from its end, to read on upwards; the arrows, from its top. The wheel goes one page or pair for each whole step it
  turns there: a touchpad, which sends many small ones, for as far as a step of the wheel scrolls (as on the slides).
  Going to a page (its number, a thumbnail) shows it from its
  top, and a bookmark, a link or a search result shows the height it asks for, not where the page before was.
- **Floating zoom buttons** (round OSD buttons) at the bottom right, in a column: Fit Width and Whole Page (only the one
  that is not active is shown; with a manual zoom, both), Zoom In and Zoom Out.
- On opening a PDF, whenever the width of the viewer changes and when the layout changes, the zoom fits the width
  (one page or pair at a time, the whole page). Changing the layout stays on the page being read.
- **Full screen** (F11, or Full Screen in the document menu, with a tick that follows the window): the window takes the
  whole monitor and everything stays in sight (headers, panel, zoom buttons, annotation bar), so the reader can keep
  annotating. F11, the menu or Esc leave it; Esc only when there is nothing else to cancel before (see “Annotation
  bar”, the order of Esc).
- **Present as Slides** (F5, or the document menu): the pages alone on black, whole, filling the screen of the monitor
  where the window is, without headers, panel or buttons, from the page being read. They follow the layout: with Two
  Pages, in pairs (and with First Page Alone, as a printed book); without it, one page at a time; Continuous does not
  count. The right and down arrows, Space, Page Down, a click (except on a link) and the wheel (a whole step of it; on
  a touchpad, as far as that scrolls) go to the next slide; the
  left and up arrows, Page Up and Backspace to the previous one; Home and End to the first and the last. Every other
  key does nothing, so nothing changes the document unseen. Night mode shows the pages with its looks (the background
  stays black); annotations show but cannot be touched, nor can text be selected or fields filled in; links work, with
  the hand pointer over them. The pointer hides when it rests for two seconds. Esc or F5 leave, on the last page shown,
  with the window as it was (in full screen only if it was before). No transitions or automatic advance.
- Pages wider than the viewer stay where the reader scrolled them to when a menu or a popover opens on them: they are
  not centred again unless the width of the viewer changes.
- **Going to a destination** (a bookmark, an annotation, a link, a search result) puts its height in the **top third**
  of the viewer, never above the start of the page; without a height, it goes to the start of the page.
- Internal links go to their destination; external links open in the browser.
- Text can be selected with the mouse, across pages, and copied; or an area of a page (see “Selecting an area”).
- **Reading position.** With “Remember Position” on (see “Preferences”), each document opens at the page,
  height and zoom where it was left. With “Respect Initial View” on, one opened for the first time (or with “Remember
  Position” off) opens where it asks (see “Following the initial view”).

### Selecting an area

An area of a page, to take its text (a column, some cells of a table) or its picture (1.9). Two ways, for the same: the
**button in the document header**, right of the pencil, whose tooltip says the other, “Select an Area (Alt and Drag)”;
and **Alt and dragging**, without choosing anything. It is neither in the annotation bar, as it makes no annotation, nor
in the document menu, as it changes nothing. In a PDF that does not allow copying, the button is grayed out and Alt does
nothing: the text and the picture are the same permission.

- **Dragging draws a rectangle** over the page, with a border of the accent color and a faint background, whatever is
  under it: text, a link, a form field. It stays inside the page where it starts. A click, or a drag narrower or shorter
  than 3 px, selects nothing.
- **On releasing, a menu** opens at its corner: **Copy Text**, **Copy as Image** · **Save as Image…**. Copying says
  nothing, as Ctrl+C. Copy Text is grayed out if the area has no text, as in a scan without its text recognized. “As
  Image”, as whatever is inside is drawn: an image of the PDF is never taken out of it, even alone in the area.
- **It is for once:** choosing in the menu, closing it or Esc takes the rectangle away, and the annotation tool chosen
  before is there again, as after putting an image. Choosing an annotation tool leaves it too.
- **Its text** is that of the letters whose center is inside, line by line, in the order Poppler reads the page. Two
  letters of a line with a gap between them of 0.3 times their height or more are told apart with a space: Poppler joins
  the cells of some tables. The text of a page shown on its side comes in an order of its own.
- **Its picture** is a PNG of 300 dots per inch that says so, for the programs that paste it as big as on the page; it
  is also given as a BMP, for those that do not take a PNG. It has what is seen: the annotations and the values of the
  form, saved or not, and the page turned as it is shown, always in the colors of the page, also in night mode. An area
  so large that its picture would have over 64 million dots (that of a poster) has fewer per inch. It is drawn in the
  background, from the page written alone in a temporary folder as saving would write it.
- **Save as Image…** proposes “report_image.png”, next to the document, and says “Image saved as “report_image.png””.
  Closing the window waits for it, as for a save. If it cannot be written, “Could not save the file”, and why if another
  program has it open; if the picture to copy cannot be made, “Could not copy the image”.

### Annotation bar

The pencil shows a bar **floating at the bottom center of the document**, to the left of the zoom buttons, without
pushing the document. In a narrow window it moves aside so as not to touch them; if both still do not fit, the zoom
buttons rise just above the bar, which is then centered again, with the same space at each side. It looks like GNOME’s
side panel: light gray (dark gray in dark style), with a thin border and a soft shadow, so it stands out from white
paper. While it is shown, toasts appear just above it.

```
[Select Text] | [Highlight] [Underline] [Squiggly Underline] [Strike Through] | [Rectangle] [Circle] [Polygon] [Cloud] [Arrow] [Polyline] [Freehand] | [Comment] [Text Box] [Callout] | [Image] [Stamp] | [Attach File] | [Color] | [⋯]
```

- The separators mark the groups of annotations (see “Annotation groups”); Attach File, of the Other Types, has a
  group of its own, the last.
- **Tools shown.** Select Text is always in the bar; the other tools only if they are not hidden. By default
  Squiggly Underline, Strike Through, Cloud, Polyline, Freehand, Stamp and Attach File are hidden. The last button, **three
  dots** (tooltip “Choose Tools”), opens upwards a list with the look of a menu: every tool but Select Text, by
  group with separators between them, text only, with a tick at the left of those shown. A click ticks or unticks a tool and the bar changes at once; the list stays open (Esc or a click outside
  close it). The hidden tools are a setting shared by every window, so a change shows in all of them at once; going
  back to the default keeps the default, so a new default of a later version reaches it. A group with none of its
  tools shown leaves out its separator too, so two separators never stand together; with all hidden, Select Text,
  the color and the three dots remain. Hiding the tool in use goes back to Select Text. Annotations of hidden types
  are still shown, edited, listed, filtered and printed: only the button to make them is gone. The side panel can be
  as wide as the bar shown leaves room for.
- One tool at a time; Select Text is the default; the initial color is yellow. **The tool stays active** after an
  annotation is made, and the cursor shows which one it is (but for Image, Stamp and Attach File). Each annotation made can be undone and
  redone.
- **Image** first opens the file chooser, “Insert Image”, with the images that can be inserted; its button stays
  pressed. Back on the document, with the crosshair cursor, a thin frame in the accent color, as big as the image,
  follows the pointer with its top left corner, all inside the page (only while the pointer is over the pages: not
  where it last left them); an image bigger than the page is shrunk to fit
  inside its margins, an inch (about 2.5 cm) from each edge, and stays inside them. A **click** puts the image there,
  as the frame shows it, as soon as the button is pressed: holding it down and moving changes nothing (its size is
  changed afterwards, with Move and Resize). Then the tool chosen before comes back. Cancelling the
  file chooser, or Esc, puts nothing and brings it back too; a file that cannot be read says so in a toast (“The image
  could not be opened”).
- **Stamp** has an arrow beside its icon, as the color button: it opens upwards a menu with the names of Penfold’s
  eight stamps, in three sections by their color (Approved, Final, Received, Paid · Draft, For Comment · Not Approved,
  Confidential); its button stays pressed. Choosing one closes the menu, and a thin frame as big as that stamp follows
  the pointer as the image’s does; a **click** puts it there, at once, in its own color (the bar’s does not change
  it), and the tool chosen before comes back. Closing the menu without choosing one, or Esc, puts nothing and brings
  it back too.
- **Attach File** (its icon, the paperclip; its tooltip says what it does) first opens the file chooser, “Attach
  File”, with any file; its button stays pressed. The file is copied privately at once, as an attachment added (see
  “Saving”). Back on the document, its icon, in the color chosen, follows the pointer, centred on it, all inside the
  page; a **click** attaches the file there, as soon as the button is pressed, and the tool chosen before comes back.
  Cancelling the file chooser, or Esc, puts nothing and brings it back too; a file that cannot be read says so in a
  toast (“Could not read “notes.txt””).
- **Color:** a button with the current color opens upwards a row of six color circles, with a ring around the one
  chosen; choosing a color closes it. Every palette in the app looks like this.
- **H and U:** with text selected, they highlight or underline it without changing the tool; with nothing selected,
  they choose the Highlight or Underline tool. They work even if that tool is hidden from the bar.
- **Drawing and selecting are separate.** A left click never selects an annotation, so selecting highlighted text is
  easy; annotations are edited with the right click (see “Editing annotations”). Form fields only respond with Select
  Text.
- **Esc** does only the first of these that applies: close an open menu or palette → cancel the text being written →
  close the Find view → clear the selection of Pages or Bookmarks → stop selecting an area → go back to
  the Select Text tool (from Image, Stamp and Attach File, to the tool chosen before) → leave full screen. During the
  slides, Esc only leaves them.

### Side panel

A **view switcher** at the bottom of the panel with four icons: Pages, Bookmarks, Annotations and Attachments; a signed
PDF adds a fifth, last, Signatures (see below). The magnifier in the header opens one more view, Find.

What the four list views share:

- **Header:** the view’s title in bold on the left and its buttons on the right.
- **Selection:** click, Ctrl+click (several) and Shift+click (a range). Clicking an empty part of the list or pressing
  Esc clears the whole selection; Ctrl+click on a selected item unselects only that one. Clicking the document does not
  clear it.
- **Right-click menu:** on a selected item, it acts on the whole selection; on an unselected one, it selects only that
  one first. It opens without an arrow, to the right of the pointer; also with the Menu key or Shift+F10 on the
  selection (whatever has the focus, as long as the panel is shown), and with a long press on touch screens. What cannot
  be applied is grayed out; when the PDF does not allow the change, everything is. Delete (also the Delete key) does
  not ask: a toast offers “Undo”.
- **Empty:** a view with nothing to list says so in its middle: “No bookmarks”, “No annotations” (with the filter
  hiding them all, “No annotations of the types shown”) and “No attachments”.
- **Counter** (Pages and Bookmarks): while something is selected, “N selected” floats at the bottom with the look of a
  toast. The lists always leave room for it after the last row, so nothing moves when selecting.

**Pages**

- Header: “Pages” · **Add** · **Extract**.
- Thumbnails of a fixed size, in as many columns as fit, centered; each page fitted into the same cell without
  distortion, with its page label underneath. Ctrl + wheel (or Ctrl++ and Ctrl+− with the focus on them) changes their
  size, which is remembered. Each thumbnail shows the page with its annotations, and is updated when an annotation is
  made, changed, moved or deleted, and on undo and redo.
- The thumbnail of the page being read is marked, and a soft frame shows the part visible in the document.
- **Drag to reorder:** pages can be dropped anywhere in the list and go next to the nearest thumbnail (before it on its
  left half, after it on its right half); a blue line shows where, and the list scrolls by itself near its edges.
- Right-click menu: Rotate Left, Rotate Right, Rotate 180°, Extract…, Recognize Text… · Delete. Not every page can be
  deleted: with all of them selected, Delete is grayed out.

**Bookmarks**

- Header: “Bookmarks” · **Add** (takes the selected text as title, or “Page N”) · **Collapse All** · **Expand All**
  (each grayed out when there is nothing to do).
- A tree with an arrow to expand each branch, the page number on the right, and bold, italic and color visible. A long
  title takes as many lines as it needs, never cut, with the arrow and the page number centered beside it; every row
  keeps the same gap to the next, whatever its number of lines. The
  bookmark of the section being read is marked with a vertical bar in the accent color on the left of its row (not a
  background, so it is not mistaken for the selection), and kept in view.
- **Drag** before, after or inside another bookmark (top 30 % of a row: before; bottom 30 %: after; the middle:
  inside; below the list: at the end); a blue line or the row in blue shows where.
- Right-click menu: four color circles · Bold ✓, Italic ✓, Clear Formatting · Rename… (F2) · Point to the Current
  Page · Increase Indent, Decrease Indent · Delete. Rename and Point are grayed out with several selected; the indent
  items when they cannot apply.
- **Bookmark colors.** A color tints the title, so bookmarks have their own palette, readable on white: burgundy
  `#ad182e`, orange `#d54400`, green `#2c873e` and blue `#2676d5` (libadwaita’s accent colors darkened just enough to
  reach a contrast of 4.5:1 on white). That is what is saved in the PDF. In the panel, **any** bookmark color, also
  those from other programs, is darkened in light style or lightened in dark style just enough to reach 4.5:1 on the
  panel’s background, without changing the file.

**Annotations**

- Header: “Annotations” · **Filter**: a popover with the look of a menu, one row per group with a tick at its left
  while the group is shown. Unlike a menu, it stays open while rows are ticked or unticked (Esc or a click outside
  close it). All five are ticked by default.
- The list has the five sections of the groups, each with a count (“Text Elements (2)”), sorted by page and position.
  Every annotation type the PDF has falls into one of them.
- **Each row:** a small icon of the type on the left; “Page N” in bold, followed by a lock for a locked annotation
  (see Replies, Locks), and the author on the right in gray (or “(External)” without one); under it, up to about four lines of its text, with a vertical bar in the annotation’s
  color. White or colorless annotations from other programs use orange `#c64600` for the bar, so it can be seen;
  images, which have no color, have no bar.
  Text markups without text of their own show the marked text in quotation marks; stamps, which stamp they are (their
  name, `/Name`: translated for those of the standard and Penfold’s, as it is for others; “Draft” without one, as the
  standard says); shapes without text, “No text”. A file attachment (“File Attachment”, the paperclip) shows the
  name of its file and, if it has one (other programs’), its own text in the lines below; without text, nothing more.
  So does multimedia (1.7), in Other Types: a video (“Video”, Adwaita’s video camera, `camera-video-symbolic`), a
  sound (“Sound”, Adwaita’s musical note, `audio-x-generic-symbolic`), a 3D object (“3D Object”, a box from GNOME’s
  icon collection, `3d-box`) and a Flash animation (“Flash Animation”, `applications-multimedia-symbolic`). One whose
  file is only named shows that name, and one at a web address the whole address. A sound or a 3D object without a
  file name (a sound annotation, a 3D annotation) shows the name of its type (“Sound”, “3D Object”), in the language of
  the interface, not the title its program gave it (`/Subj`, in that program’s language).
- The annotations of the page being read are marked, and the list scrolls to the first one.
- Click goes to the annotation. Right click opens the same menu as on the page (see “Editing annotations”); it acts
  on one annotation, so there is no counter. Delete removes the selected ones, with “Undo”.

**Attachments**

- Header: “Attachments” · **Add** (several files at once, as one change; each selected afterwards). A file that cannot
  be read is named in a toast; a name another attachment has becomes “photo (2).png”.
- The files attached to the document as a whole (`/EmbeddedFiles`), in the order of their names, ignoring case and
  accents. **Each row:** the icon of the file’s type in a gray circle, its name (cut in the middle when it does not fit,
  with a tooltip) and, on the right, a **download** button. No size, date or description. Without attachments, “No
  attachments”.
- After them, **the files attached to pages** (file attachments, see “Annotation types”), in the order of their pages
  and places, with “Page N” in gray under their name. A click on one goes to it, as in Annotations; its right-click
  menu is that of its annotation (see “Editing annotations”).
- **Double click or Enter opens** a copy of the file with the system’s default application for its type, without
  asking (as Files does with a downloaded file); in the Flatpak, through the portal. The copies go to a private
  temporary folder, removed when Penfold stops; in the Flatpak, to its cache folder, as its temporary folder is out of
  the portal’s reach (those left by a Penfold that did not stop properly go when a file is opened again). **Programs and scripts are never opened, only downloaded**: either
  their extension (`.exe`, `.msi`, `.bat`, `.sh`, `.desktop`, `.AppImage`, `.jar`, `.py`…) or how the file begins
  (ELF, `MZ`, `#!`) is enough, so a program named as text is known by its content, and a name made to look like
  another (`readme.txt      .exe`, dots or spaces at the end, a mark that shows it backwards) by its real extension.
  Trying to open one says “Programs and scripts can only be downloaded”.

**Signatures** (only for a signed PDF; see “Signed PDFs”)

- Header: “Signatures”, with no buttons. Its icon is the certificate of the icon-development-kit.
- One row per signature, in the order they were made: a certificate in a gray circle, who says they signed (or
  “Signature without a name”), who issued their certificate in gray under it, and an arrow. Nothing is checked, so
  nothing is colored as good or bad. No selection and no right-click menu.
- **A click or Enter opens what the signature says** in a window of its own (see “Signed PDFs”).
- Opening a PDF without signatures takes the button away, and the panel shows Pages if it showed Signatures.
- Right-click menu: Open · Download… · Rename… (F2) · Delete. Download… asks where to save it, proposing its name.
  Open is grayed out for a program, without saying why. Rename refuses a name another attachment of the document has:
  Save is grayed out with “An attachment with this name already exists” in red under the name (the name of a file
  attached to a page may be any). Like Annotations, it acts on one attachment, so there is no counter; Delete removes
  the selected ones, those of the document and of pages, as one change with “Undo”; locked ones stay, and the toast
  says how many (“Attachment deleted; 1 locked one was not”).
- **A file the PDF only names** (outside it) has Open and Download grayed out, and its download button too; trying to
  open it says “The file is not inside the PDF”. **A PDF that encrypts only its attachments** (`/EFF`) needs its
  password to be opened, but the libraries cannot decrypt files encrypted that way: Open and Download are grayed out
  (“Protected with a password” when trying to open one). A portfolio (`/Collection`) is one more PDF: its files are listed here.

**Find**

- A search box at the top; under it, “N results” and the list: “Page N” and the sentence with the match highlighted.
  The list fills up as the search goes on, without blocking anything, also in large PDFs.
- It ignores case, accents and irregular line breaks. It does not search the text of annotations.
- A click on a result goes to it (in the top third). Enter / Shift+Enter and Ctrl+G / Shift+Ctrl+G go to the next and
  previous result. Esc goes back to the previous view and, if the panel was hidden and Find (Ctrl+F) showed it, hides
  it again; if another view is chosen meanwhile, or the panel is hidden and shown by hand, it stays.

### Dialogs and notices

| Situation | Component |
|---|---|
| Short questions (unsaved changes, overwriting) | `AdwAlertDialog`; the destructive answer in red |
| Asking for a text (a new bookmark’s title, renaming a bookmark) | `AdwAlertDialog` with a text box |
| Short messages and “Undo” | `AdwToast` at the bottom of the window, also those of a dialog open over it |
| What a whole document is (signed, PDF/A) | `AdwBanner` under the document header |
| Open, Save As, choosing a folder, choosing a PDF to add | The system’s file chooser (`GtkFileDialog`) |
| Merge Files, Extract Pages, Add Pages, Print, Reduce Size, Recognize Text, Sign Digitally | `AdwDialog` with Cancel at the top left and the main button at the top right |
| Preferences, Properties | `AdwPreferencesDialog`, one page (Properties: and a subpage for the fonts), 460 pixels wide |
| What a signature says | `AdwPreferencesDialog`, one page, 520 pixels wide (issuers have long names), closed with its X |
| Protection and Initial View | `AdwDialog` with an `AdwNavigationSplitView`: the blocks on the left under Cancel, the one chosen on the right under its title and Apply |
| Keyboard Shortcuts | The standard shortcuts window |
| About | `AdwAboutDialog` |

Enter confirms and Esc cancels.

The heading of an alert about a file is short, so that it fits in a line, and does not name it. The body names it where
it could be in doubt (merging, adding pages, extracting), and says why, if it is known.

### Icons

Adwaita’s symbolic icons; where there is no suitable one, an icon from the GNOME design team’s icon-development-kit,
included in the app; where neither has one, an icon drawn for Penfold (selecting an area, the squiggly
underline, polygon, cloud, polyline, freehand, text box, callout and stamp types, Collapse All and Expand All). Images
have Adwaita’s `image-x-generic`. See `THIRD-PARTY-NOTICES.md`. Each annotation type has the same icon in the annotation
bar and in the panel. Right-click menus have text, no icons.

### Light and dark style

The app follows the style of the system, light or dark, like every libadwaita app; there is no choice of its own (the
three circles of the main menu were taken out in 1.2). Night mode puts it in dark style while it is on.

**Night mode** (1.2), for reading in the dark, as in other readers: the interface turns dark and so do the
pages. Main menu → Night Mode, or Ctrl+I, turns it on and off; it is kept when Penfold is closed and applies at once to
every window. Off, the interface follows the system again and the pages are white: the dark style of the system never
changes them (with a dark interface they stay white, as on paper), and night mode never turns on by itself. While it is
on, PDF pages look as chosen in Preferences → Night Mode → Pages: **Black** or **Dark Gray** (the default); to see
them as they are, night mode is turned off. A third look, **Sepia**, is in the code and the settings but not offered
(1.3): it does not look well with the dark interface of night mode. Black turns the lightness round and keeps each color’s hue (white
paper turns black, black text white, an orange stays orange); Dark Gray does the same between a dark gray paper and a
light gray text; Sepia gives beige paper and brown text. The images of the pages (pictures, not drawings: a chart drawn
with lines stays with the page) look as chosen in Images: **Same as Pages** (the default, so that everything is dark, as
in other readers), **Unchanged** or **Dimmed** (as they are, at 62 % of their brightness; an image with a white
background then stays a light rectangle). A picture that covers 90 % of its page or more is taken as the page, so that a
scanned page darkens like any other. Penfold finds the pictures in the content of the page itself, following the forms
it draws (Poppler’s list of images has them in the wrong place on turned or cropped pages). Each look is a color filter
that GTK applies on the screen as it paints (a color matrix), to the page and to the annotations painted over it, so
that they look as they do on the page; image annotations (Image, and the images of other programs) take the look of the
images. The thumbnails look as the pages. Form fields and the text box being written take the look of the page too, so
that they look as what is on it (the text of the box is black, as it will be once written, whatever the style or night
mode). The text selection, the matches of Find, the handles and the frames keep their colors. A change applies at once
to every window. Only on the screen: saving, printing, extracting and the picture of an area never change.

## Behavior

### Opening

- A PDF opens from Open… (Ctrl+O), the welcome page, the file manager (“Open With”), the command line, or by dropping it
  on a window. Several at once open Merge with them in the list; so does an image dropped, even alone. With a dialog
  open, a window takes nothing dropped on it: only Merge Files does, for its list.
- **One instance, several windows.** A PDF from the desktop opens in an empty window if there is one, otherwise in a
  new window; whichever it is, it comes to the front. “New Window” opens an empty one. On Windows it is the same: a
  Penfold started with a PDF hands it over to the one running, with the permission to come to the front, which Windows
  gives only to the program in use and to those it starts.
- **A file that cannot be opened** is told of in an alert that says why, as far as Penfold knows: “This file is not a
  PDF” (it does not start as one, whatever its name), “This file is empty”, “This PDF is damaged” (also one Poppler
  cannot draw), or “Could not read the file”, with “It no longer exists or has been moved.” or “You do not have
  permission to read it.”. The same goes for the PDF whose pages are to be added.
- **Something dropped that is no file on the computer** (on Windows, what is dragged from a phone or from inside a
  compressed file, of which Windows gives no path): “Could not read what you dropped”, “If it is on a phone or inside a
  compressed file, copy it to a folder on the computer first.”, on the window and on Merge Files alike.
- **Open Them in New Windows** (1.3, in the Documents group of Preferences, off by default). Off, a PDF chosen in a window with a
  document (Recent, Open…, or dropped on it) replaces that document, asking first about unsaved changes. On, it opens in
  a new window and the document stays in its own, with nothing asked. From the welcome page it always opens in that same
  window. The new window is made only once the PDF is open: a password is asked, or why it cannot be opened is said, in
  the window it was chosen in, and no empty window is left behind. A PDF dropped waits (a second at most) for its window
  to have the focus, so that the new one comes to the front; if that window is closed meanwhile, the new one opens it as
  “Open With” does (asking for a password, or saying why it cannot be opened, there). It does not change “Open With”,
  Merge Files… or New Window.
- **A PDF is never open twice** (1.3). Opening one already open in a window, from Recent, Open…, by dropping it or with
  “Open With”, brings that window to the front instead, with no notice (two copies could each be saved over the
  other’s changes). In its own window nothing happens, not even the question about unsaved changes. The same file
  reached through a link counts as the same PDF (but in a network folder of Windows that does not number its files,
  where only the same path does). GNOME (Wayland) brings a window forward only when asked from the window
  with the focus right after something the user did: Recent asks before its drop-down closes, and Open… once its window
  has the focus back from the file chooser. When the window still does not come forward (a PDF dropped from the file
  manager, which keeps the focus), a toast in the window it was asked from says “This document is already open in
  another window”, with a **Show** button that brings it.
- **Private copy.** While a document is open, Penfold reads it from a private copy of the PDF as it was opened, in a
  temporary folder. Saving always starts from that copy, so after saving one can still undo, and another program
  changing the file meanwhile does not break the document. A PDF prepared for fast web viewing (linearized) whose
  linearization data is broken is not copied as it is but written again without it (keeping its encryption): the
  library that draws the pages trusts that data and would miss a page and shift the others. The file itself is not
  changed.
- A PDF that needs a password to open asks for it (see “Passwords and user access permissions”).
- **PDFs written wrong** in ways some programs write them open all the same (1.8.1), and saving them loses nothing
  of what they had: what is not an annotation in a page’s list of them (`/Annots`: a null, a number, a reference to
  nothing) is skipped, and kept where it was; a text marked as UTF-8 that is not all UTF-8 is read as far as it can
  be, the rest as “�”; a date a day or more off UTC counts as not given, as one with a 13th month; a number written
  wrong in a text box’s default appearance (`/DA`) is left out (its letters take their default size); a tree of named
  destinations written wrong counts as empty (what names a destination in it leads nowhere), and is saved as it was;
  XMP metadata that is not a stream, or cannot be decompressed, is XMP metadata that cannot be read (see “Saving”); a
  stamp whose drawing is smaller or bigger than a page may be (3 to 14,400 points a side) looks the same.
- **Last document.** With “Start With Last Document” on, Penfold started without files opens the last document shown
  (the first of the history), at its position if it is remembered. If there is none, or it no longer exists or cannot be opened, the welcome page
  is shown, without a notice.
- **Annotation bar at start.** With “Show Annotation Bar at Start” on, each document opens with the bar shown and
  Select Text chosen, unless the PDF does not allow annotating.
- **Initial view.** With “Respect Initial View” on, each PDF opened shows what it asks, as far as Penfold can (see
  “Following the initial view”).

### Rendering

- **Poppler draws the pages:** their content, links and the annotations Penfold does not manage. So everything in the
  PDF looks as the standard defines.
- **Penfold paints the annotations it manages** (those made or changed in Penfold) with cairo, over the page, exactly
  as they will be saved. An annotation of the PDF that is changed is hidden in Poppler’s copy, so it is not drawn
  twice (one deleted, too, until the PDF is saved). Penfold finds it there by its unique name (`/NM`), else by its
  rectangle (`/Rect`), else by its place among those of its type: Poppler does not know every type (rich media, say)
  and warns when it is asked the type of one of those, so the type is asked only to tell apart two that are alike. An annotation from another program that is only moved keeps the drawing its program made: Penfold records it
  once and paints it moved.
- The form fields that can be filled in are not drawn by Poppler, hidden one by one in the same way: GTK widgets over
  each field show and edit them (see “Forms”). The other parts of a form are, as the PDF has them: the drawing of a
  signature, a place left to sign and the push buttons, which do nothing.
- Pages are drawn **in worker threads**, only the visible ones and those nearby, and kept in a texture cache with a
  memory limit, so the interface never blocks, not even with a PDF of hundreds of pages. Each thread has its own
  Poppler document, and Poppler draws one page at a time (a lock), because drawing in parallel corrupted its memory.
  Thumbnails and search work the same way, in the background.

### Annotation types and how they are saved

Penfold makes seventeen types. Each is saved with its own `/AP` (a Form XObject in `/AP /N`),
the entries the standard asks for (`/NM`, dates, `/F` with the print flag, color, border style…) and the author of
Preferences as `/T` (`Penfold` if it is empty). Text in `/Contents` is UTF-16.

| Type | Subtype | Made by | Default look |
|---|---|---|---|
| Highlight | `/Highlight` | Selecting text | The color with `Multiply` blending, opacity 0.75 |
| Underline | `/Underline` | Selecting text | A 1 pt line under the text |
| Squiggly underline | `/Squiggly` | Selecting text | A 1 pt zigzag under the text, with round corners, as tall as a sixth of the line (at least 1.5 pt); each stroke goes up or down as much as along |
| Strikethrough | `/StrikeOut` | Selecting text | A 1 pt line through the middle of the text |
| Rectangle | `/Square` (cloudy: `/BE << /S /C /I 1 >>` and `/RD`) | Dragging | A 1 pt line, hollow |
| Circle | `/Circle` (cloudy: `/BE << /S /C /I 1 >>` and `/RD`) | Dragging (four Bézier curves) | A 1 pt line, hollow |
| Polygon | `/Polygon` | Clicking at each of its vertices | A 1 pt line from vertex to vertex (`/Vertices`) and back to the first, with round corners, as a polyline’s; hollow |
| Cloud | `/Polygon`, `/BE << /S /C /I 1 >>`, `/IT /PolygonCloud` | Clicking at each of its vertices | A 1 pt row of small bumps round its vertices (see “Clouds”), solid; hollow |
| Arrow | `/Line` | Dragging from its start to its end | A 1 pt line with an open arrowhead at the end (`/LE`) |
| Polyline | `/PolyLine` | Clicking at each of its vertices | A 1 pt line from vertex to vertex (`/Vertices`), with round corners; no arrowheads (`/LE`), which can be chosen as an arrow’s |
| Freehand | `/Ink` | Dragging; each stroke is one annotation | A 2 pt line through the points of the stroke (`/InkList`), drawn as a smooth curve (Catmull-Rom, as Bézier curves), with round ends and corners |
| Comment | `/Text` | Clicking, then writing its text | GNOME’s comment bubble, filled with the color, with three lines of text inside (the last one shorter) |
| Text box | `/FreeText` (cloudy border: `/BE << /S /C /I 1 >>` and `/RD`) | Dragging to set its width, then writing on the page | A faint background (14 %) and a 1 pt border in the color; black Liberation Sans 11 pt |
| Callout | `/FreeText`, `/IT /FreeTextCallout` | Three clicks (its tip, its knee, where its line joins its box), then writing on the page | A text box, and a 1 pt line in the color from its box to what it points at, with a knee and an open arrowhead |
| Image | `/Stamp`, `/IT /StampImage` | Choosing its file, then clicking | The image, as big as it is printed (see “Images from files”); if bigger than the page, shrunk to fit an inch inside its edges |
| Stamp | `/Stamp`, `/IT /Stamp`, `/Name` | Choosing it in the menu, then clicking | A word in a double rounded border, in its color (see “Penfold’s stamps”) |
| File attachment | `/FileAttachment`, `/FS`, `/Name /Paperclip` | Choosing its file, then clicking | A 20 pt square with round corners, filled with the color, with a black edge and GNOME’s paperclip inside, upright as a comment |

- **Clouds** (1.2). A cloud is a polygon whose line is a row of bumps (a cloudy line, one of its line styles: it can be
  changed in Format…, and back): `/Polygon` with `/BE << /S /C /I 1 >>` and `/IT /PolygonCloud`, its vertices in `/Vertices` and its `/Rect` holding its bumps. The standard does not say how the bumps
  are drawn; Penfold draws them as another program does: circles of the same size with their centres on the outline, one
  on each vertex and, between, a whole number on each side, evenly spaced about 6.9 pt apart with a 1 pt line (more
  apart as the line grows: twice with 4 pt); their radius is the spacing divided by 1.6, so that neighbours overlap;
  each bump is the part of its circle outside its two neighbours, on the outside of the polygon (whichever way it goes
  round), and they meet in a point. At an inward corner, bumps that would go backwards or be almost hidden (turning less
  than 45°) are left out and their neighbours meet. The line is always solid, with round corners; inside, nothing or the
  soft tint (`/IC`). A **cloudy rectangle** has the same bumps round its four corners: `/Square` with `/BE << /S /C /I 1
  >>` and no intent, its `/Rect` holding its bumps and its inner margins (`/RD`, as wide as a cloud's margin) giving the
  rectangle they go round, where its handles are. A **cloudy circle** (`/Circle`, written alike) has them round the
  ellipse its rectangle holds, their centres evenly spaced along it by length, as near the spacing as a whole number
  of them allows (at least three). A **text box or callout with a cloudy border** (Format… → Border: Cloudy) has the
  bumps of a 1 pt line round its box, as a cloudy rectangle's, outside it, filled with its background; the box keeps
  its size, so its text stays in place. It is written alike (`/BE << /S /C /I 1 >>` and `/RD` as wide as a cloud's
  margin): its drawing has the bumps, and the box over them, without its own background. A callout's line goes on to
  the box, under the bumps.
- **Images.** The standard has no image type: an image is a stamp (`/Stamp`) whose drawing is an image. A stamp counts
  as one when it says so (`/IT /StampImage`, PDF 2.0) or when its drawing does nothing but paint one image (clipping,
  moving, scaling and opacity aside). Penfold keeps its drawing as it is and stretches it to its rectangle, as viewers
  do; written again, it is that drawing, unturned as it was, with `/IT /StampImage` and no color (the version the PDF
  declares is not changed). When it is faint, the drawing is a transparency group (`/Group /S /Transparency`), so that
  every viewer makes it faint once, not once for each drawing nested inside (another viewer did so).
- **Stamps.** Every other stamp is a stamp: a word such as “Approved”, named by `/Name`. Those of other programs keep
  their drawing as images do, stretched to their rectangle, and are written again with it, their `/Name`, `/IT /Stamp`
  and their color (if they had one). A stamp without a drawing is drawn by each viewer its own way: Penfold only moves
  it, keeping the drawing Poppler gives it, or gives it one of its own with Change Stamp.
- **Penfold’s stamps** are eight, in three groups by their color, from GNOME’s palette: green `#26a269` (Approved,
  Final, Received, Paid), blue `#1c71d8` (Draft, For Comment) and red `#c01c28` (Not Approved, Confidential). Their
  `/Name` is the standard’s (`/Approved`, `/Final`, `/Draft`, `/ForComment`, `/NotApproved`, `/Confidential`) or, for
  the two the standard lacks, `/Received` and `/Paid`. They are upright as the page is seen, like a rubber stamp: a
  double border with round corners (1.6 pt outside, 0.5 pt inside, 1.4 pt apart), a faint background of the color (14 %,
  what is under it shows through), and the word in capitals, in the interface’s language, in Liberation Sans Bold 14 pt
  spaced out by 1.4 pt, in the color. All are 28 pt (1 cm) tall; each is as wide as its word, with 11 pt at each side
  (“APPROVED”, about 4 cm). They are written with that drawing (the letters used inside), `/Name`, `/IT /Stamp` and
  their color, so every viewer shows them alike.
- **Images from files:** JPEG, PNG, WebP, GIF, BMP and TIFF, read with Pillow; of a file with several pictures, the
  first (not a smaller copy of another, in a TIFF). Also the photos that some phones save with another inside (MPO). A
  JPEG goes in with its pixels as they are (`/DCTDecode`), without loss and without growing, but without the data of the
  photo: where and when it was taken, and with what (EXIF, XMP, IPTC…), and any other picture or video in its file. The
  others go in without loss (`/FlateDecode` with PNG predictors), their transparency as a soft mask (`/SMask`); but one
  that had lost quality already, and would grow many times (a WebP with loss and without transparency, a TIFF compressed
  as JPEG), goes in as a JPEG of quality 95. A photo is seen as its EXIF orientation says, and the image is upright as
  the page is seen, however its PDF and Penfold turn it. Its size is the one it is printed at (its resolution) or, if it
  says none, as on a screen at 96 dots per inch.
- **Text markups** turn the selection into one quadrilateral per line (`/QuadPoints`).
- **Highlighters of other programs** stay highlighters: a rectangle made with a highlighter pen (`/Square`, `/IT
  /Highlight`, its color in `/IC`, no line) and a freehand drawing made with one (`/Ink`, `/IT /InkHighlight`). Penfold
  does not make them, but lists them as highlights (in the Shapes group, by their subtype) and draws them as their
  programs do: the color multiplied over the page (`Multiply` blending), so that the text under them stays as dark as
  it was. The rectangle is filled with its color, without a line; the freehand drawing’s strokes are one line, so
  that where they cross the color is not multiplied twice. They are written again with their `/IT`, `/BM /Multiply` in
  their drawing and their opacity (`/CA`); the rectangle with its color in `/IC` too and a border of no width. On the
  screen, as highlights, they tint the page drawn again under them. Moved, they are drawn again (the drawing of their
  program, painted apart from the page, could not multiply it).
- **Shapes** are drawn while dragging, so their shape is seen before releasing. A click, or a drag smaller than 3 pt,
  makes nothing.
- **Freehand:** the stroke follows the drag and is seen as it is drawn. On release it is smoothed a little, without
  changing its shape: points closer than 0.75 pt are left out, the others are averaged twice with their neighbors
  (the ends stay), and those not needed to keep it within 0.2 pt are left out (Ramer–Douglas–Peucker). Each stroke is
  one annotation, so Undo takes away the last one. Freehand drawings of other programs may have several strokes.
- **Polyline:** drawn click by click: each click puts a vertex, and a stretch of line goes from the last one to the
  pointer, so the polyline is seen as it will look. A double click (which puts the last vertex once) or Enter finishes
  it; Esc cancels it; Backspace takes away the last vertex. Every vertex stays inside the page of the first: clicks
  off it put theirs at its edge. With fewer than two vertices, or smaller than 3 pt, nothing is made. Choosing another
  tool cancels it; saving, printing and the other actions that finish what is being edited finish it, as Enter does.
- **Polygon:** drawn as a polyline, but seen closed as it is drawn: the stretch to the pointer goes back to the first
  vertex. A click on the first vertex (within 9 px) also finishes it, without putting a vertex. With fewer than three
  vertices, nothing is made. New polygons are hollow.
- **Cloud:** drawn as a polygon, seen closed and with its bumps as it is drawn. New clouds are hollow, with a 1 pt line.
- **Comment:** a popover pointing at the place, with a multi-line box and Cancel · Apply (Enter: new line; Ctrl+Enter:
  Apply; Esc: Cancel; empty: nothing is made). On hover, the comment and its replies (see Replies). Each comment is written with its pop-up window (`/Popup`, 180 × 120 pt,
  10 pt beside it on its right, or on its left if there is no room, within the page; flags 28), where other viewers
  show its text and replies: closed for a comment, open for a reply, so that they show it unfolded. Comments and
  replies are written with the title other programs show over them (`/Subj`): “Comment”, in the language of the
  interface.
- **File attachment** (1.6): a file attached to a page, shown as an icon, as big as a comment and upright as one (the
  NoRotate flag): Penfold’s is a square of its color with GNOME’s paperclip (“attachment”, by Jakub Steiner, CC0), and
  `/Name /Paperclip`, the closest of the standard’s four icons, for viewers that draw their own. Its file is written
  inside it as the standard asks (`/FS` with `/F`, `/UF` and `/EF`; the file as an attachment added is, see “Saving”);
  one of another program keeps its file specification (with its description), its text (`/Contents`, only read) and
  the drawing its program made when it is only moved, locked or renamed (a new name changes `/F` and `/UF`); a color
  gives it Penfold’s, a 20 pt square round the centre of its own (so does it to a comment of another size). Deleted, its file goes with it. It is only moved, as a comment, without handles. A double click on
  its icon opens its file, as in the side panel. When the pointer rests on its icon (1.7), GNOME’s tooltip shows the
  name of its file, whole (on two lines if it is long), and nothing else. It goes with its page when pages are
  extracted, merged or added.
- **Multimedia** (1.7): videos, sounds, 3D objects and Flash animations, as PDF 2.0 makes them. Penfold does not
  make, draw or play them: the page shows the picture the PDF has for each (its appearance), unchanged. They are:
  - a **rich media annotation** (`/RichMedia`), of the type of its first configuration with a file
    (`/RichMediaContent /Configurations`: `/Subtype` `/Video`, `/Sound`, `/3D` or `/Flash`, or, without one, that of
    its first instance): its file is that of its first instance with one (`/Asset`);
  - a **screen annotation** (`/Screen`) with a rendition: an action of it (`/A`, else its additional actions, `/AA`)
    plays a media rendition (`/S /Rendition`; the rendition `/S /MR`, or the first a selector rendition, `/S /SR`,
    chooses), whose media clip (`/C`, `/S /MCD`) has its file (`/D`). It is a video or a sound by the type the clip
    gives its file (`/CT`), else by the file’s name; of another type, it is another annotation;
  - a **sound annotation** (`/Sound`), which PDF 2.0 deprecates but word processors still make: its samples, in the PDF
    (`/Sound`), are made into a WAV file, their bytes turned round as WAV has them (mu-law and A-law kept as they
    are); a sound WAV cannot have (compressed, `/CO`, or of samples that are not whole bytes) is listed, but its file
    is neither opened nor downloaded;
  - a **3D annotation** (`/3D`): its 3D stream (`/3DD`, or that of the 3D reference there), as it is, a `.u3d` or
    `.prc` file by its format (`/Subtype`).

  A sound or a 3D object without a file name is opened and downloaded as the name of its type with its extension
  (“Sound.wav”, “3D Object.u3d”). The file of any of them is opened and downloaded as a file attachment’s (see
  “Editing annotations”), from its menu or with a double click anywhere on it; one whose file is not inside the PDF
  (only named, or a web address) is neither opened nor downloaded. A 3D object in PRC (`.prc`) is only downloaded:
  Open is grayed out and a double click downloads it, as systems take `.prc` files for e-books. They are locked and deleted as any annotation, and
  go with their page when pages are extracted, merged or added. The movies of older PDFs (`/Movie`, deprecated in PDF
  2.0) are other annotations. They are not files of the Attachments view.
- **Text box:** written **directly in the box, on the page**, which grows downwards as the text needs; Ctrl+Enter or a
  click outside accept (that click does nothing else: it selects no text and follows no link), Esc cancels; empty,
  nothing is made. The text is laid out with Pango and saved as a drawing with
  the glyphs embedded (Liberation Sans, under the SIL Open Font License, allows it); characters it lacks are drawn, and
  embedded, with other fonts of the system. `/Contents` keeps the plain text. Those of other programs in Arial or
  Helvetica are drawn in Liberation Sans, and those in Courier New or Courier (a typewriter’s) in Liberation Mono
  (also under the SIL Open Font License), their twins with the same measures, and keep their font when changed: the
  font is the one their default style (`/DS`) names, else the one of `/DA`; Penfold writes `/Helv` or `/Cour` in
  `/DA` and the Liberation font in `/DS`. Any other font, or letters not black, becomes black Liberation Sans when
  changed. A typewriter’s
  (`/IT /FreeTextTypewriter`), whose box is just round its text, grows by 7.5 pt on every side when Penfold first draws
  it (its inner space and border, and a hair more), so its text keeps its place and its lines. Its background is faint (a 14 % tint of
  the color), white or none (Format), saved in `/IC`; none is an `/IC` without a color (`[]`, transparent), since
  viewers paint the color (`/C`) as the background of a text box without `/IC`. Text boxes of other programs may have their color in their
  default appearance (`/DA`, as the border’s) and their background in `/C`, as callouts; a color of letters in `/DA` is
  taken as the border’s only if their default style (`/DS`) does not give the letters a color. A white background is
  read as White.
- **Callout:** a text box with a callout line (`/CL`), from its tip, which has an open arrowhead as an arrow’s
  (`/LE /OpenArrow`), to its knee, and from there to the middle of the side of the box that faces the knee (left or
  right when the knee is to that side; top or bottom when it is just above or below). The line is 1 pt wide, in the
  color, under the box, with round corners, with or without a border (or a cloudy one). `/Rect` holds the box and the
  line (and the bumps), and the inner margins (`/RD`) give the box inside it. When the box changes (its text, its letter size), the tip and the knee
  stay, and only the point where the line joins the box moves. Callouts of other programs may have their color in
  their default appearance (`/DA`, as the line’s and border’s) and their background in `/C`; one with two points in
  `/CL` gets its knee in the middle of its line, so it looks the same. One with another arrowhead (or none), another
  font or another background (neither white nor Penfold’s faint one) takes Penfold’s when changed.
  It is put with **three clicks**: the first where the arrowhead points (a line, with its arrowhead, then follows the
  pointer), the second where the knee goes (from there another line and the empty box follow the pointer), and the
  third where the line joins the box, which goes beyond it, away from the knee (beside it; above or below it when the
  knee is more below or above than aside, and within half the box’s width aside), 130 pt wide (a text box’s is 200),
  moved into the page if it needs. Esc cancels it, Backspace takes away the last click, and choosing another tool
  cancels it; clicks off the page of the first put theirs at its edge; the second press of a double click puts
  nothing, and Enter does not finish it. With the third click its text is written in the box as a text box’s
  (Ctrl+Enter or a click outside accept, Esc cancels; empty, nothing is made); the box grows downwards as the text
  needs, and the line follows it, from the side that faces the knee. The tool stays chosen.
- **Annotation groups.** Annotations are grouped the same way everywhere (the bar, the panel’s filter and sections,
  printing):
  - **Text Highlights:** highlights, underlines (also squiggly), strikethroughs;
  - **Shapes:** rectangles, circles, arrows and lines, polygons (also clouds), polylines, freehand drawings;
  - **Text Elements:** comments, text boxes (also callouts), insert-text marks;
  - **Images and Stamps:** images (stamps whose drawing is an image) and the other stamps;
  - **Other Types:** everything else that is listed (attachments, videos, sounds, 3D objects, redactions, watermarks…). Links,
    form fields and pop-ups are not listed, nor the marks and review states of an annotation (another annotation that
    answers it with `/State`): they are not replies.
- **Replies** (1.4). The interface speaks of **comments** and their **replies** alone (a reply to a
  reply is a reply too): “Open Comment…”, the Comment dialog, “3 replies”. An annotation that answers another of its
  page (`/IRT`, without `/RT /Group`) is a reply to it. Penfold reads them, and the flags of every annotation (`/F`,
  such as its lock). On the pages, a comment shows its own icon alone: the replies that hang from it are neither drawn
  nor clicked. In the side panel it is one row, that of the comment, with how many replies it has under its text,
  dimmed (“3 replies”), and counts as one in its group. A reply to an annotation of another type (a highlight answered
  in another program) shows as a comment of its own. A reply to something not listed, to another page, or in a ring of
  replies shows as a comment of its own, with the replies that hang from it. Saving keeps them whole: an annotation
  written again keeps what it answers, its title (`/Subj`) and its ReadOnly, Locked and LockedContents flags, and the
  replies, marks and states that answered it answer what took its place. A comment goes with its replies: deleting a
  comment or a reply deletes the replies that hang from it (and, on saving, the marks and states of all of them), as
  one edit with its toast; moving a comment, or giving it another color, moves its replies as far or gives them that
  color, as one edit.
  **Locks** (1.4) of every annotation are respected, and what they keep from being done is grayed out.
  A locked annotation (the Locked flag) is not given another color, moved, formatted, turned, given another stamp or
  deleted, nor its text changed (as in other programs, more than the standard asks); one whose text alone is locked
  (LockedContents) only keeps its text. A comment or a reply is not deleted while it or any reply that hangs from it
  is locked, and a comment is not moved or given another color while it or any of its replies is locked (they change
  with it). Anyone may still reply, also to what is locked: a reply does not change it.
  **Lock** in the menu of any annotation, and in that of each card of the Comment dialog, puts both flags
  (Locked and LockedContents); on an annotation with a lock it is **Unlock**, which takes both away (ReadOnly is left
  as it is). Anyone may, as the standard has it. Each is one edit, without a toast, undone with Undo. One of another
  program keeps the drawing its program made: saving only changes its flags in its place.
  A **closed lock** (`changes-prevent-symbolic`, as that of a PDF whose permissions deny something) says why: in
  the cards of the popover and of the Comment dialog, after the author of each comment or reply with a lock, and in
  the Annotations view, after “Page N” of an annotation with a lock, or of a comment with a lock in it or in any of
  its replies. A lock of the text alone shows it too. Nothing shows it on the pages, so as not to fill them with locks.
  When the pointer rests on the icon of a comment (half a second, as a tooltip), the comment and all its replies open
  in a popover pointing at it, only to read: a card for each, with its author (bold), its date and time on the right
  (dimmed: when it was written, else when it was changed; in the reader's time, the date format of their region with
  the whole year, and hours and minutes; as the PDF writes it if it cannot be in the reader's time, see
  “Properties”), and its text (at most ten lines and about 500 characters; longer, with “…” at the end). Replies go
  under what they answer, oldest first, indented with a line. A comment without replies shows one card, and a
  comment that answers another type of annotation shows its own alone. What does not fit in the view
  leaves a last dimmed line, “and 3 more replies; double-click to open the comment”. It has the look of a menu
  (light, or dark gray with a dark interface), and closes when the pointer leaves the icon, and on a click, a scroll,
  a key or a change of the annotations. Nothing opens while a button is held (a drag), or for a comment without any
  text in it or its replies.
  **Open Comment…** in a comment’s menu (on the page or on its row in the Annotations view), or a double click on its
  icon, opens the **Comment** dialog (also in a PDF that does not allow annotating: it is to read): the cards of the
  popover, with each text whole, 380 pixels wide, as tall as they need up to what the window allows, then scrolling;
  it grows while a card is written in it and goes back afterwards.
  It follows the changes of the annotations while it is open (an undo, a redo), keeping where it was scrolled, and
  closes if the comment is no longer there. Ctrl+Z and Ctrl+Shift+Z undo and redo while it is open (while writing in a
  box, what was written there). Each card has **Reply** and a menu (⋮, “More Options”) at its right; when the PDF does
  not allow annotating, they are grayed out. Reply opens a card where the reply will go, the last of the replies to
  that card, with the name of the preferences (or “Penfold”), a box of several lines with the cursor in it, Cancel and
  Reply (grayed out while the text is blank). Enter starts a new line, Ctrl+Enter replies, Esc cancels; replying to
  another card moves the card there with what was written, and a change of the document keeps it. The reply is a
  comment answering that one (`/IRT`), with the color of the comment, its icon a step (5 pt) right and down from the
  one furthest down and right among the comment and its replies, inside the page, so that viewers that show each reply
  as an icon show every one; one edit, undone with Undo. The menu has **Edit Text**, **Lock** (or **Unlock**: see
  Locks) and, in a section of its own, **Delete**. Edit Text is grayed out but in the reader’s own comments and
  replies (the same author as the name of the preferences, without the spaces round it, or “Penfold” without one) and
  those without an author: the one rule of who changes a text, so that no one is made to say what they did not say
  (it does not truly protect: it keeps from doing it without meaning to); also for a locked one (see Locks). It writes
  over the card, with its author and its text: Cancel and Apply (Ctrl+Enter applies, Esc cancels); one card is written
  at a time. Delete deletes the comment or the reply and the replies that hang from it (the comment: all of it, and
  the dialog closes), with a toast that says which (“Reply deleted”, “Comment deleted, with 2 replies”), at the bottom of
  the window, as any other, over the dialog, and still there if it closes; it is grayed out while a lock holds it (see
  Locks).

### Editing annotations

A **right click on an annotation** (on the page or on its row in the Annotations view; a long press on touch screens)
opens a menu, also while an annotation tool is active (it stays active). The annotation is outlined while the menu is
open; when several are under the pointer, a line wins over the empty inside of a shape, and otherwise the topmost wins.
A right click elsewhere does nothing. When the PDF does not allow annotating, everything in the menu is grayed out; for a
locked annotation, everything but Open Comment… (see Replies, Locks), and for one whose text alone is locked,
Edit Text….

```
( ● ) ( ● ) ( ● ) ( ● ) ( ● ) ( ● )     the six colors; one click changes and closes
Open                                    file attachments and multimedia
Download…                               file attachments and multimedia
Rename…                                 file attachments
Open Comment…                           comments
Edit Text…                              text boxes and callouts
Format…                                 every type but comments and file attachments (grayed out for stamps without a drawing)
Change Stamp ▸                          stamps: Penfold’s eight, the stamp’s own marked
Move and Resize                         “Move and Reshape” for polylines, polygons, clouds and callouts; “Move” for comments, file attachments and stamps without a drawing; “Adjust Ends” for text markups
Rotate Left                             images
Rotate Right                            images
Lock                                    “Unlock” for an annotation with a lock (see Replies, Locks)
Delete
```

- **Open, Download… and Rename…** (file attachments): as in the Attachments view, on the file attached (see “Side
  panel”); Rename… takes any name. With a lock, or in a PDF that does not allow annotating, only Open and Download…
  (and Unlock, with a lock) are left. The menu of multimedia (a video, a sound, a 3D object, a Flash animation) is Open ·
  Download… · Lock · Delete (1.7), Open and Download… on its file in the same way; grayed out if its file is not
  inside the PDF (or, for a sound, if it cannot be made a WAV file).
- **Open Comment…:** the Comment dialog (see Replies).
- **Edit Text…:** a text box or a callout by writing on the page, as when it was made (a
  callout’s line and a cloudy border stay shown meanwhile, and follow the box as it grows).
- **Format…:** a popover beside the annotation, without covering it: the six colors and rows for its type. Changes
  apply at once, without an Apply button; Esc or a click outside close it; everything changed is one undo step.

  | Type | Rows |
  |---|---|
  | Highlight, underline, squiggly underline, strikethrough | Opacity |
  | Rectangle, circle | Line Width (Thin 1 pt · Medium 2 pt · Thick 4 pt) · Line (Solid · Dashed · Cloudy: bumps round the rectangle or the ellipse, outside it, always solid, growing with the line width; see “Clouds”) · Fill (a soft tint of the color) · Opacity (10–100 %); cloudy, they keep their name and icon |
  | Polygon, cloud | As a rectangle: a polygon with a cloudy line is a cloud (named and shown so); choosing Solid or Dashed makes it a polygon again |
  | Highlighter’s rectangle (of another program) | Opacity; its color fills it, without a line |
  | Arrow, polyline | Line Width · Line · Arrowheads (At the End · At Both Ends · None) · Opacity |
  | Freehand (also a highlighter’s, of another program) | Line Width · Opacity |
  | Image | Opacity; it has no color, so the six colors are grayed out (also in the right-click menu) |
  | Stamp | Opacity; its color goes with the stamp, so the six colors are grayed out (also in the right-click menu) |
  | Text box, callout | Letter Size (Small 9 · Normal 11 · Large 14 · Very Large 18 pt) · Background (Faint · White · None) · Border (None · Solid · Cloudy: bumps round the box, outside it; see “Clouds”); the color is the background’s, the border’s and a callout line’s, the text is always black |

- **Move and Resize:** handles on the annotation: corners for rectangles and circles; for freehand drawings, whose
  strokes stretch or shrink to fill the new frame without being mirrored, while their line keeps its width; for
  images and stamps, which keep their proportion (they follow the pointer along the side it is taken furthest by,
  never mirrored, within the page), their drawing stretched as viewers stretch it; for a text box, one on each side,
  which change only its width (the height follows the text, live); the ends of an arrow; for text markups, drop-shaped
  handles at the start and the end, which follow the text letter by letter within the page (grayed out where there is
  no text under them). Dragging inside moves it. Enter or a click outside accept, Esc cancels; one undo step. As with
  a text box, the click that accepts (here and in Move and in Move and Reshape below) does nothing else: it selects or
  marks no text and follows no link.
- **Move** (comments and file attachments; measures and other cloudy borders of other programs; stamps without
  their drawing): no handles. The frame, in
  the accent color, goes 6 pixels outside all of its drawing, so that it shows over any drawing, and dragging from
  anywhere inside the frame moves it (with the move pointer), not only from its line. Enter or a click outside
  accept, Esc cancels; one undo step.
- **Move and Reshape** (polylines, polygons and clouds): a handle on each vertex, which moves only that vertex, within the page
  (the stretches that reach it follow; it does nothing if the whole shape would be smaller than 3 pt). Dragging its
  line (a cloud's bumps), away from the handles, moves it whole, keeping its shape, and so does dragging the inside of
  a filled polygon or cloud;
  as with an arrow, no frame is drawn and a press elsewhere accepts. Vertices are not added or taken away. Enter or a
  click outside accept, Esc cancels; one undo step.
- **Move and Reshape** (callouts): a handle at the tip of its line and one at its knee, which go anywhere in the page
  (the knee not into the box: it stops at its edge), and one on each side of its box, which change only its width, as a
  text box’s. The line joins the box at the middle of the side that faces the knee, changing side by itself; when the
  box changes, the tip and the knee stay, and only that point moves (a knee the box grows over goes to its edge).
  Dragging its box or its line, away from the handles, moves it whole, its line with it, within the page; a press
  elsewhere accepts, as with an arrow. The frame goes round its box. Enter or a click outside accept, Esc cancels; one
  undo step.
- **Change Stamp** (stamps): a submenu with Penfold’s eight stamps, in their three groups, with a dot on the stamp’s
  own if it is one of them. Choosing one gives the stamp its name, color and drawing (the word in the interface’s
  language); it keeps its centre and its height as seen, and is as wide as the new word needs at that height, moved in
  from the edges of the page if it needs. A stamp of another program is changed without asking: Penfold’s drawing
  takes the place of its own. One undo step.
- **Rotate Left, Rotate Right** (images): a quarter turn around its centre, anticlockwise or clockwise, as the page is
  seen; its width and height swap. If it no longer fits in the page, it is shrunk to fit, keeping its proportion, and
  it is moved in from the edges as far as it needs. Its drawing is kept, turned. One undo step.
- **Delete:** no question; a toast “Annotation deleted” with “Undo” (“Annotation deleted, with 3 replies” when replies
  went with it). With the Delete key on several annotations selected in the Annotations view, those locked (see
  Replies, Locks) stay: “2 annotations deleted; 1 locked one was not”, or “Locked annotation: not deleted” when none
  could be.
- **Annotations from other programs** of the sixteen types are edited like Penfold’s, **without asking**, and have
  handles from the start (a freehand drawing without strokes, `/InkList`, a polyline without two vertices,
  `/Vertices`, a polygon without three, an arrow without its line, `/L`, or a mark on text without the text it marks,
  `/QuadPoints`, counts as another type; a polygon that repeats its first vertex at its end has it once; a stamp
  without its drawing is only moved or changed for one of Penfold’s). What is not touched does
  not change: a color outside the palette has no circle marked; a value outside the options appears as one more
  option. They are moved **keeping their own drawing**; changing them in any other way draws them again in Penfold’s
  look, and what Penfold does not imitate becomes its own: other arrowheads become open ones; beveled, inset or
  underlined borders, solid; a fill of another color, the soft tint of the line’s color; rich text, plain text;
  another comment icon, Penfold’s; another font, black Liberation Sans. Undo gives back their own look. Their inner
  margins (`/RD`: a rectangle’s, circle’s or text box’s line inside its `/Rect`) are left out of their rectangle, so
  they are drawn where they were.
  **Clouds** (polygons with a cloudy border, `/BE /S /C`, with or without `/IT /PolygonCloud`) are listed as Cloud,
  with their own icon, and changed like the others: Penfold draws them again with its own bumps (see “Clouds” above);
  bigger bumps (`/I 2`) or a dashed line become Penfold’s small bumps and solid line. So are **cloudy rectangles and
  circles**, listed as rectangles and circles, and **text boxes and callouts with a cloudy border**: their rectangle is
  the outline their bumps go round (a text box's, its box), inside their inner margins (`/RD`). **Other cloudy borders
  and measures** (a cloudy border on an open line; a line, polyline or polygon that measures,
  `/IT /LineDimension`, `/IT /PolyLineDimension`, `/IT /PolygonDimension` or `/Measure`, or a polyline or polygon
  with any other `/IT` but `/PolygonCloud`) are only moved or deleted: Penfold does not draw them, and would lose
  their bumps or their number. Their menu has Move and Delete; colors, Edit Text… and Format… are grayed out. A
  cloudy border’s inner margins hold its bumps: they stay in its rectangle; so does a cloud’s `/Rect`. A dimension line drawn away from the points it measures
  (`/LL`, with its leader lines) is picked where it draws its lines, not on those points. Annotations of other types
  can be seen and listed, but not edited.

### Bookmarks

- Bookmarks are read as a tree with their title, destination, color, bold, italic and open state.
- **Destinations are kept as they were.** An untouched bookmark is written back with its original destination
  (`/XYZ`, `/FitH`, `/Fit`…). A new bookmark, or one pointed at the current page, leads to the start of its page.
  A bookmark read is remembered by its place in the list, not by the PDF's object numbers, which change when the PDF
  is rewritten (as recognizing text and reducing the size do).
- A new bookmark takes the selected text as title (or asks for one, “Page N” by default) and is placed in page order.
- Expanding or collapsing a branch is not a change to save.

### Pages: adding, extracting and merging

- **Add Pages** (Pages view): from a PDF or an image, chosen with **Choose File…**, or a blank page (portrait **A4**,
  **Letter**, **A5** or **A3**); at the start, at the end or after a given page. With pages selected it proposes “After
  page X”, the last selected; without, “At the End”. For a PDF with page labels the row shows the label and the position
  of the chosen page, “Page 2 (4 of 12)”.
  The pages of a PDF arrive with a new expanded bookmark named after the file, holding that file’s bookmarks, and its
  attachments with them; an image arrives as a page (a TIFF, as all of its pages: see “Images made pages”), with a
  bookmark too. If its permissions, respected, do not allow it: “Could not add the pages”, “The user access
  permissions of “name” do not allow it.”.
- **Extract Pages:** by ranges (`1, 4, 7-10, 15, 22-`), explained under the field with that example; the selected
  pages are written in it. Options: extract as separate pages, and delete the pages afterwards (one undo step). For a
  PDF with page labels, a line warns that the numbers are positions, not labels. A folder is chosen; the files are
  named after the document, without its last extension (1.7): `report_extracted.pdf`, or `report_extracted_01.pdf`,
  `report_extracted_02.pdf`…; if a name is taken, an alert without a heading asks “There are already files with the
  same name in the destination folder. Do you want to overwrite them or rename the new ones?”: Cancel · Rename
  (`report_extracted (2).pdf`) · Overwrite. If a file cannot be written: “Could not extract the pages”, “Could not save
  “name”.”, and why if another program has it open (see “Saving”).
- **Merge Files:** a list where PDFs and images are added with a button or dropped from the file manager, reordered by
  dragging and removed. **No file is left out without a word:** once the files given are read, an alert tells of those
  that could not be added, “Could not add 2 files”, each with its name and why (“it is neither a PDF nor an image that
  Penfold can read”, “it is damaged”…). A PDF whose name does not end in `.pdf` is added too: how a file starts says
  whether it is one. A PDF whose permissions, respected, do not let it be merged stays in the list, in red. Options:
  create a bookmark for each file, and keep the files’ bookmarks. At least two files that can be merged are needed, or
  an image: alone, it is made a PDF. Form fields brought from another PDF with a name already used are renamed (`name`
  → `name_2`). The result has the attachments of every PDF; a name already used becomes “photo (2).png”. A merged
  document is new: it has no file until it is saved, and Save As… proposes `merged.pdf`, or for an image alone, its own
  name (`photo.pdf`). As with any other, the side panel shows its bookmarks, or its pages if it has none.
  - **Alternate Pages of Two Files** (group Pages; off): one page of each in turn, for sheets scanned on both sides
    with a scanner that reads one, a file with the fronts and another with the backs. The first of the list is the
    fronts. **Reverse the Order of the Pages of the Second File** (on) takes that file from its last page to its first,
    as turning the stack over to scan the backs leaves them. It can be chosen with exactly two files that can be
    merged; otherwise it is off and grayed out, and what was chosen comes back with two files again. If they do not
    have the same number of pages, a line under Pages says so in the color of a warning, “The files do not have the
    same number of pages”, and they can be merged all the same: paired from the first sheet, the pages left over go at
    the end. No bookmark is made for each file then (grayed out), as neither has a place of its own; the files’ own
    bookmarks lead to their pages, wherever they are.
- **Images made pages** (1.9), by Merge Files and Add Pages: each image is a page, with nothing to choose. They are the
  formats that the image tool inserts, read in the same way (see “Images from files”); a TIFF with several pages gives
  them all, but not the small copies of them it may have (`/NewSubfileType` 1 or 4). HEIC photos cannot be read, nor
  other formats.
  - **The page** has the size of the one before it, as it is seen (cropped and turned); without one before, that of the
    first page after it, and with images alone, an A4. In Add Pages, that of the page of the document it goes after, or
    of the first, at the start. It is upright or lying as the image is.
  - **The image** is fitted in it, centered, with a margin of 0.5 cm, and never enlarged over its own size (as the image
    tool measures it). One with the shape and the size of the page, or almost, has no margin: a scanned sheet fills its
    page. It is content of the page, not an annotation.
  - It is done in the background. If it takes more than a moment, the dialog shows how far it went, as Reduce Size does:
    “Image 3 of 12”, a bar and Cancel. An image damaged further in is told of then: “Could not merge the files”, with
    its name and why, and nothing is merged; adding pages, “Could not read the file”, and nothing is added.
  - Their text is not recognized unless asked (see “Recognizing text (OCR)”).
- **Attachments when extracting:** the files attached to the document stay out of the pages extracted; those attached
  to pages go with their pages, when extracting, merging and adding pages alike.
- **Signatures when extracting:** the pages of a signed PDF can be extracted, merged and added to another document,
  but the new file leaves out its signatures (see “Signed PDFs”).

### Recognizing text (OCR)

Scanned pages are pictures: their text cannot be selected, copied or found. **Recognize Text…** reads it with
Tesseract and puts it on each page as invisible text, so the page looks the same and its words can be selected,
copied, searched and highlighted.

- **Where:** in the document menu ⋮, starting with the whole document, and in the right-click menu of the thumbnails,
  starting with the pages selected (written in the field as ranges). Grayed out for a PDF that does not allow changing
  its content (Modify Content, while permissions are respected) and for a signed PDF; in the thumbnails, also without
  pages selected.
- **The dialog** (“Recognize Text”, 440 pixels wide, Cancel · Recognize):
  - **Pages to Recognize:** Whole Document, or Pages with a field for ranges, as in Extract Pages (the same help under
    it, the line about page labels, and a wrong list explained in red until it is corrected). Opened from ⋮, a line
    adds “You can also select them in the thumbnails panel and choose “Recognize Text…” with the right mouse button.”
  - **Language of the Text:** English and Spanish, which Penfold includes, and those downloaded, named in the
    language of the interface and in alphabetical order. It starts with the language the PDF says it is in (`/Lang`),
    if it is one of them; else with the language of the interface, if it is one of them; else with English. A button
    beside it, with the download icon (“Download More Languages”), opens “More Languages”.
  - **Accuracy:** Normal (“Fast; enough with good scans”) and High (“For poor quality scans; takes almost twice as
    long”), which reads with a file of its own for each language. While that file is not downloaded for the language
    chosen, a line under the group, in blue, says “The file needed will be downloaded when recognition starts
    (15.4 MB).”, with its size.
- **More Languages** is a page over the options, with an arrow to go back (the dialog keeps a size of its own, 440 by
  640 pixels or less, while it shows it):
  - a search at the top, which shows the languages whose names have what is written (without minding accents or
    capitals), or “No Results Found”;
  - **Downloaded:** English and Spanish (“Included”; with the file for high accuracy downloaded, “Included · High
    accuracy, 13.6 MB” and a bin that removes only that file) and the others downloaded, with their size and a bin that
    removes them at once, with their file for high accuracy;
  - **Available:** the rest, with how many there are (“120 languages.”), each with its size and a download button.
    While a language downloads, its row shows a small bar and a button to cancel; if it fails, the row says “Could not
    download. Check the internet connection.” in red, and the download button comes back. Several can download at
    once; going back does not stop them, and closing the dialog cancels them (what came is thrown away). A language
    downloaded can be chosen at once.
  - **The 123 languages** are those of Tesseract but its orientation detection (`osd`), mathematics (`equ`), the
    models by script (`script/`) and `frk` (the same as `deu_latf`). They come from Tesseract’s official repositories
    on GitHub (`tessdata_fast` for each language, `tessdata_best` for high accuracy), at a fixed commit of each.
    Penfold carries their list, with the size and the Git fingerprint (SHA-1) of each file, so that opening the page
    connects to nothing and every file downloaded is checked: what comes goes to a hidden file in the same folder and
    is put in place only if its size and fingerprint are right. A download that receives nothing for 30 seconds fails.
    The files go in Penfold’s data folder (`~/.local/share/penfold/tessdata/fast` and `…/best`; on Windows,
    `%LOCALAPPDATA%\penfold\tessdata\…`), and Tesseract reads them from there (`--tessdata-dir`). Hidden files left
    half downloaded (by a power cut, say) are thrown away when the dialog opens, if they are more than an hour old.
  - **Their names are Penfold’s own,** in English and translated (those of iso-codes had some wrong or untranslated);
    Properties uses them too for those languages, so that a language is called the same in both places.
- **Without permission to connect** (only in the Flatpak, which may be given no network, with Flatseal for example;
  read once at start from `/.flatpak-info`, as for the home folder): High is grayed out for the languages without its
  file, with “Penfold does not have permission to connect to the internet and download the file needed for high
  accuracy.” under the group, and in More Languages those available are grayed out, with “Penfold does not have
  permission to connect to the internet.” under their title (those downloaded can still be removed). Having the
  permission is not having a connection: that is only known when a download fails, and it says so.
- **Reading:** with High chosen and its file not downloaded, Recognize first downloads it: the dialog shows
  “Downloading the file needed”, a bar, how much came (“6.2 of 15.4 MB”) and a Cancel button, which stops it and
  recognizes nothing (Esc too). If the download fails, the dialog goes back to its options with “Could not download.
  Check the internet connection.” in red under Accuracy. Then Recognize makes sure Tesseract and the language are
  installed (if not, a message says so: “Could not recognize the text”). Pages that already have text are left as they
  are. The others are read one after another in a thread of their own: each is drawn as it is shown (with the turn
  given in Penfold, without annotations or form fields), as sharp as its scan, at most 300 pixels per inch (a page that
  is not a scan, at 300; a very large one, with at most 40 million pixels), and Tesseract, run as a program apart,
  writes its text as a PDF of invisible text. Its invisible font says its letters go from the baseline up the whole size
  of the text; put on the page, it says they go from the tails of g, p or y up to the capitals, as most fonts do, so
  that underlining, highlighting and selecting fit the text read as they fit any other.
- **Turned upright and straightened first,** always, with no option, so that the page looks right and its lines of
  text are read whole (read crooked, they came out in pieces, with words cut, and search missed them):
  - **Upside down or on its side:** Tesseract tells how the page is turned from its text (orientation and script
    detection), and the page is turned upright, but only when it is sure (at least 5, about three lines of text): a
    page with little text, or a photo, stays as it is.
  - **Crooked:** a scanned page (a picture that covers almost all of it) is measured once upright: its ink is turned
    by small angles, up to 15° either way, and the one that leaves its lines of text level is kept, to a few
    hundredths of a degree. A page crooked by at least 0.1° is straightened. A page without clear lines of text (blank,
    a word or two, a photo, a page on its side that stayed so) is not; neither is a page that is not a scan, whose
    pictures may be crooked on purpose.
  - The page is then read as it will look.
- **Meanwhile** the dialog shows its title, “Page 3 of 5”, a bar, “If you cancel, the pages already recognized are kept.”
  and a Cancel button; Esc cancels too, and so does closing the document. Cancelling stops Tesseract at once. Once
  every page is read, the bar shows full for half a second, with Cancel grayed out, before the dialog closes.
- **The result**, when it ends or is cancelled, is one change, undone at once (Ctrl+Z or the notice’s Undo): “The text
  of 5 pages was recognized”, or “7 of 20 pages were recognized” if cancelled. If every page had text: “The pages
  already had text”. If a page cannot be read, the pages read before it are kept (“3 of 5 pages were recognized; the
  rest could not be”), or, if none was, a message says the text could not be recognized.
- **How it is kept:** the source PDFs are never changed while open; each source PDF with pages read gets a new private
  copy with the invisible text on top of those pages (on their crop box, turned as Penfold turns them), and the
  document reads it from then on; undoing goes back to the previous copy. A page read with a turn given in Penfold has
  that turn as its own in the copy (`/Rotate`, as saving would write it), and no longer from Penfold: it looks the
  same, and its text is upright, which Poppler needs to select it well (it selects text turned within its page
  badly). A page turned upright has that turn as its own too, and keeps it: it shows upright. A page straightened has
  its content drawn turned about the centre of its crop box, under the text: its pictures stay as they are, byte for
  byte, and the corners that come in show the colour of the paper. Undoing brings back the page as it was, turn and
  all. Annotations, bookmarks, forms, passwords and permissions are kept, and saving writes the pages as usual.

### Reducing the size

**Reduce Size…** makes the images of the document smaller, which in a scanned one are almost all its size. It works on the
open document, not on a copy: how it looks can be checked, and undone, before saving.

- **Where:** in the document menu ⋮, after Recognize Text…. Grayed out for a PDF that does not allow changing its content
  (Modify Content, while permissions are respected) and for a signed PDF.
- **The dialog** (“Reduce Size”, 440 pixels wide, Cancel · Reduce), everything in sight:
  - **Estimated Size After Reduction:** “3.8 MB (-81%)”, for what is chosen; “Calculating…” until it is known, a second or
    two, without having to wait for it. The percentage is from what the document would take saved as it is now, also with
    changes or without a file. If nothing would be gained it says so, “0%”, with no other notice, and Reduce can be
    pressed all the same.
  - **Color of the Images:** In Color (by default), Grayscale, or Black and White, No Grays.
  - **Quality of the Images:** High (“Suitable if the document will be printed”), Medium (by default; “For viewing on
    screen”) or Low (“Letters lose sharpness”).
- **What each quality is:** in color and in grays, 200, 150 and 100 pixels per inch, compressed as JPEG with quality 85, 75
  and 75; in black and white, 300, 200 and 150 pixels per inch, compressed as faxes are (CCITT, group 4). The resolution of
  an image is that of the largest place where it is drawn, wherever in the document; one with fewer pixels never gets
  more.
- **What changes:** the images of the pages, those inside other drawings or in the content of a page, their
  transparency, and the images that annotations place. The text and the drawings stay as they are, in their colors.
  - **In color,** an image is changed only if it takes less; so reducing twice the same way changes nothing the second
    time. One for printing (CMYK) is not touched, as its tones could change.
  - **In grays and in black and white,** every image is changed, so that none is left in color.
  - **Black and white** is pure: a pixel is black if it is clearly darker than those around it, so that a shadow on the
    paper stays white, or if it is very dark. Text comes out sharp; photos lose almost everything.
  - Images of one bit are in black and white already and never change. One that is damaged, or stored in a way Penfold
    does not read, stays as it is.
- **Nothing is taken out of the PDF:** attachments, fonts, bookmarks, forms, annotations, passwords and permissions are
  kept. Besides, the objects of the PDF are written compressed together if that takes less, which loses nothing.
- **The estimate** makes smaller some of the images, the largest ones and a few of every size, and takes the rest to lose
  as much as those of their size.
- **Meanwhile** the dialog shows its title, “Image 12 of 20”, a bar and a Cancel button; Esc cancels too, and so does
  closing the document. Cancelled, the document stays as it was. At the end the bar shows full for half a second before the
  dialog closes.
- **The result** is one change, undone at once (Ctrl+Z or the notice’s Undo): “New document size: 3.8 MB (-81%)”. If nothing
  could be made smaller, the notice says the size, with nothing to undo. If it fails, “Could not reduce the size”.
- **How it is kept:** as recognized text, in new private copies of the source PDFs, from which the document reads from then
  on; undoing goes back to the previous ones. Once saved over its file and closed, the images do not get back what they
  lost.

### Forms (AcroForm)

- **Filled in on the page:** text fields (single or multiple lines, with their maximum length, alignment and font
  size), check boxes, radio buttons, dropdowns (editable or not) and lists. Each is a GTK widget over its place on the
  page. Push buttons and signatures are not filled in (see “Signed PDFs”). No JavaScript calculations or validation.
- The values live in the document, only those that differ from the PDF; a field set back to its value in the PDF counts
  as untouched again. Filling in a field is a change that can be undone.
- **Saved editable:** the values are written into the form, and only the touched fields are drawn again (by qpdf).
- **Flatten:** only in Save As…, and only when the document has fillable fields: a dialog with a switch “Flatten the
  Form” (off by default) before choosing the file. Each field’s appearance becomes fixed page content and the form is
  removed. A flattened copy is an **export**: the document keeps its file and its unsaved changes.

### Saving

- **Save** (Ctrl+S) writes over the file; a new (merged) document asks where, as Save As…. **Save As…** writes a new
  file, which becomes the document’s file. A signed PDF is written in a way of its own (see “Signed PDFs”), and one that
  declares itself as PDF/A is not saved over (see “PDF/A documents”).
- **The PDF is changed, not rebuilt.** pikepdf takes the private copy and applies the changes: pages in their new order
  and rotation, pages added from other PDFs, pages deleted (with their form fields), annotations made, changed, moved
  or deleted, bookmarks (`/Outlines`, with their color and bold and italic flags), page labels and form values.
  Everything else stays as it was. Unused objects are dropped and streams compressed, as qpdf does; a document whose
  size was reduced may be written more compactly (see “Reducing the size”).
- **Page labels:** `/PageLabels` is written again for the final order: each page keeps its label, pages without one
  (blank, or from a PDF without labels) get their number, and runs are grouped so the tree stays compact.
- **Safe writing:** in a worker thread, to a temporary file next to the target; the result is opened again to check
  it, and only then put in the target’s place. If anything fails, the file that was there is untouched, and an alert
  says so: “Could not save the file”.
- **A file another program has open** cannot be replaced on Windows (on Linux it can). Penfold tries again for about
  three seconds, as an antivirus or the File Explorer may hold it only for a moment; if it is still open, the alert says
  “Another program has it open. Close it in that program and save again.”. The changes stay in the document.
- **A file another program changed** while it was open in Penfold is not saved over (1.9), as that would erase what the
  other program did (a second signature, say). Penfold knows what the file had when it read it, or what it left in it
  the last time it saved it, by its size and its SHA-256 hash (`document/known_file.py`), never by its date; it compares
  them just before replacing the file, also when there is nothing of one’s own to save. If they differ, the file is left
  alone and an alert says “Another program edited the file”, with “So as not to lose those changes, save yours in a
  copy.”: Cancel · Save As…, which proposes another name (“contract (2).pdf”). A file that is no longer there is written
  again, and one chosen in Save As… is replaced whatever it has, as the system’s dialog has asked already.
- An encrypted PDF is saved with its encryption, passwords and permissions, unless another protection was chosen in
  Protection and Initial View (see there).
- **Initial view:** only the parts chosen in Protection and Initial View differently from what the PDF had are written
  (see there); bookmarks do not change it. A page to open at that was deleted gives way to the first page.
- **Document information** (1.7): the title, author, subject and keywords written in Properties are saved where they
  differ from the PDF’s, in its document information (`/Info`) and, if the PDF has them, in its XMP metadata
  (`dc:title`, `dc:creator`, `dc:description`, `pdf:Keywords`), so that no reader shows the old ones; a PDF without
  XMP metadata does not get it. XMP metadata that cannot be read (1.7) is kept byte for byte in a file without
  changes of its own (Save As… without changes, printing), and made again from the document information in one that
  has them (an edited document, the flattened copy, extracted pages); metadata that can be read is written again with
  the same content, its PDF version updated. Every file Penfold writes (Save,
  Save As…, extracting, the flattened copy) says it was **modified** at that moment (`/ModDate`, and `xmp:ModifyDate`
  and `xmp:MetadataDate`), and Properties shows it after saving; printing does not, and a signed PDF keeps its
  dates. Nothing else of either changes: the producer and the creation date stay. Extracted pages take the information
  as it is now.
- **Attachments:** untouched, the PDF’s list is kept as it was. Otherwise the name tree is written again, in order:
  those kept and renamed keep their file specification (with its description and dates; a new name changes `/F` and
  `/UF`), and each one added is written as the standard asks (`/Subtype` with its MIME type, `/Params` with its size,
  dates and MD5 checksum, compressed). Those deleted also leave the document’s associated files (`/AF`). A file added
  is copied privately at once: if it changes or goes before saving, what was added is saved.

### Unsaved changes and undo

- **Everything can be undone.** Every change to the document (annotations, pages, bookmarks, form values, recognized
  text, a smaller size) is a command with `apply()` and `revert()`, kept in the history: Undo and Redo in the header, Ctrl+Z and
  Shift+Ctrl+Z. An action that does several things (extracting and deleting) is one command. Commands keep only what
  they need to revert, never copies of the PDF; the exceptions are recognizing text and reducing the size, which keep
  the private copies they replaced (see “Recognizing text”). The history is emptied when another document is opened.
- **Unsaved changes:** the history remembers the point where the document was saved; undoing back to it leaves nothing
  to save. A merged document is unsaved until it is saved.
- **Before the document is replaced** (opening another one, merging) **or the window is closed** (also when quitting),
  Penfold asks, first, “Save Changes?” (“The document contains unsaved changes. If you don’t save them, they will be
  permanently lost.”) with Cancel, Discard (destructive) and Save; the window is brought to the front, and its title
  names the document. Save saves (or asks where) and then goes ahead; if saving fails or is canceled, nothing is
  replaced. Without unsaved changes nothing is asked. Open… asks before showing the file chooser, so that no one looks
  for a PDF, perhaps far away, only to be asked afterwards; with “Open Them in New Windows” on, it does not ask, as
  nothing is replaced. What is being edited on a page (a text box being written, an annotation being moved) is
  accepted first, as part of the document: it counts as a change, and with Cancel it stays on the page. With a
  dialog open (Properties…), it does what closing the window does: the dialog closes, as Esc closes it, keeping what
  was chosen in it as a change, and nothing is replaced; doing it again asks as above.
- **While a save is being written** (Save, Save As…, a flattened copy), and also while pages are being extracted or
  something is being printed (from preparing the PDF to print until the printing is over, or cancelled in the system’s
  print dialog), replacing the document, closing the window or quitting waits for it to end, with nothing new on
  screen; so does what Save in the question above was asked for. Then, with everything saved, it goes ahead without
  asking; with changes made meanwhile (the pages extracted and deleted after, for example), it asks as above; if
  something fails, it says so and goes no further (trying again asks). Asked more than once while waiting, only the last
  request goes ahead. If the reader goes on working in the window meanwhile (a key pressed or a click there: writing
  a comment, choosing a folder…), it does not go ahead, and nothing says so: what they were doing stays, and doing it
  again waits again. Nor with a dialog open then: the dialog stays, and what it applies as it closes is asked about
  the next time.
- Quitting (Ctrl+Q) asks in every window with changes, in turn; Cancel in any of them stops quitting. With a dialog
  open, Ctrl+Q does what closing the window does: it closes the dialog, as Esc does, keeping what was chosen in it,
  and the window stays; quitting again asks as above.

### Printing

Print… (Ctrl+P) first shows a dialog with five switches, one per annotation group, all on; Continue opens the
system’s print dialog. If the document has no annotations (counting those not yet saved), it goes straight to the
system’s dialog. The PDF printed is prepared as saving does (with the form values and the annotations chosen, without
the others), and drawn by Poppler. The signatures of a signed PDF are printed as they are shown. If it fails: “Could not
print the document”.

### Passwords and user access permissions

The standard calls what an encrypted PDF allows its **user access permissions**: printing, filling in forms,
annotating, assembling (changing pages), copying text, modifying.

- **A PDF with permissions** (encrypted without an open password) opens without a notice. With “Respect Document
  Permissions” on (the default), whatever it allows can be used and the rest is grayed out. A **closed padlock** in
  front of the title shows it; its tooltip says “This document does not allow:”, the names of what is not allowed as
  the switches of Protection and Initial View have them, in their order (1.7; printing in high quality is never
  named, as Penfold does not respect it), and “They can be ignored in Preferences.” With the option off, everything
  is allowed, and an **open padlock** says the same, ending with “They have been ignored as set in Preferences.” Both are in the
  color of the text (1.9; they were red and gray).
- **A PDF with an open password:** an alert “Protected Document” asks for it (“Opening “file.pdf” requires its
  password.”), with a password box that can show the text, and Cancel · Open (grayed out while the box is empty). A
  wrong password says “Incorrect password” in red and empties the box. The password is never remembered: it lives only
  in memory, never in a log. Opened with the owner password, everything is allowed.
- **Copying** is taking the text or the images out: selecting text to copy it, and an area of a page.
- **Saving and extracting** keep the encryption, the passwords and the permissions, unless they were changed in
  Protection and Initial View, which needs the permissions password.
- **Attachments:** adding, renaming and deleting those of the document need permission to modify the content; those
  attached to pages are annotations, which need permission to annotate. Opening and downloading them are always
  allowed (no permission of the standard is about attached files).
- **Document information** (1.7): writing the title, author, subject and keywords in Properties needs permission to
  modify the content, as the initial view: the standard gives it no permission of its own.
- **Merging and adding pages:** the pages of a PDF with a password can be used once it is typed. With permissions
  respected, a PDF that does not allow assembling cannot be merged or added; with them ignored, it can. The result
  carries no password or permissions.

### Signed PDFs

A PDF is **signed** when a field of its form holds a digital signature. Penfold does not check signatures: a field
counts if it holds one, valid or not. An empty signature field (a place left to sign) does not count, nor do the usage
rights some forms carry (a signature that lets other readers fill them in).

- **Only its annotations may be changed.** A signature covers exact bytes of the file. What the format allows is to add
  to its end, which leaves them as they were, and annotating is what those who signed usually allow. The rest is grayed
  out, as with permissions: filling in forms, turning, deleting, moving and adding pages, bookmarks, adding, renaming
  and deleting the attachments of the document (those of the pages are annotations), the title, author, subject and
  keywords in Properties, Reduce Size…, Recognize Text… and Protection and Initial View….
- **The limits of those who signed** (`document/signature_limits.py`): a certification (`/DocMDP`) or the lock of a
  signed field (`/Lock`, PDF 2.0) may say which changes are allowed. Of several, the strictest counts. If they allow
  nothing, or only filling in forms and signing, not even annotating is possible. Turning “Respect Permissions” off
  does not change any of this: a signature is not a permission, it is the proof of what was signed. Annotating follows
  the PDF’s permissions too. It is not possible either in the few PDFs to which nothing can be added safely (damaged, or
  over 4 GB).
- **Allow Changes That Invalidate the Digital Signature** (Preferences, off by default) lets annotate whatever those who
  signed say, and change the bookmarks, which no signature allows: the standard has no level that includes them. It is
  for those who receive signed documents to read and mark, as the file that was signed can be got back. Everything else
  stays as said here, and signing always follows those who signed. The bookmarks follow the PDF’s permission to assemble
  it, as in any other. It applies at once, also to the documents open; turned off, what was already done stays, and is
  saved. Folding a bookmark in the side panel is not a change of a signed PDF: nothing is written for it.
- **A banner** (`AdwBanner`) under the document header says so as soon as it opens, with a button, **View Signatures**,
  that shows the Signatures view of the side panel (and the panel, if it is hidden) and takes the banner away. It
  always says “Digitally signed document”.
- **A certificate in front of the title**, always there, says in its tooltip what may be done, as the padlock of the
  permissions does (each speaks of its own: a PDF may have both):
  - “The signature allows these changes:” and a list with those that all its signatures allow: Annotate, Fill In Forms
    (which Penfold does not do yet in a signed PDF) and Sign; without limits, the three. A signature that locks all the
    fields of the form allows neither filling them in nor signing; one that locks all but some, does not allow signing.
    If none is allowed, “The signature does not allow changing the document.” With several, “The signatures…”.
  - Then, what Preferences could let: “In Preferences, you can allow adding annotations and/or bookmarks.” (or only
    bookmarks, if annotating is allowed). With the option on, “As set in Preferences, you can add annotations and/or
    bookmarks, but the signature will be invalidated.”
  - If nothing can be added to the file, only “The document cannot be changed because of its internal structure.”
- **Its changes are saved over it,** with Save, as those of any other PDF: the file that was signed stays whole inside,
  and **View Signed File** gives it back. If it cannot be got back (somebody changed or wrote again what was signed), the
  file is left as it came: Save is grayed out, and Ctrl+S, with changes, asks where to save them, as Save As…; from then
  on the copy is the document’s file, and Save writes over it. Of several signatures, the last one counts. It is found
  out in the background as the PDF opens, as it takes reading all of it. Save As…, with changes, proposes
  “contract_annotated.pdf” (or “contract_annotated (2).pdf”, if it is taken).
- **How it is saved** (`document/appending.py`): the file as it was opened, byte for byte, then the objects that changed
  (the annotations, their drawings and the lists of annotations of their pages; the catalog and the bookmarks, if they
  changed) and a cross-reference section of the
  same kind as the last one it had (ISO 32000-1, 7.5.6). In a PDF with passwords or permissions, what is added is
  encrypted as the rest (see “Signing”). The dates and the rest of the information stay as they were:
  other programs could take a new date for a change in what was signed. Before the file is put in place it is opened
  and checked (`document/signed_checks.py`): it starts with all that the original had, no object is different but those
  of its annotations, or its bookmarks if they changed (of the catalog, only `/Outlines`), the fields and links on its
  pages are untouched, and the end of the file says the same of the
  whole of it (its catalog, its information, its encryption, its identifier). If anything else changed, it is not saved,
  and it says so. Without changes, it is copied byte for byte. Penfold keeps a private copy of a signed PDF untouched
  for all this: the one it reads may be written again when it opens (a broken fast web view).
- **What is deleted stays in the file.** An annotation that was in the PDF when it was opened is no longer shown once
  deleted, but it can still be got out of the file, so the toast says it: “The annotation is no longer shown, but it is
  still in the file”, “The annotation and 2 replies are no longer shown, but they are still in the file”, “3 annotations
  are no longer shown, but 1 is still in the file”; the same for a reply, for an attachment (“… still in the document”)
  and, when a text is changed, for the one it had (“The previous text is no longer shown, but it is still in the file”).
  All have Undo. What was made since the PDF was opened leaves nothing behind, and has the usual toasts.
- **What its signatures say** is shown, never checked: anyone can make a certificate in anyone’s name, so it is what
  each signature claims, not proof. The Signatures view lists them; a click on one opens a window, titled “Signature of
  …”, that first says “Signature not verified”, with the sign of information in gray, and under it “The details included
  in the signature are shown, but whether it is valid is not checked. To verify it, use a validation tool.” Then:
  - **Signed By:** Name (the holder of its certificate, or else the name the PDF gives); Date and Time According to the
    Program It Was Signed With, from the PDF, or else from inside the signature: the clock of whatever made the
    signature, often a web service rather than the signer’s computer; Date and Time According to the Timestamp, and
    Timestamp Issued By (the holder of the certificate of the timestamp), or “Timestamp: None”; Reason and Location, if
    given; and the button **View Signed File**.
  - **Allowed Changes:** Annotate, Fill In Forms and Sign, each with a tick or a cross, of this signature alone. Without
    colors: they are not a judgement of the signature.
  - **Certificate Details,** in bold as the names of the groups, folded until asked for: Holder, Issued By (the
    organization, or else the name), Valid From and Valid Until (days), Serial Number (hexadecimal pairs) and
    Certificate Fingerprint (SHA-256), in two lines of sixteen pairs.

  Times are shown in the computer’s time zone, as in Properties, or as written when they cannot be in it. A row
  without a value is left out, and the certificate too if there is none that can be read. Nothing goes to the
  network, and no list of trusted authorities is used.
- **View Signed File** (`document/signed_file.py`) opens, in another window, the PDF as that signature left it: what was
  added later goes behind the bytes it covers, so the file up to there is the one that was signed. The window is only to
  be read. Its banner, which stays, says “Version signed by …, not verified. Read-only”, its title is “contract.pdf
  (signed version)”, and Save As… writes that file apart, byte for byte, without the window changing. It is not put in
  the history. With several signatures, each one has its own. The button is grayed out, with “The signed file cannot be
  recovered” in its tooltip, if the bytes the signature says it covers do not end as a PDF or do not leave out exactly
  the signature, or if their hash is not the one it states; if the hash cannot be compared (an algorithm Penfold does not
  know), it is offered. That the hash is the same proves nothing about the signature, and nothing says that it does.
- **How signatures are read** (`document/signatures.py`, the only code that reads them, kept apart to be audited): the
  signature dictionary of each field (time, reason, location, name, and the bytes it covers, which give the order), and
  the signature itself, a CMS structure (RFC 5652) in ASN.1, read by a small reader of Penfold’s own that accepts both
  DER and BER (some signing services write indefinite lengths): the signer’s certificate (X.509, the one the signature
  names, never another), the signing time, the hash it states and the timestamp token (RFC 3161). The bytes come from
  the PDF, so every length is checked against the data, the depth is limited, and anything unexpected leaves that value
  empty instead of failing. A signature broken by a program that saved over it is still read: what it says is still
  there.
- **What stays:** reading, finding, copying text, opening and downloading attachments (and multimedia, 1.7), the views
  and slides, printing (with the signatures as they are shown), Properties (to read), and extracting pages (“Delete Pages
  After Extraction” is grayed out). Printing, copying and extracting follow the PDF’s permissions as for any PDF.
- **Files made from its pages** (extracted, merged, or with its pages added) are not signed, and say so: the fields
  that hold a signature are left out with their drawing on the page, and so is what only the signatures use (the
  certification, their validation data, and the request to change the file only by adding to it). Fields left to sign
  stay. The original is not touched.

### Signing

**Sign Digitally…**, in the document menu, signs the document with a certificate of the user’s, in a copy (1.9). What
others can check afterwards is that the document is as it was signed, and with which certificate.

- **The dialog** has three groups, Cancel at the top left and **Sign** at the top right, grayed out until a certificate
  is chosen. Neither the certificate nor its password are remembered.
  - **Certificate:** “Select Certificate…” or, once there is one, its holder, who issued it, until when it is valid, and
    Change. Both open a page with the **Certificates Found** in the computer (or “None were found”), those that cannot
    be used grayed out with the reason, and **Load From a File…** (`.p12` or `.pfx`). If it needs a password, an alert
    “Protected Certificate” asks for it as that of a PDF.
  - **Timestamp:** **Add Timestamp** (off) and the **Server** it is asked of: Sectigo (the first; its timestamps are
    qualified in the European Union), DigiCert or those the user adds in **More Servers**, with a name and an address.
    Before one is added it is asked for a test timestamp; if it gives none, it is not added. The one that gave the last
    timestamp is proposed the next time (the `last-timestamp-server` setting); if it was removed, the first. Without
    permission to connect (in the Flatpak), the group is grayed out, and a line says so.
  - **Changes Allowed After Signing:** No Limits (the default), Annotating, Filling In Forms and Signing, Forms and
    Signing, or None (Not Even Signatures). Only the first signature of a PDF can limit them: in a signed one the group
    is grayed out, and says why.
- **Sign asks where to save the copy**, proposing “contract_signed.pdf” (or “contract_signed (2).pdf”, if it is taken).
  The copy has the changes not saved yet, and the window goes on with it, where the reader was, with a toast “Document
  signed”. The original stays as it was. Closing the dialog before then stops everything, and there is no copy.
- **Where the certificates are found.** On Linux, in those of the browsers: Chrome and others like it
  (`~/.pki/nssdb`), and each profile of Firefox (not those of browsers installed as a Flatpak). On Windows, in the
  user’s personal store, which programs and smart cards share. They are only read. If Firefox has a primary password, it
  is asked for when one of its certificates is chosen; on Windows, if the key needs a PIN, Windows itself asks for it
  when it signs, and canceling it goes back to the dialog.
- **Which can be used:** those valid today, made for signing (`keyUsage`), with a key of RSA or of an elliptic curve
  (ECDSA). Whether whoever issued one can be trusted is not looked at: that is up to who receives the document.
- **How it is signed** (`signing/`): the document is written with its changes, as when saving, or, if it is signed
  already, adding them to its end; then a signature is added behind, always without changing a byte of what there was
  (`document/appending.py`). It goes in a new field of the first page that is not seen on it; a box left to sign stays
  as it is. It is a PAdES signature (ETSI EN 319 142-1) with SHA-256: a CMS structure with the certificate, those of
  its authorities and, if it was asked for, the timestamp (RFC 3161).
- **The key is only in a process apart** (`signing/worker.py`), which opens the certificate and signs with
  [GnuTLS](https://www.gnutls.org), or has the system sign, if the key is one it keeps; that key never leaves its store.
  The password reaches it through its input, never in its arguments, and Penfold does not keep it. It ends with the
  dialog.
- **The copy is checked before it is put in place:** that the signature is that of the certificate over the file, that
  what there was is still there byte for byte, and that nothing else is different. If something is not as it should,
  there is no copy: “Could not sign the document”.
- **The timestamp server** gets only a hash of the signature, nothing of the document. What it answers has to be a
  timestamp of that hash, signed with a certificate made for that. If there is none, the document is not signed without
  it unless the user says so: “Could not get the timestamp”, with Back and Sign Without Timestamp.
- **A PDF with passwords or permissions** is signed as any other: what is added is encrypted as the rest
  (`document/encryption.py`), the copy keeps them, and the window goes on with it without asking for them again. A PDF’s
  permissions, while they are respected, have to allow both annotating and modifying (ISO 32000-1, table 22).
- **Sign Digitally… is grayed out** if those who signed the PDF do not allow another signature, if nothing can be added
  to it safely (see “Signed PDFs”), and in forms that the program that opens them draws (dynamic XFA): what others see
  would not be what was signed.

### PDF/A documents

PDF/A (ISO 19005) is a kind of PDF made to be archived: it has all it needs to be shown the same years later. A file
says in its XMP metadata that it is one, and of which kind. Penfold reads that declaration but does not check whether it
is true, nor can it tell whether a document with changes still follows the standard. So what it writes with changes no
longer declares it (1.9). It does not make, check or repair PDF/A files.

- **A banner** under the document header says so as soon as it opens: “The document declares itself as PDF/A. If it is
  modified, a copy without that declaration will be saved”, with a button, **Got It**, that takes it away. There is
  nothing else in the window; Properties says which PDF/A it is.
- **Everything can be changed,** as in any other PDF.
- **Its changes are saved in a copy.** Save is grayed out; Ctrl+S, with changes, asks where to save them, as Save As…,
  which proposes “report_modified.pdf” (or “report_modified (2).pdf”, if it is taken). The copy does not declare itself
  as PDF/A; nothing else is taken out of it. From then on it is the document’s file, a PDF as any other, and Save writes
  over it. The original stays as it was, unless it is the file chosen in Save As….
- **Without changes,** Save As… copies it byte for byte, and the copy is PDF/A as the original.
- **Files made from its pages** (extracted, merged, or with its pages added) and the flattened copy do not declare
  themselves as PDF/A, and nothing more is said.
- **Signing it** keeps the declaration, as the standard takes signatures. Signed with changes not saved yet, the copy
  does not have it.
- **If it is signed,** it is above all a signed PDF (see “Signed PDFs”): it has that banner, not this one, it is saved
  over as any other signed PDF, and what is added to its end leaves the declaration as it was, as taking it out would
  change more than its annotations.
- **What declares it** (`document/pdf_a.py`) is what the metadata has in the namespace of the standard
  (`http://www.aiim.org/pdfa/ns/id/`): the part, the conformance, the revision and the amendment.

### Protection and Initial View

Document menu → Protection and Initial View…: an `AdwDialog` of 860 × 790 (smaller if the window is), as GNOME’s
Settings: the blocks on the left (General, Access Permissions, Initial View and Opening Password), each with its icon,
under Cancel (no title: beside Cancel it would be cut); the block
chosen on the right, under its title and Apply (`suggested-action`). Narrower than 600 sp, the blocks and their
content are shown one after the other. Nothing changes until **Apply**, which makes all that was chosen **one edit**,
undone with Undo, and marks the document as changed (•); it is written when the document is saved. Apply without a
change, Cancel and Esc leave the document as it was.

- **General:** “When Applied”, property rows that follow every change before Apply: **Opening Password** and
  **Permissions Password** (Yes or No); without a permissions password, **Permissions**: “Unrestricted”; with one,
  **Allowed** (one per line, “Everything” if nothing is denied) and **Not Allowed** (hidden if nothing is); and
  **Initial View**, with what will be asked, one thing per line (“Panel: bookmarks”, “Panel: none”, “Initial page: 3”, “Zoom: 125%”,
  “Layout: two pages, continuous”, “First page alone”…), “The Reader’s Choice” when nothing is asked. Under it,
  **Presets** (see below).
- **Access Permissions,** two groups:
  - **Permissions Password,** with “Officially called “owner password”. It gives full control over the document: it is
    needed to change the permissions. If the document has an opening password, the permissions password also opens
    it.”: the password
    typed twice. Empty: “Without a permissions password, whoever opens the
    document will have every permission.” The same as the opening password: “It is the same as the opening password:
    whoever opens the document will have every permission.” in the colour of a warning; Apply stays available. “The
    passwords do not match” in red while they differ.
  - **Allowed**, with “It is up to the program that opens the document whether to respect them. They are the
    permissions of the standard, some with a simpler name.”, greyed out without a permissions password, a switch each,
    with what it allows under it: **Print** and **Print in High Quality** (greyed out without Print), with nothing
    under them; **Modify Content** (“Change the content of the pages (text, images, drawings) and what belongs to the
    whole document, such as its initial view or its attached files (those not on a page).”); **Copy or Extract Text
    and Images** (“Select text to copy it and paste it elsewhere, or take the images out of the document. It does not
    affect accessibility: screen readers can always read it.”); **Annotate** (“Add and change annotations (comments,
    underlines, drawings, stamps, attachments on pages…) and fill in forms. If “Modify Content” is also allowed, it
    also allows creating or changing form fields.”); **Fill In Forms** (“Fill in the fields of a form that already
    exists. If “Annotate” is allowed, it is included.”, on and greyed out while Annotate is on); and **Assemble Pages**
    (“Insert, rotate and delete pages, as well as create and change bookmarks.”). Extracting for accessibility is always
    allowed: PDF 2.0 does not let it be denied.
- **Apply is greyed out** while two passwords do not match, while Require Password to Open is on with no password, and
  while the protection would change with an opening password Penfold does not know (a PDF opened with its permissions
  password: AES-256 does not let one be found from the other). Kept as it was, it is saved as it was.
- **Without the permissions password** (a PDF opened without it), both protection blocks are greyed out, with the
  permissions password boxes empty, under an `AdwBanner` “Changing the protection requires the permissions password”
  with **Unlock**: an alert “Permissions Password” (“Enter the document’s permissions password to change its
  protection.”, Cancel · Unlock, “Incorrect password” in red if wrong). The right one unlocks the blocks and counts as
  having opened the PDF with it: the PDF’s permissions no longer grey out Penfold’s tools. It is not an edit.
- **The protection written,** on saving, extracting and the flattened copy, only if it was changed: AES-256 (revision 6),
  with the opening password as the user password and the permissions password as the owner password; without a
  permissions password, the opening password is written as both (an empty owner password would open the PDF as its
  owner with no password); with no password at all, the PDF is written without encryption. The written file is opened
  again with its new opening password before it takes the place of the old one. The PDF to print keeps the protection
  it was opened with. The new permissions apply to whoever opens the saved file, not to the document already open.
- **Initial View**, three groups:
  - **On Opening**, with “It is up to the program that opens the document whether to follow them.”: **Panel** (Not Set, None,
    Bookmarks, Thumbnails, Attachments; Penfold has no panel of layers), **Full Screen** (a switch; the panel is then the one for leaving it),
    **Page** (1 to the number of pages), **Zoom** (Not Set, Whole Page, Fit Width, Percentage) and **Percentage** (10 to
    6400, greyed out unless the zoom is Percentage).
  - **Pages:** **Layout** (Not Set, Single Page, Continuous, Two Pages, Two Pages, Continuous) and **First Page
    Alone** (“Only with two pages”, greyed out with the others; the same name as in the document menu).
  - **Reader Window:** **Hide Reader Controls** (“Toolbars, menus and window controls”, the three of the norm
    together) and **Show Document Title Instead of File Name**.
- **Opening Password,** last: “Officially called “user password”. It is the one asked for to open the document,
  although the permissions password, if there is one, also opens it. This password does not allow changing the access
  permissions if there is a permissions password.”, **Require Password to Open** (a switch) and the password typed
  twice (**Password**, **Repeat Password**, `AdwPasswordEntryRow`, greyed out with the switch off). “The passwords do
  not match” in red while they differ.
- **What is read:** the PDF’s `/PageMode` (and `/NonFullScreenPageMode` in full screen; none is Not Set, `/UseNone` is
  None, and `/UseOC`, layers, is Not Set), the page and zoom of its `/OpenAction` destination, given as such or by its
  name (`/Fit` and `/FitB` as Whole Page, `/FitH` and `/FitBH` as Fit Width, `/XYZ` with a zoom as Percentage;
  anything else, as `/FitV` or `/FitR`, as Not Set), its `/PageLayout` and its viewer preferences. What Penfold cannot show is read as not set and, as each part is written only if it was changed, kept as
  it was. Going back to the page shown first changes nothing.
- **What is written,** on saving, only for the parts chosen differently: the panel and full screen together, the page
  and zoom together (`[page /Fit]`, `[page /FitH null]`, `[page /XYZ null null zoom]`; with no page and no zoom, no
  `/OpenAction`), the layout, the three controls together and the title. Not Set is written as nothing (None is
  `/UseNone`; no empty viewer preferences). The page follows its page when pages are moved; extracted pages take the
  initial view too.
- **Penfold follows the initial view** only with “Respect Initial View” on (see the next section).
- **Permissions:** the initial view is a change to the document, so with “Respect Permissions” on and a PDF that does
  not allow modifying it, the Initial View block is greyed out.

#### Following the initial view

With **Respect Initial View** on (Preferences, off by default), each PDF opened from then on shows what its initial
view asks and Penfold can show; what it does not ask, or Penfold cannot show, is as always, with nothing said. Changing
the preference leaves the document being read as it is.

- **What counts as opening:** a file, however it is opened (Open…, Recent, dropped, “Open With”, the last document at
  start, in a new window). Not a merged document (it is no file yet), nor a PDF already open in another window (that
  window only comes to the front).
- **Panel:** Bookmarks, Pages (for thumbnails), Attachments, or the panel hidden (None). Bookmarks or attachments asked
  by a PDF that has none, and layers, give the usual panel.
- **Page and zoom:** the page asked, with the height of its destination on the top third of the viewer, as with a
  bookmark (only its height, never a shift to the side), and its zoom: Whole Page, Fit Width, or the percentage, 100 %
  being the page at its size on a screen of 96 dots per inch (within Penfold’s zoom limits). Fitting the height
  (`/FitV`, `/FitBV`) shows the whole page, the closest Penfold has; fitting a rectangle (`/FitR`) goes to the height of
  its top with the usual zoom. **Only the first time:** a document remembered with its position (see “History”) opens
  where it was left; with “Remember Position” off, or once forgotten, where it asks.
- **Layout:** the ticks of the document menu show the layout asked (Continuous, Two Pages and First Page Alone), and can
  be changed. It is for that document only: the next one that asks for none takes the layout the reader chose last,
  and changing a tick while reading one that asked for its own counts as the reader’s choice.
- **Full screen** presents the slides (see “Document and zoom”), from the page asked; leaving them, the panel is the one
  asked for when full screen is left.
- **Title:** “Show Document Title Instead of File Name” names the window after the document’s title (see “The window”).
- **Passed over:** an action on opening other than going to a destination (a script, say: never run), hiding the
  reader’s controls, fitting or centring the window, and reading from right to left.

#### Presets

A **preset** keeps the passwords, the permissions and the initial view under a name, to give them to other documents:
the same ones are often given to many PDFs.

- **Where:** a file each, `<name>.json`, in `penfold/presets/` of the user’s data folder (in the Flatpak, the app’s own:
  `~/.var/app/io.github.ibanurq.Penfold/data/penfold/presets/`; on Windows, `%LOCALAPPDATA%\penfold\presets`). A
  preset is passed to another computer by copying its file there, and deleted by deleting it: Penfold does not delete
  presets. The folder is made when the dialog opens.
- **The file:** JSON, with the number of its format (`"format": 1`), the protection (`opening_password`,
  `permissions_password`, and `allowed`, a yes or no for each switch) and the initial view (`panel`, `full_screen`,
  `page`, `zoom`, `percentage`, `layout`, `separate_cover`, `hide_reader_controls`, `show_title`; choices as words, such
  as `"fit-width"`). **The passwords are kept unencrypted:** whoever has the file can read them. The page is kept as a
  number (1 for the first; `null`, none asked). What is missing is as by default and what is not known is left out; a
  file that is not JSON, has a value that is not what it should be, or is of a later format cannot be loaded.
- **Load Preset:** an `AdwComboRow` with **None** and the presets in alphabetical order (capitals and accents do not
  count), with a flat button, “Open the presets folder”, that shows the folder in the file manager (through the portal
  in the Flatpak). Choosing a preset shows it in the blocks, as if chosen there, with the summary; nothing changes until
  Apply. Its page, if the document has not so many, becomes none asked (the first). The list shows its name until
  something is changed by hand, when it goes back to None, so the same one can be loaded again; choosing None loads
  nothing. A preset that cannot be loaded says ““name” could not be loaded” (`AdwToast`). With none saved, the row
  says “None saved yet” and looks greyed out, but its folder button still works. The list follows the folder while the
  dialog is open.
- **Save Current Settings as Preset…** (an `AdwButtonRow`): an alert, “Save Preset”, with a box for the **Name** and
  Cancel · Save; with passwords, “Passwords are saved unencrypted: anyone with the file can read them.”. Spaces around
  the name are taken out. A name Windows does not allow as a file name greys out Save, and a line in red says why,
  only while it is not allowed: one with a character it does not allow, “The name cannot contain these characters:
  / \ : * ? " < > |”; the name of one of its devices (1.7: CON, PRN, AUX, NUL, COM1 to COM9, LPT1 to LPT9, in any
  capitals, alone or with something after a period, as `nul.office`), “Windows does not allow this name”; and one that
  ends in a period (1.7), “The name cannot end in a period”. Those already saved with such a name (Linux allowed it)
  are still listed and loaded. A name already saved, capitals apart (on
  Windows they are the same file), asks “Replace “name”?” (“A preset with this name already exists.”, Cancel ·
  Replace, in red). It keeps what the blocks show, which the list then shows as loaded. It is greyed out when Apply is,
  and with an opening password Penfold does not know. If it cannot be written, “Could not save “name””.
- **A document opened without its permissions password:** loading or saving a preset first asks for it, as Unlock
  does; without it, nothing is loaded or saved.

### Properties

Document menu → Properties: an `AdwPreferencesDialog` with the X to close it. Each row has the name small on top and
the value under it, selectable to copy it. Groups:

- **Document** (1.7): the **title**, the **author**, the **subject** and the **keywords**, always, even if the PDF does
  not have them, each written in place (`AdwEntryRow`, with the pencil); one the PDF lacks is empty, with only its
  name. The keywords are one text, written as it is: the standard does not say how to separate them, and programs
  differ. Nothing has the cursor when it opens. What was written is applied **when the dialogue is closed**, all
  together and as **one edit** that can be undone; the spaces around a value are dropped, and an empty one is removed
  from the PDF (its entry is still there the next time). The header and the window title follow the new title.
  Grayed out, with nothing more said, in a signed PDF and in one whose permissions, respected, do not allow modifying
  its content (the standard gives this information no permission of its own; as the initial view).
- **File:** name, full folder, size in the format of the language.
- **Content:** pages; page size as shown, with its paper when known, “A4, 210 × 297 mm”, or “Various”; PDF version;
  **PDF/A** (1.7, the conformance the PDF declares in its XMP metadata, such as “PDF/A-2b”, not checked); **Language**
  (1.7, `/Lang`, named in the language of the interface, such as “Spanish” for `es-ES`: with Penfold’s own name if
  Tesseract reads it, as in Recognize Text, else from the system’s iso-codes; the tag itself if it is unknown); and
  **Fonts** (1.7), last: how many fonts the pages use, with an arrow. It opens a subpage of the dialogue (with the
  arrow back) that lists them in alphabetical order, each with its name (without a subset’s `ABCDEF+` prefix;
  “Unnamed” if it has none) and, under it, its kind and “Embedded”, “Partly embedded” or
  “Not embedded”, under “Fonts that are not embedded are replaced by similar ones from the computer that opens the
  PDF.” The fonts are those of the pages as they are now (also those added from other PDFs) and of the forms they
  draw, not those of the annotations; they are read in a worker thread, from files opened on their own, with a
  spinner in the row meanwhile. Without fonts (a scanned document), the row says “None” and opens nothing.
- **History:** created and modified, in local time; creator program; producer. A date that cannot be in local time,
  out of the years 1 to 9999 there, is shown as the PDF writes it (1.8.1): some programs write the first or the last
  moment there is for “no date” or “never” (the last of 9999 in UTC is in 10000 east of UTC).
- **Security:** Password: Yes or No, the open password; Permissions: “Unrestricted”, or “Does not allow:” and the
  names of what is not allowed, one a line, as the padlock’s tooltip has them.

Empty rows and empty groups are not shown (but for Document). The version, PDF/A, language and security are those of
the file as it was opened (but a copy saved with changes is no longer PDF/A, see “PDF/A documents”); the document
information, the pages, their sizes and fonts, those of the document as it is now. A merged document without saving has
no File group, version, PDF/A or language, and its title and author are empty, to be written.

### Preferences

Main menu → Preferences (Ctrl+,): an `AdwPreferencesDialog`, one page, no OK or Cancel (changes apply at once).

- **Annotations:** **Author**: the row is the entry itself, its title always small on top; empty, it shows “Penfold”
  as a hint, the name used when it is empty. **Show Annotation Bar at Start** (off by default).
- **Documents:** **Respect Permissions** (on). **Respect Initial View** (1.6; off, with nothing under it): see
  “Following the initial view”. **Open Them in New Windows** (1.3; off): see “Opening”. **Allow Changes
  That Invalidate the Digital Signature** (1.9; off), with a sentence a line under it, “Add bookmarks and/or annotate
  even if the signature does not allow it.” and “The signed file can be recovered from the signatures panel.”: see
  “Signed PDFs”.
- **Night Mode** (1.2), with no explanation under it, two drop-down lists (`AdwComboRow`): **Pages**
  (Black or Dark Gray —the default—; not Sepia, for now) and **Images** (Same as Pages —the default—, Unchanged or Dimmed): how
  they look while night mode is on (it is turned on in the main menu); see “Light and dark style”.
- **History** (1.3; the title has a translation context of its own, as “History” in Properties is another word in
  some languages), last: **Documents to Remember**, a number with − and + (`AdwSpinRow`, 0 to 20, 10 by default),
  with “Set to 0 to remember none” under it; lowering it forgets the documents beyond it at once, with their positions.
  Under it, the two options that apply to the documents it keeps: **Remember Position** (on): each document
  opens where it was left (turned off, positions are neither used nor written, but those kept stay); **Start With Last
  Document** (on). With the number at 0, both are greyed out and shown off, without changing their settings. Without
  access to the home folder (in the Flatpak), the number is greyed out at 0 and the two options greyed out and off,
  all without changing their settings, and the group says “Penfold has no access to your home folder”. See “History”.
- **Clear History**, last of all and apart (an `AdwButtonRow` in red, as in GNOME’s Text Editor): greyed out while
  nothing is remembered (it follows the history’s file while the dialogue is open); also without access to the home
  folder, it can clear what was kept. It asks first (`AdwAlertDialog`:
  “Clear History?”, “This cannot be undone”, Cancel —the default— and Clear in red), then forgets every document with
  its position (the file is deleted) and greys out. The preferences do not change. The documents open at that moment
  go into the history again when they are closed.

Settings are kept with **GSettings** (`data/io.github.ibanurq.Penfold.gschema.xml`; on Windows, in the
registry): window size and maximized state, side panel width, thumbnail size, the tools left out of the annotation bar,
author name, the switches above, night mode and how the pages and their images look in it, and the timestamp servers
added and the last one used.

### History


Penfold keeps a **history** of the documents opened most recently, on the computer (`history.json` in the user’s
data folder, never in the PDFs): a list, the most recent first, with where each one was left. It keeps up to
“Documents to Remember” (the `remembered-documents` setting, from 0 to 20, 10 by default); beyond that, the oldest are
forgotten, with their positions, and with 0 nothing is kept.

- **When a document goes in:** when it opens, and again when it is closed or replaced (then with its position, if
  positions are remembered); it goes first each time. After Save As, the new file goes in (it is the one open). A new
  document (merged) goes in once saved.
- **The last document** is the first of the list: “Start With Last Document” opens it.
- **Not remembered:** documents that come through the document portal (paths in `/run/user/…/doc/` or
  `/run/flatpak/doc/`), which in the Flatpak are those outside the home folder: the permission to open them again is
  lost when the computer restarts. Outside the Flatpak there are no such paths, and every document goes in.
- **Several windows:** each change reads the file again before writing it, so that windows do not undo each other’s
  changes. A file that cannot be read or written is only logged.
- **Without access to the home folder** (1.3; only in the Flatpak, if it was taken away, with Flatseal for example),
  every document comes through the portal and could not be opened again after a restart. Penfold looks at its
  permissions once, at start, in `/.flatpak-info` (with the user’s changes applied): there is access with `home` or
  `host` among the filesystems, read-only or not; not with some folders only. Without it, the history offers nothing
  and changes nothing: no recent documents (the clock and Recent are grey), no last document at start, no positions,
  and no document goes in. What it kept stays, for when the access comes back; it can only be cleared (Clear History).
  Outside the Flatpak (from the source, or on Windows) there is always access.

**The list of recent documents** is a drop-down (`Gtk.Popover` with a `Gtk.ListBox`, as GNOME Text Editor’s list of
recent documents, without its search) that opens from two places: the clock of the welcome page, and **Recent** in
every main menu ☰, just under Open…, a plain item that closes the menu and opens the drop-down under its button. Not a
submenu: in GTK a submenu is another page of the same menu, which takes the width of its widest page, so the list
would widen the main menu. It has the documents of the history, the most recent first, read again each time it opens,
except the one in the window itself, which is already in sight (in other windows it is listed).

- **Each row** has two lines: the file name and, under it, smaller and dimmed, its folder, with the home folder as “~”
  (“~/Documents/Home”; on Windows, where no one writes “~”, whole: “C:\Users\Alex\Documents\Home”), so documents with
  the same name are told apart. The drop-down has a width of its own (360 px):
  a name or a folder that does not fit is shortened in the middle, and shown whole on hovering it (only then). Beyond
  about eleven rows, the list scrolls. The row lights up under the pointer, and so does its X.
- **A click** opens the document in that window, asking first about unsaved changes, as Open… does, and closes the
  drop-down; one already open in another window brings that window to the front (see “Opening”).
- **The X** (“Remove From List”) takes the document out of the history, with its position, at once and without asking;
  the file is not touched. The drop-down stays open and shrinks; taking out the last one closes it.
- **A document that no longer exists** is shown as the others; clicking it shows the toast “This document no longer
  exists or has been moved” (always the same words) and takes it out of the list. Start With Last Document does not
  say anything in that case: the welcome page stays.
- **With no recent documents to show** (the first time, after Clear History, with Documents to Remember at 0, with
  only the window’s own document, or without access to the home folder), the clock and Recent are grey. They follow the file of the history, so other
  windows and Preferences change them at once.

### Keyboard shortcuts

The Keyboard Shortcuts window (Ctrl+?) lists them in groups:

- **Annotations:** H highlight, U underline, Esc back to the text selection tool.
- **General:** Ctrl+O open, Ctrl+S save, Shift+Ctrl+S save as, Ctrl+P print, Ctrl+Z undo, Shift+Ctrl+Z redo, Ctrl+,
  preferences, Ctrl+? this window, Ctrl+W close the window, Ctrl+Q quit.
- **Find:** Ctrl+F find, Ctrl+G / Shift+Ctrl+G next / previous result, Esc close the search.
- **View:** F9 side panel, F11 full screen, F5 present as slides, Ctrl++ (or Ctrl+=) zoom in, Ctrl+− zoom out, Ctrl+0 fit to width, Ctrl+I night mode; with
  the focus on the thumbnails, Ctrl++ and Ctrl+− change their size.
- **Moving around:** Page Down / Page Up next / previous page, Ctrl+Home / Ctrl+End first / last page, Ctrl+L go to
  page.
- **Side panel:** Delete deletes the selected pages, bookmarks, annotations or attachments; F2 renames the selected
  bookmark or attachment (in Annotations, the file of a file attachment); Menu or Shift+F10 opens the menu of the
  selection; Esc clears the selection.

The keys without Ctrl (H, U, Delete, Esc, Page Down / Page Up) do nothing while typing in a field.

### About

`AdwAboutDialog` with the app’s icon, name and version, the website and issue tracker, the developer, the license,
the credits for the icons, and the libraries, fonts, names of languages (iso-codes) and models of Tesseract used,
with their licenses.

**Troubleshooting** → Debugging Information (libadwaita’s own page, with its buttons to copy the text or save it) has
what helps to look into a problem, in English:

- Penfold’s version and package, the system (on Linux, with its desktop) and the kind of screen, the language, how GTK
  draws the window, and the version of each library.
- **The log of the session:** the last 1,000 messages of Penfold and its libraries, Python’s warnings and the errors
  nothing caught. The terminal shows them too.
- **Without the names of documents:** each path is written as `<file 1.pdf>`, `<file 2.pdf>`… (the same file, the same
  number) and the user’s folder as `~`. A library could still write a name in a message of its own: whoever passes the
  text on should look at it first.
- **On Windows, also in files,** as there is no terminal there: `penfold.log`, this session’s, and those of the four
  before (`penfold.1.log`…), in `%LOCALAPPDATA%\penfold\logs`, each of 1 MB at most and also without names. The
  last line of each is “Penfold closed correctly”: without it, Penfold ended in another way (a crash, of which the file
  says where it was, or Windows shut down with it open).

## Languages

- **gettext**, as in GNOME: strings in the code are wrapped in `_()`, with `ngettext` for plurals and `pgettext` for
  contexts (the same English word translated differently). Blueprint files mark them with `_()` too.
- **The base language is American English**, as in GNOME. Code, comments and documentation are in English.
- Translations live in `po/` (`es.po`, Spanish). The language follows the system’s (on Windows, the one chosen for its
  interface).
- **Adding a language:** add its code to `po/LINGUAS` and its `.po` file, made from the template that Meson generates
  (`po/penfold.pot`). A test checks that every string is translated into Spanish.
- Identifiers written into PDFs are not translated, such as the default author `Penfold`. A new bookmark’s default
  title (“Page 3”) is translated when it is made and stays in the PDF in that language.

## Quality, tests and building

- **Style:** PEP 8, formatted with **Ruff** (`ruff format`) and checked with Ruff (`ruff check`) with a wide set of
  rules; lines of 120 characters; no warnings allowed (a rule that makes no sense somewhere is disabled on that line,
  with the reason). **Types:** annotations everywhere, checked with **mypy**, in strict mode for `document/`.
- **Names and functions:** English, complete names; short functions with one task each; no magic numbers; docstrings
  (Google style) on every module, class and public function; comments explain *why*; references to the standard cite
  their section (`ISO 32000-1, 12.4.2`).
- **Errors:** Penfold’s own exceptions (`PenfoldError` and its subclasses) for expected failures (damaged PDF, missing
  password, not allowed); errors that reach the interface are shown with a GNOME dialog or toast, never swallowed.
  An unforeseen error while opening, adding pages, merging, saving, extracting or printing says the same (“This PDF is
  damaged”, “Could not save the file”…) and is logged with its traceback; expected ones are logged in one line.
- **Tests:** pytest. The `document` layer is tested in depth (opening, changing, undoing, saving and opening again,
  checking the result with pikepdf), because that is where data can be lost. The interface tests run the real windows
  on a display without a screen. Test PDFs are made by the tests themselves, plus a real form
  (`tests/fixtures/form.pdf`); the scans for recognizing text are pictures of lines of text, which Tesseract itself
  reads in the tests.
- **Before every commit** (a pre-commit hook) and **on GitHub Actions** for every push to a branch: `ruff check`, `ruff format
  --check`, `mypy` and `pytest` on Debian 13 (with Tesseract and its Spanish), and the Flatpak build on the GNOME
  runtime. The Flatpak built there
  (`penfold.flatpak`) is the one attached to each release.
- **On Windows, also on every push to a branch** (`.github/workflows/windows.yml`), with MSYS2: the same tests, and those of
  Windows’ own code; and the installer (`penfold-<version>-setup.exe`, the one attached to each release), built, checked
  (that the folder it carries has all Penfold needs) and tried: installing it, opening PDFs, installing it again and
  uninstalling it.
- **No test is made weaker to pass on Windows.** One that took something of Linux for granted is written so that it
  checks the same on both; only what Windows does not have (the Flatpak’s portal, the validators of the desktop files,
  the permission bits of files, a time zone for one program) is skipped there, with the reason; and if Penfold is what
  fails, Penfold is corrected.
- **Development:** `build-aux/set-up-dev-environment.sh` creates the virtual environment with the tools and installs
  the hook; `build-aux/run-from-source.sh` builds Penfold with Meson into `_build/` and runs it, without installing
  anything in the system.
- **Meson** builds and installs everything: the Python package, the compiled interface, the icons, the `.desktop`
  file, the AppStream metainfo, the settings schema and the translations.

## Decisions taken

- **A native GNOME app**, built from GTK 4 and libadwaita widgets as they are, rather than imitating them: it looks and
  behaves like the rest of the desktop and follows its changes.
- **Windows, with the same rank as Linux,** and the same app: GTK and libadwaita draw it as on GNOME. What is Windows’
  own in the code is apart, so that it is in no one’s way on Linux.
- **An installer for each user, not a portable folder:** a PDF double-clicked opens in Penfold, in the one already open,
  and nothing needs an administrator.
- **Change the PDF, never rebuild it**, and keep everything Penfold does not edit: a PDF reader must not lose anything
  of a file.
- **Own `/AP` for everything Penfold writes:** Penfold decides exactly how its annotations look, instead of leaving it
  to each viewer.
- **Hollow shapes by default:** rectangles, circles and arrows have a transparent inside, so they can surround text or
  images without hiding them; a fill can be chosen.
- **Annotations from other programs are edited without asking:** what is not touched is kept and moving keeps their
  drawing; changed, they take Penfold’s look, and Undo gives theirs back. Only what Penfold does not make at all
  (measures, and cloudy borders of open lines) is only moved, so that nothing that can be read is lost.
- **Undo instead of confirmations:** deleting asks nothing, because it can be undone.
- **Right-click menus instead of buttons that appear on hover:** the left click selects text or draws, the right click
  edits; the list views of the panel work alike.
- **Bookmark colors readable on white**, adjusted on screen to the panel’s background without changing the file.
- **Fixed blank page sizes:** A4, Letter, A5 and A3, portrait only, to keep the dialog simple.
- **Passwords are never remembered**, and permissions can be ignored only by the user’s choice in Preferences. A preset
  keeps the passwords the user saves in it, unencrypted, as its dialog says: presets are shared by copying their files.
- **Penfold never lifts a protection on its own:** changing the passwords or the permissions of a PDF needs its
  permissions password.
- **In a signed PDF, only annotations, added to its end:** that leaves what was signed as it was, and annotating is the
  change that those who sign usually allow; any other could break the signatures, or look as if it did. It is saved over
  because the file that was signed can always be got back from it; when it cannot, the changes go to a copy. The files
  made from its pages leave its signatures out rather than carry a broken one.
- **Bookmarks in a signed PDF, and annotating one that does not allow it, only by the user’s choice in Preferences:**
  other programs will say that the signature is not valid. But who receives a report or a law signed, only to read it,
  wants to mark it and does not mind; and as all goes behind what was signed, the signed file is still there. The icon
  in front of the title says it, before and after.
- **A PDF/A with changes no longer says it is one, and goes to a copy:** telling which changes break the standard takes
  checking the whole file against it, and a false declaration deceives whoever archives it. The file that came is the
  one to keep.
- **What stays in a signed PDF is told when it is deleted,** not when it is sent: it is then that a private note can be
  taken for gone.
- **Signatures are reported, never checked:** checking one well needs trusted lists, the network and code where a
  mistake shows a false “valid”; showing only what a signature says, with a notice that it was not verified, cannot
  mislead that way. There are no colors of validity, and nothing says whether the document changed since it was signed: a
  reassuring answer would read as “the signature is good”. The file that was signed can be seen instead.
- **Signing is done in a copy, by a library known for it, in a process apart:** the file received stays as it came; what
  a mistake would make worthless is left to GnuTLS; and the key is never in the memory of the program that opens the
  PDFs of others, nor does a fault of the library close it.
- **The initial view is the reader’s:** Penfold writes the one chosen, and changes a PDF’s only when it is chosen
  (saving bookmarks no longer opens a PDF on them). It follows it only if the reader turns on “Respect Initial View”,
  and then what the PDF does not ask is still the reader’s choice.
- **Attachments open without asking, programs never:** asking every time is a notice that ends up accepted unread; the
  risk is in programs and scripts, which are only downloaded.
- **The internet, only when the user asks:** Penfold never connects on its own, only to download a file for
  recognizing text or to get the timestamp of a signature, when the user asks for them, and
  everything that connects is in `network/`, so that it can be checked.
- **The log leaves out the names of documents,** so that it can be passed on: they may say what is private.
- **Original code:** everything is written from scratch for Penfold, using libraries only through their API; the
  third-party works included are listed in `THIRD-PARTY-NOTICES.md`.
