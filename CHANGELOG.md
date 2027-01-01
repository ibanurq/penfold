# Changelog

All notable changes to Penfold are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Version numbers: the second number goes up when features are added (0.5 → 0.6); the third one (0.6.1, 0.6.2…) only
for visual polish, translations and bug fixes.

## 1.9-alpha.6 — 2027-01-01

### Added
- Allow Changes That Invalidate the Digital Signature, in Preferences: bookmarks can be added to a signed PDF, and it
  can be annotated even if its signature does not allow it. The signed file can still be recovered.
- The window of a signature says what it allows to change.
- Signed PDFs with a password or permissions can be annotated too, and so can those some office programs make.

### Changed
- Save writes over a signed PDF, as over any other, if the signed file can be recovered from it.
- The icon of a signed PDF, in front of the title, says what its signature allows.
- The locks of protected PDFs and locked annotations are no longer in color.

### Fixed
- The signatures drawn on a page, the places left to sign and the buttons were not shown.
- Saving erased what another program had changed in the file since it was opened. It now says so, and offers to save a
  copy.

## 1.9-alpha.5 — 2026-12-31

### Added
- Merge Files (before, Merge PDFs) and Add Pages take images too: each one is a page.
- Select an Area, with its button in the header or with Alt and dragging: it copies the text of a part of a page, or
  copies or saves that part as an image.

### Changed
- The changes of a PDF/A are saved in a copy, which is a PDF as any other; a banner says so.

### Fixed
- Some photos of phones could not be inserted, and where they were taken stayed in the PDF.
- The first file dropped on a window after closing a dialog could be lost.
- The empty list of Merge Files did not say how to add files to it.

## 1.9-alpha.4 — 2026-12-29

### Added
- Sign Digitally, in the document menu: it signs a copy of the document with a certificate from a file (.p12 or .pfx),
  or with one of those Windows keeps or, on Linux, of those of Chrome and Firefox. It can add a timestamp, and limit
  what others may change afterwards.

### Changed
- The banner of a signed PDF also says whether it can be signed again.

## 1.9-alpha.3 — 2026-12-28

### Added
- Signed PDFs can be annotated, if those who signed them allow it. What was signed stays as it was, and the changes are
  saved in a copy.
- View Signed File, in the window of a signature: the file as it was when that signature was made.

### Changed
- The notices of a dialog appear at the bottom of the window, as the others.

### Fixed
- Deleting notes left remains of them in the file.

## 1.9-alpha.2 — 2026-12-25

### Added
- Reduce Size, in the document menu: it makes the images of the document smaller, in color, in grayscale or in black and
  white. It says the size it will have before, and can be undone.
- Merge PDFs can alternate the pages of two files, for sheets scanned on both sides with a scanner that reads one.

### Changed
- A merged PDF left without bookmarks opens the side panel in Pages.

## 1.9-alpha.1 — 2026-12-24

### Added
- Penfold for Windows 10 and 11, with an installer for each user that needs no administrator.
- Troubleshooting, in About: the versions of Penfold, the system and the libraries, and the log of the session, without
  the names of documents.

### Changed
- Penfold starts at the size its last window had, also without a document, and opening a PDF keeps it.
- The message that a file could not be opened says why: it is not a PDF, it is empty, it is damaged…

### Fixed
- Merge PDFs left out the files whose name does not end in “.pdf” without a word. It now adds those that are PDFs, and
  names the rest.

## 1.8.2 — 2026-12-20

### Fixed
- Closing the window, opening another PDF in it, merging or quitting while a save was still being written asked
  “Save Changes?” at once. Save then wrote the same file twice at the same time, and Discard (or closing while a copy
  was being written, with Save As…) made the save fail without a word, and what was being saved was lost. They now
  wait, with nothing new on screen, until the save is written, and then go on (asking only about what was changed
  meanwhile), unless the window was worked in meanwhile.
- What was changed while the save chosen in “Save Changes?” was being written was lost as the window closed, without
  asking: on the pages, or in a dialog opened meanwhile, such as Properties. It now asks about it; with the dialog
  still open, the window stays.
- Closing the window or quitting while pages were being extracted, or a PDF was being prepared to print, did not
  wait: the files to extract were left unwritten, or the print dialog never came, without a word. Closing now waits
  for them too, and for a print until it is over or cancelled.
- A click that accepts a text box being written (away from it) or the change made with handles (Move and Resize,
  Adjust Ends, Move and Reshape) went on as a click on the page: moved a pixel, it selected from where the last
  selection had started (with Highlight, it made another highlight), and let go on a link, it followed it. It now
  does nothing else.
- Without Continuous (one page or pair at a time), a short swipe on a touchpad went through many pages, as each of its
  small steps at the edge of the page turned it; so did the slides, with a touchpad that tells how far it moved in
  pixels. A page now turns after a whole step of the wheel.
- Back on the document after choosing an image or a stamp (in the bar or in the file chooser), the frame of what is to
  be put showed where the pointer had last left the pages, until it moved. It now shows only where the pointer is.
- With Open Them in New Windows on, a PDF dropped on a window that was closed before it had the focus never opened,
  and an internal error was raised. It now opens in its new window.
- About lists Liberation Mono and iso-codes, which were missing, and THIRD-PARTY-NOTICES.md names every library
  Penfold uses: those included in the Flatpak and those of the GNOME runtime.

## 1.8.1 — 2026-12-18

### Fixed
- Saving after recognizing text broke the bookmarks the PDF already had: they led to another page, or nowhere. So
  did extracting and printing after it.
- When an unforeseen error kept a PDF from being opened, saved, extracted or printed, Penfold said nothing, and Save
  stayed grayed out after a failed save. It now says so (“Could not open…”, “Could not save…”), and it can be tried
  again.
- Quitting (Ctrl+Q) or opening another PDF (Ctrl+O, a recent one or one dropped on the window) with a text box being
  written lost what was written without asking. It now counts as a change, so they ask whether to save it.
- Ctrl+Q with a dialog open (Properties, for example) closed the window too when the dialog was closed, without
  asking, and the changes were lost. It now closes only the dialog, as Esc does, and the window stays.
- PDFs with flaws that some programs leave, which did not open before (and Penfold did not say so), now open: null
  annotations, stamps whose drawing has an impossible size, texts encoded wrong, dates with an impossible offset from
  UTC, text boxes with their font described wrong, and bookmarks leading to a broken destination.
- PDFs that could not be saved now can be: those with metadata that cannot be read (Properties now opens too), and
  those with a line or an arrow without its points, or a highlight without its text, whose color had been changed
  (they are now other annotations, whose color is not changed).
- Properties, the window of a signature and a comment’s conversation open even if the PDF has dates in the year 1 or
  9999, which some programs use to say “no date” or “never expires”. Such dates are shown as the PDF writes them.

## 1.8.1-beta.1 — 2026-12-17

### Fixed
- Saving after recognizing text keeps where the bookmarks lead; unforeseen errors on opening and saving are said; and
  quitting or opening another PDF no longer loses what is being written, nor closes the window with a dialog open.
- PDFs written wrong in ways some programs write them open, and can be saved.

## 1.8 — 2026-12-17

### Added
- Recognize Text (OCR), in the document menu and in the thumbnails’ menu: the whole document or some pages, in the
  language of the text, with Normal or High accuracy. Tesseract reads the scanned pages, and their text is put on them
  as invisible text, to select, copy, search and highlight it. Pages that already have text are skipped. A window shows
  the progress; cancelling keeps the pages already recognized, and Undo removes it all in one step.
- Before reading a page, Recognize Text turns it upright if it is upside down or on its side, and straightens it if
  it is a crooked scan, without changing its images.
- English and Spanish are included; More Languages downloads others (123 in all). High accuracy, for poor quality
  scans, downloads its file the first time.
- For these downloads, the Flatpak has network access (the details are in `docs/flatpak-permissions.md`); without it,
  what downloads is grayed out. Penfold connects to the internet only for these downloads, and only when asked to.

### Changed
- Properties lets the subject and the keywords be written even if the document does not have them; before, they
  could be changed but not added.
- About lists Tesseract, Leptonica and Tesseract’s models.
- In Spanish, the group of Extract Pages is named “Páginas a extraer”, like “Páginas a reconocer” in Recognize Text.
- New images in the README and in the software center.

### Fixed
- The slideshow (F5) could start with the page a little short of the screen.
- About lists lxml, a library the Flatpak has included since 1.0.

## 1.8-beta.2 — 2026-12-17

### Changed
- The README, the Flatpak permissions document and the software center card describe text recognition and the
  network access.

### Fixed
- The underline and the highlight of recognized text fit its letters, and the progress bar shows full before the
  window closes.

## 1.8-beta.1 — 2026-12-16

### Added
- The Flatpak recognizes text: it includes Tesseract, with English and Spanish, and may connect to the internet to
  download other languages, when asked to. About lists Tesseract, Leptonica, Tesseract’s models and lxml.

## 1.8-alpha.4 — 2026-12-15

### Added
- Properties lets the subject and the keywords be written even if the PDF does not have them.

