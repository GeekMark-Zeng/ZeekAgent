import syntax from "../../../../../resources/providers/workspace-choice-syntax.json";

const ordinal = new RegExp(syntax.ordinal_pattern, "u");

export function choiceReferences(text: string) {
  const raw = text.trim();
  let end = raw.length;
  while (end && syntax.sentence_endings.includes(raw[end - 1])) end--;
  const body = raw.slice(0, end).trimEnd();
  const lowered = body.toLowerCase();
  const heads = new Set([body]);
  for (const prefix of syntax.introductions) {
    if (lowered.startsWith(prefix)) heads.add(body.slice(prefix.length).trim());
  }
  for (const head of [...heads]) {
    if (head.toLowerCase().startsWith("the ")) heads.add(head.slice(4).trim());
  }
  const forms = new Set([raw, ...heads]);
  for (const head of heads) {
    const loweredHead = head.toLowerCase();
    for (const ending of syntax.endings) {
      if (loweredHead.endsWith(ending)) forms.add(head.slice(0, -ending.length).trim());
    }
  }
  for (const term of [...forms]) {
    if (term.length >= 2 && syntax.quotes.includes(term[0] + term.at(-1))) {
      forms.add(term.slice(1, -1).trim());
    }
  }
  forms.delete("");
  return forms;
}

export function refersToPosition(term: string, count: number) {
  return /^[0-9]+$/.test(term) || ordinal.test(term) || syntax.english_ordinals.includes(term) ||
    (count === 2 && Object.hasOwn(syntax.pair_positions, term));
}
