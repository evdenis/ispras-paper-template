#!/usr/bin/env python3
"""Strip metadata from a built DOCX or PDF, or check that none is left.

Both commands use the same scan. `strip` applies it and then scans the result
again, so whatever cannot be removed fails the build instead of passing
unnoticed.

A DOCX first goes through watermarks-remover, which also removes invisible
characters from the text. It is called as a library rather than through
clean_file.py, whose CLI always normalizes "exotic" spaces. On this paper that
rewrites every NO-BREAK SPACE in the body to a plain space and destroys the
typography the journal expects, where an initial or an abbreviation is glued to
what follows.

Usage:
    artifact_metadata.py strip INPUT -o OUTPUT
    artifact_metadata.py check FILE [FILE ...]

The format is detected from the content, so staging names such as
paper.docx.tmp work. Exit codes: 0 clean, 1 metadata found, 2 error. `strip`
replaces OUTPUT atomically, and only when the result passes the check.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

from figure_metadata import FigureError, clean_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent


class ArtifactError(RuntimeError):
    """The artifact cannot be processed."""


# --- DOCX -------------------------------------------------------------------

EMPTY_PROPERTIES = {
    "docProps/core.xml": (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        b'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        b'metadata/core-properties"/>'
    ),
    "docProps/app.xml": (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        b'extended-properties"/>'
    ),
}
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
FIGURES = "word/media/"

# Word's revision-save and document ids, which link files edited on one machine.
REVISION_IDS = re.compile(
    rb'\s+w:rsid\w*="[^"]*"'
    rb"|<w:rsids>.*?</w:rsids>|<w:rsids/>"
    rb"|<w:rsid\s[^>]*?/>|<w:rsid\s[^>]*>\s*</w:rsid>"
    rb"|<w1[45]:docId\s[^>]*/>",
    re.S,
)
# Pandoc stores the path of the source file here; alternative text goes into the
# wp:docPr element and is left alone.
IMAGE_PATH = re.compile(rb'(<pic:cNvPr\b[^>]*?\sdescr=)"[^"]+"')


def _open_package(data: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ArtifactError(f"not a DOCX package: {exc}") from exc


def scrub_docx(data: bytes, original: bytes | None = None) -> tuple[bytes, list[str]]:
    """Return the package without metadata, and what was or has to be removed.

    Figures are taken from the original package if one is given: upstream drops
    the JPEG orientation, ICC profile and Adobe marker the picture depends on.
    """
    findings: list[str] = []
    output = io.BytesIO()
    source = _open_package(data)
    figures = _open_package(original) if original else source

    with source, figures, zipfile.ZipFile(output, "w") as target:
        if source.comment:
            findings.append("ZIP comment")
        if any(i.date_time != ZIP_EPOCH or i.extra for i in source.infolist()):
            findings.append("ZIP timestamps")
        for info in source.infolist():
            name = info.filename
            if info.is_dir():
                continue
            is_figure = name.startswith(FIGURES)
            part = (figures if is_figure else source).read(name)

            if is_figure:
                try:
                    part, found = clean_bytes(part)
                except FigureError as exc:
                    found = [str(exc)]
                findings += [f"{name}: {finding}" for finding in found]
            elif name in EMPTY_PROPERTIES:
                if part != EMPTY_PROPERTIES[name]:
                    findings.append(f"{name}: document properties")
                    part = EMPTY_PROPERTIES[name]
            elif name.startswith(("docProps/", "customXml/")):
                findings.append(f"{name}: custom properties")
            elif name.endswith(".rels"):
                if re.search(rb'Target="file:', part, re.I):
                    findings.append(f"{name}: link to a local file")
            elif name.endswith(".xml"):
                part, count = REVISION_IDS.subn(b"", part)
                if count:
                    findings.append(f"{name}: revision ids")
                part, count = IMAGE_PATH.subn(rb'\1""', part)
                if count:
                    findings.append(f"{name}: image paths")
                # word/people.xml keeps w15:author after the comments are gone.
                if re.search(rb'\sw(?:15)?:author="[^"]+"', part):
                    findings.append(f"{name}: author of a comment or tracked change")
            elif not name.startswith("word/fonts/"):
                # An embedded workbook or macro project has properties of its own.
                findings.append(f"{name}: embedded file, which cannot be checked")

            entry = zipfile.ZipInfo(name, ZIP_EPOCH)
            if not name.endswith((".png", ".jpg", ".jpeg")):  # compressed already
                entry.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(entry, part)
    return output.getvalue(), findings


def strip_docx(data: bytes) -> bytes:
    # The Makefile exports WMR_DIR, so an overridden checkout is used here too.
    scripts = REPO_ROOT / (os.environ.get("WMR_DIR") or "lib/watermarks-remover") / "service/scripts"
    if not (scripts / "container_meta.py").is_file():
        raise ArtifactError("watermarks-remover submodule not initialized. Run 'make setup'.")
    if str(scripts) not in sys.path:
        sys.path.append(str(scripts))
    from container_meta import clean_docx

    # Upstream need not clean figures that are then taken from the original.
    without_figures = io.BytesIO()
    with _open_package(data) as source, zipfile.ZipFile(without_figures, "w") as target:
        for info in source.infolist():
            target.writestr(info, b"" if info.filename.startswith(FIGURES) else source.read(info))
    cleaned, _ = clean_docx(without_figures.getvalue(), normalize_spaces=False)
    return scrub_docx(cleaned, original=data)[0]


# --- PDF --------------------------------------------------------------------

PDF_METADATA_KEYS = {
    "/Author", "/CreationDate", "/Creator", "/DocChecksum", "/Info",
    "/LastModified", "/Metadata", "/ModDate", "/PieceInfo", "/Producer",
}


def _qpdf(*arguments: str | Path) -> bytes:
    if shutil.which("qpdf") is None:
        raise ArtifactError("qpdf not found. Install it (see README.md).")
    result = subprocess.run(["qpdf", *arguments], capture_output=True, check=False)
    if result.returncode not in (0, 3):  # 3: succeeded with warnings
        raise ArtifactError(f"qpdf: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def _without_metadata(value: object, dropped: set[str]) -> object:
    """Copy a PDF object without its metadata keys, adding them to dropped."""
    if isinstance(value, dict):
        dropped |= PDF_METADATA_KEYS & value.keys()
        return {
            key: _without_metadata(item, dropped)
            for key, item in value.items()
            if key not in PDF_METADATA_KEYS
        }
    if isinstance(value, list):
        return [_without_metadata(item, dropped) for item in value]
    return value


def _clean_pdf_image(stream: dict) -> list[str]:
    """Clean a JPEG stream in place and return the findings."""
    filters = stream["dict"].get("/Filter", [])
    filters = [filters] if isinstance(filters, str) else filters
    if "/JPXDecode" in filters:
        return ["JPEG 2000 image, which cannot be checked"]
    if "/DCTDecode" not in filters:
        return []
    try:
        image = base64.b64decode(stream["data"])
        if filters == ["/FlateDecode", "/DCTDecode"]:
            image = zlib.decompress(image)
        image, findings = clean_bytes(image)
    except (FigureError, zlib.error) as exc:
        return [f"unreadable image: {exc}"]
    if findings:
        stream["data"] = base64.b64encode(image).decode("ascii")
        stream["dict"]["/Filter"] = "/DCTDecode"
        stream["dict"].pop("/DecodeParms", None)
    return findings


def scan_pdf(data: bytes) -> tuple[dict, list[str]]:
    """Return a qpdf JSON update that removes the metadata, and what was found."""
    findings = []
    # exiftool edits a PDF by appending an update that can be reverted.
    if b"%BeginExifToolUpdate" in data:
        findings.append("reversible exiftool update")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "in.pdf"
        path.write_bytes(data)
        dump = _qpdf("--json=2", "--json-stream-data=inline", "--decode-level=none", path)
    header, objects = json.loads(dump)["qpdf"]
    update = {}
    for key, entry in objects.items():
        dropped: set[str] = set()
        cleaned = _without_metadata(entry, dropped)
        found = sorted(dropped)
        if "'/EmbeddedFiles':" in str(entry.get("value")):
            found.append("attached files, which cannot be checked")
        if "stream" in cleaned:
            if cleaned["stream"]["dict"].get("/Type") == "/Metadata":
                found.append("XMP packet")
            found += _clean_pdf_image(cleaned["stream"])
        if found:
            update[key] = cleaned
            findings += [f"{key.removeprefix('obj:')}: {finding}" for finding in found]
    return {"qpdf": [header, update]}, findings


def strip_pdf(data: bytes) -> bytes:
    """Remove metadata without touching page content or re-encoding images.

    qpdf writes only the objects still in use, which drops the old ones. The
    file names matter: in Ubuntu 26.04 AppArmor lets qpdf open only files with
    the extension of a document.
    """
    with tempfile.TemporaryDirectory() as directory:
        source, update, output = (Path(directory) / n for n in ("in.pdf", "update.json", "out.pdf"))
        source.write_bytes(data)
        update.write_text(json.dumps(scan_pdf(data)[0]), encoding="utf-8")
        _qpdf(source, f"--update-from-json={update}", output)
        return output.read_bytes()


# --- Command line -----------------------------------------------------------


def _is_pdf(data: bytes) -> bool:
    if data.startswith(b"%PDF-"):
        return True
    if data.startswith(b"PK"):
        return False
    raise ArtifactError("neither a DOCX nor a PDF")


def check(data: bytes) -> list[str]:
    return (scan_pdf if _is_pdf(data) else scrub_docx)(data)[1]


def strip(path: Path, output: Path) -> list[str]:
    """Write a clean copy to output. Return what is left; then nothing is written."""
    data = path.read_bytes()
    cleaned = (strip_pdf if _is_pdf(data) else strip_docx)(data)
    left = check(cleaned)
    if not left:
        with tempfile.TemporaryDirectory(dir=output.resolve().parent) as directory:
            staged = Path(directory) / output.name
            staged.write_bytes(cleaned)
            os.replace(staged, output)
    return left


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    strip_parser = commands.add_parser("strip")
    strip_parser.add_argument("path", type=Path)
    strip_parser.add_argument("-o", "--output", type=Path, required=True)
    check_parser = commands.add_parser("check")
    check_parser.add_argument("paths", type=Path, nargs="+")
    args = parser.parse_args(argv)

    status = 0
    for path in [args.path] if args.command == "strip" else args.paths:
        try:
            if args.command == "strip":
                left = strip(path, args.output)
            else:
                left = check(path.read_bytes())
        except (ArtifactError, OSError) as exc:
            print(f"Error: {path}: {exc}", file=sys.stderr)
            return 2
        if left:
            status = 1
            print(f"Error: metadata left in {path}:", file=sys.stderr)
            for finding in left:
                print(f"  - {finding}", file=sys.stderr)
        else:
            print(f"[metadata] {args.output if args.command == 'strip' else path}: clean")
    return status


if __name__ == "__main__":
    sys.exit(main())
