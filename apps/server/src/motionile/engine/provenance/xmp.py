import re
import struct
import zlib
from enum import StrEnum
from typing import Final
from xml.sax.saxutils import escape

from motionile.engine.provenance.manifest import DigitalSourceType

IPTC_EXTENSION_NAMESPACE: Final = "http://iptc.org/std/Iptc4xmpExt/2008-02-29/"
RDF_NAMESPACE: Final = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
AI_SYSTEM_PATTERN: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$")
ATTRIBUTE_ENTITIES: Final = {'"': "&quot;"}

PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
PNG_XMP_KEYWORD: Final = b"XML:com.adobe.xmp"
PNG_HEADER_CHUNK: Final = b"IHDR"
PNG_TEXT_CHUNK: Final = b"iTXt"

JPEG_START: Final = b"\xff\xd8"
JPEG_MARKER_PREFIX: Final = 0xFF
JPEG_APP0: Final = 0xE0
JPEG_APP1: Final = 0xE1
JPEG_START_OF_SCAN: Final = 0xDA
JPEG_STANDALONE_MARKERS: Final = frozenset({0x01, *range(0xD0, 0xD8)})
JPEG_XMP_HEADER: Final = b"http://ns.adobe.com/xap/1.0/\x00"
JPEG_MAX_SEGMENT_BYTES: Final = 65_533

RIFF: Final = b"RIFF"
WEBP: Final = b"WEBP"
WEBP_EXTENDED: Final = b"VP8X"
WEBP_LOSSY: Final = b"VP8 "
WEBP_LOSSLESS: Final = b"VP8L"
WEBP_XMP: Final = b"XMP "
WEBP_XMP_FLAG: Final = 0x04
WEBP_ALPHA_FLAG: Final = 0x10
WEBP_LOSSY_START_CODE: Final = b"\x9d\x01\x2a"
WEBP_LOSSLESS_SIGNATURE: Final = 0x2F
WEBP_LOSSY_HEADER_BYTES: Final = 10
WEBP_LOSSLESS_HEADER_BYTES: Final = 5
WEBP_DIMENSION_MASK: Final = 0x3FFF
WEBP_LOSSLESS_ALPHA_BIT: Final = 28
RIFF_HEADER_BYTES: Final = 12
CHUNK_HEADER_BYTES: Final = 8


class ImageFormat(StrEnum):
    PNG = "png"
    JPEG = "jpeg"
    WEBP = "webp"


class XmpError(ValueError):
    pass


def xmp_packet(source_type: DigitalSourceType, ai_system: str) -> bytes:
    if AI_SYSTEM_PATTERN.fullmatch(ai_system) is None:
        raise XmpError("the AI system name is a short plain name")
    system = escape(ai_system, ATTRIBUTE_ENTITIES)
    return (
        '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        f'<rdf:RDF xmlns:rdf="{RDF_NAMESPACE}">'
        f'<rdf:Description rdf:about="" xmlns:Iptc4xmpExt="{IPTC_EXTENSION_NAMESPACE}" '
        f'Iptc4xmpExt:DigitalSourceType="{source_type.value}" Iptc4xmpExt:AISystemUsed="{system}"/>'
        "</rdf:RDF></x:xmpmeta>"
        '<?xpacket end="w"?>'
    ).encode()


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def png_with_xmp(data: bytes, packet: bytes) -> bytes:
    if not data.startswith(PNG_SIGNATURE):
        raise XmpError("the image is not a PNG file")
    text = png_chunk(PNG_TEXT_CHUNK, PNG_XMP_KEYWORD + b"\x00\x00\x00\x00\x00" + packet)
    output = bytearray(PNG_SIGNATURE)
    offset = len(PNG_SIGNATURE)
    inserted = False
    while offset < len(data):
        if offset + CHUNK_HEADER_BYTES > len(data):
            raise XmpError("the PNG file is truncated")
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        kind = data[offset + 4 : offset + 8]
        end = offset + CHUNK_HEADER_BYTES + length + 4
        if end > len(data):
            raise XmpError("the PNG file is truncated")
        payload = data[offset + CHUNK_HEADER_BYTES : offset + CHUNK_HEADER_BYTES + length]
        if not (kind == PNG_TEXT_CHUNK and payload.startswith(PNG_XMP_KEYWORD + b"\x00")):
            output += data[offset:end]
        if kind == PNG_HEADER_CHUNK and not inserted:
            output += text
            inserted = True
        offset = end
    if not inserted:
        raise XmpError("the PNG file has no header chunk")
    return bytes(output)