## 1.8-alpha.3 — 2026-12-15

### Added
- Recognize Text downloads more languages (123 in all) and reads with high accuracy, for poor quality scans. Penfold
  connects to the internet only to download them, when asked to.

## 1.8-alpha.2 — 2026-12-15

### Added
- Recognize Text turns upright the pages upside down or on their side, and straightens crooked scans, before reading
  them.

## 1.8-alpha.1 — 2026-12-14

### Added
- Recognize Text (OCR), in the document menu and in the thumbnails’ menu: the text of scanned pages, in Spanish or
  English, read with Tesseract and put on them as invisible text, to select, copy, search and highlight it.

## 1.7 — 2026-12-13

### Added
- Digitally signed PDFs: a banner at the top says “Document with digital signatures. Changes are not allowed”.
  Everything that changes the document is grayed out, as with permissions, even with Respect Permissions off; printing,
  copying, Properties, extracting pages and opening and downloading attachments still work. Pages extracted from a
  signed PDF, or added to another document, come out without signatures.
- Signatures, a new view of the side panel, only in signed PDFs (and opened with View Signatures from the banner): one
  row per signature, in the order they were made. A click opens a window with what the signature says, under “This
  signature has not been checked”: who signs and when, the timestamp, the reason and the place, and the certificate
  details. Penfold does not check signatures.
- Properties: the title and the author can be written, and the subject and keywords if the PDF has them. They are
  applied when Properties closes, in one step of Undo, both in the document information and in its XMP metadata. They
  need Modify Content, and are grayed out in signed PDFs.
- Properties also shows the PDF/A conformance, the language and the fonts of the pages.
- Multimedia on the pages, as PDF 2.0 makes it: videos, sounds, 3D objects and Flash animations. They are listed in
  the Annotations view, in Other Types, with their icon and the name of their file, and are opened with the program
  the system uses for them (also with a double click), downloaded, locked and deleted from their menu. A sound is
  opened as a WAV file; 3D objects in PRC are only downloaded; those whose file is not inside the PDF cannot be opened
  or downloaded. Penfold neither plays nor makes them.

### Changed
- The name of a file attached to a page shows when the pointer rests on its icon.
- Saving updates the document's Modified date.
- Extracted pages are named after the document: “NAME_extracted.pdf”, and “NAME_extracted_01.pdf”… as separate pages.
- Extracting into a folder that already has files with the same names asks without a title or a list of names.
- The padlock and the permissions of Properties list what the document does not allow (“This document does not
  allow:”) with the names of the Protection and Initial View window, in its order.
- Preset names that Windows does not allow (CON, NUL, COM1…, or ending in a dot) are refused.

### Fixed
- Saving a signed PDF no longer breaks its signatures: it can no longer be changed, and Save As copies it as it is.
- XMP metadata that cannot be read is no longer emptied when saving: it is kept as it is, or written again from the
  document information if the document changed.
- A deleted annotation of a type the page renderer does not know (rich media, the way videos are made today) is no
  longer drawn until the document is opened again.

## 1.7-beta.3 — 2026-12-12

### Changed
- Extracted pages are named after the document, the padlock names permissions as the Protection window does, and 3D
  objects in PRC are only downloaded.

### Fixed
- XMP metadata that cannot be read is no longer emptied when saving.

## 1.7-beta.2 — 2026-12-12

### Added
- Sounds, 3D objects and Flash animations on the pages: listed with their icon, opened and downloaded, as videos.

### Fixed
- An annotation of a type the page renderer does not know (a video) is no longer drawn after it is deleted.

## 1.7-beta.1 — 2026-12-12

### Added
- Videos on the pages: listed as videos, opened and downloaded.

### Changed
- The name of a file attached to a page shows over its icon; preset names that Windows does not allow are refused.

## 1.7-alpha.3 — 2026-12-11

### Added
- Properties: writing the title and the author (and the subject and keywords a PDF has); the PDF/A conformance, the
  language and the fonts.

### Changed
- Saving says when the document was modified.

## 1.7-alpha.2 — 2026-12-11

### Added
- What the signatures of a signed PDF say, unchecked: a Signatures view in the side panel and a window for each one.

## 1.7-alpha.1 — 2026-12-11

### Fixed
- The signatures of a signed PDF are no longer broken when it is saved: it can no longer be changed, and Save As copies
  it as it is.

## 1.6 — 2026-12-11

### Added
- Attachments, a new view of the side panel (the paper clip): the files attached to a PDF, opened with the program the
  system uses for them (except programs and scripts, whose Open is grayed out), downloaded, added (several at once),
  renamed (F2) and deleted (Delete), from their menu or with the keys, with multiple selection and Undo. With none,
  “No attachments”.
- Files attached to a page, shown as an icon (a colored square with a paper clip): put with the new Attach File tool,
  in its own group of the annotation bar and hidden by default, and opened (also with a double click), downloaded,
  renamed, moved, recolored, locked and deleted from their menu. They are listed in Attachments, with their page, and
  in Annotations as File Attachment.
- The layout as three ticks of the document menu: Continuous, Two Pages and First Page Alone. Together they give one
  page at a time, continuous, two pages, and two pages continuous; with First Page Alone, the first page goes alone
  on the right and the rest in pairs, as in a printed book. Without Continuous the whole page is fitted; with it, the
  width.
- Full screen (F11, or the document menu): the window takes the whole monitor, with everything still in sight. F11,
  the menu or Esc leave it.
- Present as Slides (F5, or the document menu): the pages alone on black, filling the monitor, following the layout.
  The arrows, Space, Page Up and Page Down, a click and the wheel move between slides; Home and End go to the first
  and the last; Esc or F5 leave. Links work; nothing else changes the document.
- Respect Initial View, in Preferences (off by default): a PDF opens at the page, zoom, layout, side panel and full
  screen it asks for, as far as Penfold can show them. The page and zoom only the first time, if where the reader left
  it is remembered.

### Changed
- Protection and Initial View: clearer explanations of the passwords and of each permission; the blocks in a new order
  (General, Access Permissions, Initial View and Opening Password); Annotate and Fill In Forms is now called
  Annotate, and Separate Cover, First Page Alone. The panel of the initial view can be Not Set or None, and Layers is
  no longer offered.
- Merging PDFs and adding pages from a PDF bring its attachments too, and extracting pages takes the files attached
  to them.
- The empty Bookmarks and Annotations views say “No bookmarks” and “No annotations”.

## 1.6-beta.2 — 2026-12-10

### Changed
- Reworded explanations of the passwords and the initial view in Protection.

### Fixed
- One page at a time, the next page is shown from its top and the previous one from its end.
- Attached files open in the Flatpak.

## 1.6-beta.1 — 2026-12-10

### Added
- Respect Initial View, in Preferences: a PDF opens at the page, zoom, layout, side panel and full screen it asks for.

### Changed
- Clearer explanations of the passwords and permissions in Protection, and No bookmarks and No annotations in the
  empty panels.

## 1.6-alpha.3 — 2026-12-10

### Added
- The layout as three ticks of the document menu (Continuous, Two Pages and First Page Alone), full screen (F11) and
  Present as Slides (F5).

## 1.6-alpha.2 — 2026-12-10

### Added
- Files attached to a page, shown as an icon: put with the new Attach File tool, opened, downloaded, renamed, moved
  and deleted from their menu, and listed in the Attachments and Annotations views.

## 1.6-alpha.1 — 2026-12-09

### Added
- Attachments, a new view of the side panel: the files attached to a PDF, opened, downloaded, added, renamed and
  deleted.

### Changed
- Merging PDFs and adding pages from a PDF bring its attachments too.

## 1.5 — 2026-12-09

### Added
- Protection and Initial View, in the document menu (⋮): a window as GNOME’s Settings, with four blocks (General,
  Opening Password, Access Permissions and Initial View). Nothing changes until Apply, which is one edit, undone with
  Undo; the document is written when it is saved.
- General: a summary of what the PDF will have when applied (the passwords, what is allowed and not, and the initial
  view), updated with every change.
- Opening password: typed twice, and written with AES-256 encryption.
- Access permissions, with their own password, a switch each: print, print in high quality, modify content, copy or
  extract text and images, annotate and fill in forms, fill in forms, and assemble pages. A notice when the
  permissions password is empty or the same as the opening password.
- A PDF opened without its permissions password shows the protection grayed out, with Unlock, which asks for it.
- Initial view: the panel, full screen, the page and zoom to open at, the page layout (with a separate cover), hiding
  the reader controls, and showing the document title instead of the file name. Penfold writes it, but opens each
  document as the reader left it.
- Presets: save the passwords, permissions and initial view under a name, and load them into another document. A file
  each, which is passed to another computer by copying it; a button opens their folder in the file manager. Passwords
  are kept unencrypted, and saving one with passwords says so.

### Changed
- Saving a PDF with bookmarks no longer makes it open on them: Penfold keeps the initial view the PDF had, unless
  another one is chosen.

### Fixed
- The cursor sometimes did not reach the reply box of the Comment dialog.

