#!/usr/bin/env python3
"""Strip provenance metadata from a built paper.docx or paper.pdf.

This wraps watermarks-remover's container_meta library instead of shelling out
to its clean_file.py CLI. The reason is specific: clean_file.py always
normalizes "exotic" spaces and exposes no flag to turn that off. On this paper
that rewrites every NO-BREAK SPACE in the document body to a plain space --
35 of them in a typical build -- destroying the typography the journal expects,
where an initial or an abbreviation is glued to what follows
("A.<NBSP>Solzhenitsyna", "d.<NBSP>25"). clean_docx() accepts
normalize_spaces=False, so we call it directly and keep the same policy as
`make clean-marks`.

(If clean_file.py ever grows a --no-normalize-spaces flag, this script can be
replaced by a direct CLI call.)

Exit codes: 0 success, 2 error.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
# The Makefile exports WMR_DIR, so an overridden checkout stays in sync with the
# path its recipes probe. Falls back to the pinned submodule.
WMR_DIR = Path(os.environ.get("WMR_DIR") or (REPO_ROOT / "lib" / "watermarks-remover"))
if not WMR_DIR.is_absolute():
    WMR_DIR = REPO_ROOT / WMR_DIR
SCRIPTS = WMR_DIR / "service" / "scripts"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="paper.docx or paper.pdf")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()

    if not SCRIPTS.is_dir():
        print(
            "Error: watermarks-remover submodule not initialized. Run 'make setup'.",
            file=sys.stderr,
        )
        return 2

    sys.path.insert(0, str(SCRIPTS))
    try:
        from container_meta import clean_docx, clean_pdf
    except ImportError as exc:  # pragma: no cover - submodule layout changed
        print(f"Error: cannot import container_meta: {exc}", file=sys.stderr)
        return 2

    suffix = args.path.suffix.lower()
    try:
        if suffix == ".docx":
            # normalize_spaces=False keeps the journal's NO-BREAK SPACEs; Layer A
            # scrubbing of genuinely invisible characters stays on.
            data, findings = clean_docx(
                args.path.read_bytes(), normalize_spaces=False
            )
            args.output.write_bytes(data)
        elif suffix == ".pdf":
            findings, _report = clean_pdf(args.path, args.output)
        else:
            print(f"Error: unsupported artifact {args.path}", file=sys.stderr)
            return 2
    except Exception as exc:
        print(f"Error: failed to strip {args.path}: {exc}", file=sys.stderr)
        return 2

    for finding in findings:
        print(f"  - {finding}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
