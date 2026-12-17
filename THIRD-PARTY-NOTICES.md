# Third-party notices

Penfold is licensed under the GNU General Public License v3.0 (see `LICENSE`). It includes or derives from the
following third-party works, each under its own license, which is compatible with the GPL-3.0.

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
- Not included in Penfold: they come with the system (Debian's `fonts-liberation`) or with the GNOME runtime of the
  Flatpak. Text boxes are drawn with Liberation Sans, and those of other programs in Courier New (or Courier) with
  Liberation Mono, which has its measures; the characters they use are embedded in the PDFs saved, and characters
  they lack are drawn, and embedded, with other fonts of the system.

## Debian GNU/Linux Installation Guide

- Project: https://www.debian.org/releases/stable/installmanual — Copyright © 2004–2026 the Debian Installer team.
- License: GNU General Public License, as the manual states (with the text of version 2 in its Appendix F).
- Not included in Penfold: it is the document shown in the README screenshot of the side panels
  (`docs/images/panels.png`), with annotations added.

## Tux

- Tux, the Linux penguin, by Larry Ewing (lewing@isc.tamu.edu), made with The GIMP.
- License: its author allows using and changing the image, as long as he and The GIMP are acknowledged if someone
  asks.
- Not included in Penfold: it is the image in the README screenshot of the annotations
  (`docs/images/annotations.png`).
