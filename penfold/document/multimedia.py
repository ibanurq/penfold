"""Multimedia on pages: videos, sounds, 3D objects and Flash animations (ISO 32000-2, 13).

Penfold does not play them: the page shows the picture the PDF has for each (its appearance), and its file is opened or
downloaded as an attached file is. They are annotations of four types:

- A rich media annotation (/RichMedia, 13.7) has its content (/RichMediaContent): the files it uses (/Assets, a name
  tree of file specifications) and how it plays them (/Configurations), each configuration of a type (/Subtype:
  /Video, /Sound, /3D or /Flash) with its instances, each of a type too and with the file it plays (/Asset). One
  without a type is of the type of its first instance. Its first configuration with a file is what it is.
- A screen annotation (/Screen, 12.5.6.18) is a video or a sound when an action of it (/A, or one of its additional
  actions, /AA) plays a rendition (/S /Rendition, 12.6.4.14): a media rendition (/S /MR), or the first of those a
  selector rendition chooses from (/S /SR), whose media clip (/C, /S /MCD) has the file (/D) and its type (/CT), else
  the type its name suggests.
- A sound annotation (/Sound, 12.5.6.16) has its sound (/Sound, 13.3): its samples, in the PDF, without a file name.
  PDF 2.0 deprecates it, but word processors still make it. Penfold makes a WAV file of it (sounds.py).
- A 3D annotation (/3D, 13.6) has its 3D stream (/3DD, or that of the 3D reference it has there), in the U3D or PRC
  format (its /Subtype), without a file name. Penfold makes a file of it as it is.

The movies of older PDFs (/Movie, deprecated in PDF 2.0) and what is none of these are other annotations.
"""

import mimetypes
from collections.abc import Iterator
from dataclasses import dataclass

import pikepdf

from penfold.document.attachments import specified_name
from penfold.document.pdf_values import name, text
from penfold.document.sounds import sound_format, wav_file

VIDEO = "Video"
SOUND = "Sound"
OBJECT_3D = "3D"
FLASH = "Flash"
# The types of rich media content.
RICH_MEDIA_KINDS = frozenset({VIDEO, SOUND, OBJECT_3D, FLASH})
# How deep selector renditions may choose from others: a PDF that loops is not followed for ever.
MAX_RENDITION_DEPTH = 8
# The file extension of each format of 3D stream (/Subtype).
MODEL_EXTENSIONS = {"U3D": ".u3d", "PRC": ".prc"}
SOUND_EXTENSION = ".wav"


@dataclass(frozen=True)
class Media:
    """What an annotation plays: its type (VIDEO, SOUND, OBJECT_3D or FLASH), and the file specification of its file.

    A sound annotation and a 3D annotation have their content in themselves, with no file specification (None):
    Penfold makes a file of it (made_file), with this extension ("" for a 3D format it does not know), if it can.
    """

    kind: str
    specification: pikepdf.Object | None = None
    extension: str = ""
    can_make: bool = False


def media_of(annotation: pikepdf.Dictionary) -> Media | None:
    """What an annotation plays, if it is multimedia Penfold knows; None if not, or if what it plays cannot be read."""
    subtype = name(annotation.get("/Subtype"))
    if subtype == "RichMedia":
        return _rich_media(annotation)
    if subtype == "Screen":
        return _screen(annotation)
    if subtype == "Sound":
        sound = annotation.get("/Sound")
        if not isinstance(sound, pikepdf.Stream):
            return None
        return Media(SOUND, extension=SOUND_EXTENSION, can_make=sound_format(sound) is not None)
    model = _model(annotation) if subtype == "3D" else None
    if model is None:
        return None
    return Media(OBJECT_3D, extension=MODEL_EXTENSIONS.get(name(model.get("/Subtype")), ""), can_make=True)


def made_file(annotation: pikepdf.Dictionary) -> bytes | None:
    """The file Penfold makes of a sound or a 3D annotation (Media); None if it cannot."""
    subtype = name(annotation.get("/Subtype"))
    if subtype == "Sound":
        return wav_file(annotation.get("/Sound"))
    model = _model(annotation) if subtype == "3D" else None
    if model is None:
        return None
    try:
        return model.read_bytes()
    except pikepdf.PdfError:
        return None