def jpeg_with_xmp(data: bytes, packet: bytes) -> bytes:
    if not data.startswith(JPEG_START):
        raise XmpError("the image is not a JPEG file")
    payload = JPEG_XMP_HEADER + packet
    if len(payload) > JPEG_MAX_SEGMENT_BYTES:
        raise XmpError("the XMP packet is too large for a JPEG segment")
    segment = bytes([JPEG_MARKER_PREFIX, JPEG_APP1]) + struct.pack(">H", len(payload) + 2) + payload
    output = bytearray(JPEG_START)
    offset = len(JPEG_START)
    inserted = False
    while offset + 4 <= len(data):
        if data[offset] != JPEG_MARKER_PREFIX:
            raise XmpError("the JPEG file has an invalid segment")
        marker = data[offset + 1]
        if marker in JPEG_STANDALONE_MARKERS:
            output += data[offset : offset + 2]
            offset += 2
            continue
        if not inserted and marker != JPEG_APP0:
            output += segment
            inserted = True
        if marker == JPEG_START_OF_SCAN:
            output += data[offset:]
            return bytes(output)
        (length,) = struct.unpack(">H", data[offset + 2 : offset + 4])
        end = offset + 2 + length
        if end > len(data):
            raise XmpError("the JPEG file is truncated")
        is_xmp = marker == JPEG_APP1 and data[offset + 4 : end].startswith(JPEG_XMP_HEADER)
        if not is_xmp:
            output += data[offset:end]
        offset = end
    raise XmpError("the JPEG file has no image data")


def riff_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    if len(data) < RIFF_HEADER_BYTES or data[:4] != RIFF or data[8:12] != WEBP:
        raise XmpError("the image is not a WebP file")
    chunks: list[tuple[bytes, bytes]] = []
    offset = RIFF_HEADER_BYTES
    while offset + CHUNK_HEADER_BYTES <= len(data):
        kind = data[offset : offset + 4]
        (size,) = struct.unpack("<I", data[offset + 4 : offset + 8])
        start = offset + CHUNK_HEADER_BYTES
        if start + size > len(data):
            raise XmpError("the WebP file is truncated")
        chunks.append((kind, data[start : start + size]))
        offset = start + size + (size % 2)
    if not chunks:
        raise XmpError("the WebP file has no chunks")
    return chunks


def riff_chunk(kind: bytes, payload: bytes) -> bytes:
    return kind + struct.pack("<I", len(payload)) + payload + (b"\x00" if len(payload) % 2 else b"")


def webp_canvas(kind: bytes, payload: bytes) -> tuple[int, int, bool]:
    if kind == WEBP_LOSSY:
        if len(payload) < WEBP_LOSSY_HEADER_BYTES or payload[3:6] != WEBP_LOSSY_START_CODE:
            raise XmpError("the WebP image data is invalid")
        width, height = struct.unpack("<HH", payload[6:10])
        return width & WEBP_DIMENSION_MASK, height & WEBP_DIMENSION_MASK, False
    if kind == WEBP_LOSSLESS:
        if len(payload) < WEBP_LOSSLESS_HEADER_BYTES or payload[0] != WEBP_LOSSLESS_SIGNATURE:
            raise XmpError("the WebP image data is invalid")
        (bits,) = struct.unpack("<I", payload[1:5])
        width = (bits & WEBP_DIMENSION_MASK) + 1
        height = ((bits >> 14) & WEBP_DIMENSION_MASK) + 1
        return width, height, bool((bits >> WEBP_LOSSLESS_ALPHA_BIT) & 1)
    raise XmpError("the WebP file has an unknown image chunk")


def extended_header(width: int, height: int, flags: int) -> bytes:
    return bytes([flags, 0, 0, 0]) + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")


def webp_with_xmp(data: bytes, packet: bytes) -> bytes:
    chunks = [(kind, payload) for kind, payload in riff_chunks(data) if kind != WEBP_XMP]
    first_kind, first_payload = chunks[0]
    if first_kind == WEBP_EXTENDED:
        header = bytes([first_payload[0] | WEBP_XMP_FLAG]) + first_payload[1:]
        body = chunks[1:]
    else:
        width, height, alpha = webp_canvas(first_kind, first_payload)
        header = extended_header(width, height, WEBP_XMP_FLAG | (WEBP_ALPHA_FLAG if alpha else 0))
        body = chunks
    content = WEBP + riff_chunk(WEBP_EXTENDED, header)
    content += b"".join(riff_chunk(kind, payload) for kind, payload in body)
    content += riff_chunk(WEBP_XMP, packet)
    return RIFF + struct.pack("<I", len(content)) + content


def write_digital_source_type(
    data: bytes, fmt: ImageFormat, source_type: DigitalSourceType, ai_system: str = "Motionile"
) -> bytes:
    packet = xmp_packet(source_type, ai_system)
    if fmt is ImageFormat.PNG:
        return png_with_xmp(data, packet)
    if fmt is ImageFormat.JPEG:
        return jpeg_with_xmp(data, packet)
    return webp_with_xmp(data, packet)
