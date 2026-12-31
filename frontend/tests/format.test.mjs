import test from 'node:test';
import assert from 'node:assert/strict';
import { csvText, formatCell, label } from '../src/format.ts';

test('CSV conserves exact result columns and Unicode', () => {
  const result = { columns: ['gender', 'n'], rows: [['female', 45], ['Échantillon', 67]] };
  assert.equal(csvText(result), '\ufeff"gender";"n"\r\n"female";"45"\r\n"Échantillon";"67"');
});
test('CSV quotes separators, double quotes and newlines', () => {
  assert.equal(csvText({columns:['text'],rows:[['A;"B"\nC']]}), '\ufeff"text"\r\n"A;""B""\nC"');
});
test('CSV neutralises formula-like strings, without changing numerical values', () => {
  const out = csvText({columns:['=cmd','n'],rows:[['=SUM(1,1)',-2],['  @data','-12'],['\tunsafe',5]]});
  assert.ok(out.includes('"\'=cmd"'));
  assert.ok(out.includes('"\'=SUM(1,1)";"-2"'));
  assert.ok(out.includes('"\'  @data";"\'-12"'));
  assert.ok(out.includes('"\'\tunsafe";"5"'));
});
test('rendering preserves PostgreSQL decimal strings and handles missing values', () => {
  assert.equal(formatCell('100000000000000000000.123456789'), '100000000000000000000.123456789');
  assert.equal(formatCell(null), '—');
  assert.equal(label('gender'), 'Genre administratif');
});
