# AGENTS.md

## Project Overview

This repository is a template for scientific papers published in ISPRAS
Proceedings.

Each paper body is written in Russian. Its title, abstract, keywords, author
details, acknowledgements, and other publication metadata are maintained in
both Russian and English in the YAML frontmatter of `paper.md`.

## Repository Structure

- `paper.md` — primary editable paper source and bilingual frontmatter.
- `bibliography.bib` — BibTeX entries available to the paper.
- `Makefile` — document build and validation commands.
- `images/` — figures, free of metadata; run `make clean-figures` after adding
  one.
- `proceedings-md/` — converter submodule; do not modify it unless explicitly
  requested.
- `.github/workflows/paper.yml` — CI build for DOCX and PDF artifacts.

`paper.docx` and `paper.pdf` are generated outputs. Rebuild them for validation
when useful, but do not commit them.

## Writing Standards

- Use a formal academic style.
- Avoid unnecessary foreign-language words and professional jargon whenever a
  well-established Russian term is available.
- Spell out every abbreviation at its first occurrence.
- Prefer established terminology. When useful, maintain a separate glossary
  for the particular paper and its subject area.
- Verify every factual claim and every cited source.

## Prose Cleanup

Two vendored skills remove formulaic and machine-sounding wording. Use
`humanizer-ru` for Russian text and `avoid-ai-writing` for the English metadata;
neither works for the other language.

- Treat the text as a scientific article: `references/genres.md` in
  `humanizer-ru`, the technical context in `avoid-ai-writing`.
- The rules in this file override the skills. In particular, dashes stay en
  dashes, and `[@key]`, `@ref:`, formulas, and code stay as they are.
- Do not strengthen, weaken, or add a claim. If a sentence evaluates the results
  without support, report it to the author instead of silently deleting it.
- Scores are a hint, not a gate. Papers written by people contain some of the
  same phrases, and a zero score does not mean the text is good.
- Do not edit the copies in `.claude/skills/`. They are pinned in
  `scripts/skills.json` and replaced by `make sync-skills`.

Cleanup does not replace disclosing the use of generative tools where the
journal requires it.

## Research Sources and Evidence

Keep local checkouts of related projects and downloaded source data in
`research/`. Git ignores the directory: these are research inputs, not build
dependencies or submodules of the paper. Fetch only what the current claim or
experiment requires.

- Describe how a tool behaves from its source at an identified commit, not from
  this paper or an old release description.
- Record the upstream URL, exact commit, tag or branch, retrieval date, and the
  command or query behind every mutable measurement. Recompute counts instead
  of copying an undated value.
- If sources disagree, report and investigate the discrepancy. Do not silently
  select the value that best supports the text.
- A URL in project notes is research guidance, not a publication citation. Add
  each source the paper uses to `bibliography.bib`, cite it from `paper.md`, and
  keep its bibliographic data and access date accurate.

## Editing Conventions

- Edit `paper.md`, never the generated DOCX or PDF.
- Keep the Russian body and the English metadata semantically aligned when a
  change affects both languages.
- Preserve the ISPRAS Markdown extensions used by `proceedings-md`, including
  caption fences, `@ref:` cross-references, and `[@key]` citations. Lists need
  no special markup; plain Markdown bullets and both ordered styles work.
- Captions are rendered by Pandoc, so they take the same inline markup as body
  text — `**bold**`, `_italic_`, `` `code` ``, `$math$`, links — and one may
  span several source lines.
- Place figure and listing captions after their block, and table captions
  before the table.
- Write prose with ordinary spaces. `proceedings-md` inserts the non-breaking
  ones during conversion: it binds a one-letter preposition to the next word, a
  reference word or abbreviation to its number, a citation to the word before
  it, the parts of a numeric group, a number to its unit, initials to their
  surname, a dash to the word it follows, and the last short word of a
  paragraph to the one before it. A backslash followed by a space still forces
  one where a rule does not fire, and `[…]{.no-typography}` keeps a span's
  spaces as typed.
- The journal sets every dash as an en dash: write `--` in prose, never `---`,
  and let the converter print «–». `make check-dashes` enforces it. Keywords
  are parted by a semicolon and end with a period; the converter normalises a
  comma-separated list to that form. A part of a multi-part figure is referred
  to with a tilde suffix — `рис. @ref:fig:corr~а` renders «рис. 4а».
- Page-breaking defects live in the PDF, not in the source: `make check-layout`
  reports white-space holes, tables split without a repeated header, orphaned
  captions, runt lines and forbidden line breaks. Table pagination itself is
  handled by `proceedings-md`; fix what remains by moving a figure or a
  paragraph in `paper.md`.
- Keep citation keys consistent between `paper.md` and `bibliography.bib`.
  Copy only needed references from the research repository, preserving their
  bibliographic data.
- Preserve unrelated user changes and keep modifications scoped to the request.

## Setup and Build

Initialize the converter and install its dependencies once:

```bash
make setup
```

Commands used during routine paper editing:

```bash
make build        # build paper.docx from paper.md
make pdf          # convert paper.docx to paper.pdf with LibreOffice
```

Core builds require Node.js 22 or newer, npm, Pandoc, Python 3.11 or newer, and
Make. PDF generation also requires LibreOffice and qpdf.

Both commands strip metadata and fail if any is left. Fix the cause; do not
bypass the check.

## Quality Checks

When the required validation tools are available, run the complete source-check
suite:

```bash
make validate
```

This covers Markdown linting, sentence-per-line formatting, dashes, invisible
Unicode and provenance marks, figure metadata, script tests, spelling, links,
and grammar. Run an individual target from `Makefile` when only a
focused check or rerun is needed.

`make validate` does not inspect the paginated document. After a change that
can affect pagination, run `make check-layout`; it rebuilds `paper.pdf` and
requires LibreOffice.

For repository documentation changes, lint the changed Markdown files directly:

```bash
npx markdownlint-cli2 README.md AGENTS.md
npx markdown-link-check README.md --config .markdown-link-check.json
npx markdown-link-check AGENTS.md --config .markdown-link-check.json
```

Before handing off a paper change, run `make build` in addition to the relevant
text checks so converter-specific syntax errors are caught.
