export function evaluateAdaptiveStop({
  answeredCount,
  minItems,
  maxItems,
  standardError,
  standardErrorThreshold,
  responses
}) {
  if (answeredCount >= maxItems) {
    return { shouldStop: true, stopReason: 'max_items_reached' };
  }
  if (answeredCount < minItems) {
    return { shouldStop: false, stopReason: 'continue' };
  }
  if (standardError <= standardErrorThreshold) {
    return { shouldStop: true, stopReason: 'precision_converged' };
  }

  const recentResponses = responses.slice(-4);
  const responseValue = recentResponses[0]?.score;
  const isStableExtremePattern = recentResponses.length === 4 &&
    (responseValue === 0 || responseValue === 4) &&
    recentResponses.every(response => response.score === responseValue) &&
    new Set(recentResponses.map(response => response.dim)).size >= 2;

  return isStableExtremePattern
    ? { shouldStop: true, stopReason: 'response_pattern_stable' }
    : { shouldStop: false, stopReason: 'continue' };
}
