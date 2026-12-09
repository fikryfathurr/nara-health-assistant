import assert from 'node:assert/strict';
import { test } from 'node:test';
import { evaluateAdaptiveStop } from '../public/data/adaptive-stopping.js';

const defaults = {
  answeredCount: 5,
  minItems: 5,
  maxItems: 20,
  standardError: 0.8,
  standardErrorThreshold: 0.55
};

test('stops after a stable extreme pattern across multiple dimensions', () => {
  const result = evaluateAdaptiveStop({
    ...defaults,
    responses: [
      { score: 0, dim: 'Emotional Exhaustion' },
      { score: 0, dim: 'Kelelahan Kognitif' },
      { score: 0, dim: 'Distres Afektif' },
      { score: 0, dim: 'Kelelahan Kognitif' },
      { score: 0, dim: 'Emotional Exhaustion' }
    ]
  });

  assert.deepEqual(result, { shouldStop: true, stopReason: 'response_pattern_stable' });
});

test('continues when extreme answers cover only one dimension', () => {
  const result = evaluateAdaptiveStop({
    ...defaults,
    responses: Array.from({ length: 5 }, () => ({
      score: 4,
      dim: 'Distres Afektif'
    }))
  });

  assert.deepEqual(result, { shouldStop: false, stopReason: 'continue' });
});

test('stops when the standard-error threshold is reached after the minimum', () => {
  const result = evaluateAdaptiveStop({
    ...defaults,
    standardError: 0.5,
    responses: []
  });

  assert.deepEqual(result, { shouldStop: true, stopReason: 'precision_converged' });
});

test('does not stop before the minimum number of questions', () => {
  const result = evaluateAdaptiveStop({
    ...defaults,
    answeredCount: 4,
    standardError: 0.1,
    responses: []
  });

  assert.deepEqual(result, { shouldStop: false, stopReason: 'continue' });
});
