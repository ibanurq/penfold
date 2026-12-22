# Third-party notices

Penfold is licensed under the GNU General Public License v3.0 (see `LICENSE`). It uses, includes or derives from the
following third-party works, each under its own license; those of the libraries and the icons are compatible with the
GPL-3.0. The works that are not part of Penfold say so in their section. The names in bold are also listed, with their
licenses, in Penfold’s About dialog.

<!-- The names in bold are exactly those of library_licenses(), in penfold/ui/about.py, and a test checks it: when a
library or a font is added or removed, change both. -->

## Libraries

### Included in the Flatpak

Built from their source code. Their exact versions, and where the source code of each one is downloaded from, are in
the Flatpak manifest (`build-aux/flatpak/io.github.ibanurq.Penfold.json`).

- **Poppler**: GNU General Public License, version 2 or 3. It opens and draws the pages, their text and links.
- **poppler-data**: Adobe’s BSD-style license, and GNU General Public License 2.0 or later. Encoding files that let
  Poppler show text in Chinese, Japanese and Korean, and in the Cyrillic alphabet.
- **pikepdf**: Mozilla Public License 2.0. It reads the objects of the PDF and writes PDFs.
- **qpdf**: Apache License 2.0. The library pikepdf works on.
- **pybind11**: BSD 3-Clause License. It is not installed on its own: part of it is compiled into pikepdf, to reach
  qpdf from Python.
- **lxml**: BSD 3-Clause License. Needed by pikepdf.
- **Pillow**: MIT-CMU License (Historical Permission Notice and Disclaimer). It reads the images to insert.
- **Deprecated**: MIT License. Needed by pikepdf.
- **wrapt**: BSD 2-Clause License. Needed by Deprecated.
- **Tesseract**: Apache License 2.0. It recognizes the text of scanned pages.
- **Leptonica**: BSD 2-Clause License. The image library Tesseract works on.
- **Tesseract’s models**: Apache License 2.0. Those of English and Spanish, and the one that tells how a page is turned
  (from `tessdata_fast`). Those of other languages, and those for High accuracy (`tessdata_best`), are downloaded from
  the same project when the user asks for them, under the same license.

### From the GNOME runtime

Not included in the Flatpak: they come with its runtime (`org.gnome.Platform`) or, when Penfold runs from its source
code, with the system.

- **GTK**: GNU Lesser General Public License 2.1 or later. The interface.
- **libadwaita**: GNU Lesser General Public License 2.1 or later. GNOME’s widgets and style.
- **PyGObject**: GNU Lesser General Public License 2.1 or later. GTK, libadwaita and Poppler from Python.
- **Pango**: GNU Lesser General Public License 2.0 or later. It lays out and draws the text of text boxes.
- **cairo** and **pycairo**: GNU Lesser General Public License 2.1 or Mozilla Public License 1.1, to choose. They draw
  the annotations.
- **iso-codes** (data, not a library): GNU Lesser General Public License 2.1 or later. The names of the languages that
  Penfold does not name itself, in the language of the interface.

## GNOME icon-development-kit

- Project: https://gitlab.gnome.org/Teams/Design/icon-development-kit — the icon collection of the GNOME design team.
- License: CC0 1.0 Universal (public domain dedication); no attribution is required, it is given here anyway.
- Used in the interface, unchanged, in `data/icons/scalable/actions/`:
  - `arrows-horizontal` (Fit Width), as `penfold-fit-width-symbolic.svg`;
  - `notebook` (the Annotations view of the side panel), as `penfold-annotations-symbolic.svg`;
  - `filter` (Filter, in the Annotations view), as `penfold-filter-symbolic.svg`;
  - `certificate` (the Signatures view of the side panel, and its rows), as `penfold-certificate-symbolic.svg`;
  - for the annotation types, in the annotation bar and the Annotations view, as `penfold-type-*-symbolic.svg`:
    `draw-rectangle` (rectangles), `draw-circle` (circles), `top-right-arrow` (arrows), `3d-box` (3D objects) and
    `drawing` (other types).
  All by Jakub Steiner. The other icons in that folder (the highlight, squiggly underline, polygon, polyline,
  freehand, text box, callout and stamp types, Collapse All and Expand All) and the app icon are Penfold’s own.