## 1.5-beta.1 — 2026-12-08

### Added
- Presets in Protection and Initial View: save the passwords, permissions and initial view under a name, and load them
  into another document.

### Changed
- The Opening Password block says that the permissions password also opens the document.

## 1.5-alpha.2 — 2026-12-08

### Added
- Opening password and access permissions in Protection and Initial View.

### Changed
- The summary of the initial view calls the page to open at “Initial page”.

## 1.5-alpha.1 — 2026-12-08

### Added
- Protection and Initial View, in the document menu: choose what a PDF shows when it is opened.

### Changed
- Saving a PDF with bookmarks no longer makes it open on them.

## 1.4 — 2026-12-08

### Added
- Comments with replies, as other programs write them (a reply answers a comment or another reply). On the page, the
  icon of the comment alone; in the Annotations view, one row with how many replies it has under its text.
- Resting the pointer on a comment shows it whole with its replies, only to read: a card for the comment and for each
  reply (author, date, text), each reply under what it answers. It replaces the tooltip with the text of the comment.
  When they do not fit, the last line says that a double click opens the comment.
- Open Comment… in the menu of a comment (on the page and in the Annotations view), and a double click on its icon,
  open the Comment dialog: the comment and each reply whole, each reply under what it answers.
- Reply to the comment or to any reply from the dialog (Ctrl+Enter replies). The dialog grows while the reply is
  written; the reply takes the color of the comment, and its icon goes a step down a staircase, so that viewers that
  show each reply as an icon show every one.
- Change the text of your own comments and replies (and of those without an author), and delete one with its replies,
  from the menu of each card in the dialog. Undo and Redo, also while the dialog is open.
- Lock and Unlock in the menu of every annotation (above Delete) and in the menu of each card of the Comment dialog:
  both flags of the standard (Locked and LockedContents), one edit each, undone with Undo. An annotation of another
  program keeps the drawing its program made.
- A red lock after the author of each locked comment or reply (while the pointer rests on it and in the dialog), and
  after “Page N” in the Annotations view (also for a comment with a locked reply).

### Changed
- A comment goes with its replies: moving it, coloring it or deleting it takes them all, with one undo.
- Locks are respected in every annotation, also in those of other programs, and what a lock keeps from being done is
  grayed out: a locked annotation is not colored, moved, formatted, turned or deleted, nor its text changed; a comment
  with a locked reply is not moved or colored; and nothing is deleted with a locked reply under it. Anyone may still
  reply.
- Delete in the Annotations view keeps the locked annotations, and its notice says how many stayed.
- The notice of Delete says how many replies went with what was deleted.
- The text of a comment is no longer changed from its right-click menu, but in the Comment dialog.
- Comments are written with their pop-up window, where other viewers show their text and replies.
- Comments and replies are written with the title other programs show over them (“Comment”, in the language of the
  interface), instead of none.
- The comment icon has three lines of text inside its bubble, in the annotation bar, the Annotations view and on the
  page (also in the PDFs saved).

### Fixed
- Changing a comment of another program no longer breaks it: its replies, its lock and its marks are kept.
- The marks other programs add to a comment are no longer listed as empty comments.
- Changing an annotation of another program keeps its title.
- A PDF prepared for fast web viewing whose linearization data is broken opens, with all its pages in order (Penfold
  could not open it).

## 1.4-beta.2 — 2026-12-07

### Fixed
- The Comment dialog grows while a reply is written, so the comment answered stays in view.

## 1.4-beta.1 — 2026-12-07

### Changed
- Comments and their replies, called so everywhere, with a new icon and a title that other programs show.

### Fixed
- PDFs whose data for fast web viewing is broken open.

## 1.4-alpha.3 — 2026-12-07

### Added
- Lock and Unlock in the menu of every annotation and of each message of a conversation, with a red lock on what is
  locked.

### Changed
- Locked annotations, also those of other programs, have what their lock keeps from being done grayed out.

## 1.4-alpha.2 — 2026-12-07

### Added
- The Conversation dialog: a comment's conversation, to reply to any message and to change or delete one.

### Changed
- The text of a comment is changed in its conversation, no longer from its right-click menu.

## 1.4-alpha.1 — 2026-12-06

### Added
- Conversations in comments: they are kept whole when changed, shown as one comment, and read whole while the pointer
  rests on it.

## 1.3.0 — 2026-12-04

### Added
- The recent documents, in a drop-down list: from a clock at the top left of the welcome page, and from Recent in the
  main menu, just under Open. Each row shows the file name and, under it, its folder; a click opens the document, and
  the X of each row takes it out of the list without touching the file. A document that no longer exists says so and
  goes out of the list.
- A history of the documents opened most recently, with where each one was left, kept on the computer and never in
  the PDFs. Preferences end with a History group: Documents to Remember (10 by default, up to 20; 0 remembers none)
  and Clear History, which asks first.
- Open Them in New Windows, in the Documents group of Preferences (off by default). On, a PDF chosen in a window with
  a document opens in a new window, and the document stays in its own.
- In the Flatpak without access to the home folder (taken away with Flatseal, for example), documents could not be
  opened again after a restart, so everything of the history is greyed out, with a line in Preferences that says why.
  Nothing kept is lost: it comes back with the access, and Clear History can still clear it.

### Changed
- Remember Position and Start With Last Document move to the History group, under the number; with it at 0, they are
  greyed out. The last document is the first of the history.
- Reading positions are kept for as many documents as Documents to Remember says, instead of 200. The positions and
  the last document kept by earlier versions are not carried over.
- In the Flatpak, documents outside the home folder are not remembered: the permission to open them again ends when
  the computer restarts.
- Shorter names in Preferences: Respect Permissions and Remember Position.
- Sepia is no longer offered for the pages in night mode, for now: it does not look well with the dark interface.

### Fixed
- A PDF already open in a window was opened again in another one. Now that window comes to the front instead, from
  Recent, Open…, dropping it or Open With. When the desktop does not let it come forward, a notice says “This document
  is already open in another window”, with a Show button that brings it.

## 1.3.0-beta.4 — 2026-12-04

### Added
- In the Flatpak without access to the home folder (taken away with Flatseal, for example), documents could not be
  opened again after a restart, so everything of the history is greyed out: the clock of the welcome page, Recent, and
  in Preferences the number of documents to remember and the two options under it, with a line that says why. The last
  document does not open at start and documents open at their first page. Nothing kept is lost: it comes back with the
  access, and Clear History can still clear it.

### Changed
- Sepia is no longer offered for the pages in night mode, for now: it does not look well with the dark interface.

## 1.3.0-beta.3 — 2026-12-04

### Added
- Open Them in New Windows, in the Documents group of Preferences (off by default). On, a PDF chosen in a window with
  a document, from Recent, Open… or dropped on it, opens in a new window, asking nothing, and the document stays in its
  own. From the welcome page it opens in that same window. A password, or why a PDF cannot be opened, is asked or said
  in the window it was chosen in, and no empty window is left behind.

### Changed
- A PDF already open in a window is not opened twice: that window comes to the front instead, from Recent, Open…,
  dropping it or Open With. When the desktop does not let it come forward, a notice says “This document is already
  open in another window”, with a Show button that brings it.
- Shorter names in Preferences: Respect Permissions and Remember Position.

## 1.3.0-beta.2 — 2026-12-04

### Added
- The recent documents, in a drop-down list: from a clock at the top left of the welcome page, and from Recent in the
  main menu, just under Open. Each row shows the file name and, under it, its folder; a click opens the document in
  that window, and the X of each row takes it out of the list without touching the file. A document that no longer
  exists says so and goes out of the list. Without recent documents, the clock and Recent are greyed out.

## 1.3.0-beta.1 — 2026-12-03

### Added
- A history of the documents opened most recently, with where each one was left, kept on the computer and never in
  the PDFs. Preferences end with a History group: Documents to Remember (10 by default, up to 20; 0 remembers none)
  and Clear History, which asks first.

### Changed
- Remember Document Position and Start With Last Document move to the History group, under the number; with it at 0,
  they are greyed out. The last document is the first of the history.
- Reading positions are kept for as many documents as Documents to Remember says, instead of 200. The positions and
  the last document kept by earlier versions are not carried over.
- In the Flatpak, documents outside the home folder are not remembered: the permission to open them again ends when
  the computer restarts.

## 1.2.0 — 2026-12-02

### Added
- Night Mode, in the main menu or with Ctrl+I: the interface turns dark and the pages look as chosen in Preferences
  (dark gray by default, black or sepia), with their images as the pages, unchanged or dimmed. Only on the screen:
  saving, printing and extracting never change.
- Clouds: a Cloud tool in the annotation bar, drawn click by click, and Cloudy as a line style of rectangles, circles,
  polygons, text boxes and callouts. The clouds of other programs can be changed like the others.
- The tools of the annotation bar are chosen from a list behind its last button, three dots. By default, Squiggly
  Underline, Strike Through, Cloud, Polyline, Freehand and Stamp are left out of the bar.

