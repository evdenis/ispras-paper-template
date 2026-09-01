import assert from 'node:assert/strict';
import test from 'node:test';

import { checkMarkdown } from './check-dashes.mjs';

function lines(text) {
  return checkMarkdown(text).map(({ line }) => line);
}

test('reports an em dash written in prose', () => {
  assert.deepEqual(lines('Охват --- качество.\n'), [1]);
});

test('accepts the en dash the journal sets', () => {
  assert.deepEqual(lines('Охват -- качество.\n'), []);
});

test('leaves the frontmatter delimiters alone', () => {
  const text = [
    '---',
    'ispras_templates:',
    "  keywords_ru: 'охват; качество'",
    '---',
    '',
    'Охват -- качество.',
    '',
  ].join('\n');
  assert.deepEqual(lines(text), []);
});

test('reports an em dash inside the frontmatter prose', () => {
  const text = [
    '---',
    'ispras_templates:',
    '  abstract_ru: >-',
    '    Охват --- качество.',
    '---',
    '',
  ].join('\n');
  assert.deepEqual(lines(text), [4]);
});

test('leaves a table separator row alone', () => {
  const text = [
    '| Категория | Охват |',
    '| --------- | ----: |',
    '| C1 | 83 % |',
    '',
  ].join('\n');
  assert.deepEqual(lines(text), []);
});

test('leaves a setext underline alone', () => {
  assert.deepEqual(lines('Заголовок\n---------\n'), []);
});

test('leaves a fenced block alone', () => {
  const text = [
    '```makefile',
    'validate: lint --- check',
    '```',
    '',
  ].join('\n');
  assert.deepEqual(lines(text), []);
});

test('leaves a code span alone', () => {
  assert.deepEqual(lines('Флаг `--- separator` разделяет ввод.\n'), []);
});

test('reports prose around a code span', () => {
  assert.deepEqual(lines('Флаг `--- separator` --- разделитель.\n'), [1]);
});

test('reports every offending line once', () => {
  const text = [
    'Охват --- качество.',
    'Охват -- качество.',
    'Первое --- второе --- третье.',
    '',
  ].join('\n');
  assert.deepEqual(lines(text), [1, 3]);
});

test('leaves an HTML comment block alone', () => {
  const text = [
    'Охват -- качество.',
    '<!--',
    '--- Заголовки ---',
    'Черновая заметка --- не проза.',
    '-->',
    'Охват -- качество.',
    '',
  ].join('\n');
  assert.deepEqual(lines(text), []);
});

test('reports prose beside an inline comment', () => {
  assert.deepEqual(lines('Охват --- качество. <!-- --- заметка -->\n'), [1]);
});

test('reports prose after a comment closes on the same line', () => {
  assert.deepEqual(lines('<!-- --- заметка --> Охват --- качество.\n'), [1]);
});
