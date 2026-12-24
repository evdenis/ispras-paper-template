"""Tests for artifact_metadata.py.

The PDF tests need qpdf, and those that strip a DOCX the watermarks-remover
submodule; see README.md for both.
"""

import io
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifact_metadata as am  # noqa: E402
from figure_metadata import _orientation_payload  # noqa: E402
from test_figure_metadata import chunk, exif, jpeg, png, segment  # noqa: E402

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
CLEAN_PARTS = {
    "[Content_Types].xml": "<Types/>",
    "_rels/.rels": "<Relationships/>",
    **am.EMPTY_PROPERTIES,
    "word/document.xml": f"<w:document {W}><w:p><w:t>А.\u00a0Иванов</w:t></w:p></w:document>",
    "word/_rels/document.xml.rels": '<Relationships><Relationship Id="r1" TargetMode="External" '
                                    'Target="https://a.org/?x=1&amp;y=2"/></Relationships>',
}


def docx(changes: dict | None = None, date=am.ZIP_EPOCH) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as package:
        for name, body in {**CLEAN_PARTS, **(changes or {})}.items():
            package.writestr(zipfile.ZipInfo(name, date), body)
    return output.getvalue()


def part(package: bytes, name: str) -> bytes:
    return zipfile.ZipFile(io.BytesIO(package)).read(name)


def pdf(info: str = "", catalog: str = "", image: bytes = b"", trailer: str = "",
        filters: str = "/DCTDecode") -> bytes:
    """Assemble a one-page PDF with a correct cross-reference table."""
    objects = [
        f"<< /Type /Catalog /Pages 2 0 R {catalog} >>".encode(),
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 9 9] /Resources << /XObject << /I 4 0 R >> >> >>",
        b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray "
        b"/BitsPerComponent 8 /Filter %s /Length %d >>\nstream\n%s\nendstream"
        % (filters.encode(), len(image), image),
        b"<< /Type /Metadata /Subtype /XML /Length 4 >>\nstream\n<x/>\nendstream" if "Metadata" in catalog else b"null",
        f"<< {info} >>".encode(),
    ]
    out, offsets = b"%PDF-1.5\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"xref\n0 7\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    trailer += " /Info 6 0 R" if info else ""
    return out + table + f"trailer\n<< /Size 7 /Root 1 0 R {trailer} >>\n".encode() + b"startxref\n%d\n%%%%EOF\n" % len(out)


class DocxTest(unittest.TestCase):
    def assert_scrubbed(self, changes: dict, name: str, expected: bytes) -> None:
        dirty = docx(changes)
        self.assertTrue(am.check(dirty))
        cleaned, _ = am.scrub_docx(dirty)
        self.assertEqual(part(cleaned, name), expected)
        self.assertEqual(am.check(cleaned), [])

    def test_clean_package_passes(self):
        self.assertEqual(am.check(docx()), [])

    def test_properties_are_emptied(self):
        for name, empty in am.EMPTY_PROPERTIES.items():
            self.assert_scrubbed({name: "<x>2026-01-01T00:00:00Z</x>"}, name, empty)

    def test_zip_timestamps_are_reset(self):
        dirty = docx(date=(2026, 12, 24, 1, 2, 4))
        self.assertEqual(am.check(dirty), ["ZIP timestamps"])
        self.assertEqual(am.check(am.scrub_docx(dirty)[0]), [])

    def test_revision_ids_and_image_paths_are_removed(self):
        self.assert_scrubbed(
            {"word/document.xml": f'<w:p {W} w:rsidR="00A1" w:rsidRDefault="00A2" w:x="1">'
                                  '<pic:cNvPr descr="https://a.org/x?host=secret" id="1"/></w:p>'},
            "word/document.xml",
            f'<w:p {W} w:x="1"><pic:cNvPr descr="" id="1"/></w:p>'.encode(),
        )
        self.assert_scrubbed(
            {"word/styles.xml": f'<w:styles {W}><w:rsid w:val="00A1"></w:rsid><w:rsid w:val="00A2"/><w:b/></w:styles>'},
            "word/styles.xml",
            f"<w:styles {W}><w:b/></w:styles>".encode(),
        )
        self.assert_scrubbed(
            {"word/settings.xml": f'<w:settings {W}><w:rsids><w:rsidRoot w:val="1"/></w:rsids>'
                                  '<w15:docId w15:val="{A}"/><w:zoom/></w:settings>'},
            "word/settings.xml",
            f"<w:settings {W}><w:zoom/></w:settings>".encode(),
        )

    def test_alternative_text_is_kept(self):
        self.assertEqual(am.check(docx({"word/document.xml": '<wp:docPr descr="Listing of a.png"/>'})), [])

    def test_embedded_figures_are_cleaned(self):
        self.assert_scrubbed(
            {"word/media/a.png": png(chunk(b"tEXt", b"Software\0x"))}, "word/media/a.png", png()
        )

    def test_what_cannot_be_removed_is_reported(self):
        for name, body in {
            "docProps/custom.xml": "<x/>",
            "customXml/item1.xml": "<x/>",
            "word/media/a.emf": b"\x01\0\0\0",
            "word/comments.xml": f'<w:comments {W}><w:comment w:author="Someone"/></w:comments>',
            "word/people.xml": '<w15:people><w15:person w15:author="Someone"/></w15:people>',
            "word/embeddings/Sheet1.xlsx": b"PK",
            "word/_rels/settings.xml.rels": '<Relationship Target="file:///C:/Users/x/Normal.dotm"/>',
        }.items():
            with self.subTest(name):
                cleaned, _ = am.scrub_docx(docx({name: body}))
                self.assertEqual(len(am.check(cleaned)), 1)


