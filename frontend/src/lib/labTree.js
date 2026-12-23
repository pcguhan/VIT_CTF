const names = new Map([
  ['auth', 'Authentication'], ['authentication', 'Authentication'],
  ['authn', 'Authentication'], ['authz', 'Authorization'], ['authorization', 'Authorization'],
  ['ssrf', 'SSRF'], ['csrf', 'CSRF'], ['idor', 'IDOR'], ['xss', 'XSS'],
  ['sqli', 'SQL injection'], ['sqlinjection', 'SQL injection'],
  ['nosql', 'NoSQL injection'], ['nosqlinjection', 'NoSQL injection'],
  ['pathtraversal', 'Path traversal'], ['directorytraversal', 'Path traversal'],
  ['commandinjection', 'Command injection'], ['ssti', 'SSTI'], ['xxe', 'XXE'],
]);

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

export function compareLabNames(a, b) {
  return collator.compare(a.name || '', b.name || '');
}

export function labEnvironment(challenge) {
  return /^local(?: labs)?$/i.test((challenge.category || '').trim()) ? 'local' : 'web';
}

export function webLabType(challenge) {
  const name = (challenge.name || '').trim();
  const match = name.match(/^(.*?)[\s_-]*(\d+)$/);
  const stem = (match ? match[1] : name).trim();
  const known = names.get(stem.toLowerCase().replace(/[\s_-]+/g, ''));
  return known || (match && stem ? stem : 'Other Web labs');
}

export function buildLabTree(challenges) {
  const web = [];
  const local = [];
  const groups = new Map();
  for (const challenge of challenges) {
    if (labEnvironment(challenge) === 'local') {
      local.push(challenge);
      continue;
    }
    web.push(challenge);
    const name = webLabType(challenge);
    const key = name.toLowerCase();
    if (!groups.has(key)) groups.set(key, { key, name, items: [] });
    groups.get(key).items.push(challenge);
  }
  const types = [...groups.values()].sort((a, b) => collator.compare(a.name, b.name));
  for (const type of types) type.items.sort((a, b) => {
    const first = a.name?.match(/(\d+)$/)?.[1];
    const second = b.name?.match(/(\d+)$/)?.[1];
    return first && second ? collator.compare(first, second) || compareLabNames(a, b) : compareLabNames(a, b);
  });
  return { web, local: local.sort(compareLabNames), types };
}
