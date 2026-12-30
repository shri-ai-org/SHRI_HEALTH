// Downloads one pinned file and refuses it unless its hash matches the pin in ohif.env:
//   node fetch.mjs <url> <sha256:hex | sha512-base64> <out>
// Only from OHIF's source archives (GitHub) and the npm registry, never through a redirect.
// Node's own fetch and crypto, so the build image needs no curl.
import { createHash } from 'node:crypto';
import { writeFile } from 'node:fs/promises';

const HOSTS = new Set(['codeload.github.com', 'registry.npmjs.org']);
const [url, pin, out] = process.argv.slice(2);
const m = /^(?:sha256:([0-9a-f]{64})|sha512-([A-Za-z0-9+/]{86}==))$/.exec(pin ?? '');
let host = '';
try {
  const u = new URL(url);
  host = u.protocol === 'https:' ? u.host : '';
} catch {
  host = '';
}
if (!HOSTS.has(host) || !m || !out) {
  console.error('usage: node fetch.mjs <https URL on an allowed host> <sha256:hex | sha512-base64> <out>');
  process.exit(2);
}
const res = await fetch(url, { redirect: 'error' });
if (!res.ok) {
  console.error(`download failed: HTTP ${res.status}`);
  process.exit(1);
}
const body = Buffer.from(await res.arrayBuffer());
const got = m[1]
  ? `sha256:${createHash('sha256').update(body).digest('hex')}`
  : `sha512-${createHash('sha512').update(body).digest('base64')}`;
if (got !== pin) {
  console.error(`checksum mismatch for ${url}: expected ${pin}, got ${got}`);
  process.exit(1);
}
await writeFile(out, body);
console.log(`${url.split('/').pop()}: ${body.length} bytes, ${m[1] ? 'SHA-256' : 'SHA-512'} verified`);