### Changed
- The filter of the Annotations panel looks like a menu, with a tick for each group shown.
- The dark style of the system no longer changes the pages: they stay white until night mode is turned on.
- The three style circles of the main menu are gone: the interface follows the style of the system.
- The README shows clouds and night mode, with new screenshots, kept with all their colors.

### Fixed
- A stray line that sometimes appeared when a circle or a cloud was changed: a bug that had not been reproduced
  before.
- In dark style, the text box being written had light letters on its light background.

## 1.2.0-beta.3 — 2026-12-02

Third beta of Penfold 1.2: a night mode of its own.

### Added
- Night Mode, in the main menu or with Ctrl+I, for reading in the dark: the interface turns dark and the pages look as
  chosen in Preferences (dark gray by default, black or sepia, with their images). It is kept when Penfold is closed,
  applies to every window and is among the keyboard shortcuts.

### Changed
- The pages no longer turn dark with the dark style of the system: with a dark interface they stay white, as on paper,
  until night mode is turned on.
- The Dark Style group of Preferences is now Night Mode, and its Pages list no longer has Unchanged: to see the pages
  as they are, night mode is turned off.

### Removed
- The three style circles of the main menu: the interface always follows the style of the system, and night mode puts
  it in dark style.

## 1.2.0-beta.2 — 2026-12-02

Second beta of Penfold 1.2: polish after the first beta.

### Changed
- By default, the Cloud tool is left out of the annotation bar too, with Squiggly Underline, Strike Through,
  Polyline, Freehand and Stamp; it is in the list of the three dots. Who chose the tools before keeps the choice.

### Fixed
- When the zoom buttons rise above the annotation bar, the bar is centred, with the same space at each side, instead
  of touching the side panel.

## 1.2.0-beta.1 — 2026-12-02

First beta of Penfold 1.2: dark pages in dark style.

### Added
- A Dark Style group in Preferences chooses how the pages look while the app is in dark style: Unchanged, Black,
  Dark Gray (the default) or Sepia. Black and Dark Gray turn the lightness round and keep each color's hue; Sepia
  gives beige paper and brown text. In light style the pages are always as they are.
- Images, in the same group: the pictures of the pages can look the same as the pages (the default), unchanged or
  dimmed. A picture that covers almost all its page is taken as the page, so that a scanned page darkens too.
- The annotations, the thumbnails, the form fields and the text box being written take the look of the pages, and
  image annotations that of the images; the text selection, the matches of Find and the handles keep their colors.
  Only on the screen: saving, printing and extracting never change.

### Changed
- PDF pages are no longer always shown white: in dark style they follow the choice in Preferences.

### Fixed
- In dark style, the text box being written had light letters on its light background.

## 1.2.0-alpha.3 — 2026-12-02

Third alpha of Penfold 1.2: clouds.

### Added
- A Cloud tool in the annotation bar, after Polygon: a cloud is drawn as a polygon, clicking at each of its vertices,
  and its line is a row of small bumps round them, as other programs draw clouds. Its handles move each vertex, and
  its Format panel has its line width (the bumps grow with it), fill and opacity.
- Cloudy is a line style: the Line of rectangles, circles and polygons can be Solid, Dashed or Cloudy (a polygon with
  a cloudy line is a cloud, and back), and the Border of text boxes and callouts None, Solid or Cloudy. The bumps go
  round the shape or the box, outside it, and the box keeps its size.

### Changed
- Clouds, and rectangles, circles, text boxes and callouts with a cloudy border, made by other programs, can be
  changed like the others, taking Penfold's bumps, instead of only being moved.
- While the text of a callout is written, its line follows its box as it grows.

### Fixed
- A stray line that sometimes appeared when a circle or a cloud was changed, from a text box to it: a bug that had not
  been reproduced before.

## 1.2.0-alpha.2 — 2026-12-01

Second alpha of Penfold 1.2: choosing the tools of the annotation bar.

### Added
- A last button in the annotation bar, three dots, opens the list of its tools, by group, with the look of a menu:
  ticking or unticking a tool shows or hides it in the bar at once, and the list stays open. Select Text is always in
  the bar. The choice is remembered and shared by every window. A group with no tool shown leaves out its separator,
  and hiding the tool in use goes back to Select Text. Annotations of hidden types are still shown, edited, listed
  and printed, and H and U still work.

### Changed
- By default, Squiggly Underline, Strike Through, Polyline, Freehand and Stamp are left out of the bar.

## 1.2.0-alpha.1 — 2026-12-01

First alpha of Penfold 1.2: the filter of the Annotations panel, with the look of a menu.

### Changed
- The filter of the Annotations panel looks like a menu: each group is a row with a tick at its left while it is
  shown, instead of a check box. Like before, it stays open while groups are ticked or unticked; Esc or a click
  outside close it, and the arrow keys, Space and Enter work in it.

## 1.1.1 — 2026-12-01

Fixes and small improvements to Penfold 1.1.

### Changed
- Bookmark titles too long for the side panel take as many lines as they need, no longer cut with “…”, and every
  bookmark stands as far from the next, whatever its number of lines.
- A PDF whose permissions are ignored (“Respect Document Permissions” off) has a gray open lock in front of its title,
  whose tooltip lists them and says they have been ignored as set in Preferences. The tooltip of both locks starts with
  “This document has the following access permissions:”.
- The question about unsaved changes no longer names the file in its heading: “Save Changes?”, then “The document
  contains unsaved changes. If you don’t save them, they will be permanently lost.” The window behind names it.
- New icons for highlights, a letter a on a block, like underlines and strikethroughs show a letter a (it was a
  pencil, as the button that shows the annotation bar), and for polygons, an irregular shape (it was a regular
  pentagon).

### Fixed
- The question about unsaved changes of a file with a long name no longer makes GTK warn “Trying to measure GtkLabel…”
  in the terminal.
- Opening another PDF with the pointer on a page the new one does not have could write an error (`IndexError`) in the
  terminal.

## 1.1.0 — 2026-11-30

Second stable version of Penfold: new kinds of annotations, images and stamps, and editing the annotations of other
programs without a warning. Its alphas, beta and release candidate are listed below. Compared with 1.0, it brings:

- Squiggly underlines and freehand drawings.
- Images from files (JPEG, PNG, WebP, GIF, BMP and TIFF), which can be resized and turned.
- Eight stamps (Approved, Final, Received, Paid, Draft, For Comment, Not Approved and Confidential), each of which can
  be changed for another.
- Polylines and polygons, drawn click by click and reshaped vertex by vertex.
- Callouts: text boxes with a line that points at something.
- A new group of annotations, Images and Stamps, in the annotation bar, the filter, the side panel and printing.
- Annotations made in other programs are changed without a warning, taking Penfold’s look, which Undo gives back.
  Highlighter marks stay highlighters, and text boxes keep a white background and their Arial or Courier New letters;
  clouds and measures can only be moved or deleted.

### Changed
- Penfold is described as a PDF reader that also annotates documents, fills in forms and organizes their pages, no
  longer as a simple one. The README lists what can be done with bookmarks and annotations, and shows the new tools.

## 1.1.0-rc.1 — 2026-11-29

First release candidate of Penfold 1.1: fixes found in the first beta.

### Changed
- A new callout’s box is 130 points wide, narrower than a text box’s (200).

### Fixed
- An image or a stamp with a low opacity is no longer almost invisible in some viewers: it is made faint once, not
  again in each drawing nested inside it.
- A dimension line of another program drawn away from the points it measures is picked where it draws its line, not
  only at its ends.
- With a large zoom, opening a menu on the page (such as the right-click menu) no longer makes the page jump to its
  middle.
- The side panel can no longer grow so wide that the annotation bar is cut: it leaves room for the bar, shown or not.

## 1.1.0-beta.1 — 2026-11-29

First beta of Penfold 1.1: editing the annotations of other programs without a warning.

### Added
- Text boxes and callouts of other programs in Arial or Helvetica are drawn in Liberation Sans, and those in Courier
  New or Courier, as a typewriter’s, in Liberation Mono, the twins with the same measures; they keep their font when
  changed. A typewriter’s box, just round its text, grows when Penfold first draws it, so that its text keeps its place
  and its lines.
- Highlighter marks of other programs (a rectangle or a freehand drawing made with a highlighter pen) stay
  highlighters: listed as highlights, and drawn with their color multiplied over the page, so the text under them stays
  as dark as it was. Format has Opacity for the rectangle, and Line Width and Opacity for the freehand drawing.
- An annotation moved without handles (a comment, a cloud, a measure, a stamp without its drawing) shows a frame a
  little outside it while it is moved, and is dragged from anywhere inside the frame.

### Changed
- The Background of text boxes and callouts in Format is a choice: Faint (as new ones are made), White or None; it was
  on or off. One of another program with a white background keeps it.
- Annotations of other programs are changed without a warning, and have handles from the start: what Penfold does not
  imitate (another arrowhead, border style, fill, font or comment icon, rich text) takes Penfold’s look, and Undo gives
  theirs back. “Change This Annotation?” is gone.
