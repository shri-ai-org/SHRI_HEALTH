// The product is "Shri-AI Health" (D145). Fails when the old name is in text a user or a partner can
// read: the API contract, the API's own title, sign-in pages, emails and the FHIR API. The screens have
// their own check (frontend/src/app/productName.test.ts). Internal names (shri_app, SHRI_DEMO, file and
// folder names) and code comments keep theirs.
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const files = (dir, ext) =>
  readdirSync(join(root, dir), { recursive: true, withFileTypes: true })
    .filter((f) => f.isFile() && ext.some((e) => f.name.endsWith(e)))
    .map((f) => relative(root, join(f.parentPath, f.name)))
    .filter((f) => !/(^|\/)(node_modules|tests|alembic|__pycache__)\//.test(f));

/** What a file says to people: without its comments and Python docstrings. */
export function visible(path, text) {
  if (path.endsWith('.py')) return text.replace(/^\s*("""|''')[\s\S]*?\1/gm, '').replace(/(^|\s)#.*$/gm, '');
  if (path.endsWith('.ftl')) return text.replace(/<#--[\s\S]*?-->/g, '');
  if (/\.(ya?ml|properties)$/.test(path)) return text.replace(/^\s*#.*$/gm, '');
  return text;
}
export const oldName = (text) => text.split('\n').filter((line) => /\bshri health\b/i.test(line));

test('the check itself finds the old name, and only in visible text', () => {
  assert.equal(oldName(visible('a.py', '# Shri Health\ntitle="Shri-AI Health API"\n')).length, 0);
  assert.equal(oldName(visible('a.py', 'title="Shri Health API"')).length, 1);
  assert.equal(oldName(visible('a.yaml', '# Shri Health\ntitle: SHRI HEALTH')).length, 1);
  assert.equal(oldName(visible('a.ftl', '<#-- Shri Health --><p>Sign in</p>')).length, 0);
});

test('no text a user or a partner reads says "Shri Health"', () => {
  const checked = [
    ...files('contracts/openapi', ['.yaml']),
    ...files('backend/app', ['.py']),
    ...files('infra/keycloak', ['.json', '.py', '.ftl', '.properties']),
    'infra/imaging-ai/runner.py',
  ];
  assert.ok(checked.length > 100, 'the folders to check were not found');
  const found = checked.flatMap((f) => oldName(visible(f, readFileSync(join(root, f), 'utf8'))).map((l) => `${f}: ${l.trim().slice(0, 120)}`));
  assert.deepEqual(found, [], 'The product is "Shri-AI Health" (D145)');
});
