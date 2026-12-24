"""Tests for lookalike_letters.py, run against the vendored clean_paste.py."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lookalike_letters as ll  # noqa: E402

LATIN_O = "o"
DIRTY = f"пр{LATIN_O}грамма"
clean = ll.load_clean()


class FixTest(unittest.TestCase):
    def assert_untouched(self, text: str, words: set[str] = frozenset()) -> None:
        self.assertEqual(ll.fix(text, set(words), clean), (text, []))

    def test_prose_is_fixed_and_located(self):
        text, findings = ll.fix(f"Первая строка.\nЭто {DIRTY}, да.\n", set(), clean)
        self.assertEqual(text, "Первая строка.\nЭто программа, да.\n")
        self.assertEqual(findings, ["2: пр[o]грамма,"])

    def test_formulas_and_code_are_left_alone(self):
        for body in (
            "$T_{вx}$",
            "$$\\sum x_{мaкс}$$",
            "$$\nx_{мaкс}\n$$",
            f"`{DIRTY}`",
            f"``a ` {DIRTY}``",
            f"```c\n// {DIRTY}\n```",
            f"~~~\n{DIRTY}\n\n{DIRTY}\n~~~",
        ):
            with self.subTest(body):
                self.assert_untouched(f"Текст\n\n{body}\n\nтекст.\n")

    def test_prose_around_protected_spans_is_still_checked(self):
        text, findings = ll.fix(
            f"{DIRTY} $x$ {DIRTY}\n\n```\na\n```\n\n{DIRTY} `b` {DIRTY}\n", set(), clean
        )
        self.assertNotIn(DIRTY, text)
        self.assertEqual([f.split(":")[0] for f in findings], ["1", "1", "7", "7"])

    def test_prices_are_not_a_formula(self):
        _, findings = ll.fix(f"Цена $5, {DIRTY}, цена $6.", set(), clean)
        self.assertEqual(len(findings), 1)

    def test_listed_word_is_exempt_as_a_whole_word_only(self):
        self.assert_untouched("Плотность ρс мала.", {"ρс"})
        self.assertTrue(ll.fix("Плотность ρса мала.", {"ρс"}, clean)[1])

    def test_typography_and_references_survive(self):
        self.assert_untouched("А.\u00a0Иванов – см. [@ivanov2023], рис. @ref:fig:time~а, https://a.org/?x=1\n")


class CommandLineTest(unittest.TestCase):
    def run_main(self, *arguments) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return ll.main([str(a) for a in arguments])

    def test_check_reports_and_clean_fixes(self):
        with tempfile.TemporaryDirectory() as directory:
            paper = Path(directory) / "paper.md"
            source = f"{DIRTY}\r\n$T_{{вx}}$\r\n".encode()
            paper.write_bytes(source)
            self.assertEqual(self.run_main("check", paper), 1)
            self.assertEqual(paper.read_bytes(), source)
            self.assertEqual(self.run_main("clean", paper), 0)
            self.assertEqual(paper.read_bytes(), "программа\r\n$T_{вx}$\r\n".encode())
            self.assertEqual(self.run_main("check", paper), 0)
            self.assertEqual(self.run_main("check", Path(directory) / "none.md"), 2)


if __name__ == "__main__":
    unittest.main()