- Changed for Penfold: `comment`, by Jakub Steiner, with three lines of text added inside it, as
  `penfold-type-comment-symbolic.svg` (comments, in the annotation bar and the Annotations view). Its outline, with
  the same three lines, is also the speech bubble drawn on the page for a comment annotation, and written into the
  PDFs saved, in `penfold/document/appearance.py` (`BUBBLE` and `BUBBLE_LINES`).
- Changed for Penfold: `attachment`, by Jakub Steiner, two thirds as big and inside a square with round corners, as
  the icon drawn on the page for a file attachment annotation, and written into the PDFs saved, in
  `penfold/document/appearance.py` (`PAPERCLIP` and `ATTACHMENT_SQUARE`).

## Liberation Sans and Liberation Mono

- Project: https://github.com/liberationfonts/liberation-fonts — Copyright Red Hat, Inc.
- License: SIL Open Font License 1.1, which allows embedding the fonts in documents.
- Not included in Penfold: they come with the system (Debian’s `fonts-liberation`) or with the GNOME runtime of the
  Flatpak. Text boxes are drawn with **Liberation Sans**, and those of other programs in Courier New (or Courier) with
  **Liberation Mono**, which has its measures; the characters they use are embedded in the PDFs saved, and characters
  they lack are drawn, and embedded, with other fonts of the system.

## Adwaita Sans

- Project: https://gitlab.gnome.org/GNOME/adwaita-fonts — GNOME’s font, a variation of Inter. Copyright 2016 The Inter
  Project Authors; 2025 Jamie Gravendeel and Florian Müllner.
- License: SIL Open Font License 1.1.
- Included in Penfold’s installer for Windows, where the interface is shown in it. Changed for Penfold: the font’s own
  files have every weight, and `build-aux/windows/install-fonts.sh` takes out of them a file for each style (regular,
  bold, italic and bold italic), named “Adwaita Sans Text”; the letters are the same. On Linux, the interface is in the
  font of the desktop.

## Shown in the screenshots of the documentation

### Dancing Script

- Project: https://github.com/impallari/DancingScript — Copyright © 2010 Pablo Impallari and Igino Marini.
- License: SIL Open Font License 1.1. It does not cover the images made with the font, and asks for no credit in them;
  it is given here anyway.
- Not included in Penfold: it is the font of the title “Penfold” in the first screenshot of the README
  (`docs/images/intro_penfold.png`). The drawing of that page was made for Penfold.

### Debian GNU/Linux Installation Guide

- Project: https://www.debian.org/releases/stable/installmanual — Copyright © 2004–2026 the Debian Installer team.
- License: GNU General Public License, as the manual states (with the text of version 2 in its Appendix F).
- Not included in Penfold: it is the document shown in the README screenshot of the side panels
  (`docs/images/panels.png`), with annotations added.

### Tux

- Tux, the Linux penguin, by Larry Ewing (lewing@isc.tamu.edu), made with The GIMP.
- License: its author allows using and changing the image, as long as he and The GIMP are acknowledged if someone
  asks.
- Not included in Penfold: it is the image in the README screenshot of the annotations
  (`docs/images/annotations.png`).

### Plant Anatomy and Physiology

- Book: “Plant Anatomy and Physiology”, by Sean Bellairs (Charles Darwin University), from the LibreTexts project
  (https://bio.libretexts.org). The pages shown are “1.1: Eukaryote cells” (https://bio.libretexts.org/@go/page/47194)
  and “1.2: Cell wall” (https://bio.libretexts.org/@go/page/47195).
- License: Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0),
  https://creativecommons.org/licenses/by-sa/4.0/. Their figures, as their captions say: 1.1 and 1.2 by Mariana Ruiz
  (LadyofHats), public domain; 1.3 by Sean Bellairs, CC BY-SA; 1.4 by Louisa Howard and Charles Daghlian, public
  domain.
- Not included in Penfold: those two pages, unchanged, are the document shown in the README screenshot of the two-page
  view (`docs/images/two_pages_view.png`).

### The Humble-Bee

- Book: “The Humble-Bee: Its Life-History and How to Domesticate It”, by F. W. L. Sladen (Macmillan, London, 1912),
  scanned by the University of Toronto: https://archive.org/details/humblebeeitslife00sladuoft
- License: public domain (published in 1912; its author died in 1921). Internet Archive marks it “NOT_IN_COPYRIGHT”.
- Not included in Penfold: the first page of its chapter I, as an image, is the scanned page in the README screenshot
  of night mode and text recognition (`docs/images/night_mode_and_OCR.png`), turned to show how Penfold corrects the
  skew.