class PdfTest(unittest.TestCase):
    def check(self, data: bytes) -> str:
        return "; ".join(am.check(data))

    def test_clean_file_passes(self):
        self.assertEqual(self.check(pdf(image=jpeg())), "")

    def test_metadata_is_found_wherever_it_is(self):
        self.assertIn("/Producer", self.check(pdf(info="/Producer (LibreOffice)", image=jpeg())))
        self.assertIn("/Info", self.check(pdf(info="/Company (ACME)", image=jpeg())))
        found = self.check(pdf(catalog="/Metadata 5 0 R", image=jpeg()))
        self.assertIn("/Metadata", found)
        self.assertIn("XMP packet", found)
        self.assertIn("EXIF", self.check(pdf(image=jpeg(exif(1)))))
        self.assertIn("unreadable image", self.check(pdf(image=b"junk")))

    def test_missing_qpdf_is_an_error(self):
        with mock.patch.object(am.shutil, "which", return_value=None):
            with self.assertRaises(am.ArtifactError):
                self.check(pdf(image=jpeg()))


class StripTest(unittest.TestCase):
    def strip(self, data: bytes) -> tuple[list[str], bytes | None]:
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "paper.tmp", Path(directory) / "out.tmp"
            source.write_bytes(data)
            left = am.strip(source, output)
            self.assertLessEqual({p.name for p in Path(directory).iterdir()}, {"paper.tmp", "out.tmp"})
            return left, output.read_bytes() if output.exists() else None

    def test_docx_keeps_text_and_links(self):
        left, result = self.strip(docx({"docProps/core.xml": "<x>who</x>"}, date=(2026, 1, 1, 0, 0, 0)))
        self.assertEqual(left, [])
        self.assertIn("А.\u00a0Иванов".encode(), part(result, "word/document.xml"))
        self.assertIn(b"?x=1&amp;y=2", part(result, "word/_rels/document.xml.rels"))

    def test_docx_keeps_what_a_jpeg_needs_to_render(self):
        orientation = segment(0xE1, _orientation_payload(6))
        colour = segment(0xE2, b"ICC_PROFILE\0\x01\x01x") + segment(0xEE, b"Adobe\0d\0\0\0\0\x01")
        dirty = jpeg(exif(6), colour, segment(0xFE, b"made with"))
        left, result = self.strip(docx({"word/media/a.jpg": dirty}))
        self.assertEqual(left, [])
        self.assertEqual(part(result, "word/media/a.jpg"), jpeg(orientation, colour))

    def test_pdf_loses_metadata_and_nothing_else(self):
        dirty, clean = jpeg(exif(1)), jpeg()
        for name, image, filters in (
            ("plain", dirty, "/DCTDecode"),
            ("deflated", zlib.compress(dirty), "[/FlateDecode /DCTDecode]"),
        ):
            with self.subTest(name):
                left, result = self.strip(pdf(
                    info="/Producer (LibreOffice) /Company (ACME)",
                    catalog="/Lang (ru-RU) /Metadata 5 0 R /PieceInfo << /X << /LastModified (D:2026) >> >>",
                    image=image,
                    filters=filters,
                    trailer="/DocChecksum /" + "0A" * 16,
                ))
                self.assertEqual(left, [])
                self.assertIn(b"/Lang", result)
                self.assertIn(clean, result)
                for trace in (b"LibreOffice", b"ACME", b"/DocChecksum", b"<x/>", b"/PieceInfo"):
                    self.assertNotIn(trace, result)

    def test_nothing_is_written_when_metadata_is_left(self):
        with mock.patch.object(am, "strip_docx", side_effect=lambda data: data):
            left, result = self.strip(docx({"docProps/custom.xml": "<x/>"}))
        self.assertTrue(left)
        self.assertIsNone(result)

    def test_missing_submodule_is_an_error(self):
        with mock.patch.dict(am.os.environ, {"WMR_DIR": "/nonexistent"}):
            with self.assertRaises(am.ArtifactError):
                self.strip(docx())


if __name__ == "__main__":
    unittest.main()
