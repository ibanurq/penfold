"""The sound of a sound annotation (ISO 32000-2, 13.3) as a WAV file, which any player opens.

A sound (/Sound, a stream) has its samples: /R a second of each of its channels (/C, 1 by default), the channels of
each moment one after another, each sample of /B bits (8 by default) with its highest byte first. They are encoded
(/E) as unsigned numbers (/Raw, by default), as signed ones (/Signed, two's complement), or with the mu-law or A-law of
telephones (/muLaw, /ALaw, of 8 bits). A WAV file has its samples with their lowest byte first, signed but those of 8
bits, which are unsigned; mu-law and A-law it keeps as they are. Compressed sounds (/CO), and samples of bits that are
not whole bytes, cannot be made into one.
"""

import math
import struct
from dataclasses import dataclass

import pikepdf

from penfold.document.pdf_values import name, number

# The formats of a WAV file (its format tag): plain samples, A-law and mu-law.
PCM = 1
A_LAW = 6
MU_LAW = 7
COMPANDED = {"muLaw": MU_LAW, "ALaw": A_LAW}
ENCODINGS = frozenset({"Raw", "Signed", *COMPANDED})
# The sizes of a sample a WAV file has, in bits.
SAMPLE_BITS = frozenset({8, 16, 24, 32})
# What a WAV file counts its sizes with: 4 bytes.
MAX_WAV_SIZE = 2**32 - 1
# Each byte with its highest bit the other way round: a signed number made unsigned, or the other way round.
FLIP_HIGH_BIT = bytes(value ^ 0x80 for value in range(256))


@dataclass(frozen=True)
class SoundFormat:
    """How the samples of a sound are: samples a second, channels, bytes of each sample, and their encoding."""

    rate: int
    channels: int
    width: int
    encoding: str

    @property
    def frame(self) -> int:
        """The bytes of each moment: a sample of each channel."""
        return self.width * self.channels


def sound_format(sound: object) -> SoundFormat | None:
    """How the samples of a sound are; None if it is not a sound a WAV file can have."""
    if not isinstance(sound, pikepdf.Stream) or "/CO" in sound:
        return None
    rate = number(sound.get("/R"))
    channels = number(sound.get("/C")) if "/C" in sound else 1.0
    bits = number(sound.get("/B")) if "/B" in sound else 8.0
    encoding = name(sound.get("/E")) or "Raw"
    if rate is None or channels is None or bits is None or not math.isfinite(rate) or round(rate) < 1:
        return None
    if channels < 1 or not channels.is_integer() or bits not in SAMPLE_BITS or encoding not in ENCODINGS:
        return None
    if encoding in COMPANDED and bits != min(SAMPLE_BITS):
        return None
    found = SoundFormat(round(rate), int(channels), int(bits) // 8, encoding)
    return found if found.rate * found.frame <= MAX_WAV_SIZE else None


def wav_file(sound: object) -> bytes | None:
    """The sound as a WAV file; None if it cannot be one (sound_format) or its samples cannot be read."""
    found = sound_format(sound)
    if found is None or not isinstance(sound, pikepdf.Stream):
        return None
    try:
        samples = sound.read_bytes()
    except pikepdf.PdfError:
        return None
    samples = samples[: len(samples) - len(samples) % found.frame]  # Only whole moments.
    data = _lowest_byte_first(samples, found)
    file = _header(found, len(data)) + data + b"\0" * (len(data) % 2)  # Its parts have an even size.
    return file if len(file) - 8 <= MAX_WAV_SIZE else None


def _lowest_byte_first(samples: bytes, found: SoundFormat) -> bytes:
    """The samples as a WAV file has them: their bytes the other way round, signed (unsigned if of 8 bits)."""
    width = found.width
    if found.encoding in COMPANDED:
        return samples
    if width == 1:
        return samples if found.encoding == "Raw" else samples.translate(FLIP_HIGH_BIT)
    turned = bytearray(len(samples))
    for index in range(width):
        turned[index::width] = samples[width - 1 - index :: width]
    if found.encoding == "Raw":
        turned[width - 1 :: width] = bytes(turned[width - 1 :: width]).translate(FLIP_HIGH_BIT)
    return bytes(turned)


def _header(found: SoundFormat, size: int) -> bytes:
    """What a WAV file has before its samples: its format, and, for those not plain, how many moments it has."""
    tag = COMPANDED.get(found.encoding, PCM)
    layout = struct.pack(
        "<HHIIHH", tag, found.channels, found.rate, found.rate * found.frame, found.frame, found.width * 8
    )
    chunks = b"fmt " + struct.pack("<I", len(layout) + (tag != PCM) * 2) + layout
    if tag != PCM:
        chunks += struct.pack("<H", 0)  # Nothing more of its format.
        chunks += b"fact" + struct.pack("<II", 4, size // found.frame)
    chunks += b"data" + struct.pack("<I", size)
    return b"RIFF" + struct.pack("<I", 4 + len(chunks) + size + size % 2) + b"WAVE" + chunks