- Clouds and measures of other programs (a cloudy border; a dimension line, perimeter or area) are only moved or
  deleted: their colors, Edit Text… and Format… are grayed out, and the menu says Move.

### Fixed
- A text box of another program with its color in its default appearance (`/DA`) and its background in `/C` is read
  with its own color, not white.
- Rectangles, circles and text boxes of other programs with inner margins (`/RD`, as InDesign writes them) are drawn
  where they were when changed.
- A highlighter’s freehand drawing of another program no longer covers the text under it when changed.

## 1.1.0-alpha.7 — 2026-11-29

Seventh alpha of Penfold 1.1: callouts.

### Added
- Callout, after Text Box in the annotation bar: a text box with a line that points at something, ending in an open
  arrowhead. It is put with three clicks: its tip, its knee, and where its line joins its box, which goes beyond, away
  from the knee; then its text is written in the box, as in a text box. Esc cancels it and Backspace takes away the
  last click. Its box looks like a text box’s; its line is 1 pt wide, in its color, and joins the middle of the side of
  the box that faces the knee.
- Callouts are saved as the standard keeps them (`/FreeText` with `/IT /FreeTextCallout`, their line in `/CL`, their
  box in `/RD`, an open arrowhead in `/LE`) with their own drawing, so every viewer shows them alike.
- Callouts can be edited like text boxes: color, Edit Text…, Format… (letter size, background, border), Move and
  Reshape (a handle at the tip and at the knee of its line, and one on each side of its box; dragging the box or the
  line moves it whole) and Delete. When the box grows with its text, its line follows it.
- Callouts made in other programs are understood: their line, their knee (one without it gets it in the middle) and
  their color, also when it is in their default appearance. One whose arrowhead, font or background Penfold cannot
  draw is warned of before it is drawn again, and is then as tall as its text needs.
- Callouts are listed in Text Elements, with an icon of their own.

### Fixed
- A callout made in another program no longer loses its line and its arrowhead when it is changed.

## 1.1.0-alpha.6 — 2026-11-28

Sixth alpha of Penfold 1.1: polygons.

### Added
- Polygon, after Circle in the annotation bar: drawn click by click, like a polyline, but seen closed as it is drawn.
  A double click, Enter or a click on its first vertex finishes it; Esc cancels it and Backspace takes away the last
  vertex. It needs three vertices at least. New ones are 1 pt wide and hollow.
- Polygons are saved as the standard keeps them (`/Polygon`, with their vertices in `/Vertices`), with round corners,
  their fill (`/IC`) and their own drawing, so every viewer shows them alike.
- Polygons can be edited like rectangles: color, Format… (line width, solid or dashed line, fill, opacity), Move and
  Reshape (a handle on each vertex, which moves only that vertex; dragging the line, or the inside of a filled one,
  moves it whole) and Delete, also those made in other programs. One that measures, or has a cloudy border or a fill
  of another color, is warned of before Penfold draws it again.
- Polygons are listed in Shapes, with an icon of their own.

### Changed
- The second click of a double click no longer starts a polyline when none is being drawn.

## 1.1.0-alpha.5 — 2026-11-28

Fifth alpha of Penfold 1.1: polylines.

### Added
- Polyline, between Arrow and Freehand in the annotation bar: drawn click by click, a vertex at each, with a stretch
  of line that follows the pointer from the last one. A double click or Enter finishes it, Esc cancels it and
  Backspace takes away the last vertex. New ones are 1 pt wide, without arrowheads.
- Polylines are saved as the standard keeps them (`/PolyLine`, with their vertices in `/Vertices`), with round corners
  and their own drawing, so every viewer shows them alike.
- Polylines can be edited like arrows: color, Format… (line width, solid or dashed line, arrowheads at the end or at
  both ends, opacity), Move and Reshape (a handle on each vertex, which moves only that vertex; dragging the line moves
  it whole) and Delete, also those made in other programs. One that measures (a dimension line) is warned of before
  Penfold draws it again, since its measure would be lost.
- Polylines are listed in Shapes, with an icon of their own.

## 1.1.0-alpha.4 — 2026-11-28

Fourth alpha of Penfold 1.1: stamps.

### Added
- Stamp, after Image in the annotation bar: it opens a menu with eight stamps in three groups by their color (green:
  Approved, Final, Received, Paid; blue: Draft, For Comment; red: Not Approved, Confidential). A thin frame as big as
  the stamp chosen follows the pointer, and a click puts it there; then the tool chosen before comes back.
- Penfold's stamps look like a rubber stamp: a double rounded border, a faint background that lets what is under it
  show, and the word in capitals, in the interface's language, upright as the page is seen. They are saved with their
  drawing, the letters inside, so every viewer shows them alike, and with their name (`/Name`).
- Stamps can be edited: opacity, Move and Resize (they keep their proportion), Change Stamp (another of the eight,
  keeping its centre and its height) and Delete, also those made in other programs, which keep their own drawing
  until changed for one of Penfold's. One without a drawing of its own can only be moved, or changed.
- Stamps are listed in Images and Stamps, with an icon of their own and which stamp each is.

### Changed
- Image: a click puts the image as big as the frame shows it, as soon as the button is pressed; dragging no longer
  changes its size (Move and Resize does, once it is put).

## 1.1.0-alpha.3 — 2026-11-27

Third alpha of Penfold 1.1: images.

### Added
- Image, in a group of its own in the annotation bar, before the color: it asks for the file (JPEG, PNG, WebP, GIF,
  BMP or TIFF); then a thin frame as big as the image follows the pointer, and a click puts the image there, or a
  drag frames it keeping its proportion. An image bigger than the page is shrunk to fit inside a margin of an inch.
  Then the tool chosen before comes back.
- Images are saved as stamps with the image as their drawing (`/IT /StampImage`): a JPEG goes in as it is, the
  others without loss and with their transparency. A photo is seen as its EXIF orientation says, and an image is
  upright as the page is seen.
- Images can be edited: opacity, Move and Resize (they keep their proportion), Rotate Left and Rotate Right, and
  Delete, also those made in other programs (stamps whose drawing is an image).
- A new group of annotations, Images and Stamps, in the side panel's filter and lists and when printing. Stamps that
  are not images are listed with the other types, for now.

## 1.1.0-alpha.2 — 2026-11-27

Second alpha of Penfold 1.1: freehand drawings.

### Added
- Freehand, in the annotation bar after Arrow: dragging draws a stroke that follows the pointer, 2 pt wide, smoothed
  a little when the mouse is released. Each stroke is an annotation of its own, so Undo takes away the last one.
- Freehand drawings can be edited like the shapes: color, line width, opacity, Move and Resize (the strokes stretch
  while the line keeps its width) and Delete, also those made in other programs.

## 1.1.0-alpha.1 — 2026-11-27

First alpha of Penfold 1.1: squiggly underlines.

### Added
- Squiggly Underline, in the annotation bar right after Underline: it marks the selected text with a zigzag under each
  line, and works like Underline.
- Squiggly underlines made in other programs can be edited like those made in Penfold: color, opacity, Adjust Ends
  and Delete.

## 1.0.0 — 2026-11-26

First stable version of Penfold 1.0, a native GNOME app (GTK 4 and libadwaita, written in Python) that replaces the web
and Electron app of 0.6. Its alphas, betas and release candidate are listed below. Compared with 0.6, it also brings:

- Undo and redo of every change.
- Find, in the side panel, and page labels.
- Editing annotations, also those made in other programs: color, text, format, position and size.
- Right-click menus for pages, bookmarks and annotations.
- PDFs with passwords and permissions, which can be used and saved.
- Preferences, the document's properties, and choosing which annotations to print.

### Changed
- The README explains why Penfold can read and write the home folder and how to turn that off, and says that the app
  does not update itself.

## 1.0.0-rc.1 — 2026-11-25

Release candidate of Penfold 1.0: Extract in the thumbnail menu, faster bookmarks and small fixes.

### Added
- Extract…, in the right-click menu of the selected pages in the thumbnail view.

### Changed
- The Author row of Preferences is the entry itself, with its title always small on top.
- Extract Pages explains which pages to write with an example.
- The tooltip of the lock leaves an empty line between its heading and the list of permissions.
- The README says which elements are edited with the right mouse button.
- The specification and the document on working with AI describe Penfold as it is now.
- The web and Electron app of 0.6 is no longer in the repository; it stays in its history and in the `v0.6.0` tag.

### Fixed
- Collapse All and Expand All take a fraction of a second with thousands of bookmarks, instead of seconds, and show
  the list from its beginning.
- Esc closes Find and, if Find showed the hidden side panel, hides it again.

## 1.0.0-beta.2 — 2026-11-25

Second beta of Penfold 1.0: Donate in the main menu, new icons, a lighter annotation bar, and the Flatpak in Spanish
too.

### Added
- Donate, in the main menu above About Penfold, opens Penfold's page on Ko-fi; the listing in GNOME Software links to
  it too, and the README has a Support Penfold section.

