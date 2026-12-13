/*
 * node scripts/manifest.js <folder with the installers> [current desktop.json]
 *
 * Writes <folder>/desktop.json: which installer is the current one for each kind of computer. The website
 * reads it (mobileapp/desktop.py) for the download buttons and the "new version" notice in the app.
 * Kinds not built this time keep their entry from the current desktop.json (e.g. the Mac files, which are
 * built on a Mac).
 */
'use strict';
const fs = require('fs');
const path = require('path');

const dir = process.argv[2] || 'dist';
const current = process.argv[3];
const version = require('../package.json').version;

const KINDS = [
  ['windows_legacy', /-Setup-.*-Windows7\.exe$/],
  ['windows', /-Setup-[\d.]+\.exe$/],
  ['macos_legacy', /-macOS-older\.dmg$/],
  ['macos', /-macOS\.dmg$/],
  ['linux_appimage', /-Linux-x86_64\.AppImage$/],
  ['linux_deb', /-Linux-amd64\.deb$/],
];

let manifest = { files: {} };
if (current && fs.existsSync(current)) {
  try { manifest = JSON.parse(fs.readFileSync(current, 'utf8')); } catch (e) { /* start afresh */ }
}
manifest.files = manifest.files || {};

const found = [];
for (const name of fs.readdirSync(dir)) {
  const kind = KINDS.find(([, re]) => re.test(name));
  if (!kind) continue;
  const stat = fs.statSync(path.join(dir, name));
  manifest.files[kind[0]] = { file: `desktop/${version}/${name}`, size: stat.size, version };
  found.push(`${kind[0]}: ${name} (${(stat.size / 1048576).toFixed(1)} MB)`);
}
const versions = Object.values(manifest.files).map((f) => f.version);
manifest.version = versions.sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).pop() || version;
manifest.updated = new Date().toISOString();
fs.writeFileSync(path.join(dir, 'desktop.json'), JSON.stringify(manifest, null, 2) + '\n');
console.log(found.length ? found.join('\n') : 'No installers found in ' + dir);
console.log('Wrote ' + path.join(dir, 'desktop.json') + ' (current version ' + manifest.version + ')');
