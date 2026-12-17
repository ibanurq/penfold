<p align="center">
<img src="data/icons/hicolor/scalable/apps/io.github.ibanurq.Penfold.svg" width="128" alt="Penfold icon">
</p>

# Penfold

A PDF reader that also organizes pages and bookmarks, adds annotations, recognizes text (OCR), fills in forms, and more.

I made it because I wanted a single, simple, free-licensed tool that lets me do everything I have needed to do with PDF
files on my personal computer over quite a few years.

<p align="center">
  <img src="docs/images/intro_penfold.png" alt="Introducing Penfold">
</p>

## Features

- **Add pages** from other PDFs, and blank pages.
- **Merge files** into a single file.
- **Pages**: reorder, rotate, extract and delete.
- **Bookmarks**: add, edit and delete.
- **Recognize text (OCR)**, with automatic correction of skew and rotation.
- Access **permissions**, **opening password** and setting the **initial view**.
- **Annotations** (add, edit, delete):
    - Highlights, underlines (also squiggly) and strikethroughs.
    - Rectangles, circles, polygons, arrows, polylines, clouds and freehand drawings.
    - Text boxes, callouts, and comments (with the option to reply).
    - Images, stamps and files attached to the document.
    - Videos, sounds and 3D objects (open with an external program, download and delete; not add or edit).
- Fill in **forms**.
- **Night mode**.

## Screenshots

<p align="center">
  <br>
  <em>A combined view of the left panels of pages, bookmarks and annotations. Their width can be changed. The right mouse button opens a menu of actions that depend on the selected item. For annotations in particular, their actions can also be reached from their own drawing on the document.</em>
<br>
  <img src="docs/images/panels.png" width="75%" alt="Pages, bookmarks and annotations panels">
<br>
</p>

<p align="center">
  <br>
  <em>With the annotation bar on, you can choose which tools it shows. In the picture, some annotations made with Penfold; the polygon with a cloud line shows its vertices, to change its shape.</em>
<br>
  <img src="docs/images/annotations.png" alt="Annotations and the annotation bar">
<br>
</p>

<p align="center">
  <br>
  <em>Two-page view, with the left panel hidden. Other ways of viewing the document are the continuous or page-by-page view, full screen (F11) and the presentation view (F5).</em>
<br>
  <sub>The document is “Plant Anatomy and Physiology”, by Sean Bellairs (Charles Darwin University, LibreTexts),
  licensed under <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>.</sub>
<br>
  <img src="docs/images/two_pages_view.png" alt="Two-page view">
<br>
</p>

<p align="center">
  <br>
  <em>A picture showing two of Penfold's features. On the left, night mode with a filter for the images (top) and without it (bottom). On the right, at the top, a scanned document without text, to which text recognition (OCR) has been applied. At the bottom, the final result, in which the text can be selected and the skew has been corrected.</em>
<br>
  <sub>The scanned page is from the book “The Humble-Bee”, by F. W. L. Sladen (1912, public domain), taken and copied as an image from Internet Archive, inserted and rotated in a word processor from which the PDF was made.</sub>
<br>
  <img src="docs/images/night_mode_and_OCR.png" width="75%" alt="Night mode and Recognize Text (OCR)">
<br>
</p>

<p align="center">
  <br>
  <em>A selection of Penfold's dialogs: the window where the document's permissions and initial view can be set, text recognition (OCR), merging several files, and extracting pages.</em>
<br>
  <img src="docs/images/dialogs.png" width="75%" alt="Some of Penfold's dialogs">
<br>
</p>

## Details

- Pages, bookmarks and the files to merge are reordered by dragging them with the mouse.
- The editing menu of pages, bookmarks and annotations opens with the right mouse button.
- Multiple selection (Shift or Ctrl) of pages in the thumbnail view and of bookmarks.
- Configurable annotation bar.
- Light and dark mode, following the system.
- Night mode, with different filters for the pages and the images.
- Resizable left panel, which can be hidden.
- The thumbnail view fits as many thumbnails as the panel's width allows, and you can zoom them in or out.
- Read one or two pages at a time, scrolling continuously or page by page. The first page can be shown on its own
  (in the two-page view).
- Full screen and presentation views.
- Forms can be saved to keep editing them later, or flattened to send them to others.
- When printing, you can choose which kinds of annotations are printed.
- Every document with a digital signature opens as read-only.
- Digital signatures are not validated.
- Keyboard shortcuts (the list opens with `Ctrl + ?`).
- Configurable document history, which can be cleared all at once or document by document.
- Whether to respect the document's permissions is up to the user (ISO 32000).
- Penfold never runs the code (JavaScript) that a PDF may contain.

## Installation

Download [Penfold](https://github.com/ibanurq/penfold/releases/latest/download/penfold.flatpak) and install it with a
double click (your system needs [Flatpak and Flathub](https://flathub.org/setup)).

Or from the terminal:

    flatpak install --user ~/Downloads/penfold.flatpak

Penfold does not update itself. To get a new version, download it and install it with the same command.

Penfold has access to your home folder to be able to remember recent files, and to the network to download the
languages that are not included and the files for the high accuracy of text recognition (OCR).

Why, how to remove them (if you want to) and what changes without them are described in
[docs/flatpak-permissions.md](docs/flatpak-permissions.md).

## Languages

- English
- Spanish

## Notes

- Its look is inspired by [Papers](https://apps.gnome.org/Papers/) and the
  [GNOME Human Interface Guidelines](https://developer.gnome.org/hig/).
- I have tried not to clutter the interface, so the editing tools are mostly reached with the right mouse button, and
  the annotation tools have to be turned on. This last behavior can be changed.
- I don't know how to program, so I relied on AI to develop it. In
  [docs/working-with-ai.md](docs/working-with-ai.md) I explain the method I followed.
- One of the instructions given to the AI was that the code it wrote should always be easy for people to understand,
  and that it should follow all the conventions and recommendations for programming.
- Although in its current state it meets my needs for home use, I have also tried it with real files from work,
  following the workflow we use there, and the result was satisfactory: merging several files with text, images and
  drawings, into a final file of 50–70 MB, with about 1500 pages and 1700 bookmarks.
- On my computer, Penfold is the default reader for PDF documents.
- Thanks to the whole free software community. Penfold would not have been possible without it.

## Support Penfold

Penfold is free of charge and will stay that way. If you find it useful and would like to support its development, you
can buy me a coffee:

<p align="center">
  <a href="https://ko-fi.com/ibanurq"><img src="https://ko-fi.com/img/githubbutton_sm.svg" alt="Support Penfold on Ko-fi"></a>
</p>

You can also help by reporting bugs, suggesting improvements or translating the app into your language.

## License

Penfold is free software, released under the [GNU General Public License, version 3](LICENSE) (GPL-3.0).
