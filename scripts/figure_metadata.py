#!/usr/bin/env python3
"""Check or strip metadata in the paper's figures (PNG, JPEG, SVG).

Pandoc copies figures into the DOCX byte for byte, so whatever a plotting tool,
editor or image generator left in the file is submitted with the paper. The
upstream commit gate does not look inside PNG and JPEG files, hence this script.

Each format is handled by what rendering needs rather than by a list of known
metadata: PNG chunks, JPEG segments and SVG namespaces that do not affect the
picture are dropped, whatever they are called. Pixel data is never re-encoded.

ICC profiles are kept, because removing one shifts colours, and so is a JPEG's
EXIF orientation, reduced to that single tag.

Usage:
    figure_metadata.py check [PATH ...]   exit 1 if any figure carries metadata
    figure_metadata.py clean [PATH ...]   strip it in place

PATH is a file or a directory and defaults to images/. Exit code 2 means a
figure could not be processed.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import functools
import os
import re
import shutil
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, unquote_to_bytes

# Every image Pandoc would embed; clean_bytes rejects those it cannot vouch for.
IMAGE_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".jfif", ".svg",
    ".avif", ".bmp", ".emf", ".eps", ".gif", ".heic", ".jp2", ".pdf",
    ".svgz", ".tif", ".tiff", ".webp", ".wmf",
}


class FigureError(ValueError):
    """The figure is malformed or cannot be cleaned without changing it."""


# --- PNG --------------------------------------------------------------------

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_RENDER_CHUNKS = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS",
    b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"cICP", b"mDCV", b"cLLI",
    b"sBIT", b"bKGD", b"hIST", b"pHYs",
    b"acTL", b"fcTL", b"fdAT",
}


def clean_png(data: bytes) -> tuple[bytes, list[str]]:
    out = [PNG_SIGNATURE]
    findings = []
    pos = len(PNG_SIGNATURE)
    while True:
        if pos + 12 > len(data):
            raise FigureError("truncated PNG")
        length = struct.unpack_from(">I", data, pos)[0]
        kind = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(data):
            raise FigureError("truncated PNG")
        if kind in PNG_RENDER_CHUNKS:
            out.append(data[pos:end])
        else:
            name = kind.decode("latin-1")
            keyword = data[pos + 8 : end - 4].split(b"\0", 1)[0]
            if kind in (b"tEXt", b"zTXt", b"iTXt") and len(keyword) < 80:
                name += f" ({keyword.decode('latin-1')})"
            findings.append(f"PNG chunk {name}")
        pos = end
        if kind == b"IEND":
            break
    if pos != len(data):
        findings.append(f"{len(data) - pos} bytes after the end of the PNG")
    return b"".join(out), findings


# --- JPEG -------------------------------------------------------------------


def _exif_orientation(payload: bytes) -> int:
    """Return the IFD0 orientation of an EXIF APP1 payload, 1 if absent."""
    tiff = payload[6:]
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    try:
        if order is None:
            return 1
        offset = struct.unpack_from(order + "I", tiff, 4)[0]
        count = struct.unpack_from(order + "H", tiff, offset)[0]
        for index in range(count):
            entry = offset + 2 + 12 * index
            if struct.unpack_from(order + "H", tiff, entry)[0] == 0x0112:
                value = struct.unpack_from(order + "H", tiff, entry + 8)[0]
                return value if 1 <= value <= 8 else 1
    except struct.error:
        pass
    return 1


def _orientation_payload(orientation: int) -> bytes:
    """Build an EXIF APP1 payload that holds the orientation and nothing else."""
    return (
        b"Exif\0\0II*\0"
        + struct.pack("<IH", 8, 1)
        + struct.pack("<HHIHH", 0x0112, 3, 1, orientation, 0)
        + struct.pack("<I", 0)
    )


def clean_jpeg(data: bytes) -> tuple[bytes, list[str]]:
    out = [b"\xff\xd8"]
    findings = []
    pos = 2
    while True:
        if pos + 2 > len(data) or data[pos] != 0xFF:
            raise FigureError("malformed JPEG")
        while pos + 1 < len(data) and data[pos + 1] == 0xFF:  # fill bytes
            pos += 1
        if pos + 2 > len(data):
            raise FigureError("truncated JPEG")
        marker = data[pos + 1]
        if marker == 0xD9:
            out.append(b"\xff\xd9")
            pos += 2
            break
        if pos + 4 > len(data):
            raise FigureError("truncated JPEG")
        length = struct.unpack_from(">H", data, pos + 2)[0]
        end = pos + 2 + length
        if length < 2 or end > len(data):
            raise FigureError("truncated JPEG")
        segment = data[pos:end]
        payload = segment[4:]

        if marker == 0xFE:
            findings.append("JPEG comment")
        elif marker == 0xE0 and payload.startswith(b"JFIF\0") and len(payload) >= 14:
            if payload[12] and payload[13]:
                findings.append("JFIF thumbnail")
                payload = payload[:12] + b"\0\0"
                segment = b"\xff\xe0" + struct.pack(">H", len(payload) + 2) + payload
            out.append(segment)
        elif marker == 0xE1 and payload.startswith(b"Exif\0"):
            orientation = _exif_orientation(payload)
            minimal = _orientation_payload(orientation)
            if orientation != 1:
                out.append(b"\xff\xe1" + struct.pack(">H", len(minimal) + 2) + minimal)
            if orientation == 1 or payload != minimal:
                findings.append("EXIF")
        elif 0xE0 <= marker <= 0xEF:
            colour = (marker == 0xE2 and payload.startswith(b"ICC_PROFILE\0")) or (
                marker == 0xEE and payload.startswith(b"Adobe")
            )
            if colour:
                out.append(segment)
            else:
                label = payload[:28].split(b"\0", 1)[0].decode("latin-1")
                label = "".join(c for c in label if c.isprintable())
                findings.append(f"JPEG APP{marker - 0xE0} segment ({label})")
        else:
            out.append(segment)
        pos = end

        if marker == 0xDA:  # entropy-coded data runs up to the next real marker
            start = pos
            while True:
                pos = data.find(b"\xff", pos)
                if pos < 0 or pos + 1 >= len(data):
                    raise FigureError("truncated JPEG")
                if data[pos + 1] == 0 or 0xD0 <= data[pos + 1] <= 0xD7:
                    pos += 2
                else:
                    break
            out.append(data[start:pos])
    if pos != len(data):
        findings.append(f"{len(data) - pos} bytes after the end of the JPEG")
    return b"".join(out), findings


# --- SVG --------------------------------------------------------------------

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = "http://www.w3.org/XML/1998/namespace"
XHTML_NS = "http://www.w3.org/1999/xhtml"
MATHML_NS = "http://www.w3.org/1998/Math/MathML"
ELEMENT_NAMESPACES = {SVG_NS, XHTML_NS, MATHML_NS}
ATTRIBUTE_NAMESPACES = {"", XLINK_NS, XML_NS}
DESCRIPTIVE_ELEMENTS = {"metadata", "title", "desc"}

for _prefix, _uri in (("", SVG_NS), ("xlink", XLINK_NS), ("xhtml", XHTML_NS), ("mml", MATHML_NS)):
    ET.register_namespace(_prefix, _uri)


@functools.cache
def _split(name: str) -> tuple[str, str]:
    if name.startswith("{"):
        uri, local = name[1:].split("}", 1)
        return uri, local
    return "", name


def _clean_data_uri(uri: str) -> tuple[str, list[str]]:
    head, _, body = uri.partition(",")
    is_base64 = head.lower().endswith(";base64")
    try:
        raw = (
            base64.b64decode(unquote_to_bytes("".join(body.split())), validate=True)
            if is_base64
            else unquote_to_bytes(body)
        )
    except (binascii.Error, ValueError) as exc:
        raise FigureError(f"undecodable embedded image: {exc}") from exc
    cleaned, findings = clean_bytes(raw)
    if not findings:
        return uri, []
    mime = head[5:].split(";", 1)[0]
    encoded = base64.b64encode(cleaned).decode("ascii")
    return f"data:{mime};base64,{encoded}", [f"embedded image: {f}" for f in findings]


def _css_unescape(css: str) -> str:
    """Resolve CSS escapes, so that "#a\\.1" reads as the id it selects."""

    def character(match: re.Match[str]) -> str:
        if match[1] is None:
            return match[2]
        code = int(match[1], 16)
        return chr(code) if 0 < code <= 0x10FFFF else "\ufffd"

    return re.sub(r"\\(?:([0-9A-Fa-f]{1,6})\s?|(.))", character, css)


def _reject_local_path(value: str) -> None:
    if "file:" in value.lower() and re.search(r"\bfile:", value, re.I):
        raise FigureError(f"links to a local file: {value.strip()[:80]}")


def clean_svg(data: bytes) -> tuple[bytes, list[str]]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FigureError(f"malformed SVG: {exc}") from exc
    if _split(root.tag) != (SVG_NS, "svg"):
        raise FigureError("the root element is not an SVG in the SVG namespace")

    # ElementTree discards comments, processing instructions and the DOCTYPE
    # while parsing, so they have to be looked for in the source.
    findings = []
    if b"<!--" in data:
        findings.append("comment")
    if re.search(rb"<\?(?!xml\s)", data):
        findings.append("processing instruction")

    elements: set[str] = set()
    attributes: set[str] = set()

    def visit(element: ET.Element) -> None:
        tag = _split(element.tag)
        for name, value in list(element.attrib.items()):
            uri, local = _split(name)
            if (
                uri not in ATTRIBUTE_NAMESPACES
                or local.startswith(("data-", "aria-"))
                or (uri == XLINK_NS and local == "title")
                # draw.io keeps the whole diagram source in this attribute
                or (element is root and name == "content")
            ):
                attributes.add(local)
                del element.attrib[name]
                continue
            if tag == (SVG_NS, "image") and local == "href":
                if not value.strip().startswith("data:"):
                    raise FigureError(f"links to an external image: {value[:80]}")
                cleaned, embedded = _clean_data_uri(value.strip())
                if embedded:
                    findings.extend(embedded)
                    element.set(name, cleaned)
            elif local in ("href", "base", "style") or "url(" in value:
                _reject_local_path(value)
            if name == "style" and "-inkscape-" in value:
                attributes.add("-inkscape-* style")
                element.set(name, re.sub(r"\s*-inkscape-[^:;]*:[^;]*;?", "", value))
        if tag[1] == "style" and element.text:
            if "/*" in element.text:
                findings.append("CSS comment")
                element.text = re.sub(r"/\*.*?\*/", "", element.text, flags=re.S)
            _reject_local_path(element.text)
        kept: list[ET.Element] = []
        for child in element:
            uri, local = _split(child.tag)
            if uri not in ELEMENT_NAMESPACES or (
                uri == SVG_NS and local in DESCRIPTIVE_ELEMENTS
            ):
                elements.add(local)
                # The text after the dropped element belongs to its parent.
                if kept:
                    kept[-1].tail = (kept[-1].tail or "") + (child.tail or "")
                else:
                    element.text = (element.text or "") + (child.tail or "")
            else:
                visit(child)
                kept.append(child)
        element[:] = kept

    visit(root)

    # Exporters name groups after themselves ("matplotlib.axis_1"). An id that
    # nothing refers to has no effect on the picture.
    values = []
    css = []
    for element in root.iter():
        values += [v for k, v in element.attrib.items() if k != "id" and "#" in v]
        if _split(element.tag)[1] == "style":
            css.append(element.text or "")
    referenced = set(re.findall(r"#([^\s\"')]+)", "\n".join(values)))
    referenced |= {v.strip()[1:] for v in values if v.strip().startswith("#")}
    referenced |= {unquote(name) for name in referenced}
    stylesheet = _css_unescape("\n".join(css))
    referenced |= set(re.findall(r"\[\s*id\s*=\s*[\"']?([^\"'\]]+)", stylesheet))
    unused = 0
    for element in root.iter():
        identifier = element.get("id")
        if (
            identifier is not None
            and identifier not in referenced
            and f"#{identifier}" not in stylesheet
        ):
            unused += 1
            del element.attrib["id"]

    if elements:
        findings.append("elements: " + ", ".join(sorted(elements)))
    if attributes:
        findings.append("attributes: " + ", ".join(sorted(attributes)))
    if unused:
        findings.append(f"{unused} unused id(s)")
    if not findings:
        return data, []
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n", findings


# --- Dispatch ---------------------------------------------------------------


def clean_bytes(data: bytes) -> tuple[bytes, list[str]]:
    """Return the figure without metadata and a description of what was dropped."""
    if data.startswith(PNG_SIGNATURE):
        return clean_png(data)
    if data.startswith(b"\xff\xd8"):
        return clean_jpeg(data)
    if re.search(rb"<(?:\w+:)?svg[\s>]", data[:65536]):
        return clean_svg(data)
    raise FigureError("unsupported image format; convert it to PNG, JPEG or SVG")


def collect(paths: list[Path]) -> list[Path]:
    """Expand directories to the image files in them."""
    figures = []
    for path in paths:
        if path.is_dir():
            figures += sorted(
                p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
            )
        elif not path.exists():
            raise FigureError(f"{path}: no such file")
        elif path.suffix.lower() in IMAGE_SUFFIXES:
            figures.append(path)
    return figures


def replace_file(path: Path, data: bytes) -> None:
    """Replace path atomically, keeping its permissions."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("mode", choices=("check", "clean"))
    parser.add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args(argv)

    try:
        figures = collect(args.paths or [p for p in (Path("images"),) if p.exists()])
    except FigureError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    dirty = failed = 0
    for path in figures:
        try:
            cleaned, findings = clean_bytes(path.read_bytes())
        except FigureError as exc:
            print(f"Error: {path}: {exc}", file=sys.stderr)
            failed += 1
            continue
        if not findings:
            continue
        dirty += 1
        if args.mode == "clean":
            replace_file(path, cleaned)
            print(f"{path}: removed {'; '.join(findings)}")
        else:
            print(f"{path}: {'; '.join(findings)}", file=sys.stderr)

    if failed:
        return 2
    if dirty and args.mode == "check":
        print("Strip figure metadata with `make clean-figures`.", file=sys.stderr)
        return 1
    print(f"Figures: {len(figures)} checked, {dirty} cleaned, no metadata left.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
