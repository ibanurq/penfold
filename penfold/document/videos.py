"""Videos on pages: rich media annotations whose content is a video (ISO 32000-2, 13.7).

A rich media annotation (/RichMedia) has its content (/RichMediaContent): the files it uses (/Assets, a name tree of
file specifications) and how it plays them (/Configurations), each configuration of a type (/Subtype: /Video, /Sound,
/Flash or /3D) with its instances, each of a type too and with the file it plays (/Asset). One without a type is of
the type of its first instance.

Penfold does not play them: the page shows the picture the PDF has for it (its appearance), and its video, the file
of its first video configuration (of its first instance with one), is opened or downloaded as an attached file is. The
other kinds of rich media (sounds, Flash, 3D) and the videos of the multimedia of older PDFs (screen and movie
annotations) are listed as other annotations.
"""

from collections.abc import Iterator

import pikepdf

from penfold.document.pdf_values import name

VIDEO = "Video"


def video_specification(annotation: pikepdf.Dictionary) -> pikepdf.Object | None:
    """The file specification of the video of a rich media annotation; None if it has no video."""
    content = annotation.get("/RichMediaContent")
    configurations = content.get("/Configurations") if isinstance(content, pikepdf.Dictionary) else None
    for configuration in _items(configurations):
        instances = list(_items(configuration.get("/Instances")))
        if not _is_video(configuration, instances):
            continue
        for instance in instances:
            asset = instance.get("/Asset")
            if isinstance(asset, pikepdf.Dictionary | pikepdf.String):
                return asset
    return None


def _items(array: object) -> Iterator[pikepdf.Dictionary]:
    """The dictionaries of a PDF array; nothing if it is not one."""
    if isinstance(array, pikepdf.Array):
        found = (array[index] for index in range(len(array)))
        yield from (item for item in found if isinstance(item, pikepdf.Dictionary))


def _is_video(configuration: pikepdf.Dictionary, instances: list[pikepdf.Dictionary]) -> bool:
    """Whether a configuration plays a video: by its type, else by that of its first instance."""
    kind = name(configuration.get("/Subtype"))
    if not kind and instances:
        kind = name(instances[0].get("/Subtype"))
    return kind == VIDEO


def annotation_file(annotation: pikepdf.Dictionary) -> pikepdf.Object | None:
    """The file specification of the file of an annotation: a file attachment's (/FS), or a video's."""
    if name(annotation.get("/Subtype")) == "RichMedia":
        return video_specification(annotation)
    return annotation.get("/FS")
