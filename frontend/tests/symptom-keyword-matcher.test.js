import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { matchSymptomKeywords } from '../public/data/symptom-keyword-matcher.js';

const lexicon = JSON.parse(readFileSync(
  new URL('../public/data/symptom-keyword-lexicon.json', import.meta.url),
  'utf8'
));

test('matches Indonesian anhedonia phrases to PHQ-9 and NARA items', () => {
  const matches = matchSymptomKeywords(
    'Hal yang biasanya kusukai terasa hambar dan aku kehilangan minat.',
    lexicon
  );
  const anhedonia = matches.find(match => match.symptom.id === 'anhedonia');

  assert.ok(anhedonia);
  assert.deepEqual(anhedonia.symptom.phq9_item_ids, ['DPQ010']);
  assert.deepEqual(anhedonia.symptom.nara_item_ids, ['DA_03', 'DA_06']);
});

test('does not treat a positive or explicitly negated mention as symptom evidence', () => {
  assert.deepEqual(matchSymptomKeywords('Hari ini aku merasa senang.', lexicon), []);
  assert.deepEqual(matchSymptomKeywords('Aku tidak merasa hampa.', lexicon), []);
});

test('matches stress context without mapping it to a PHQ-9 item', () => {
  const matches = matchSymptomKeywords('Aku merasa kewalahan dengan tuntutan.', lexicon);
  const stress = matches.find(match => match.symptom.id === 'stress_overload');

  assert.ok(stress);
  assert.deepEqual(stress.symptom.phq9_item_ids, []);
});
