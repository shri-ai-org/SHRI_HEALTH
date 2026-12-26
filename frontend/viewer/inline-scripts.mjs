// Moves OHIF's inline <script> blocks out of index.html into files of their own, in the same order,
// so the viewer runs under a content security policy with no 'unsafe-inline' for scripts.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const [dist, publicUrl] = process.argv.slice(2);
const file = join(dist, 'index.html');
let n = 0;
const html = readFileSync(file, 'utf8').replace(/<script(\s[^>]*)?>([\s\S]*?)<\/script>/g, (tag, attrs = '', body) => {
  if (/\ssrc\s*=/.test(attrs) || !body.trim()) return tag;
  if (/\stype\s*=\s*["']?(?!text\/javascript|module)/i.test(attrs)) return tag; // data blocks stay
  const name = `boot-${++n}.${createHash('sha256').update(body).digest('hex').slice(0, 12)}.js`;
  writeFileSync(join(dist, name), body);
  return `<script${attrs} src="${publicUrl}${name}"></script>`;
});
if (/<script(?![^>]*\ssrc=)[^>]*>\s*\S/.test(html)) {
  console.error('an inline script is left in index.html');
  process.exit(1);
}
writeFileSync(file, html);
console.log(`index.html: ${n} inline script(s) moved to files`);
