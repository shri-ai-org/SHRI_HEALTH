// D75 licence check for the viewer's packages, from `pnpm licenses list --json`.
// Shipped packages (--prod) must be on D75's Allowed list; anything else fails the build.
// Build-only packages are reported, not enforced: D75's list covers code linked into or shipped with
// the application, and they never reach the browser.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// Packages with no SPDX licence in package.json, and the licence their own files give (reviewed).
const EVIDENCE = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'licence-evidence.json'), 'utf8'));
// Laptop trials only: "report" lists what is outside D75 without stopping. The web image never sets it.
const REPORT_ONLY = process.env.VIEWER_LICENCE_CHECK === 'report';

const ALLOWED = new Set([
  'MIT', 'MIT-0', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', '0BSD', 'ISC', 'Unlicense',
  'BlueOak-1.0.0', 'PSF-2.0', 'Python-2.0', 'PostgreSQL', 'MPL-2.0',
  'LGPL-2.1', 'LGPL-2.1-only', 'LGPL-2.1-or-later', 'LGPL-3.0', 'LGPL-3.0-only', 'LGPL-3.0-or-later',
  'GPL-3.0', 'GPL-3.0-only', 'GPL-3.0-or-later', 'AGPL-3.0', 'AGPL-3.0-only', 'AGPL-3.0-or-later',
  'OFL-1.1', 'CC0-1.0', 'CC-BY-3.0', 'CC-BY-4.0', 'CDLA-Permissive-2.0',
  'Zlib', 'BSL-1.0', 'MIT-CMU', // D75 amendment of 14 Dec 2026
  'Apache-2.0 WITH LLVM-exception', // D75 amendment of 21 Dec 2026 (mousetrap, in OHIF's UI)
]);

// True when an SPDX expression is allowed: OR needs one allowed side, AND needs both.
function allowed(expr) {
  const e = expr.trim().replace(/^\((.*)\)$/, '$1').trim();
  const or = splitTop(e, ' OR ');
  if (or.length > 1) return or.some(allowed);
  const and = splitTop(e, ' AND ');
  if (and.length > 1) return and.every(allowed);
  return ALLOWED.has(e);
}

function splitTop(s, sep) {
  const out = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < s.length; i++) {
    if (s[i] === '(') depth++;
    else if (s[i] === ')') depth--;
    else if (depth === 0 && s.startsWith(sep, i)) {
      out.push(s.slice(start, i));
      start = i + sep.length;
      i += sep.length - 1;
    }
  }
  out.push(s.slice(start));
  return out;
}

function rows(file) {
  const byLicence = JSON.parse(readFileSync(file, 'utf8'));
  return Object.entries(byLicence).flatMap(([licence, pkgs]) =>
    pkgs.flatMap(p => (p.versions || ['?']).map(v => {
      const known = EVIDENCE[`${p.name}@${v}`];
      return { licence: known ? known.licence : licence, name: p.name, versions: v, ...(known ? { note: 'from its own files' } : {}) };
    })));
}

const [prodFile, allFile] = process.argv.slice(2);
const prod = rows(prodFile);
const prodNames = new Set(prod.map(r => `${r.name}@${r.versions}`));
const build = rows(allFile).filter(r => !prodNames.has(`${r.name}@${r.versions}`));
const count = list => Object.entries(list.reduce((m, r) => ({ ...m, [r.licence]: (m[r.licence] || 0) + 1 }), {}))
  .sort((a, b) => b[1] - a[1]).map(([l, n]) => `${l} ${n}`).join(', ');

console.log(`shipped packages: ${prod.length} (${count(prod)})`);
console.log(`build-only packages: ${build.length} (${count(build)})`);
const badBuild = build.filter(r => !allowed(r.licence));
for (const r of badBuild) console.log(`build-only, outside D75 (reported): ${r.name}@${r.versions} ${r.licence}`);
const bad = prod.filter(r => !allowed(r.licence));
for (const r of bad) console.log(`SHIPPED, OUTSIDE D75: ${r.name}@${r.versions} ${r.licence}`);
if (bad.length && REPORT_ONLY) {
  console.log(`${bad.length} shipped package(s) outside D75's list (report only, laptop trial).`);
} else if (bad.length) {
  console.log(`${bad.length} shipped package(s) outside D75's list: the build stops.`);
  process.exit(1);
}
console.log('licence check passed');
