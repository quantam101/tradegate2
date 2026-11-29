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
  for (const p of ['svc/uploader_v2.py', 'lib/api.old.ts', 'app/page-copy.tsx', 'a/b.bak.js', 'lib/api.ts.bak', '_includes/form.html.old', 'assets/main_v2.scss', 'app/coverage/page-copy.tsx']) assert.ok(isStaleCopy(p), p);
  for (const p of ['scripts/backup.sh', 'docs/SEED_DATA_V1.md', 'lib/v2ray.ts', 'app/api/v1/route.ts', 'lib/threshold.ts', 'data/dump.json.bak']) assert.ok(!isStaleCopy(p), p);
});

test('scans production routes named like build output', () => {
  assert.equal(run({ 'app/coverage/page-copy.tsx': '' }).length, 1);
  assert.equal(run({ 'coverage/lcov-report/sorter.js': 'setInterval(a, 1);' }).length, 0);
});

test('flags polling in browser helpers without a client directive', () => {
  assert.equal(run({ 'lib/offline-queue.ts': 'window.addEventListener("online", flush);\nsetInterval(flush, 5000);' }).length, 1);
});

test('ignores polling mentioned only in comments', () => {
  const src = "'use client';\n// replaced setInterval(load, 30000) with events\n/* setInterval(x) */\nload(); // was setInterval(load, 1)\n";
  assert.equal(run({ 'app/page.tsx': src }).length, 0);
});

test('requires timer-ok in a comment with a reason', () => {
  assert.equal(run({ 'app/a.tsx': '/* timer-ok: */\nsetInterval(a, 1);' }).length, 1);
  assert.equal(run({ 'app/b.tsx': 'const s = "timer-ok: x"; setInterval(a, 1);' }).length, 1);
  assert.equal(run({ 'app/c.tsx': 'setInterval(a, 1); // timer-ok: animation' }).length, 0);
});

test('finds polling after a comment or a string containing slashes on the same line', () => {
  assert.equal(run({ 'app/a.tsx': '/* note */ setInterval(load, 1000);' }).length, 1);
  assert.equal(run({ 'app/b.tsx': 'const u = "https://x"; setInterval(load, 1000);' }).length, 1);
  assert.equal(run({ 'app/c.tsx': '/*\n setInterval(load, 1)\n*/\nload();' }).length, 0);
});

test('accepts formatted reasons and multiline comments for timer-ok', () => {
  assert.equal(run({ 'app/a.tsx': '/**\n * timer-ok: `tick` drives the typing animation\n */\nsetInterval(tick, 55);' }).length, 0);
  assert.equal(run({ 'app/b.tsx': '/* typing animation\n   timer-ok: (local only) */\nsetInterval(tick, 55);' }).length, 0);
  assert.equal(run({ 'app/c.tsx': '// timer-ok: `tick` animation\nsetInterval(tick, 55);' }).length, 0);
  assert.equal(run({ 'app/d.tsx': '// timer-ok: animation\nstart();\nsetInterval(load, 55);' }).length, 1);
  assert.equal(run({ 'app/e.tsx': 'const t = // timer-ok: animation\n  setInterval(tick, 55);' }).length, 0);
  assert.equal(run({ 'app/g.tsx': 'setInterval(tick, 55); // timer-ok: animation\nsetInterval(load, 55);' }).length, 1);
  assert.equal(run({ 'app/h.tsx': '// timer-ok: animation\n\nsetInterval(load, 55);' }).length, 1);
  assert.equal(run({ 'app/i.tsx': 'setTimeout(tick, 55); // timer-ok: animation\nsetInterval(load, 55);' }).length, 1);
  assert.equal(run({ 'app/f.tsx': '// TODO: add timer-ok: after bounding\nsetInterval(load, 55);' }).length, 1);
});

test('does not treat server files or stylesheets as client polling', () => {
  assert.equal(run({ 'workers/a.js': '// mirrors window.addEventListener in the UI\nsetInterval(job, 60000);' }).length, 0);
  assert.equal(run({ 'app/api/x/route.ts': 'const document = rec; document.id;\nsetInterval(job, 60000);' }).length, 0);
  assert.equal(run({ 'public/site.css': '.refreshInterval:hover { color: red; }' }).length, 0);
});

test('regex literals do not hide later polling', () => {
  assert.equal(run({ 'app/a.tsx': 'const a = s.replace(/\\/*$/, "");\nsetInterval(load, 1000);' }).length, 1);
  assert.equal(run({ 'app/b.tsx': 'if (/[/*]/.test(s)) setInterval(load, 1000);' }).length, 1);
  assert.equal(run({ 'lib/focus.ts': 'if (document.hasFocus()) setInterval(load, 1000);' }).length, 1);
  assert.equal(run({ 'lib/jobs.ts': 'log(document.title);\nsetInterval(sweep, 1000);' }).length, 0);
});

test('covers shell copies, quoted polling keys and disabled polling values', () => {
  assert.equal(isStaleCopy('scripts/VERIFY_RELEASE_v2.sh'), true);
  assert.equal(isStaleCopy('scripts/VERIFY_RELEASE.sh.bak'), true);
  assert.equal(isStaleCopy('scripts/VERIFY_RELEASE.sh'), false);
  assert.equal(run({ 'app/a.tsx': "useQuery({ 'refetchInterval': 5000 });" }).length, 1);
  assert.equal(run({ 'app/b.tsx': 'useQuery({ refetchInterval: false });\nuseSWR(k, f, { refreshInterval: 0 });' }).length, 0);
  assert.equal(run({ 'app/c.tsx': 'useSWR(k, f, { refreshInterval: 0.5 * MINUTE });' }).length, 1);
});
