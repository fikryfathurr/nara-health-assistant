function findUnnegatedPhrase(text, phrases, negationTokens) {
  for (const phrase of phrases) {
    let index = text.indexOf(phrase);
    while (index !== -1) {
      const prefix = text.slice(0, index);
      const lastClauseBreak = Math.max(
        prefix.lastIndexOf('.'),
        prefix.lastIndexOf('!'),
        prefix.lastIndexOf('?'),
        prefix.lastIndexOf(';'),
        prefix.lastIndexOf(','),
        prefix.lastIndexOf('\n')
      );
      const precedingWords = prefix.slice(lastClauseBreak + 1, index).trim().split(/\s+/).slice(-4);
      const isNegated = negationTokens.some(token => precedingWords.includes(token));
      if (!isNegated) return phrase;
      index = text.indexOf(phrase, index + phrase.length);
    }
  }
  return null;
}

export function matchSymptomKeywords(text, lexicon) {
  if (typeof text !== 'string') {
    throw new TypeError('Symptom matching input must be text');
  }
  if (lexicon.schema_version !== 1 || !Array.isArray(lexicon.symptoms)) {
    throw new TypeError('Symptom keyword lexicon has an unsupported schema');
  }

  const normalizedText = text.normalize('NFKC').toLocaleLowerCase();
  const negationTokens = [...lexicon.negation_tokens.id, ...lexicon.negation_tokens.en];
  const matches = [];

  for (const symptom of lexicon.symptoms) {
    const phrase = findUnnegatedPhrase(
      normalizedText,
      [...symptom.phrases.id, ...symptom.phrases.en],
      negationTokens
    );
    if (phrase) matches.push({ symptom, phrase });
  }
  return matches;
}