### Changed
- Bookmarks have two buttons, Collapse All and Expand All, instead of one that did either; each is greyed out while
  there is nothing for it to do.
- New icons for text boxes (a letter A in a box) and for Collapse All and Expand All.
- The annotation bar is grey, light or dark as the style, with a thin edge and a soft shadow, instead of dark.
- A PDF with bookmarks opens with the Bookmarks view in sight, and one without them with Pages.
- About Penfold shows the website first, without a description.
- New screenshots in the README.

### Fixed
- The Flatpak bundle was only in English: it now carries its translations.

## 1.0.0-beta.1 — 2026-11-25

First beta of Penfold 1.0: the final icons, new preferences to open documents where they were left, the document's
properties, and the annotations shown in the thumbnails.

### Added
- Preferences: Show Annotation Bar at Start, Remember Document Position (page and zoom of each document, on by
  default) and Start With the Last Document.
- Properties…, the last item of the document menu, to read only: title, author, subject and keywords; file name,
  folder and size; pages, page size and PDF version; dates, creator and producer; password and permissions.
- The thumbnails show the annotations of their pages, kept up to date while annotating.
- The Keyboard Shortcuts window lists every key, with the Find group and a new Side panel group.
- About lists every library Penfold uses, with its license, and the author of the icons.
- Screen readers name the rows of Bookmarks, Annotations and Find, the thumbnails, Find's box and the Color button.

### Changed
- The final icons, for the app and for the tools, fit and annotations.
- The welcome page says “Penfold”, and Annotations starts with every group shown.
- Bookmarks have four colours of their own (red, orange, green and blue) that can be read in the light and dark
  styles. The bookmark of the section being read, and the annotations of the page being read, are marked with a line
  in the accent colour on their left, instead of a background.
- Reshape is called Adjust Ends on highlights, underlines and strikethroughs, and their handles are drops off the
  first and last letters.
- The edge between the side panel and the document is highlighted while the pointer is on it or it is dragged.
- When the annotation bar and the zoom buttons do not fit side by side, the zoom buttons go up above the bar.
- Printing a document without annotations goes straight to the print dialogue.
- The Menu key opens the menu of Annotations from anywhere, as in Pages and Bookmarks.
- Preferences: the author is an entry that shows the default name when empty, with fewer explanations.
- Only comments show their text in a tooltip, cut after 10 lines or 500 characters.
- The listing in GNOME Software and the README describe Penfold 1.0, with new screenshots.
- The Flatpak can read and write the home folder, so the last document and each position are remembered after a
  restart too.

### Fixed
- The installed Flatpak did not start (a library pikepdf needs was left out).
- Undoing pages added took away the pages but not the notice.
- After deleting the last thumbnails with Delete, the focus jumped to the first page.
- Editing a bookmark in sight scrolled the list back to the top.
- A match in the middle of a word showed its sentence with spaces around the match in Find.

## 1.0.0-alpha.12 — 2026-11-24

Twelfth preview of Penfold 1.0: pages and bookmarks are edited from a menu, a right click away, as annotations are.

### Added
- A right click on a thumbnail (or a long press, the Menu key or Shift+F10) opens the menu of the pages selected:
  Rotate Left, Rotate Right, Rotate 180° (new) and Delete. A thumbnail not selected is selected alone first.
- A right click on a bookmark opens the menu of the bookmarks selected: the eight colours (the bookmarks’ own with a
  ring), Bold and Italic (ticked when all of them have it), Clear Formatting, Rename… (F2), Point to the Current Page,
  Increase Indent, Decrease Indent and Delete. What cannot be done is greyed out; a PDF that does not allow changing
  its pages or bookmarks shows the menus greyed out.
- While pages or bookmarks are selected, a counter floats at the bottom of the list, with the look of a toast:
  “3 selected”.
- F2 renames the bookmark selected, and the Menu key opens the menu of the pages or bookmarks selected, wherever the
  focus is, while their view is shown.

### Changed
- The bars at the bottom of Pages and Bookmarks, and the Format panel of the bookmarks, are gone: their menus do what
  they did.
- The dialogue to change the text of a bookmark is called Rename.

## 1.0.0-alpha.11 — 2026-11-23

Eleventh preview of Penfold 1.0: annotations are moved and resized on the page, with handles.

### Added
- Move and Resize, in the menu of an annotation (Move for comments, whose size is fixed), also from the Annotations
  panel. The annotation shows its handles over a thin frame: dragging a handle changes its size, dragging the
  annotation moves it, inside its page. Enter or a click outside accept the change, Esc cancels it, and one undo takes
  it back.
- Rectangles and circles have a handle at each corner; arrows one at each end.
- Text boxes have a handle at each side, which changes only their width: the text is laid out again as the handle is
  dragged, and the box grows or shrinks to it.
- Highlights, underlines and strikethroughs have a handle where they start and one where they end, which cover more
  or less text, letter by letter; the item is greyed out where there is no text under them.
- Annotations made with other programs are moved keeping the drawing their program made, on the screen and when
  saving. They are resized only if Penfold can draw all of their look again; otherwise their menu has Move.

### Fixed
- Saving, printing, extracting, editing the pages or closing first accept what is being edited on the page: a move
  not accepted yet, or a text box being written, were left out of the file saved.

## 1.0.0-alpha.10 — 2026-11-23

Tenth preview of Penfold 1.0: annotations are edited from their menu, a right click away, also those made with other
programs.

### Added
- A right click on an annotation (or a long press) opens its menu, and outlines it: the six colours at the top, the
  annotation’s own with a ring, then Edit Text…, Format… and Delete, as its type has them. A left click still only
  selects text, also over a highlight. Annotations of types Penfold does not make only have Delete; a PDF that does
  not allow annotating shows the menu greyed out.
- A colour of the menu changes the annotation at once. Delete deletes it without asking, with a toast to undo it.
- Edit Text… opens a comment’s popover with its text, and writes a text box’s text on the page, with its format; the
  box keeps where its text starts and its width, and grows or shrinks to the text.
- Format… opens a panel beside the annotation, with its colours and the rows of its type: opacity for marks on text;
  line width (thin, medium, thick), solid or dashed line, a soft fill and opacity for rectangles and circles; the same
  and arrowheads (at the end, at both ends or none) for arrows; letter size, background and border for text boxes.
  Every change shows at once, and all of them are undone as one.
- Annotations made with other programs, of the types Penfold makes, are edited too: Penfold reads their look, name and
  dates, keeps what is not changed, and warns before changing one whose look it cannot draw again (a cloudy border, a
  closed arrowhead, another font or background colour). Until changed, they are drawn as their program made them.
- The Annotations panel: rows are selected and unselected as in Pages and Bookmarks; a right click on a row, the Menu
  key or Shift+F10 open the menu of its annotation, the document going to it; Delete deletes the rows selected.
- Annotations deleted or changed are taken out of their pages when saving, printing or extracting, with the pop-up
  windows of their notes.

### Fixed
- The group headings of the Annotations panel count the annotations left after an edit.

## 1.0.0-alpha.9 — 2026-11-22

Ninth preview of Penfold 1.0: annotations are made, with the pencil’s floating bar, and saved as the PDF standard asks.

### Added
- The pencil shows a floating bar at the bottom of the document, with the look of the zoom buttons: Select Text, then
  the tools by group (highlight, underline, strike through · rectangle, circle, arrow · comment, text box) and the
  colour, whose palette of six circles opens above it and closes on choosing. A tool stays chosen until another one is,
  or Esc; hiding the bar goes back to Select Text. Toasts rise above the bar.
- Highlight, underline and strike through mark the text selected when the mouse is released, one mark per line,
  fitted to the characters; a selection over several pages makes one mark on each, undone together. H and U mark the
  text selected without changing the tool, or else choose their tool. Text can be marked even in a PDF that does not
  let it be copied.
- Rectangles, circles and arrows are drawn by dragging, shown while dragging and kept inside the page.
- A comment is placed with a click: its speech bubble shows there, and its text is written in a popover below it
  (Enter, a new line; Ctrl+Enter, apply; Esc, cancel). Its text shows when the pointer is over it.
- A text box is written on the page, in a box that grows with the text: a drag sets its width, a click gives it the
  usual width; Ctrl+Enter or a click outside apply, Esc cancels. Its font, Liberation Sans 11 pt, goes inside the PDF
  with only the characters used, and characters it lacks are taken from other fonts of the system: any text shows
  everywhere, and the lines break as they did while writing.
- Every annotation made can be undone and redone; its author is the one in Preferences (empty: “Penfold”).
- Annotations are saved with their own drawing and every entry of the PDF standard (colour, opacity, border, unique
  name, dates, texts in UTF-16…), so any viewer shows them as Penfold does and any editor can change them. Comments
  stay upright on turned pages. Saving, printing and extracting write them.
- With any tool but Select Text, the mouse goes through form fields to the page.
- A PDF that does not allow annotating has the pencil greyed out.
- The Keyboard Shortcuts window lists the annotation keys first: H, U and Esc.

