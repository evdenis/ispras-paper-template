#!/usr/bin/env python3
"""Find or fix Latin and Greek letters that pose as Cyrillic in Russian words.

The rules, and those for chatbot residue such as citation markers, come from
clean_paste.py of the vendored humanizer-ru skill. That script also rewrites
formulas and some code blocks, where mixed alphabets are legitimate: a Latin
variable often has a Cyrillic index. Here formulas and code are left alone, and
so are the words listed in spelling.dict, for a symbol that has to stand in the
prose.

Usage: lookalike_letters.py check|clean FILE [--dictionary spelling.dict]

`check` exits with 1 if anything is found, `clean` fixes it in place. Exit code
2 means the check could not run.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_SCRIPTS = REPO_ROOT / ".claude" / "skills" / "humanizer-ru" / "scripts"

PROTECTED = (
    r"^[ ]{0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n(?:.*?\n)??[ ]{0,3}(?P=fence)[`~]*[ \t]*$",
    r"\$\$.*?\$\$",
    r"(?<!`)(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`)",
    # Pandoc's rule: no space inside the dollars, no digit after them.
    r"(?<!\\)\$(?=\S)(?:\\.|[^$\\\n]|\n(?!\s*\n))+?(?<=\S)\$(?!\d)",
)


def load_clean() -> Callable[[str], tuple[str, dict[str, int]]]:
    sys.path.insert(0, str(SKILL_SCRIPTS))
    from clean_paste import clean

    return clean


def mark(before: str, after: str) -> str:
    """Bracket the letters that differ, since they look the same."""
    if len(before) != len(after):
        return before
    return "".join(b if b == a else f"[{b}]" for b, a in zip(before, after))


def fix(text: str, words: set[str], clean: Callable) -> tuple[str, list[str]]:
    """Return the corrected text and one finding per changed word."""
    patterns = list(PROTECTED)
    if words:
        listed = "|".join(sorted(map(re.escape, words), key=len, reverse=True))
        patterns.append(rf"(?<!\w)(?:{listed})(?!\w)")
    protected = re.compile("|".join(patterns), re.M | re.S)

    result: list[str] = []
    findings: list[str] = []

    def prose(start: int, end: int) -> None:
        source = text[start:end]
        cleaned, _ = clean(source)
        result.append(cleaned)
        first = text.count("\n", 0, start) + 1
        lines = zip(source.split("\n"), cleaned.split("\n"), strict=True)
        for line, (old, new) in enumerate(lines, first):
            if old == new:
                continue
            pairs = list(zip(old.split(), new.split()))
            changed = [mark(a, b) for a, b in pairs if a != b]
            if len(old.split()) != len(new.split()) or not changed:
                changed = [old.strip()[:80]]
            findings.extend(f"{line}: {word}" for word in changed)

    position = 0
    for match in protected.finditer(text):
        prose(position, match.start())
        result.append(match[0])
        position = match.end()
    prose(position, len(text))
    return "".join(result), findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("mode", choices=("check", "clean"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--dictionary", type=Path)
    args = parser.parse_args(argv)

    try:
        clean = load_clean()
        words = set()
        if args.dictionary and args.dictionary.exists():
            words = set(args.dictionary.read_text(encoding="utf-8").split())
        text = args.path.read_bytes().decode("utf-8")
    except (ImportError, OSError, UnicodeDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    fixed, findings = fix(text, words, clean)
    if not findings:
        print(f"{args.path}: no look-alike letters or chatbot residue")
        return 0
    if args.mode == "clean":
        args.path.write_bytes(fixed.encode("utf-8"))
    for finding in findings:
        print(f"{args.path}:{finding}", file=sys.stderr)
    if args.mode == "clean":
        print(f"{args.path}: {len(findings)} fixed")
        return 0
    print(
        "Look-alike letters are in brackets. Fix them with `make clean-marks`, "
        "or list a legitimate symbol in spelling.dict.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
