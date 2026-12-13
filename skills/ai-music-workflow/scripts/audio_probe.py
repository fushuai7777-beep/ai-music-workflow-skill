"""Local, bounded MP3 frame / PCM WAV inspection. No decoding or external programs."""
import re
import struct
import wave

_TAG_LIMIT = 2 * 1024 * 1024
_SONG = re.compile(
    r"(?:https?://(?:www\.)?suno\.com/song/|\b(?:song|clip)[ _-]?id\s*[:=]\s*)"
    r"([a-zA-Z0-9_-]{1,128})(?![a-zA-Z0-9_-])"
    r"|\bid\s*=\s*([a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})\b", re.I
)


def _ids(raw):
    # Limit inspection to metadata, never search the waveform or a lyrics frame.
    text = raw.replace(b"\x00", b"").decode("latin1")
    return {a or b for a, b in _SONG.findall(text)}


def _syncsafe(data):
    if len(data) != 4 or any(b & 128 for b in data):
        raise ValueError("Invalid ID3 size.")
    return sum(b << shift for b, shift in zip(data, (21, 14, 7, 0)))


def _id3(data):
    ids = set()
    if len(data) < 10 or data[:3] != b"ID3" or data[3] not in (3, 4):
        return ids
    size = _syncsafe(data[6:10])
    pos = 10
    if data[5] & 64:
        pos += (_syncsafe(data[10:14]) if data[3] == 4 else 4 + int.from_bytes(data[10:14], "big"))
    end = min(10 + size, len(data))
    while pos + 10 <= end:
        kind = data[pos:pos+4]
        n = data[pos+4:pos+8]
        if kind == bytes(4):
            break
        length = _syncsafe(n) if data[3] == 4 else int.from_bytes(n, "big")
        pos += 10
        if pos + length > end:
            break
        if kind in (b"COMM", b"TXXX", b"WXXX", b"WOAS", b"WOAR", b"WPUB"):
            ids.update(_ids(data[pos:pos+length]))
        pos += length
    return ids


def _wave_tags(handle, size):
    ids = set()
    header = handle.read(12)
    end = min(size, 8 + int.from_bytes(header[4:8], "little"))
    budget = _TAG_LIMIT
    pos = 12
    while pos + 8 <= end:
        handle.seek(pos)
        key, length = struct.unpack("<4sI", handle.read(8))
        pos += 8
        if pos + length > end:
            raise ValueError("Truncated WAV chunk.")
        if key.lower() in (b"id3 ", b"list") and length <= budget:
            data = handle.read(length)
            budget -= length
            if key.lower() == b"id3 ":
                ids.update(_id3(data))
            elif data[:4] == b"INFO":
                start = 4
                while start + 8 <= len(data):
                    name, n = struct.unpack_from("<4sI", data, start)
                    start += 8
                    if name in (b"ICMT", b"IURL", b"ISRC", b"ISRF") and start+n <= len(data):
                        ids.update(_ids(data[start:start+n]))
                    start += n + n % 2
        pos += length + length % 2
    return ids


def _frame(header):
    bits = int.from_bytes(header, "big")
    version, layer = (bits >> 19) & 3, (bits >> 17) & 3
    bitrate, rate = (bits >> 12) & 15, (bits >> 10) & 3
    if bits >> 21 != 2047 or version == 1 or layer != 1 or bitrate in (0, 15) or rate == 3:
        raise ValueError("Not an MPEG layer III frame.")
    br = ((0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
          if version == 3 else (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144))
    hz = (44100, 48000, 32000)[rate] // (1 if version == 3 else 2 if version == 2 else 4)
    samples = 1152 if version == 3 else 576
    return (samples // 8) * br[bitrate] * 1000 // hz + ((bits >> 9) & 1), samples / hz


def _mp3(handle, size):
    ids = set()
    header = handle.read(10)
    pos = 0
    if header.startswith(b"ID3"):
        pos = 10 + _syncsafe(header[6:10])
        if header[3] == 4 and header[5] & 16:
            pos += 10
        if pos > size:
            raise ValueError("Truncated ID3.")
        handle.seek(0)
        ids = _id3(handle.read(min(pos, _TAG_LIMIT)))
    handle.seek(pos)
    duration, count = 0.0, 0
    while pos < size:
        head = handle.read(4)
        if head[:3] == b"TAG" and size-pos == 128:
            break
        if head == bytes(4) and size-pos <= 8192 and not any(handle.read(8192)):
            break
        length, step = _frame(head)
        if pos + length > size or len(handle.read(length - 4)) != length - 4:
            raise ValueError("Truncated MP3 frame.")
        duration += step
        count += 1
        pos += length
    if count < 2:
        raise ValueError("Too few frames.")
    return duration, ids


def inspect(path):
    size = path.stat().st_size
    suffix = path.suffix.lower()
    if suffix == ".wav":
        with wave.open(str(path), "rb") as audio:
            frames = audio.getnframes()
            width = audio.getnchannels() * audio.getsampwidth()
            if not 0 < frames * width <= size or audio.getframerate() <= 0:
                raise ValueError("Invalid WAV length.")
            audio.setpos(frames - 1)
            if len(audio.readframes(1)) != width:
                raise ValueError("Truncated WAV.")
            duration = frames / audio.getframerate()
        with path.open("rb") as handle:
            ids = _wave_tags(handle, size)
    elif suffix == ".mp3":
        with path.open("rb") as handle:
            duration, ids = _mp3(handle, size)
    else:
        raise ValueError("Unsupported format.")
    return dict(format=suffix[1:], size_bytes=size, duration_ms=max(1, round(duration * 1000)),
                scope="structure_metadata_only"), ids
