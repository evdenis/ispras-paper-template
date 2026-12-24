"""Tests for figure_metadata.py. Fixtures are built here, byte by byte."""

import base64
import contextlib
import io
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import figure_metadata as fm  # noqa: E402


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(*extra: bytes) -> bytes:
    return (
        fm.PNG_SIGNATURE
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
        + chunk(b"pHYs", struct.pack(">IIB", 11811, 11811, 1))
        + b"".join(extra)
        + chunk(b"IDAT", zlib.compress(b"\0\x7f"))
        + chunk(b"IEND", b"")
    )


def segment(marker: int, body: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(body) + 2) + body


JFIF = segment(0xE0, b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0")
# Two scans, with a stuffed byte and a restart marker in the entropy-coded data.
SCANS = (
    segment(0xDA, b"\x01\x01\0\0\x3f\0") + b"\x12\xff\0\x34\xff\xd0\x56"
    + segment(0xDA, b"\x01\x01\0\0\x3f\0") + b"\x78"
)


def jpeg(*extra: bytes, tail: bytes = b"") -> bytes:
    return b"\xff\xd8" + JFIF + b"".join(extra) + segment(0xDB, b"\0" * 65) + SCANS + b"\xff\xd9" + tail


def exif(orientation: int, order: str = "<") -> bytes:
    mark = b"II*\0" if order == "<" else b"MM\0*"
    entries = struct.pack(order + "HHII", 0x0131, 2, 4, 0x41424300) + struct.pack(
        order + "HHIHH", 0x0112, 3, 1, orientation, 0
    )
    return segment(0xE1, b"Exif\0\0" + mark + struct.pack(order + "IH", 8, 2) + entries + b"\0" * 4)


def svg(body: str, attributes: str = "", prolog: str = "") -> bytes:
    return (
        f'<?xml version="1.0"?>{prolog}<svg xmlns="{fm.SVG_NS}" xmlns:xlink="{fm.XLINK_NS}" '
        f'width="10" height="10" {attributes}>{body}</svg>'
    ).encode()


class CleanCase(unittest.TestCase):
    def assert_cleans_to(self, dirty: bytes, clean: bytes) -> list[str]:
        result, findings = fm.clean_bytes(dirty)
        self.assertEqual(result, clean)
        self.assertTrue(findings)
        self.assert_clean(result)
        return findings

    def assert_clean(self, data: bytes) -> None:
        self.assertEqual(fm.clean_bytes(data), (data, []))


class PngTest(CleanCase):
    def test_clean_file_is_untouched(self):
        self.assert_clean(png())

    def test_colour_and_resolution_survive(self):
        self.assert_clean(png(chunk(b"iCCP", b"sRGB\0\0" + zlib.compress(b"x")), chunk(b"gAMA", b"\0\0\xb1\x8f")))

    def test_metadata_chunks_are_dropped_and_named(self):
        findings = self.assert_cleans_to(
            png(
                chunk(b"tEXt", b"parameters\0a prompt"),
                chunk(b"iTXt", b"XML:com.adobe.xmp\0\0\0\0\0<x/>"),
                chunk(b"eXIf", b"MM\0*"),
                chunk(b"tIME", b"\x07\xea\x01\x01\0\0\0"),
            ),
            png(),
        )
        self.assertIn("PNG chunk tEXt (parameters)", findings)

    def test_unknown_chunk_counts_as_metadata(self):
        self.assert_cleans_to(png(chunk(b"caBX", b"c2pa")), png())

    def test_trailing_data_is_dropped(self):
        self.assert_cleans_to(png() + b"secret", png())

    def test_truncated_file_is_an_error(self):
        for cut in (20, len(png()) - 3):
            with self.assertRaises(fm.FigureError):
                fm.clean_bytes(png()[:cut])


class JpegTest(CleanCase):
    def test_clean_file_is_untouched(self):
        self.assert_clean(jpeg())
        self.assert_clean(jpeg(segment(0xE2, b"ICC_PROFILE\0\x01\x01x"), segment(0xEE, b"Adobe\0d\0\0\0\0\x01")))

    def test_metadata_segments_are_dropped(self):
        self.assert_cleans_to(
            jpeg(
                exif(1),
                segment(0xE1, b"http://ns.adobe.com/xap/1.0/\0<x/>"),
                segment(0xED, b"Photoshop 3.0\0"),
                segment(0xEB, b"JP\0\0c2pa"),
                segment(0xFE, b"made with"),
            ),
            jpeg(),
        )

    def test_orientation_is_the_only_exif_kept(self):
        for order in "<>":
            cleaned, findings = fm.clean_bytes(jpeg(exif(6, order)))
            self.assertEqual(findings, ["EXIF"])
            self.assertNotIn(b"ABC", cleaned)
            self.assertNotIn(b"CBA", cleaned)
            self.assertIn(fm._orientation_payload(6), cleaned)
            self.assertEqual(fm._exif_orientation(fm._orientation_payload(6)), 6)
            self.assert_clean(cleaned)

    def test_jfif_thumbnail_is_dropped(self):
        thumb = segment(0xE0, b"JFIF\0\x01\x01\0\0\x01\0\x01\x01\x01abc")
        self.assert_cleans_to(jpeg().replace(JFIF, thumb), jpeg())

    def test_second_image_after_the_end_is_dropped(self):
        self.assert_cleans_to(jpeg(tail=jpeg()), jpeg())

    def test_truncated_file_is_an_error(self):
        for cut in (3, 30, len(jpeg()) - 2):
            with self.assertRaises(fm.FigureError):
                fm.clean_bytes(jpeg()[:cut])


class SvgTest(CleanCase):
    def clean(self, data: bytes) -> tuple[str, str]:
        result, findings = fm.clean_bytes(data)
        self.assert_clean(result)
        return result.decode(), "; ".join(findings)

    def test_clean_file_is_untouched(self):
        self.assert_clean(svg('<defs><path id="a.1" d="M0 0"/></defs><use xlink:href="#a.1"/><text>a &lt; b</text>'))

    def test_descriptions_comments_and_editor_data_are_dropped(self):
        text, _ = self.clean(
            svg(
                "<!-- in --><metadata><x>who</x></metadata><title>t</title><desc>d</desc>"
                '<ink:grid xmlns:ink="urn:ink"/><rect data-tool="x" aria-label="y" width="1"/>',
                'xmlns:s="urn:s" s:docname="/home/user/a.svg" content="&lt;mxfile agent=&quot;x&quot;>"',
                "<!-- Created with matplotlib -->",
            )
        )
        for word in ("who", "grid", "docname", "mxfile", "data-", "aria-", "<!--", "title", "desc"):
            self.assertNotIn(word, text)
        self.assertIn('<rect width="1"', text)

    def test_unused_ids_go_and_used_ones_stay(self):
        text, findings = self.clean(
            svg(
                "<style>#styled{fill:red}</style>"
                '<clipPath id="clip.1"><rect width="1" height="1"/></clipPath>'
                '<g id="matplotlib.axis_1" clip-path="url(#clip.1)"/><g id="styled"/>'
            )
        )
        self.assertEqual(findings, "1 unused id(s)")
        self.assertNotIn("matplotlib", text)
        self.assertIn('id="clip.1"', text)
        self.assertIn('id="styled"', text)

    def test_ids_referenced_in_an_encoded_form_stay(self):
        for body in (
            '<path id="путь" d="M0 0"/><use xlink:href="#%D0%BF%D1%83%D1%82%D1%8C"/>',
            '<path id="a(1)" d="M0 0"/><use xlink:href="#a(1)"/>',
            '<style>#a\\.1{fill:red}</style><path id="a.1" d="M0 0"/>',
            '<style>#\\31 a{fill:red}</style><path id="1a" d="M0 0"/>',
            "<style>[id='a']{fill:red}</style><path id=\"a\" d=\"M0 0\"/>",
        ):
            with self.subTest(body):
                self.assert_clean(svg(body))

    def test_text_after_a_dropped_element_survives(self):
        text, _ = self.clean(svg("<text>a<title>x</title>b<tspan>c</tspan><desc>y</desc>d</text>"))
        self.assertIn("<text>ab<tspan>c</tspan>d</text>", text)
        text, _ = self.clean(svg("<text>a<title>x</title> <tspan>b</tspan></text>"))
        self.assertIn("<text>a <tspan>b</tspan></text>", text)

    def test_embedded_raster_is_cleaned(self):
        def image(data: bytes) -> bytes:
            uri = "data:image/png;base64," + base64.b64encode(data).decode()
            return svg(f'<image width="1" height="1" xlink:href="{uri}"/>')

        self.assert_clean(image(png()))
        percent_encoded = quote(base64.b64encode(png()))
        self.assert_clean(svg(f'<image xlink:href="data:image/png;base64,{percent_encoded}"/>'))
        text, findings = self.clean(image(png(chunk(b"tEXt", b"Software\0x"))))
        self.assertIn(base64.b64encode(png()).decode(), text)
        self.assertIn("embedded image", findings)

    def test_external_image_is_an_error(self):
        with self.assertRaises(fm.FigureError):
            fm.clean_bytes(svg('<image xlink:href="file:///home/user/a.png"/>'))

    def test_link_to_a_local_file_is_an_error(self):
        for body in (
            '<use xlink:href="file:///home/user/a.svg#x"/>',
            '<filter id="f"><feImage xlink:href="file:///home/user/a.png"/></filter>',
            '<style>@import url("file:///home/user/a.css");</style>',
            '<g xml:base="file:///home/user/"/>',
        ):
            with self.subTest(body), self.assertRaises(fm.FigureError):
                fm.clean_bytes(svg(body))
        self.assert_clean(svg('<a xlink:href="https://a.org/"><text>file: a</text></a>'))

    def test_malformed_or_foreign_document_is_an_error(self):
        for data in (b"<svg", b"<html><svg></html>", b"<svg><g/></svg>"):
            with self.assertRaises(fm.FigureError):
                fm.clean_bytes(data)


class CommandLineTest(unittest.TestCase):
    def run_main(self, *arguments) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return fm.main([str(a) for a in arguments])

    def test_check_reports_and_clean_fixes(self):
        with tempfile.TemporaryDirectory() as directory:
            figure = Path(directory) / "sub" / "a.PNG"
            figure.parent.mkdir()
            dirty = png(chunk(b"tEXt", b"Software\0x"))
            figure.write_bytes(dirty)
            figure.chmod(0o640)
            (Path(directory) / "source.drawio").write_text("ignored")
            self.assertEqual(self.run_main("check", directory), 1)
            self.assertEqual(figure.read_bytes(), dirty)
            self.assertEqual(self.run_main("clean", directory), 0)
            self.assertEqual(figure.read_bytes(), png())
            self.assertEqual(figure.stat().st_mode & 0o777, 0o640)
            self.assertEqual(self.run_main("check", directory), 0)
            self.assertEqual([p.name for p in figure.parent.iterdir()], ["a.PNG"])

    def test_unsupported_format_and_missing_path_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "a.gif").write_bytes(b"GIF89a")
            self.assertEqual(self.run_main("check", directory), 2)
            self.assertEqual(self.run_main("clean", directory), 2)
            self.assertEqual(self.run_main("check", Path(directory) / "none.png"), 2)


if __name__ == "__main__":
    unittest.main()
