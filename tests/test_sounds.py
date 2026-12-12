"""The sounds of sound annotations as WAV files."""

import io
import struct
import wave

import pikepdf
import pytest

from penfold.document.sounds import A_LAW, MU_LAW, sound_format, wav_file

# The PDF the sounds of these tests belong to: a stream lives only as long as its PDF.
PDF = pikepdf.new()


def sound(samples: bytes, **keys: object) -> pikepdf.Stream:
    """A sound (/Sound) with these samples and keys (R, C, B, E…); 22050 samples a second unless R says otherwise."""
    found = pikepdf.Stream(PDF, samples)
    found.Type, found.R = pikepdf.Name.Sound, 22050
    for key, value in keys.items():
        found[f"/{key}"] = pikepdf.Name(f"/{value}") if key == "E" else value
    return found


def read(file: bytes | None) -> tuple[tuple[int, int, int], bytes]:
    """What a WAV file has: its channels, bytes of a sample and samples a second, and its samples."""
    assert file is not None
    with wave.open(io.BytesIO(file)) as read_file:
        return (read_file.getnchannels(), read_file.getsampwidth(), read_file.getframerate()), read_file.readframes(-1)


def test_signed_samples_of_16_bits_have_their_bytes_turned() -> None:
    samples = struct.pack(">4h", 1, -2, 300, -32768)
    layout, frames = read(wav_file(sound(samples, C=2, B=16, E="Signed")))
    assert layout == (2, 2, 22050)
    assert struct.unpack("<4h", frames) == (1, -2, 300, -32768)


def test_unsigned_samples_are_made_signed() -> None:
    samples = struct.pack(">3H", 0, 32768, 65535)
    _layout, frames = read(wav_file(sound(samples, B=16)))  # Raw, by default.
    assert struct.unpack("<3h", frames) == (-32768, 0, 32767)


@pytest.mark.parametrize(("encoding", "kept"), [("Raw", bytes([0, 128, 255])), ("Signed", bytes([128, 0, 127]))])
def test_samples_of_8_bits_are_unsigned(encoding: str, kept: bytes) -> None:
    layout, frames = read(wav_file(sound(bytes([0, 128, 255]), E=encoding)))  # One channel, 8 bits: by default.
    assert (layout, frames) == ((1, 1, 22050), kept)


def test_samples_of_24_bits_have_their_bytes_turned() -> None:
    layout, frames = read(wav_file(sound(bytes([1, 2, 3, 0xFF, 0xFE, 0xFD]), B=24, E="Signed", R=8000.0)))
    assert (layout, frames) == ((1, 3, 8000), bytes([3, 2, 1, 0xFD, 0xFE, 0xFF]))


@pytest.mark.parametrize(("encoding", "tag"), [("muLaw", MU_LAW), ("ALaw", A_LAW)])
def test_telephone_samples_are_kept_as_they_are(encoding: str, tag: int) -> None:
    file = wav_file(sound(bytes([1, 2, 3, 4, 5]), E=encoding, R=8000))
    assert file is not None
    assert file[:4] + file[8:16] == b"RIFFWAVEfmt "
    size, format_tag, channels, rate, per_second, frame, bits, extra = struct.unpack("<IHHIIHHH", file[16:38])
    assert (size, format_tag, channels, rate, per_second, frame, bits, extra) == (18, tag, 1, 8000, 8000, 1, 8, 0)
    assert file[38:50] == b"fact" + struct.pack("<II", 4, 5)
    assert file[50:58] == b"data" + struct.pack("<I", 5)
    assert file[58:] == bytes([1, 2, 3, 4, 5, 0])  # With a byte more: the parts of a WAV file have an even size.
    assert struct.unpack("<I", file[4:8]) == (len(file) - 8,)


def test_only_whole_moments_are_kept() -> None:
    _layout, frames = read(wav_file(sound(struct.pack(">3h", 1, 2, 3), C=2, B=16, E="Signed")))
    assert struct.unpack("<2h", frames) == (1, 2)  # The third sample has no partner.


@pytest.mark.parametrize(
    "keys",
    [
        {"CO": pikepdf.Name.Compressed},  # Compressed.
        {"B": 12},  # Samples of bits that are not whole bytes.
        {"R": 0},
        {"R": pikepdf.String("fast")},
        {"C": 0},
        {"C": 1.5},
        {"E": "Unknown"},
        {"E": "muLaw", "B": 16},  # The law of telephones is of 8 bits.
    ],
)
def test_what_a_wav_file_cannot_have_makes_none(keys: dict[str, object]) -> None:
    assert sound_format(sound(b"\0\0", **keys)) is None
    assert wav_file(sound(b"\0\0", **keys)) is None


def test_what_is_not_a_sound_makes_none() -> None:
    without_rate = pikepdf.Stream(PDF, b"\0")
    assert wav_file(without_rate) is None
    assert wav_file(pikepdf.Dictionary(R=22050)) is None
