import test from 'node:test';
import assert from 'node:assert/strict';
import { scan, isStaleCopy } from './change-discipline-guard.mjs';

const run = (files) => scan(Object.keys(files), (p) => files[p]);

test('flags timer polling in client code', () => {
  const f = run({ 'app/page.tsx': "'use client';\nsetInterval(load, 30000);\n" });
  assert.deepEqual(f.map((x) => [x.rule, x.line]), [['no-polling', 2]]);
});

test('flags library polling options', () => {
  assert.equal(run({ 'components/A.jsx': 'useQuery({ refetchInterval: 5000 })' }).length, 1);
});

test('allows an annotated non-polling timer', () => {
  assert.equal(run({ 'app/Hero.tsx': '// timer-ok: typing animation\nsetInterval(tick, 55);' }).length, 0);
});

test('ignores server-side schedulers and tests', () => {
  assert.equal(run({ 'workers/index.js': 'setInterval(job, 60000);', 'tests/x.test.tsx': 'setInterval(a, 1);' }).length, 0);
});

test('flags versioned or stale copies of source files', () => {
  for (const p of ['svc/uploader_v2.py', 'lib/api.old.ts', 'app/page-copy.tsx', 'a/b.bak.js']) assert.ok(isStaleCopy(p), p);
  for (const p of ['scripts/backup.sh', 'docs/SEED_DATA_V1.md', 'lib/v2ray.ts', 'app/api/v1/route.ts', 'lib/threshold.ts']) assert.ok(!isStaleCopy(p), p);
});
