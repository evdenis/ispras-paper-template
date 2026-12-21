#!/usr/bin/env node

import fs from 'node:fs';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';

function run(command, args, input) {
  const result = spawnSync(command, args, {
    input, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024,
  });
  if (result.stderr) process.stderr.write(result.stderr);
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`${command} failed (${result.signal ?? result.status})`);
  }
  return result.stdout;
}

// Use the same Markdown parser as the document build. Preserve the prose in
// captions, links and tables, but do not proofread code or publication markup.
function proseOnly(value, state = { code: 0 }) {
  if (Array.isArray(value)) return value.map((item) => proseOnly(item, state)).filter((item) => item !== undefined);
  if (!value || typeof value !== 'object') return value;
  if (['CodeBlock', 'RawBlock', 'RawInline', 'Image'].includes(value.t)) return undefined;
  if (value.t === 'Cite') {
    const reference = value.c[0].every((citation) => citation.citationId.startsWith('ref:'));
    return { t: 'Str', c: reference ? '1' : '[1]' };
  }
  if (['Code', 'Math'].includes(value.t)) return { t: 'Str', c: `CODE${++state.code}` };
  if (value.t === 'Str') {
    return { ...value, c: value.c.replace(/@ref:[a-z]+:[a-z0-9-]+(?:~[\p{L}])?/gu, '1') };
  }
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, proseOnly(item, state)]));
}

export function prepareText(markdown) {
  const document = JSON.parse(run('pandoc', ['-f', 'markdown', '-t', 'json'], markdown));
  document.meta = {};
  document.blocks = proseOnly(document.blocks);
  const plain = run('pandoc', ['-f', 'json', '-t', 'plain', '--wrap=none'], JSON.stringify(document));
  // The plain writer adds indentation, table padding and separator rows.
  return plain.split('\n').map((line) => /^[-\s]+$/u.test(line)
    ? '' : line.trim().replace(/[ \t]+/gu, ' ')).join('\n');
}

export function actionableMatches(text, matches, words) {
  return matches.filter((match) => {
    const word = text.slice(match.offset, match.offset + match.length);
    // A dictionary entry exempts only spelling, never agreement or repetition.
    if (match.rule.issueType === 'misspelling' && words.has(word)) return false;
    // LanguageTool 6.6 misreads this reference abbreviation as a sentence end.
    if (match.rule.id === 'UPPERCASE_SENTENCE_START'
        && /\(см\.\s*$/u.test(text.slice(0, match.offset))
        && word === 'раздел') return false;
    return true;
  });
}

function main() {
  const [filename, dictionary, command, ...args] = process.argv.slice(2);
  if (!filename || !dictionary || !command) {
    throw new Error('Usage: node scripts/check-grammar.mjs <markdown-file> <dictionary> <command> [args...]');
  }
  // Like hunspell, tolerate a project without a word list.
  const wordList = fs.existsSync(dictionary) ? fs.readFileSync(dictionary, 'utf8') : '';
  const words = new Set(wordList.split(/\r?\n/u).map((word) => word.trim()).filter(Boolean));
  const text = prepareText(fs.readFileSync(filename, 'utf8'));
  // The paper body is Russian; automatic detection also logs to JSON stdout.
  const result = JSON.parse(run(command, [...args, '--language', 'ru', '--json', '-'], text));
  if (!Array.isArray(result.matches) || result.warnings?.incompleteResults) {
    throw new Error('LanguageTool returned missing or incomplete results');
  }
  const matches = actionableMatches(text, result.matches, words);
  for (const match of matches) {
    console.log(`${filename}: ${match.rule.id}: ${match.message}`);
    console.log(`  ${match.context.text}`);
    const suggestions = match.replacements.map(({ value }) => value).join('; ');
    if (suggestions) console.log(`  Suggestion: ${suggestions}`);
  }
  console.log(`${filename}: ${matches.length} grammar findings (${result.matches.length - matches.length} dictionary/context exceptions)`);
  if (matches.length) process.exitCode = 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    main();
  } catch (error) {
    console.error(`Error: ${error.message}`);
    process.exitCode = 2;
  }
}
