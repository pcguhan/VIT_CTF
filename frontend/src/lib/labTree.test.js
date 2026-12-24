import test from 'node:test';
import assert from 'node:assert/strict';
import { buildLabTree, compareLabNames, labEnvironment, webLabType } from './labTree.js';

test('numbered Web series share a type and use natural ordering', () => {
  const input = ['Auth 10', 'Auth 2', 'Authentication 1', 'SSRF2', 'SSRF 1', 'CSRF 1']
    .map((name, id) => ({ id, name, category: 'Web' }));
  const snapshot = JSON.stringify(input);
  const tree = buildLabTree(input);
  assert.deepEqual(tree.types.map(type => type.name), ['Authentication', 'CSRF', 'SSRF']);
  assert.deepEqual(tree.types[0].items.map(lab => lab.name), ['Authentication 1', 'Auth 2', 'Auth 10']);
  assert.ok(compareLabNames({ name: 'Auth 2' }, { name: 'Auth 10' }) < 0);
  assert.equal(JSON.stringify(input), snapshot);
});

test('Local labs stay flat and keep their original names', () => {
  const tree = buildLabTree([{ name: 'Copper VM', category: 'Local' },
    { name: 'Aster workstation', category: ' local ' }, { name: 'Path Traversal 1', category: 'Web' }]);
  assert.deepEqual(tree.local.map(lab => lab.name), ['Aster workstation', 'Copper VM']);
  assert.equal(tree.types.length, 1);
  assert.equal(tree.types[0].name, 'Path traversal');
  assert.equal(labEnvironment({ category: 'Web', docker_enabled: false }), 'web');
});

test('unnumbered and unknown Web names remain accessible without fabricated series', () => {
  assert.equal(webLabType({ name: 'Inspect the request' }), 'Other Web labs');
  assert.equal(webLabType({ name: 'Upload validation 3' }), 'Upload validation');
  assert.equal(webLabType({ name: 'IDOR 1' }), 'IDOR');
  assert.equal(webLabType({}), 'Other Web labs');
  assert.deepEqual(buildLabTree([]), {
    web: [],
    local: [],
    types: [],
    labels: { web: 'Web labs', local: 'Local labs' },
  });
});
