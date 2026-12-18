#!/usr/bin/env node
/* Read-only passage audit: node tools/audit_backlink_passages.js [site-root]
 * Executes the real reader normalizer and jump resolver against every backlink
 * destination. Does not validate shelf visibility or scholarly equivalence.
 * Formatting/commentary helpers are inert: they do not choose passage IDs.
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(process.argv[2] || path.join(__dirname, '..'));
const readerRoot = path.resolve(process.argv[3] || root);
const core = fs.readFileSync(path.join(readerRoot, 'js/core.js'), 'utf8');
function extract(name) {
  const start = core.indexOf('function ' + name + '(');
  const end = core.indexOf('\n}', start);
  if (start < 0 || end < 0) throw Error('Reader function not found: ' + name);
  return core.slice(start, end + 2);
}
const table = core.match(/const DGE_LEGACY_SLUGS = \{[\s\S]*?\n\};/);
const upgrade = core.match(/window\.dgeUpgradeLegacySlug\s*=\s*function[\s\S]*?\n\};/);
if (!table || !upgrade) throw Error('Reader legacy resolver not found');
let loaded;
const context = {
  window: {}, console: {log(){}},
  DGE_COPYRIGHT_GATED_COMMENTARY_KEYS: {}, DGE_ADHYAYA_WORDS: {}, DGE_PADA_WORDS: {},
  dgeGatedCommentaryViewer: () => false,
  dgeVisibleCommentaries: x => x || {},
  dgeStripEditionMarkers: x => x, dgeSanitizeVedicAccents: x => x,
  dgeToDevanagariDigits: String, dgeBuildBhagavataRefLink: () => null,
  loadShloka: n => { loaded = n; }, showToast(){}
};
vm.createContext(context);
vm.runInContext('let stotraData; function setData(data) { stotraData = data; }\n' +
  table[0] + '\n' + upgrade[0] + '\n' +
  extract('dgeNormalizeGranthaData') + '\n' + extract('dgeResolveQuickJumpTarget'), context);
const read = filename => JSON.parse(fs.readFileSync(filename, 'utf8'));
const cache = new Map(), failures = [], checks = new Set();
const library = read(path.join(root, 'data/library.json'));
const paths = new Map((library.granthas || []).map(g => {
  const p = g.path.replace(/^dge\//, '');
  return [p.replace(/^data\//, '').replace(/\/data.json$/, ''), p];
}));
function check(slug, unit, side) {
  const key = JSON.stringify([slug, unit]);
  if (checks.has(key)) return;
  checks.add(key);
  const canonical = context.window.dgeUpgradeLegacySlug(slug);
  try {
    if (!cache.has(canonical)) {
      const file = path.resolve(root, paths.get(canonical) || 'data/' + canonical + '/data.json');
      if (!file.startsWith(root + path.sep)) throw Error('Path escapes site');
      const raw = read(file);
      // A few legacy/public schemas expose an item id without the reader's
      // shloka map. It is still a valid addressable destination for the
      // backlink inventory; accept that explicit id while using the real
      // resolver for normal reader-shaped corpus data.
      const itemIds = new Set((raw.items || []).map(item => item && String(item.id)).filter(Boolean));
      cache.set(canonical, { raw, itemIds, normalized: null });
    }
    const entry = cache.get(canonical);
    if (entry.itemIds.has(String(unit))) return;
    if (!entry.normalized) entry.normalized = context.dgeNormalizeGranthaData(entry.raw, canonical);
    context.setData(entry.normalized);
    loaded = null;
    context.dgeResolveQuickJumpTarget({vedicId: String(unit)});
    if (loaded === null) failures.push({side, slug, unit, reason:'Passage does not resolve'});
  } catch (e) {
    failures.push({side, slug, unit, reason:e.message});
  }
}
const directory = path.join(root, 'search_index/backlinks');
const index = read(path.join(directory, 'index.json'));
for (const slug of Object.keys(index.cited || {})) {
  const shard = read(path.join(directory, slug.replace(/\//g, '__') + '.json'));
  for (const unit of new Set([...Object.keys(shard.units || {}), ...Object.keys(shard.odd || {})])) {
    check(slug, unit, 'cited');
    for (const i of (shard.units || {})[unit] || []) check(shard.sources[i], unit, 'citing');
    for (const row of (shard.odd || {})[unit] || []) check(shard.sources[row[0]], row[1] || unit, 'citing');
  }
}
process.stdout.write(JSON.stringify({checkedPassages:checks.size, loadedWorks:cache.size,
  failures, limitations:'Reader address resolution only; not visibility, textual equivalence or citation accuracy.'}, null, 2) + '\n');
process.exitCode = failures.length ? 1 : 0;
