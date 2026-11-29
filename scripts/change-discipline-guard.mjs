#!/usr/bin/env node
// Fails when client code polls on a timer or when a versioned/stale copy of a source file is tracked.
// Rules: subscribe or refresh on events instead of polling; replace old code instead of keeping a second version.
// A timer that is not data polling is allowed with a `timer-ok: <reason>` comment on the same or previous line.
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { basename, extname } from 'node:path';
import { fileURLToPath } from 'node:url';

const SOURCE_EXT = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.py', '.html', '.vue', '.svelte', '.css', '.scss', '.sass', '.less']);
const BACKUP_EXT = new Set(['.bak', '.old', '.orig', '.copy', '.tmp']);
const UI_EXT = new Set(['.tsx', '.jsx', '.html', '.vue', '.svelte']);
const SKIP_PATH = /(^|\/)(node_modules|vendor|dist|\.next|_site|__snapshots__)\/|^(build|out|coverage)\/|\.min\.js$/;
const TEST_PATH = /(^|\/)(tests?|__tests__|e2e)\/|\.(test|spec)\.[a-z]+$/;
const POLL = /\bsetInterval\s*\(|\b(refetchInterval|refreshInterval|pollInterval|pollingInterval)\b\s*[:=]/;
const STALE_NAME = /(^|[._-])(v\d+|old|bak|orig|copy|deprecated)$/i;
const ALLOW = /(\/\/|\/\*|<!--)\s*timer-ok:\s*\w/;
const BROWSER_API = /\b(window|document|navigator|localStorage|sessionStorage)\s*\./;
const COMMENT_LINE = /^\s*(\/\/|\/\*|\*|<!--)/;
const stripTrailingComment = (line) => line.replace(/(^|[^:'"`\\])\/\/.*$/, '$1');

export function isClientFile(path, text) {
  if (UI_EXT.has(extname(path))) return true;
  if (/^(frontend|client|public)\/|\/(public|components)\//.test(path)) return true;
  if (/^\s*['"]use client['"]/m.test(text.slice(0, 400))) return true;
  // Helpers without a directive still ship to the browser when they use browser APIs.
  return BROWSER_API.test(text);
}

export function findPolling(path, text) {
  if (!isClientFile(path, text)) return [];
  const lines = text.split('\n');
  const hits = [];
  lines.forEach((line, i) => {
    if (COMMENT_LINE.test(line) || !POLL.test(stripTrailingComment(line))) return;
    if (ALLOW.test(line) || (i > 0 && ALLOW.test(lines[i - 1]))) return;
    hits.push({ path, line: i + 1, rule: 'no-polling', text: line.trim().slice(0, 120) });
  });
  return hits;
}

export function isStaleCopy(path) {
  const ext = extname(path);
  if (BACKUP_EXT.has(ext.toLowerCase())) return SOURCE_EXT.has(extname(basename(path, ext)));
  if (!SOURCE_EXT.has(ext)) return false;
  return STALE_NAME.test(basename(path, ext));
}

export function scan(files, read) {
  const findings = [];
  for (const path of files) {
    if (SKIP_PATH.test(path)) continue;
    if (isStaleCopy(path)) {
      findings.push({ path, line: 0, rule: 'no-versioned-copy', text: 'replace the original file instead of keeping a versioned copy' });
    }
    if (TEST_PATH.test(path) || !SOURCE_EXT.has(extname(path)) || extname(path) === '.py') continue;
    let text;
    try { text = read(path); } catch { continue; }
    findings.push(...findPolling(path, text));
  }
  return findings;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const files = execFileSync('git', ['ls-files', '-z'], { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 }).split('\0').filter(Boolean);
  const findings = scan(files, (p) => readFileSync(p, 'utf8'));
  for (const f of findings) console.error(`${f.rule}: ${f.path}${f.line ? ':' + f.line : ''}  ${f.text}`);
  if (findings.length) {
    console.error(`\nchange-discipline-guard: ${findings.length} finding(s). Refresh on events (push, visibility, user action) instead of polling, and replace old code instead of versioning it.`);
    process.exit(1);
  }
  console.log(`change-discipline-guard: ${files.length} files checked, 0 findings.`);
}
