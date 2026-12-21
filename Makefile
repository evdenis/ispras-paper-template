# Path to the https://github.com/ispras/proceedings-md checkout
PROCEEDINGS_MD_DIR ?= proceedings-md
# Path to the https://github.com/guillaumemeyer/watermarks-remover checkout
WMR_DIR ?= lib/watermarks-remover
WMR_SCRIPTS = $(WMR_DIR)/service/scripts
# Exported so scripts/strip-artifact-metadata.py resolves the same checkout the
# recipes probe when WMR_DIR is overridden.
export WMR_DIR
PYTHON ?= python3
UV ?= uv
ifneq ($(strip $(PROCEEDINGS_MD)),)
PROCEEDINGS_MD_INPUTS := $(PROCEEDINGS_MD)
PROCEEDINGS_MD_CONVERT = node "$(PROCEEDINGS_MD)"
else
PROCEEDINGS_MD_SOURCES := $(wildcard $(PROCEEDINGS_MD_DIR)/src/*.ts)
PROCEEDINGS_MD_BUILD_FILES := \
	$(PROCEEDINGS_MD_DIR)/package.json \
	$(PROCEEDINGS_MD_DIR)/tsconfig.json \
	$(PROCEEDINGS_MD_DIR)/scripts/build.mjs \
	$(PROCEEDINGS_MD_DIR)/resources/isp-reference.docx
PROCEEDINGS_MD_INPUTS := $(PROCEEDINGS_MD_SOURCES) $(PROCEEDINGS_MD_BUILD_FILES)
PROCEEDINGS_MD_CONVERT = npm --prefix "$(PROCEEDINGS_MD_DIR)" run convert --
endif
PAPER_ASSETS := $(shell find images -type f 2>/dev/null)
PAPER_SOURCES := paper.md $(wildcard bibliography.bib) $(PAPER_ASSETS)

# Project word list for spelling and grammar: terms the system dictionaries do not know.
# One word per line; both checks tolerate the file being absent.
SPELLING_DICT ?= spelling.dict

# Path to LanguageTool command-line JAR
LANGUAGETOOL_JAR ?= languagetool-commandline.jar

# LanguageTool executable (used when available, e.g. from Homebrew)
LANGUAGETOOL ?= languagetool

# Detect platform-specific desktop and office-suite commands. All may be
# overridden on the make command line when installed in a non-standard path.
UNAME_S := $(shell uname -s)
ifeq ($(UNAME_S),Darwin)
OPENER ?= open
else
OPENER ?= xdg-open
endif

LIBREOFFICE ?= $(shell command -v libreoffice 2>/dev/null || command -v soffice 2>/dev/null || if [ -x /Applications/LibreOffice.app/Contents/MacOS/soffice ]; then printf '%s\n' /Applications/LibreOffice.app/Contents/MacOS/soffice; fi)

# Ghostscript PDF optimization preset (/screen, /ebook, /printer, /prepress)
GS_PDFSETTINGS ?= /printer

# qpdf compression level (1-9)
QPDF_COMPRESS_LEVEL ?= 9

# Artifact recipes use fixed staging names, so serialize multi-goal invocations.
.NOTPARALLEL:

default: build

build: paper.docx

paper.docx: $(PAPER_SOURCES) $(PROCEEDINGS_MD_INPUTS) FORCE
	rm -f "$@.tmp" "$@.tmp.tmp"
	@if ! $(PROCEEDINGS_MD_CONVERT) "$(abspath $<)" "$(abspath $@).tmp"; then \
		rm -f "$@.tmp" "$@.tmp.tmp"; \
		exit 1; \
	fi
	@test -f "$@.tmp" || { rm -f "$@.tmp.tmp"; echo "Error: converter did not create $@.tmp." >&2; exit 1; }
	mv "$@.tmp" "$@"

pdf: paper.pdf

paper.pdf: paper.docx
	@if [ -z "$(LIBREOFFICE)" ]; then \
		echo "Error: LibreOffice not found. Install with 'brew install --cask libreoffice' (macOS) or 'sudo apt install libreoffice' (Debian/Ubuntu)." >&2; \
		exit 1; \
	fi
	rm -f "$@.tmp.docx" "$@.tmp.pdf"
	cp "$<" "$@.tmp.docx"
	@if ! "$(LIBREOFFICE)" --headless --convert-to pdf --outdir . "$@.tmp.docx"; then \
		rm -f "$@.tmp.docx" "$@.tmp.pdf"; \
		exit 1; \
	fi
	@test -f "$@.tmp.pdf" || { rm -f "$@.tmp.docx"; echo "Error: LibreOffice did not create $@.tmp.pdf." >&2; exit 1; }
	mv "$@.tmp.pdf" "$@"
	rm -f "$@.tmp.docx"

optimize-pdf-gs: paper.pdf
	$(MAKE) --no-print-directory optimize-pdf-gs-current

optimize-pdf-gs-current:
	@if ! command -v gs >/dev/null 2>&1; then \
		echo "Warning: Ghostscript (gs) not installed, skipping. Install with 'brew install ghostscript' (macOS) or 'sudo apt install ghostscript' (Debian/Ubuntu)."; \
	else \
		orig_size=$$(wc -c < paper.pdf | tr -d '[:space:]'); \
		rm -f paper.pdf.tmp; \
		if ! gs -sDEVICE=pdfwrite -dCompatibilityLevel=1.5 -dPDFSETTINGS=$(GS_PDFSETTINGS) \
			-dCompressFonts=true -dSubsetFonts=true -dDetectDuplicateImages=true \
			-dNOPAUSE -dQUIET -dBATCH -sOutputFile=paper.pdf.tmp paper.pdf; then \
			rm -f paper.pdf.tmp; \
			echo "Error: Ghostscript failed to optimize paper.pdf." >&2; \
			exit 1; \
		fi; \
		if [ ! -s paper.pdf.tmp ]; then \
			rm -f paper.pdf.tmp; \
			echo "Error: Ghostscript did not create paper.pdf.tmp." >&2; \
			exit 1; \
		fi; \
		opt_size=$$(wc -c < paper.pdf.tmp | tr -d '[:space:]'); \
		if [ "$$opt_size" -lt "$$orig_size" ]; then \
			mv paper.pdf.tmp paper.pdf; \
			echo "[gs] Optimized: $$orig_size -> $$opt_size bytes (saved $$(( orig_size - opt_size )) bytes)"; \
		else \
			rm -f paper.pdf.tmp; \
			echo "[gs] Already optimal: $$orig_size bytes"; \
		fi; \
	fi

optimize-pdf-qpdf: paper.pdf
	$(MAKE) --no-print-directory optimize-pdf-qpdf-current

optimize-pdf-qpdf-current:
	@if ! command -v qpdf >/dev/null 2>&1; then \
		echo "Warning: qpdf not installed, skipping. Install with 'brew install qpdf' (macOS) or 'sudo apt install qpdf' (Debian/Ubuntu)."; \
	else \
		orig_size=$$(wc -c < paper.pdf | tr -d '[:space:]'); \
		rm -f paper.pdf.tmp; \
		if ! qpdf --compress-streams=y --object-streams=generate \
			--recompress-flate --compression-level=$(QPDF_COMPRESS_LEVEL) \
			paper.pdf paper.pdf.tmp; then \
			rm -f paper.pdf.tmp; \
			echo "Error: qpdf failed to optimize paper.pdf." >&2; \
			exit 1; \
		fi; \
		if [ ! -s paper.pdf.tmp ]; then \
			rm -f paper.pdf.tmp; \
			echo "Error: qpdf did not create paper.pdf.tmp." >&2; \
			exit 1; \
		fi; \
		opt_size=$$(wc -c < paper.pdf.tmp | tr -d '[:space:]'); \
		if [ "$$opt_size" -lt "$$orig_size" ]; then \
			mv paper.pdf.tmp paper.pdf; \
			echo "[qpdf] Optimized: $$orig_size -> $$opt_size bytes (saved $$(( orig_size - opt_size )) bytes)"; \
		else \
			rm -f paper.pdf.tmp; \
			echo "[qpdf] Already optimal: $$orig_size bytes"; \
		fi; \
	fi

optimize-pdf: paper.pdf
	@set -e; \
	orig_size=$$(wc -c < paper.pdf | tr -d '[:space:]'); \
	$(MAKE) --no-print-directory optimize-pdf-gs-current; \
	$(MAKE) --no-print-directory optimize-pdf-qpdf-current; \
	final_size=$$(wc -c < paper.pdf | tr -d '[:space:]'); \
	echo "Total: $$orig_size -> $$final_size bytes (saved $$(( orig_size - final_size )) bytes)"

# Strip provenance metadata (document properties, XMP, C2PA) from the built
# artifacts. Kept separate from optimize-pdf: that target manages size, this one
# manages provenance, and it must run *after* optimize-pdf because Ghostscript
# rewrites /Producer and the document ID.
#
# No prerequisites on purpose: paper.docx is FORCE-rebuilt, so depending on
# paper.pdf here would rebuild the paper and throw the optimize-pdf pass away.
# Chain the two goals instead -- .NOTPARALLEL serializes them:
#     make optimize-pdf strip-metadata
strip-metadata:
	@if [ ! -d "$(WMR_SCRIPTS)" ]; then \
		echo "Warning: watermarks-remover submodule not initialized, skipping. Run 'make setup'."; \
		exit 0; \
	fi; \
	for artifact in paper.docx paper.pdf; do \
		tag=$${artifact##*.}; \
		if [ ! -f "$$artifact" ]; then \
			echo "Warning: $$artifact not found, skipping metadata strip."; \
			continue; \
		fi; \
		orig_size=$$(wc -c < "$$artifact" | tr -d '[:space:]'); \
		rm -f "$$artifact.tmp"; \
		if ! $(PYTHON) scripts/strip-artifact-metadata.py "$$artifact" -o "$$artifact.tmp"; then \
			rm -f "$$artifact.tmp"; \
			echo "Warning: could not strip $$artifact metadata, leaving it unchanged."; \
		elif [ ! -s "$$artifact.tmp" ]; then \
			rm -f "$$artifact.tmp"; \
			echo "Warning: no $$artifact.tmp produced, leaving $$artifact unchanged."; \
		else \
			new_size=$$(wc -c < "$$artifact.tmp" | tr -d '[:space:]'); \
			mv "$$artifact.tmp" "$$artifact"; \
			echo "[$$tag] Metadata stripped: $$orig_size -> $$new_size bytes"; \
		fi; \
	done

open: paper.docx
	@if ! command -v "$(OPENER)" >/dev/null 2>&1; then \
		echo "Error: document opener '$(OPENER)' not found. Set OPENER=/path/to/command to override." >&2; \
		exit 1; \
	fi
	"$(OPENER)" "$<"

clean:
	rm -f paper.md.tmp paper.docx paper.docx.tmp paper.docx.tmp.tmp \
		paper.pdf paper.pdf.tmp paper.pdf.tmp.docx paper.pdf.tmp.pdf

# The .claude/skills copy is vendored out of the pinned submodule, so bumping the
# submodule would otherwise leave the agent-facing skill on stale rules while
# check-marks, the pre-commit hook and CI move on. Re-vendor it after a bump.
# install_skill.py --force leaves a .backup.<hash> directory behind, so clear the
# target first.
sync-skill:
	@if [ ! -f "$(WMR_DIR)/install_skill.py" ]; then \
		echo "Error: watermarks-remover submodule not initialized. Run 'make setup'." >&2; \
		exit 1; \
	fi
	rm -rf .claude/skills/clean-user-facing-text
	$(PYTHON) "$(WMR_DIR)/install_skill.py" --skill clean-user-facing-text \
		--target claude-project --project-dir .

setup:
	git submodule update --init
	npm --prefix "$(PROCEEDINGS_MD_DIR)" install
	npm --prefix "$(PROCEEDINGS_MD_DIR)" run build

watch:
	@echo "Watching paper and converter sources for changes... (press Ctrl+C to stop)"
	node scripts/watch.mjs "$(MAKE)" "$(PROCEEDINGS_MD_DIR)" "$(PROCEEDINGS_MD)"

lint:
	npx markdownlint-cli2 paper.md

check-sentence-lines:
	node --test scripts/check-sentence-lines.test.mjs
	node scripts/check-sentence-lines.mjs paper.md

check-dashes:
	node --test scripts/check-dashes.test.mjs
	node scripts/check-dashes.mjs paper.md

# Invisible Unicode and provenance marks. check_staged.py is the shared gate:
# the same severity rules back this target, the pre-commit hook and CI, so all
# three agree on what counts. Deliberate NO-BREAK SPACEs in the Russian
# metadata (an initial or an abbreviation glued to what follows, e.g.
# 'A.<NBSP>Solzhenitsyna', 'd.<NBSP>25') are typography, not marks: the gate
# rates them informational, and --no-normalize-spaces stops clean-marks from
# rewriting them to plain spaces.
check-marks:
	@if [ ! -f "$(WMR_SCRIPTS)/check_staged.py" ]; then \
		echo "Error: watermarks-remover submodule not initialized. Run 'make setup'." >&2; \
		exit 1; \
	fi
	$(PYTHON) "$(WMR_SCRIPTS)/check_staged.py" paper.md

clean-marks:
	@if [ ! -f "$(WMR_SCRIPTS)/clean_text.py" ]; then \
		echo "Error: watermarks-remover submodule not initialized. Run 'make setup'." >&2; \
		exit 1; \
	fi
	rm -f paper.md.tmp
	$(PYTHON) "$(WMR_SCRIPTS)/clean_text.py" paper.md -o paper.md.tmp --no-normalize-spaces --stats
	@test -s paper.md.tmp || { rm -f paper.md.tmp; echo "Error: clean_text.py did not create paper.md.tmp." >&2; exit 1; }
	mv paper.md.tmp paper.md

test-layout:
	$(PYTHON) -m unittest scripts/test_check_layout.py

# Page-breaking defects only exist once the PDF is paginated, so this target
# rebuilds it and needs LibreOffice; it stays out of 'validate' for that reason.
check-layout: paper.pdf
	$(UV) run --quiet --with pdfplumber $(PYTHON) scripts/check_layout.py paper.pdf $(CHECK_LAYOUT_FLAGS)

spell:
	@if ! command -v hunspell >/dev/null 2>&1; then \
		echo "Error: hunspell not found. Install with 'brew install hunspell' (macOS) or 'sudo apt install hunspell hunspell-en-us hunspell-ru' (Debian/Ubuntu)." >&2; \
		exit 1; \
	fi; \
	if ! hunspell -d en_US,ru_RU -D </dev/null >/dev/null 2>&1; then \
		echo "Error: Hunspell dictionaries en_US and ru_RU were not found. On macOS, install both .aff/.dic pairs in ~/Library/Spelling (see README.md)." >&2; \
		exit 1; \
	fi; \
	misspelled=$$(sed '1,/^---$$/d' paper.md \
		| sed '/^<!--/,/-->$$/d' \
		| sed '/^```/,/^```/d' \
		| sed -E 's|^:::.*||' \
		| sed -E 's|!\[([^]]*)\]\([^)]*\)|\1|g' \
		| sed -E 's|`[^`]*`||g' \
		| sed -E 's|\[@[A-Za-z0-9]+([;, ]+@[A-Za-z0-9]+)*\]||g' \
		| sed -E 's|@ref:[a-z]+:[a-z0-9-]+||g' \
		| sed -E 's|\{[^{}]*\}||g' \
		| sed -E 's|https?://[^ ]*||g' \
		| sed -E 's|[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+||g' \
		| sed -E 's|[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9X]{4}||g' \
		| hunspell -d en_US,ru_RU -p $(SPELLING_DICT) -l \
		| sort -u); \
	if [ -n "$$misspelled" ]; then \
		echo "Misspelled words found:"; \
		echo "$$misspelled"; \
		exit 1; \
	else \
		echo "No misspelled words found."; \
	fi

check-links:
	npx markdown-link-check paper.md --config .markdown-link-check.json

grammar:
	@if command -v "$(LANGUAGETOOL)" >/dev/null 2>&1; then \
		node scripts/check-grammar.mjs paper.md "$(SPELLING_DICT)" "$(LANGUAGETOOL)"; \
	elif [ -f "$(LANGUAGETOOL_JAR)" ]; then \
		if ! command -v java >/dev/null 2>&1; then \
			echo "Error: Java not found. Install Java 17+ or install LanguageTool with 'brew install languagetool'." >&2; \
			exit 1; \
		fi; \
		node scripts/check-grammar.mjs paper.md "$(SPELLING_DICT)" java -jar "$(LANGUAGETOOL_JAR)"; \
	else \
		echo "Error: LanguageTool not found. Install with 'brew install languagetool' or set LANGUAGETOOL_JAR=/path/to/languagetool-commandline.jar." >&2; \
		exit 1; \
	fi

count:
	@sed '1,/^---$$/d' paper.md | sed '/^<!--/,/-->$$/d' | wc -w

test-grammar:
	node --test scripts/check-grammar.test.mjs

validate: lint check-sentence-lines check-dashes check-marks test-layout test-grammar spell check-links grammar

FORCE:

help:
	@echo "Available targets:"
	@echo "  make build        — Force a fresh paper.docx build"
	@echo "  make pdf          — Force fresh DOCX and PDF builds (requires LibreOffice)"
	@echo "  make optimize-pdf    — Rebuild PDF, then optimize with Ghostscript + qpdf"
	@echo "  make optimize-pdf-gs — Rebuild PDF, then optimize with Ghostscript only"
	@echo "  make optimize-pdf-qpdf — Rebuild PDF, then optimize with qpdf only"
	@echo "  make strip-metadata — Strip provenance metadata from built paper.docx/paper.pdf (run after optimize-pdf)"
	@echo "  make open         — Force a fresh build, then open paper.docx"
	@echo "  make clean        — Remove generated files"
	@echo "  make setup        — Initialize submodules and install dependencies"
	@echo "  make sync-skill   — Re-vendor .claude/skills from the pinned submodule"
	@echo "  make watch        — Auto-rebuild on paper, image, or converter changes"
	@echo "  make lint         — Run markdownlint on paper.md"
	@echo "  make check-sentence-lines — Enforce one prose sentence per source line"
	@echo "  make check-dashes — Enforce the en dash the journal sets"
	@echo "  make check-marks  — Fail on invisible Unicode / provenance marks in paper.md"
	@echo "  make clean-marks  — Strip those marks from paper.md in place"
	@echo "  make test-layout  — Unit-test the layout report"
	@echo "  make check-layout — Report page-breaking defects in paper.pdf"
	@echo "  make spell        — Run hunspell spell checker on paper.md"
	@echo "  make check-links  — Check links in paper.md"
	@echo "  make grammar      — Run LanguageTool grammar checker on paper.md"
	@echo "  make test-grammar — Test grammar input and dictionary filtering"
	@echo "  make count        — Word count of paper body (excluding YAML frontmatter)"
	@echo "  make validate     — Run all source checks listed above"
	@echo "  make help         — Show this help message"

.PHONY: FORCE default build pdf optimize-pdf optimize-pdf-gs optimize-pdf-qpdf \
	optimize-pdf-gs-current optimize-pdf-qpdf-current strip-metadata \
	open clean setup sync-skill watch \
	lint check-sentence-lines check-dashes check-marks clean-marks test-layout \
	check-layout spell grammar test-grammar check-links count validate help