### Changed
- Annotations are grouped in four groups everywhere: text highlights, shapes, text elements and, new, other types.
  The Annotations panel lists them in those four sections, with the icon of each type on its row, and its filter is a
  popover with a box for each group, which stays open while choosing. The print dialogue has a fourth switch.
- Annotations of turned or cropped pages are placed as they are shown, like form fields.

## 1.0.0-alpha.8 — 2026-11-22

Eighth preview of Penfold 1.0: Preferences, the choice of a light or dark style, and PDFs with an open password.

### Added
- Preferences (in the main menu, Ctrl+,): the author name of new annotations (empty: “Penfold”) and “Respect Document
  Permissions”, on by default. Every change is kept at once.
- With “Respect Document Permissions” off, the permissions of a PDF are ignored: no lock and every tool, at once in
  every window. Files are still saved keeping their permissions, and PDFs that deny assembling can be merged or have
  their pages added to another document; the result has no permissions.
- Three circles at the top of the main menu choose the style: follow the system (the default), light or dark. The
  pages of the PDF keep their colours.
- PDFs with an open password ask for it when they are opened, however that is done; a wrong password asks again.
  Penfold does not remember it. Saving, Save As and extracting keep both passwords and the permissions.
- A PDF opened with its owner password allows everything, with no lock.
- PDFs with an open password can be merged or have their pages added to another document, asking for the password;
  the result has none.

### Changed
- “Restrictions” are now called user access permissions, as in the PDF standard. The lock’s tooltip lists them and
  says they can be ignored in Preferences.
- Only its permissions stop a PDF from being merged or having its pages added: an encrypted PDF that allows assembling
  no longer counts as protected.

## 1.0.0-alpha.7 — 2026-11-21

Seventh preview of Penfold 1.0: forms are filled in and saved, the document is printed choosing which annotations go
on paper, and PDFs with restrictions can be used as far as they allow, and saved.

### Added
- Form fields can be filled in on the pages: text (with the maximum length, password, alignment and font size of the
  PDF), checkboxes, radio buttons, dropdowns (also those that let you write) and lists of one or several options.
  Each field shows its value in every place it appears; push buttons and signatures are not filled in. Every change
  can be undone, and typing in a field is undone at once.
- Save writes only the fields that changed, and the form stays editable in other viewers; a field that cannot be
  written does not stop the save and is reported. Extracted pages keep their values.
- Save As offers to flatten the form of a PDF that has one: the data becomes part of the page in a copy named
  “…_flattened.pdf”, and the document keeps its own file and changes.
- Print (Ctrl+P) first asks which annotations go on paper — text highlights, shapes and text elements, all on — and
  then opens the system’s print dialogue. Form values are always printed.
- A PDF with restrictions shows a red lock before its title; its tooltip says what the PDF does not allow.

### Changed
- PDFs with restrictions (encrypted without an open password) are no longer read-only: every tool the PDF allows
  works, the rest is greyed out, and saving keeps the encryption and the permissions. They open without a notice and
  without a banner, and their changes are saved like any others. Ctrl+P says when a PDF does not allow printing.
- Alerts with a single button answer both Enter and Esc.

## 1.0.0-alpha.6 — 2026-11-21

Sixth preview of Penfold 1.0: bookmarks can be edited, and every change can be undone.

### Added
- Add, in the Bookmarks view: a bookmark titled with the text selected in the document, at the page where the selection
  starts; with no text selected, it asks for a title, proposing “Page N” with the label of the current page. The new
  bookmark goes in page order and is selected.
- With bookmarks selected in the Bookmarks view, a bar at the bottom formats them, points one to the current page,
  edits the text of one, decreases or increases their indent, and deletes them (also with the Delete key, with a
  notice to undo it). What cannot be done with the bookmarks selected is greyed out.
- Format opens a panel with Bold, Italic, the eight bookmark colours as a row of circles, and Clear Formatting; it
  shows the style the bookmarks selected share.
- Bookmarks can be dragged before, after or inside another, several at once if the one dragged is selected; a line or
  a highlighted row shows where they will go, and the list scrolls near its edges.

### Changed
- Unlike 0.6, bookmarks that lead nowhere do not decide where a new bookmark goes, and the hover and editing menus of
  each row are gone: everything is in the bar at the bottom.

## 1.0.0-alpha.5 — 2026-11-21

Fifth preview of Penfold 1.0: pages from other PDFs. Pages can be added, extracted and merged.

### Added
- Add, in the Pages view: the pages of another PDF, or a blank page (A4, Letter, A5 or A3), at the start, at the end or
  after a page. With pages selected it proposes the place after the last of them; in a PDF with page labels it shows
  the label of the page chosen. The pages keep their labels and annotations, and the PDF's bookmarks come under a new,
  unfolded bookmark named after the file.
- Extract, in the Pages view: the pages written as a list such as “1, 5, 10-12, 56-”, starting with the selected ones,
  into one file or one per page, in a folder chosen. A name already in the folder can be overwritten or the new file
  renamed. The pages can be deleted afterwards, with Undo. The files keep their pages as they are, with their
  annotations and the bookmarks that lead to them.
- Merge PDFs, in the main menu and on the welcome page: a list of files, added with a button or dropped on it,
  reordered by dragging and removed; protected PDFs are shown in red and left out. It can create a bookmark for each
  file and keep the files' own bookmarks. The merged document opens unsaved, and Save asks where to save it.
- Dropping several PDFs on a window, or opening several with Penfold at once, opens Merge PDFs with them.
- The form fields of added or merged pages join the document's form; a name already used gets a number (“name_2”).
- A click in an empty part of the Pages or Bookmarks list, or Esc, clears the selection.

### Changed
- Unlike 0.6, Extract no longer offers to remove bookmarks and annotations from the files: they can be removed from
  the extracted file afterwards, as wanted.

## 1.0.0-alpha.4 — 2026-11-20

Fourth preview of Penfold 1.0: the first edits. Pages can be turned, deleted and reordered, every edit can be undone,
and the PDF can be saved.

### Added
- Undo and Redo, in the document header and with Ctrl+Z and Shift+Ctrl+Z; greyed out when there is nothing to undo
  or redo.
- With pages selected in the Pages view, a bar at the bottom says how many and turns them left or right or deletes
  them (also with the Delete key). Deleting asks nothing: a notice offers to undo it. Every page cannot be deleted.
- Thumbnails can be dragged to reorder the pages, several at once if they are selected; a line shows where they will
  go, and the list scrolls while dragging near its edges.
- Save (Ctrl+S) and Save As… (Shift+Ctrl+S) in the document menu. The PDF is changed, not rebuilt: what Penfold does
  not edit is kept as it was. Page labels follow their pages, bookmarks keep their destinations, style and unfolded
  state, and the form fields of deleted pages are removed. The file is written next to the original, checked, and
  only then put in its place, so a failure never damages it.
- A “• ” in front of the title while there are unsaved changes; undoing back to the saved state removes it.
- Closing a window, quitting, opening another PDF or dropping one on the window with unsaved changes asks first: Save,
  Discard or Cancel.

### Changed
- Bookmarks, annotations, the thumbnails and Find follow the pages to their new place and turn; links and text
  selection work on turned pages.

### Fixed
- Penfold could stop now and then with a memory error while drawing pages.

## 1.0.0-alpha.3 — 2026-11-19

Third preview of Penfold 1.0: the side panel, to find your way around a PDF. Nothing can be changed or saved yet.

### Added
- Side panel, opened by itself with a PDF and shown or hidden with F9. Its edge can be dragged and its width is
  remembered; it always leaves the document room, and goes over the document in narrow windows. The main menu moves
  to the document header while the panel is hidden.
- Pages: thumbnails with their page labels and a size of their own. Ctrl and the mouse wheel over them (or Ctrl++ and
  Ctrl+− while they have the focus) make them larger or smaller, and the size is remembered; the panel shows as many
  columns as fit. Every page sits in the same cell, so an A3 looks like an A4 and landscape pages are centred. The
  page being read is marked, with a soft box over the part shown in the document.
- Bookmarks: the outline with its bold, italic and colour, unfolded as the PDF says, and Expand or Collapse All.
- Annotations: grouped by type with a count, with the page, the author (or “External”) and the text, next to a line
  in the annotation's colour; a filter chooses the types shown (Comments and Text Boxes by default, as in 0.6).
- Bookmarks and Annotations follow the reading: the section or the annotations of the page being read are marked.
- Find (Ctrl+F): a list of every match, which fills while the PDF is searched, with the sentence around each one.
  Case, accents and line breaks do not matter; Enter, Ctrl+G and Shift+Ctrl+G move between matches, highlighted on
  the pages, and Esc goes back to the previous view.
- A click on a thumbnail, a bookmark, an annotation or a match goes there.

### Changed
- The page box is narrower and selects the page when entering it, so typing replaces it.
- Large PDFs stay smooth: searching 800 pages takes a few seconds without freezing the window, and hundreds of
  annotations are listed at once.

## 1.0.0-alpha.2 — 2026-11-18

Second preview of Penfold 1.0: it works as a PDF viewer. Nothing can be changed or saved yet.

