import assert from 'node:assert/strict';
import { test } from 'node:test';
import '../public/data/dashboard-date-range.js';

const { getBounds } = globalThis.NaraDashboardDateRange;

test('last seven days starts seven calendar days before today', () => {
  assert.deepEqual(getBounds('last7', '2026-12-09'), {
    start: '2026-12-02',
    end: '2026-12-09'
  });
});

test('one and three month ranges subtract calendar months', () => {
  assert.deepEqual(getBounds('last30', '2026-12-09'), {
    start: '2026-11-09',
    end: '2026-12-09'
  });
  assert.deepEqual(getBounds('last90', '2026-12-09'), {
    start: '2026-09-09',
    end: '2026-12-09'
  });
});

test('calendar-month subtraction clamps dates at the target month end', () => {
  assert.deepEqual(getBounds('last30', '2024-03-31'), {
    start: '2024-02-29',
    end: '2024-03-31'
  });
});

test('month selection is limited to that month and never goes past today', () => {
  assert.deepEqual(getBounds('month', '2026-12-09', '2026-12'), {
    start: '2026-12-01',
    end: '2026-12-09'
  });
});
