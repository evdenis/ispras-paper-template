#!/usr/bin/env node

/**
 * The journal sets every dash as an en dash: the published paper carries no
 * U+2014 at all. Pandoc turns `--` into an en dash and `---` into an em dash,
 * so prose is written with `--` and this check reports the places that still
 * spell an em dash.
 *
 * Only prose is looked at. A `---` that is not a dash — the frontmatter
 * delimiter, a table separator row, a setext heading underline, anything
 * inside a fence, a code span or an HTML comment — is left alone.
 */

import fs from 'node:fs';
import process from 'node:process';
import { pathToFileURL } from 'node:url';

const EM_DASH = '---';
const MESSAGE = 'em dash "---" in prose; the journal sets an en dash, write "--"';

function concealCodeSpans(line) {
  return line.replace(/`[^`]*`/gu, (match) => match.replace(/-/gu, '⁠'));
}

/**
 * The text of one line that lies outside an HTML comment. A comment holds
 * drafting notes and separators an author writes for themselves, and none of
 * it reaches the page.
 */
function outsideComment(line, state) {
  let visible = '';
  let rest = line;

  while (rest !== '') {
    if (state.inComment) {
      const close = rest.indexOf('-->');
      if (close === -1) {
        return visible;
      }
      state.inComment = false;
      rest = rest.slice(close + 3);
      continue;
    }

    const open = rest.indexOf('<!--');
    if (open === -1) {
      return visible + rest;
    }
    visible += rest.slice(0, open);
    state.inComment = true;
    rest = rest.slice(open + 4);
  }

  return visible;
}

/** Lines that carry prose, in source order, as `{ line, content }`. */
export function proseLines(text) {
  const lines = text.split('\n');
  const inFrontmatter = lines[0] === '---';
  let frontmatterDelimiters = inFrontmatter ? 0 : 2;
  let fence = null;
  const comment = { inComment: false };
  const prose = [];

  lines.forEach((line, index) => {
    const trimmed = line.trim();

    if (frontmatterDelimiters < 2) {
      if (trimmed === '---') {
        frontmatterDelimiters += 1;
        return;
      }
      prose.push({ line: index + 1, content: line });
      return;
    }

    if (comment.inComment || line.includes('<!--')) {
      const visible = outsideComment(line, comment);
      if (visible.trim() !== '') {
        prose.push({ line: index + 1, content: concealCodeSpans(visible) });
      }
      return;
    }

    const fenceMarker = line.trimStart().match(/^(`{3,}|~{3,})/u)?.[1] ?? null;
    if (fence !== null) {
      const closesFence = fenceMarker !== null
        && fenceMarker[0] === fence.character
        && fenceMarker.length >= fence.length;
      if (closesFence) {
        fence = null;
      }
      return;
    }

    if (fenceMarker !== null) {
      fence = { character: fenceMarker[0], length: fenceMarker.length };
      return;
    }

    // A table separator row and a setext underline are made of the same
    // character as an em dash and mean something else entirely.
    if (/^\|[\s\-:|]+\|$/u.test(trimmed) || /^-{3,}$/u.test(trimmed)) {
      return;
    }

    prose.push({ line: index + 1, content: concealCodeSpans(line) });
  });

  return prose;
}

export function checkMarkdown(text) {
  return proseLines(text)
    .filter(({ content }) => content.includes(EM_DASH))
    .map(({ line }) => ({ line, message: MESSAGE }));
}

function main() {
  const filename = process.argv[2];
  if (!filename || process.argv.length !== 3) {
    console.error('Usage: node scripts/check-dashes.mjs <markdown-file>');
    process.exitCode = 2;
    return;
  }

  const text = fs.readFileSync(filename, 'utf8');
  const diagnostics = checkMarkdown(text);
  if (diagnostics.length === 0) {
    console.log(`${filename}: every dash in prose is an en dash`);
    return;
  }

  diagnostics.forEach(({ line, message }) => {
    console.error(`${filename}:${line}: ${message}`);
  });
  process.exitCode = 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}
