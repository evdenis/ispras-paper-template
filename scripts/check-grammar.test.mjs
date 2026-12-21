import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

import { actionableMatches, prepareText } from './check-grammar.mjs';

test('extracts caption, table, link and list prose without code or metadata', () => {
  const markdown = [
    '---', 'title: HIDDEN_METADATA', '---', '',
    '# Заголовок', '',
    '<!-- HIDDEN_COMMENT -->', '',
    'Текст с `HIDDEN_CODE` и ``HIDDEN_BACKTICK ` CODE`` [@HiddenCitation].', '',
    'См. рис. @ref:fig:example.', '',
    '~~~c', 'HIDDEN_BLOCK', '~~~', '',
    '![](hidden-image.png){width="14cm"}', '',
    '::: img-caption', 'Рис. @ref:fig:example. **Подпись** рисунка.', ':::', '',
    '| Название | Значение |', '| --- | --- |', '| Ячейка | Текст |', '',
    '- Первый пункт.', '  Продолжение пункта.', '',
    '[Видимая ссылка](https://example.com/HIDDEN_URL).', '',
  ].join('\n');
  const plain = prepareText(markdown);
  for (const visible of ['Заголовок', 'Подпись рисунка.', 'Ячейка', 'Продолжение пункта.', 'Видимая ссылка']) {
    assert.ok(plain.includes(visible), visible);
  }
  assert.doesNotMatch(plain, /HIDDEN|HiddenCitation|hidden-image|@ref:|:::|14cm/u);
  assert.match(plain, /CODE1 и CODE2 \[1\]\./u);
  assert.match(plain, /рис\. 1\./u);
  assert.doesNotMatch(plain, / {2}/u);
  assert.doesNotMatch(plain, /-{3}/u);
});

function match(text, word, rule = {}) {
  return {
    offset: text.indexOf(word), length: word.length,
    rule: { id: 'MORFOLOGIK_RULE_RU_RU', issueType: 'misspelling', ...rule },
  };
}

test('dictionary exemptions are exact and apply only to spelling', () => {
  const text = '📝 коммита коммита Ошипка коммитта';
  const spelling = match(text, 'коммита');
  const typo = match(text, 'Ошипка');
  const nearMiss = match(text, 'коммитта');
  const repetition = match(text, 'коммита коммита', { id: 'WORD_REPEAT_RULE', issueType: 'duplication' });
  const matches = [spelling, typo, nearMiss, repetition];
  assert.deepEqual(actionableMatches(text, matches, new Set(['коммита', 'коммита коммита'])), [typo, nearMiss, repetition]);
  assert.deepEqual(actionableMatches(text, matches, new Set()), matches);
});

test('reference abbreviation exception leaves real capitalization errors visible', () => {
  const rule = { id: 'UPPERCASE_SENTENCE_START', issueType: 'typographical' };
  const reference = 'Проверка (см. раздел 4).';
  assert.deepEqual(actionableMatches(reference, [match(reference, 'раздел', rule)], new Set()), []);
  const sentence = 'Проверка завершена. раздел содержит результаты.';
  const finding = match(sentence, 'раздел', rule);
  assert.deepEqual(actionableMatches(sentence, [finding], new Set()), [finding]);
});

test('findings fail the check, and a missing dictionary counts as empty', (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'grammar test '));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const paper = path.join(directory, 'paper.md');
  const dictionary = path.join(directory, 'words.dict');
  const command = path.join(directory, 'tool.mjs');
  fs.writeFileSync(paper, 'коммит принят.\n');
  const finding = {
    ...match('коммит принят.', 'коммит'),
    message: 'Возможно найдена орфографическая ошибка.',
    context: { text: 'коммит принят.' },
    replacements: [{ value: 'комит' }],
  };
  fs.writeFileSync(command, `console.log(${JSON.stringify(JSON.stringify({ matches: [finding] }))});`);
  const check = () => spawnSync(process.execPath, [
    'scripts/check-grammar.mjs', paper, dictionary, process.execPath, command,
  ], { encoding: 'utf8' });
  const missing = check();
  assert.equal(missing.status, 1, missing.stdout + missing.stderr);
  assert.match(missing.stdout, /1 grammar findings \(0 dictionary/u);
  fs.writeFileSync(dictionary, 'коммит\n');
  const listed = check();
  assert.equal(listed.status, 0, listed.stdout + listed.stderr);
  assert.match(listed.stdout, /0 grammar findings \(1 dictionary/u);
});

test('command errors and incomplete JSON results cannot pass the check', (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'grammar test '));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const paper = path.join(directory, 'paper.md');
  const dictionary = path.join(directory, 'words.dict');
  const command = path.join(directory, 'tool.mjs');
  fs.writeFileSync(paper, 'Проверка текста.\n');
  fs.writeFileSync(dictionary, 'коммит\n');
  for (const source of [
    'process.exit(7);',
    'console.log("not JSON");',
    'console.log(JSON.stringify({warnings:{incompleteResults:true},matches:[]}));',
    'console.log(JSON.stringify({}));',
  ]) {
    fs.writeFileSync(command, source);
    const result = spawnSync(process.execPath, [
      'scripts/check-grammar.mjs', paper, dictionary, process.execPath, command,
    ], { encoding: 'utf8' });
    assert.equal(result.status, 2, result.stdout + result.stderr);
    assert.match(result.stderr, /Error:/u);
    assert.doesNotMatch(result.stdout, /0 grammar findings/u);
  }
});