### Added
- Open a PDF with the Open button, Ctrl+O, Open With in the file manager, the command line or by dropping it on the
  window. Each PDF from the desktop opens in an empty window, or in a new one.
- Continuous scrolling and Two Pages (in pairs: 1-2, 3-4…), from the document menu (⋮).
- Zoom from 30 % to 400 % with the round floating buttons (Fit Width, Whole Page, Zoom In, Zoom Out), Ctrl++, Ctrl+−
  and Ctrl+0. It fits the width on opening and when the window gets wider or narrower. New: Ctrl and the mouse wheel
  zoom around the pointer.
- Document header with the PDF's title and file name, and the page box with the PDF's own page labels, as in
  “ix (11 of 800)”. Page Down, Page Up, Ctrl+Home, Ctrl+End, Ctrl+L and the arrow keys move around.
- Internal links go to their destination, with its height on the top third of the viewer; web links open in the
  browser.
- Select text with the mouse, also across pages (double click: a word; triple click: a line), and copy it with Ctrl+C.
- Everything in the PDF is shown as Poppler draws it, including annotations made with other programs and forms.
- Protected PDFs open with a notice and a fixed banner; PDFs that need a password are not opened, with a message.
- The window remembers its size with a document; New Window also in the dock's menu; Ctrl+W and Ctrl+Q.
- Pages are drawn in the background, only the visible ones and those near them: large PDFs scroll smoothly.

## 1.0.0-alpha.1 — 2026-11-18

First preview of Penfold 1.0, a native GNOME app (Python, GTK 4 and libadwaita) that replaces the web and Electron
version. It is incomplete on purpose: it only shows the foundations, and it cannot open PDFs yet.

### Added
- Welcome window with Open… and Merge… (both greyed out until they work), in light and dark mode.
- Main menu (☰): Keyboard Shortcuts (also Ctrl+?) and About Penfold work; Open, Merge PDFs and New Window are greyed
  out for now.
- English and Spanish.
- Entry in the applications menu, AppStream card for GNOME Software, and a Flatpak package with minimum permissions.
- Automatic checks (Ruff, mypy and pytest) and the Flatpak build on GitHub Actions.

## 0.6.0 — 2026-11-17

### Added
- Keyboard shortcuts: Ctrl+O open, Ctrl+S save, Ctrl+Shift+S save as, Ctrl+G / Ctrl+Shift+G next / previous result,
  Ctrl++ / Ctrl+− / Ctrl+0 zoom, F9 side panel, Page Down / Page Up, Ctrl+Home / Ctrl+End and Ctrl+L to move around.
  Delete deletes the selected pages or bookmarks (asking first). H and U highlight or underline the selected text (with
  nothing selected they choose the tool), and Esc goes back to the text selection tool.
- Main menu (☰) in place of the Information button, as in GNOME apps, with Keyboard Shortcuts (a window listing them,
  also opened with Ctrl+?) and About Penfold.

### Changed
- Dialogues closer to GNOME (libadwaita): Extract pages explains the page list in a line under the field instead of a
  “?” tooltip that covered it; the Save As dialogue has no “…” in its title and “Flatten the form” is a switch in a
  card; About shows the version in a pill and Website / Report an issue as rows of a card; the brief messages at the
  bottom are dark pills, like GNOME's toasts.
- The code has clearer names and a comment for every part; the code checker reports nothing.

### Fixed
- A test of the unsaved-changes question could fail now and then: it checked before the document had finished opening.

## 0.5.4 — 2026-11-17

### Fixed
- The question about unsaved changes now comes first: before choosing the file to open, and when Merge is pressed
  (before choosing the files to merge), so no work is done twice.

### Changed
- App icon in livelier colours from the GNOME palette (yellow and green sheets, blue pen), with a darker edge under
  each sheet and a thin border, so the white sheet can be seen on a white background.
- Dialogues in the style of GNOME (libadwaita), with values taken from its stylesheet: dialogue background and dimmed
  backdrop, rounded corners, 11 pt text and a larger title, borderless filled buttons, tall rounded answer buttons,
  filled text fields. Questions such as “Save changes to …?” look like GNOME’s alerts: everything centred and answers
  sharing the width. In dialogues with content, the answers keep a common width and are centred.
- The Merge list looks like a GNOME list (a card with rows), with a drag handle on each row to show that the files can
  be reordered, and an accent border while files are dragged over it.
- Checkboxes and radio buttons in the dialogues look like libadwaita’s (a thin outline; checked, the accent colour with
  a white tick or dot). The PDF form fields drawn over the page keep their own look.
- The find bar looks like a libadwaita popover with a search entry (a magnifier inside, as in GNOME’s document viewer)
  and flat buttons.
- README in English and Spanish rewritten, with new screenshots (forms and the print dialogue added) and image widths
  that adapt to the screen. The browser version is now described as a zip to download from the releases page.
- Translations are now in `js/i18n/`, one file per language (`es.js`), instead of inside the app’s code; the desktop
  app reads its few texts from the same files. Spanish looks exactly as before.

### Added
- Browser version as a zip, `penfold_<version>-web.zip`, built by `npm run dist` next to the Debian package (or alone
  with `npm run dist:web`): unzip it and open `index.html`.
- A Basque translation file to fill in (`js/i18n/eu.js`): untranslated texts are shown in Spanish, as before.
  `npm run i18n` shows what is left to translate; `js/i18n/README.md` explains how to translate or add a language.

## 0.5.3 — 2026-11-15

### Fixed
- Unsaved changes are no longer lost without warning. Penfold now knows when a document has unsaved changes (pages,
  bookmarks, forms and annotations; undoing a change by hand leaves nothing to save) and, only then, asks “Save
  changes to …?” with Cancel, Discard and Save before opening another PDF, merging, or closing the window. Closing the
  browser tab makes the browser ask.
- Desktop app: opening a PDF from the file manager no longer asks, with a system dialogue, about changes that did not
  exist.

### Changed
- Desktop app: several windows. A PDF from the file manager opens in an empty window, or in a new one, so the open
  document stays; a PDF dropped on a window opens in it. “New Window” in the dock’s menu. The title shows “•” while
  there are unsaved changes.
- The unsaved-changes question has its text centred and a red Discard button, as in GNOME apps.

## 0.5.2 — 2026-11-12

### Added
- Desktop app for Linux, built with Electron: opens PDFs from the file manager (“Open with”), from the command line or
  dropped on the window, in a single instance; “Save” writes back to the opened file; remembers the window; shows the
  document’s name in the title; no browser behaviour; no network use. Installed from a Debian package (`npm run dist`)
  with a menu entry, “Open with” for PDFs and a card for GNOME Software.
- App icon in colour (`assets/penfold.svg`, with PNG sizes from 16 to 512 px in `assets/icons/`, made by
  `npm run icons`).

### Changed
- The About dialogue shows the colour icon instead of the grey welcome-screen icon. Its credit line is now “Created by
  ibanurq, with AI assistance”, and the line “Everything happens on your computer…” is gone.
- The protected-PDF reminder in the viewer is 1.5 times bigger (48 px).

## 0.5.1 — 2026-11-12

### Security
- Every PDF is opened with `isEvalSupported: false`, the documented mitigation for CVE-2024-4367 in pdf.js 3.11
  (a crafted font could run JavaScript inside the page).

### Fixed
- Forms: in radio groups whose buttons have export values different from their options (`/Opt`), the chosen option
  is now saved. It used to be lost, with the message “1 form field(s) could not be saved”.
- Opened by double-clicking the file (`file://`), the app no longer leaves an error in the browser console when it
  loads the pdf.js worker.

### Changed
- Works offline: pdf.js 3.11.174 and pdf-lib 1.17.1 are included in `vendor/`, unchanged, instead of being loaded
  from cdnjs.
- The single HTML file is now `index.html`, `css/penfold.css` and `js/penfold.js`, cut as they were; behaviour and
  look are unchanged.

### Added
- Automatic tests with Playwright: 35 tests that drive the real app, check the saved PDFs and compare 21 reference
  screenshots pixel by pixel, with the network blocked.
- Licence file, third-party notices, README in English and Spanish, specification and working method in `docs/`.

## 0.5.0 — 2026-11-11

The starting point of this history: the whole app in a single HTML file, loading its libraries from cdnjs.

- Reading: continuous scrolling and two pages, zoom and fitting, thumbnails, find (ignores case and accents).
- Annotations: highlight, underline, strikethrough, comment, text box, rectangle, circle and arrow, all saved with
  their own appearance (`/AP`); annotations from other programs shown read-only and kept on save.
- Side panel with Pages, Bookmarks and Annotations; page reordering, rotation, deletion, blank pages and pages from
  another PDF; bookmark editing.
- Merge, extract pages, print with a choice of annotations.
- Forms (AcroForm): kept on save, filled in on screen, saved editable, optionally flattened.
- Protected PDFs detected: notice and fixed reminder; save, print and extract disabled.
- English and Spanish interface; light and dark mode; About dialogue.