def _model(annotation: pikepdf.Dictionary) -> pikepdf.Stream | None:
    """The 3D stream of a 3D annotation: its own, or that of the 3D reference it has (/3DRef)."""
    model = annotation.get("/3DD")
    if isinstance(model, pikepdf.Dictionary):
        model = model.get("/3DD")
    return model if isinstance(model, pikepdf.Stream) else None


def annotation_file(annotation: pikepdf.Dictionary) -> pikepdf.Object | None:
    """The file specification of the file of an annotation: a file attachment's (/FS), or a multimedia one's."""
    if name(annotation.get("/Subtype")) == "FileAttachment":
        return annotation.get("/FS")
    media = media_of(annotation)
    return None if media is None else media.specification


def _rich_media(annotation: pikepdf.Dictionary) -> Media | None:
    """What a rich media annotation plays: its first configuration of a known type with a file."""
    content = annotation.get("/RichMediaContent")
    configurations = content.get("/Configurations") if isinstance(content, pikepdf.Dictionary) else None
    for configuration in _items(configurations):
        instances = list(_items(configuration.get("/Instances")))
        kind = name(configuration.get("/Subtype"))
        if not kind and instances:
            kind = name(instances[0].get("/Subtype"))
        if kind not in RICH_MEDIA_KINDS:
            continue
        for instance in instances:
            asset = instance.get("/Asset")
            if isinstance(asset, pikepdf.Dictionary | pikepdf.String):
                return Media(kind, asset)
    return None


def _screen(annotation: pikepdf.Dictionary) -> Media | None:
    """What a screen annotation plays: the file of the first media clip a rendition action of it plays."""
    for action in _actions(annotation):
        if name(action.get("/S")) != "Rendition":
            continue
        clip = _clip(action.get("/R"), MAX_RENDITION_DEPTH)
        file = None if clip is None else clip.get("/D")
        if clip is None or not isinstance(file, pikepdf.Dictionary | pikepdf.String):
            continue  # A form XObject, drawn in the PDF, is no file.
        mime_type = text(clip.get("/CT")) or mimetypes.guess_type(specified_name(file, ""), strict=False)[0] or ""
        if mime_type.startswith("video/"):
            return Media(VIDEO, file)
        if mime_type.startswith("audio/"):
            return Media(SOUND, file)
    return None


def _actions(annotation: pikepdf.Dictionary) -> Iterator[pikepdf.Dictionary]:
    """The actions of an annotation: the one it does when clicked (/A), then its additional actions (/AA)."""
    action = annotation.get("/A")
    if isinstance(action, pikepdf.Dictionary):
        yield action
    additional = annotation.get("/AA")
    if isinstance(additional, pikepdf.Dictionary):
        found = (additional.get(key) for key in sorted(additional.keys()))
        yield from (item for item in found if isinstance(item, pikepdf.Dictionary))


def _clip(rendition: object, depth: int) -> pikepdf.Dictionary | None:
    """The media clip data a rendition plays: a media rendition's, else the first a selector rendition chooses."""
    if not isinstance(rendition, pikepdf.Dictionary) or depth <= 0:
        return None
    kind = name(rendition.get("/S"))
    if kind == "MR":
        clip = rendition.get("/C")
        return clip if isinstance(clip, pikepdf.Dictionary) and name(clip.get("/S")) == "MCD" else None
    if kind == "SR":
        for chosen in _items(rendition.get("/R")):
            if (clip := _clip(chosen, depth - 1)) is not None:
                return clip
    return None


def _items(array: object) -> Iterator[pikepdf.Dictionary]:
    """The dictionaries of a PDF array; nothing if it is not one."""
    if isinstance(array, pikepdf.Array):
        found = (array[index] for index in range(len(array)))
        yield from (item for item in found if isinstance(item, pikepdf.Dictionary))
