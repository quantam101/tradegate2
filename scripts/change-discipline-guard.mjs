#!/usr/bin/env node
// Fails when client code polls on a timer or when a versioned/stale copy of a source file is tracked.
// Rules: subscribe or refresh on events instead of polling; replace old code instead of keeping a second version.
// A timer that is not data polling is allowed with a `timer-ok: <reason>` comment on the same or previous line.
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { basename, extname } from 'node:path';
import { fileURLToPath } from 'node:url';

const SOURCE_EXT = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.py', '.sh', '.html', '.vue', '.svelte', '.css', '.scss', '.sass', '.less']);
const BACKUP_EXT = new Set(['.bak', '.old', '.orig', '.copy', '.tmp']);
const UI_EXT = new Set(['.tsx', '.jsx', '.html', '.vue', '.svelte']);
const SKIP_PATH = /(^|\/)(node_modules|vendor|dist|\.next|_site|__snapshots__)\/|^(build|out|coverage)\/|\.min\.js$/;
const TEST_PATH = /(^|\/)(tests?|__tests__|e2e)\/|\.(test|spec)\.[a-z]+$/;
const POLL = /\bsetInterval\s*\(|\b(refetchInterval|refreshInterval|pollInterval|pollingInterval)\b['"]?\s*[:=](?!=)(?!\s*(false|0|null|undefined)\s*([,;})]|$))/;
const STALE_NAME = /(^|[._-])(v\d+|old|bak|orig|copy|deprecated)$/i;
const STYLE_EXT = new Set(['.css', '.scss', '.sass', '.less']);
const ALLOW = /(^|\/\/|\/\*+|<!--)[\s*]*timer-ok:\s*(?!\*\/|-->)\S/;
const BROWSER_API = /\b(window|navigator|localStorage|sessionStorage)\s*\.|\bdocument\s*\.\s*(addEventListener|visibilityState|hidden|hasFocus|querySelector(All)?|getElement\w+|createElement|documentElement|activeElement|body|cookie)\b/;

// Blanks out comments, keeping strings and line breaks, so only executable code is matched.
export function stripComments(text) {
  let out = '';
  let i = 0;
  const n = text.length;
  const blank = (end) => { out += text.slice(i, end).replace(/[^\n]/g, ' '); i = end; };
  while (i < n) {
    const c = text[i];
    if (c === '"' || c === "'" || c === '`') {
      let j = i + 1;
      while (j < n && text[j] !== c && (c === '`' || text[j] !== '\n')) j += text[j] === '\\' ? 2 : 1;
      out += text.slice(i, Math.min(j + 1, n));
      i = Math.min(j + 1, n);
    } else if (c === '/' && text[i + 1] !== '/' && text[i + 1] !== '*' && /(^|[(,=:[!&|?{};\n])\s*$/.test(out.slice(-40))) {
      // Regex literal: copy it whole so slashes inside it are not read as comment openers.
      let j = i + 1;
      let inClass = false;
      while (j < n && text[j] !== '\n' && (inClass || text[j] !== '/')) {
        if (text[j] === '\\') j += 1;
        else if (text[j] === '[') inClass = true;
        else if (text[j] === ']') inClass = false;
        j += 1;
      }
      out += text.slice(i, Math.min(j + 1, n));
      i = Math.min(j + 1, n);
    } else if (text.startsWith('//', i)) {
      const e = text.indexOf('\n', i);
      blank(e < 0 ? n : e);
    } else if (text.startsWith('/*', i)) {
      const e = text.indexOf('*/', i + 2);
      if (e < 0) { out += c; i += 1; } else blank(e + 2);
    } else if (text.startsWith('<!--', i)) {
      const e = text.indexOf('-->', i + 4);
      blank(e < 0 ? n : e + 3);
    } else {
      out += c;
      i += 1;
    }
  }
  return out;
}

export function isClientFile(path, text) {
  if (UI_EXT.has(extname(path))) return true;
  if (/^(frontend|client|public)\/|\/(public|components)\//.test(path)) return true;
  if (/^\s*['"]use client['"]/m.test(text.slice(0, 400))) return true;
  // Helpers without a directive still ship to the browser when they use browser APIs.
  return BROWSER_API.test(stripComments(text));
}

export function findPolling(path, text) {
  if (!isClientFile(path, text)) return [];
  const lines = text.split('\n');
  const code = stripComments(text).split('\n');
  // An exemption counts only when it sits in a comment and carries a reason.
  const allowed = (i) => i >= 0 && ALLOW.test(lines[i]) && !code[i].includes('timer-ok:');
  const hits = [];
  lines.forEach((line, i) => {
    if (!POLL.test(code[i])) return;
    if (allowed(i) || (allowed(i - 1) && !POLL.test(code[i - 1]) && !/[;)}]\s*$/.test(code[i - 1]))) return;
    // Look up through the comment block directly above the timer.
    if (i < 1 || code[i - 1].trim() || !lines[i - 1].trim()) { hits.push({ path, line: i + 1, rule: 'no-polling', text: line.trim().slice(0, 120) }); return; }
    for (let j = i - 2; j >= 0 && lines[j].trim() && !code[j].trim(); j -= 1) if (allowed(j)) return;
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
    if (TEST_PATH.test(path) || !SOURCE_EXT.has(extname(path)) || extname(path) === '.py' || STYLE_EXT.has(extname(path))) continue;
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
