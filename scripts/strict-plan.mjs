// Check the original tokens: JSON.parse discards earlier duplicate members
// before a reviver can inspect them. Syntax is validated by the native parser.
export function parsePlan(text) {
  const parsed = JSON.parse(text);
  const stack = [];
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === '{' || c === '[') {
      if (stack.length >= 64) throw Error('JSON nesting exceeds 64 levels');
      stack.push(c === '{' ? new Set() : null);
    } else if (c === '}' || c === ']') {
      stack.pop();
    } else if (c === '"') {
      const start = i++;
      let escaped = false;
      while (text[i] !== '"') {
        if (text[i] === '\\') { escaped = true; i++; }
        i++;
      }
      let next = i + 1;
      while (next < text.length && ' \r\n\t'.includes(text[next])) next++;
      const key = text[next] === ':';
      if (!escaped && !key) continue;
      const value = escaped ? JSON.parse(text.slice(start,i+1)) : text.slice(start+1,i);
      if (!value.isWellFormed()) throw Error('Unpaired surrogate in JSON string');
      if (key) {
        const names = stack.at(-1);
        if (names.has(value)) throw Error('Duplicate JSON member: ' + value.slice(0,80));
        names.add(value);
      }
    }
  }
  return parsed;
}
