#!/usr/bin/env node
// privacy-guard: the static half of the site's rule 1, "File bytes, page images, extracted text and file names NEVER go over
// the network" (CLAUDE.md). Build plan: plans/web-app-and-engineering-plan.md section 6.6 and decisions Y21 and Y22; detail:
// plans/build/engineering.md section 6.2. The allowlist is eng/policy/privacy-allowlist.json; eng/policy/README.md explains it.
//
// The page CSP, the API's strict event parser and the e2e privacy watch stay the enforcing checks at run time. This check
// stops a change before it runs: it reads code, never runs it.
//
//   node scripts/privacy-guard.mjs source [--repo DIR] [--allowlist FILE] [--counts]
//     Reads the tree of HEAD_SHA from git objects (never the working tree), so the files under check cannot change the
//     guard. Rules:
//       site-new, site-count  network call sites and build-time machine access, counted per file and API. A file and API
//                             pair that the allowlist does not name, or a count above its "max", fails.
//       host-new              every http(s) host that a first-party file names must be on the allowlist for that file.
//       event-fixed           every event property in the event table is a fixed list of values.
//       event-change          with BASE_SHA: a change of the event table needs the owner's owner-ok on this head. The
//                             workflow sets OWNER_OK_SHA to the head commit that carries the eng/owner-ok status.
//       parse                 a file that the guard cannot read as code fails: what it cannot read, it cannot pass.
//     --counts prints every count and host as JSON (for the owner, to review or to rebuild the allowlist).
//
//   node scripts/privacy-guard.mjs dist [--root DIR] [--allowlist FILE]
//     Reads the built folders that the allowlist names (after pnpm build). Rules:
//       csp-missing, csp-order, csp-connect  every HTML page of a folder with csp_meta carries the CSP meta tag before any
//                             script, style sheet or link, and its connect-src names only 'self', blob: and the allowlist's
//                             connect origins.
//       csp-source            the policy's default-src and the directives that load or send (script, style, img, font,
//                             frame, child, worker, media, object, manifest, base-uri, form-action) name only 'self', data:,
//                             blob:, 'none', 'unsafe-inline' and 'wasm-unsafe-eval', and default-src is there. The CSP is
//                             the run-time backstop for what the source scan cannot see, so it may not weaken.
//       dist-host             a page or another first-party file names a host outside the allowlist.
//     Hosts in third-party bundles (the folder's "bundles" patterns) are reported without a verdict. The CSP connect-src
//     test in ci stays the enforcing check for them.
//
// Exit codes: 0 pass, 1 a rule failed, 2 the check could not run. Output names paths, line numbers, APIs, hosts, event
// names and rule ids, never other file content. Node built-ins only (Node 20 or later).

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { builtinModules } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const CHECK = 'privacy-guard';
const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const REPO_OF_SCRIPT = path.dirname(SCRIPT_DIR);
const DEFAULT_ALLOWLIST = path.join(REPO_OF_SCRIPT, 'eng', 'policy', 'privacy-allowlist.json');

export const RULES = {
  'site-new': 'a network call site or build-time machine access that the allowlist does not name for this file',
  'site-count': 'more uses of this API in this file than the allowlist permits',
  'host-new': 'a host that the allowlist does not permit in this file',
  parse: 'the guard cannot read this file as code, so it cannot pass it',
  'event-fixed': 'every event property must be a fixed list of values',
  'event-change': 'the event table changed; it needs the owner-ok label on this head commit',
  'csp-missing': 'a page has no Content-Security-Policy meta tag',
  'csp-order': 'the Content-Security-Policy meta tag must come before every script, style sheet and link',
  'csp-connect': "connect-src may name only 'self', blob: and the allowlist's connect origins",
  'csp-source': "the policy's load and send directives may name only 'self', data:, blob:, 'none', 'unsafe-inline' and 'wasm-unsafe-eval'",
  'dist-host': 'a page or another first-party file names a host that the allowlist does not permit',
};

// ------------------------------------------------------------------------------------------------ what counts

// Each use of these names counts, wherever it stands: as a call, a property, a key or a type.
const NET_NAMES = new Map([
  ['fetch', 'fetch'],
  ['sendBeacon', 'sendBeacon'],
  ['XMLHttpRequest', 'XMLHttpRequest'],
  ['WebSocket', 'WebSocket'],
  ['WebSocketStream', 'WebSocket'],
  ['EventSource', 'EventSource'],
  ['WebTransport', 'WebTransport'],
  ['RTCPeerConnection', 'RTCPeerConnection'],
  ['webkitRTCPeerConnection', 'RTCPeerConnection'],
  ['RTCDataChannel', 'RTCPeerConnection'],
  ['importScripts', 'importScripts'],
  ['PresentationRequest', 'PresentationRequest'],
  ['registerProtocolHandler', 'registerProtocolHandler'],
  ['postMessage', 'postMessage'],
  ['dangerouslySetInnerHTML', 'html-inject'],
  ['insertAdjacentHTML', 'html-inject'],
  ['createContextualFragment', 'html-inject'],
  ['eval', 'eval'],
  ['fetchLater', 'fetch'],
  ['addModule', 'worklet'],
  ['addAll', 'cache'],
]);
// `global` is Node's name for the global object: .astro front matter and what it imports run in Node at build time.
const WINDOW_NAMES = new Set(['window', 'self', 'globalThis', 'global', 'top', 'parent', 'frames', 'opener']);
const GLOBAL_OBJECTS = new Set([...WINDOW_NAMES, 'navigator', 'document', 'location', 'process']);
const ALIAS_OBJECTS = new Set(['window', 'globalThis', 'global', 'navigator', 'self']);
// The other windows a page can reach: postMessage to them is not governed by the CSP.
const WINDOW_REFS = new Set(['opener', 'parent', 'top', 'frames']);
const GLOBAL_HOLDERS = new Set(['window', 'self', 'globalThis', 'global']);
// Tags whose spread props ({...props}) can set a URL that the browser fetches.
const FETCH_TAGS = new Set(['link', 'script', 'base', 'iframe', 'frame', 'embed', 'object', 'img', 'source', 'video', 'audio',
  'track', 'image', 'use', 'input', 'portal', 'fencedframe', 'meta']);
// Vite's root for the site: an import that starts with / resolves under it (/src/lib/x.ts is apps/web/src/lib/x.ts).
const VITE_ROOT = 'apps/web';
// What a policy's load and send directives may name (csp-source).
const CSP_SOURCES_OK = new Set(["'self'", 'data:', 'blob:', "'none'", "'unsafe-inline'", "'wasm-unsafe-eval'"]);
const CSP_LOAD_DIRECTIVES = ['default-src', 'script-src', 'script-src-elem', 'script-src-attr', 'style-src', 'style-src-elem',
  'style-src-attr', 'img-src', 'font-src', 'frame-src', 'child-src', 'worker-src', 'media-src', 'object-src', 'manifest-src',
  'base-uri', 'form-action', 'prefetch-src', 'fenced-frame-src'];
const URL_PROPS = new Set(['src', 'srcset', 'href', 'action', 'formAction', 'ping', 'poster', 'codebase', 'background']);
const URL_ATTRS = new Set(['src', 'srcset', 'href', 'action', 'formaction', 'ping', 'poster', 'data', 'codebase', 'background',
  'xlink:href']);
const ASSIGN_OPS = new Set(['=', '+=', '||=', '&&=', '??=']);
const FRAME_TAGS = new Set(['iframe', 'frame', 'object', 'embed', 'portal', 'fencedframe']);
const FETCH_RELS = new Set(['preconnect', 'dns-prefetch', 'prefetch', 'preload', 'prerender', 'modulepreload', 'stylesheet',
  'icon', 'apple-touch-icon', 'manifest', 'shortcut']);
const VOID_TAGS = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source',
  'track', 'wbr']);
// Modules whose job is to talk to a server. Their packages need a package.json change, which is owner-only; this is the
// second lock.
const HTTP_CLIENTS = ['axios', 'ky', 'got', 'node-fetch', 'undici', 'superagent', 'cross-fetch', 'isomorphic-fetch', 'ofetch',
  'ohmyfetch', 'redaxios', 'request', 'needle', 'phin', 'wretch', 'socket.io-client', 'ws', 'isomorphic-ws', 'graphql-request',
  '@apollo/client', 'urql', 'posthog-js', 'mixpanel-browser', '@sentry', '@segment', '@amplitude', '@vercel/analytics',
  'firebase', '@firebase', '@supabase', 'web-vitals'];
const NODE_BUILTINS = new Set(builtinModules.map((m) => m.replace(/^node:/, '')));
const CODE_EXT = new Set(['.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs', '.astro', '.html', '.htm', '.svg',
  '.md', '.mdx']);
// Markup files: read as tags, text and <script> bodies. An SVG or HTML file can hold a script; a Markdown page can hold HTML.
const MARKUP_EXT = new Set(['.html', '.htm', '.svg', '.md', '.mdx']);
const TEXT_EXT = new Set(['.json', '.jsonc', '.css', '.webmanifest', '.xml', '.txt']);
const DIST_TEXT_EXT = new Set([...TEXT_EXT, '.html', '.htm', '.svg', '.md']);
const TEXT_NAMES = new Set(['_headers', '_redirects']);
const OBJECT_AFTER_WORDS = new Set(['return', 'typeof', 'in', 'of', 'yield', 'await', 'case', 'throw', 'void', 'delete',
  'instanceof', 'new', 'extends', 'default']);
const KEYWORDS_BEFORE_EXPR = new Set(['return', 'typeof', 'instanceof', 'in', 'of', 'new', 'delete', 'void', 'throw', 'case',
  'do', 'else', 'yield', 'await', 'extends', 'default']);
const PUNCT = ['>>>=', '...', '===', '!==', '**=', '<<=', '>>=', '>>>', '&&=', '||=', '??=', '=>', '==', '!=', '<=', '>=', '&&',
  '||', '??', '?.', '++', '--', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '**', '<<', '>>'];
const SUSPECT_RE = /\b(fetch|sendBeacon|XMLHttpRequest|WebSocket|EventSource|WebTransport|importScripts|postMessage|eval)\s*\(|\bnew\s+(XMLHttpRequest|WebSocket|EventSource|WebTransport|RTCPeerConnection)\b/g;
const HOST_RE = /\b(?:https?|wss?|ftp):\/\/([^\s/'"`<>?#\\)\]}|,;]*)/gi;
const PLACEHOLDER = '\u0001';

// ------------------------------------------------------------------------------------------------ small helpers

export class GuardError extends Error {}
class Miss extends Error {}

function fail(msg) {
  throw new GuardError(msg);
}

function extOf(p) {
  const base = p.slice(p.lastIndexOf('/') + 1);
  const dot = base.lastIndexOf('.');
  return dot <= 0 ? '' : base.slice(dot).toLowerCase();
}

function baseOf(p) {
  return p.slice(p.lastIndexOf('/') + 1);
}

// A file name is the one thing in the output that the pull request's author chooses. Printed raw, a line feed would start
// a new log line (a ::error:: line is a workflow command in GitHub Actions) or a new row of the step summary table. So
// every control, line-break, invisible and unpaired-surrogate character is written as an escape (\n, \u2028). Invisible
// includes every Default_Ignorable_Code_Point, assigned or not (U+E0080, U+3164: review 2, finding R2-L5).
export function safeText(text) {
  return String(text).replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Cs}\p{Default_Ignorable_Code_Point}]/gu, (ch) => {
    if (ch === '\n') return '\\n';
    if (ch === '\r') return '\\r';
    if (ch === '\t') return '\\t';
    const n = ch.codePointAt(0);
    if (n < 0x100) return '\\x' + n.toString(16).padStart(2, '0');
    return n < 0x10000 ? '\\u' + n.toString(16).padStart(4, '0') : '\\u{' + n.toString(16) + '}';
  });
}

const globCache = new Map();
// The pattern syntax of the path classes file (lib/pack.py glob_match): * is any run inside one segment; a whole **
// segment is any number of segments (at the end: everything below). Every other character is literal. The regular
// expression has the s flag: without it, . does not match a line feed, a carriage return, U+2028 or U+2029, so a file
// named apps/web/src/lib/x<CR>.ts would fall outside the scope apps/web/src/** and the guard would never read it.
export function globMatch(pattern, p, ignoreCase = false) {
  const key = (ignoreCase ? 'i:' : 's:') + pattern;
  let rx = globCache.get(key);
  if (!rx) {
    const parts = pattern.split('/');
    let src = '';
    parts.forEach((part, i) => {
      const last = i === parts.length - 1;
      if (part === '**') {
        src += last ? '.*' : '(?:[^/]+/)*';
        return;
      }
      src += part.replace(/[.+^${}()|[\]\\?]/g, '\\$&').replace(/\*/g, '[^/]*');
      if (!last) src += '/';
    });
    rx = new RegExp('^' + src + '$', ignoreCase ? 'is' : 's');
    globCache.set(key, rx);
  }
  return rx.test(p);
}

function anyMatch(patterns, p, ignoreCase = false) {
  return (patterns || []).some((pat) => globMatch(pat, p, ignoreCase));
}

function lineStarts(text) {
  const out = [0];
  for (let i = 0; i < text.length; i++) if (text.charCodeAt(i) === 10) out.push(i + 1);
  return out;
}

function lineAt(starts, pos) {
  let lo = 0;
  let hi = starts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (starts[mid] <= pos) lo = mid;
    else hi = mid - 1;
  }
  return lo + 1;
}

// ------------------------------------------------------------------------------------------------ the lexer

// A small lexer for TypeScript, JSX and Astro. It keeps what the rules need: names, punctuators, the cooked text of
// strings and templates, JSX and HTML tags with their attributes, and markup text. Comments are dropped: they do not run
// and do not ship. A file that it cannot lex fails the rule `parse`.
class Lexer {
  constructor(src, opts = {}) {
    this.s = src;
    this.n = src.length;
    this.i = 0;
    this.out = [];
    this.jsx = !!opts.jsx;
    this.astro = !!opts.astro;
    this.starts = opts.starts || lineStarts(src);
    this.offset = opts.offset || 0;
    this.braces = opts.braces !== false;
    this.last = null;
  }

  line(pos = this.i) {
    return lineAt(this.starts, pos + this.offset);
  }

  push(tok) {
    if (tok.line === undefined) tok.line = this.line();
    this.out.push(tok);
    this.last = tok;
    return tok;
  }

  err(what) {
    return new GuardError(`${what} near line ${this.line()}`);
  }

  // Whitespace and comments. A hashbang line counts as a comment.
  skip() {
    const s = this.s;
    for (;;) {
      const c = s[this.i];
      if (c === ' ' || c === '\t' || c === '\n' || c === '\r' || c === '\f' || c === '\v' || c === '\u00a0' || c === '\ufeff' ||
        c === '\u2028' || c === '\u2029') {
        this.i++;
      } else if (c === '/' && s[this.i + 1] === '/') {
        while (this.i < this.n && s[this.i] !== '\n') this.i++;
      } else if (c === '/' && s[this.i + 1] === '*') {
        const e = s.indexOf('*/', this.i + 2);
        if (e < 0) throw this.err('unterminated comment');
        this.i = e + 2;
      } else if (c === '#' && s[this.i + 1] === '!' && this.i === 0) {
        while (this.i < this.n && s[this.i] !== '\n') this.i++;
      } else {
        return;
      }
    }
  }

  regexAllowed() {
    const t = this.last;
    if (!t) return true;
    if (t.t === 'p') return !(t.v === ')' || t.v === ']' || t.v === '++' || t.v === '--' || t.postfix || t.objEnd);
    if (t.t === 'id') return KEYWORDS_BEFORE_EXPR.has(t.v);
    return false;
  }

  // True when a { here opens an object literal (an expression), not a block. When unsure, the answer is "object": a /
  // after its } then divides, and a regular expression that the lexer reads as code can only fail the check.
  braceIsObject() {
    const t = this.last;
    if (!t) return false;
    if (t.t === 'id') return OBJECT_AFTER_WORDS.has(t.v);
    if (t.t !== 'p') return false;
    return !(t.v === ';' || t.v === '{' || t.v === ')' || t.v === '=>' || (t.v === '}' && !t.objEnd));
  }

  // Code until EOF, or until the unmatched } when stop is true (template and JSX expressions).
  script(stop = false) {
    const s = this.s;
    let depth = 0;
    const kinds = [];
    for (;;) {
      this.skip();
      if (this.i >= this.n) {
        if (stop) throw this.err('unterminated expression');
        return;
      }
      const c = s[this.i];
      if (c === '}' && stop && depth === 0) {
        this.i++;
        return;
      }
      if (c === '"' || c === "'") {
        const line = this.line();
        this.push({ t: 's', v: this.readString(c), line });
        continue;
      }
      if (c === '`') {
        this.readTemplate();
        continue;
      }
      if (/[A-Za-z_$\\#]/.test(c) || c.charCodeAt(0) > 127) {
        const line = this.line();
        this.push({ t: 'id', v: this.readIdent(), line });
        continue;
      }
      if (/[0-9]/.test(c) || (c === '.' && /[0-9]/.test(s[this.i + 1] || ''))) {
        const m = /^(?:0[xXoObB][0-9a-fA-F_]+n?|(?:[0-9][0-9_]*\.?[0-9_]*|\.[0-9][0-9_]*)(?:[eE][+-]?[0-9_]+)?n?)/.exec(s.slice(this.i, this.i + 400));
        this.push({ t: 'n', v: m[0] });
        this.i += m[0].length;
        continue;
      }
      if (c === '/' && this.regexAllowed()) {
        this.push({ t: 're', v: this.readRegex() });
        continue;
      }
      // In a .tsx file, `<T,>` and `<T extends U>` start type parameters, as TypeScript reads them; any other < in an
      // expression position starts an element.
      if (c === '<' && this.jsx && this.regexAllowed() && /[A-Za-z_$>]/.test(s[this.i + 1] || '') &&
        !/^<\s*[A-Za-z_$][\w$]*\s*(?:,|extends\b)/.test(s.slice(this.i, this.i + 300))) {
        const save = { i: this.i, len: this.out.length, last: this.last };
        try {
          this.element();
          this.last = { t: 'jsx' };
          continue;
        } catch (e) {
          if (!(e instanceof Miss) && !(e instanceof GuardError)) throw e;
          this.i = save.i;
          this.out.length = save.len;
          this.last = save.last;
        }
      }
      let p = null;
      for (const cand of PUNCT) {
        if (s.startsWith(cand, this.i)) {
          p = cand;
          break;
        }
      }
      if (!p) p = c;
      if (!'{}()[];,<>+-*/%&|^!~?:=.@'.includes(p[0])) throw this.err('unexpected character');
      const tok = { t: 'p', v: p };
      if (p === '{') {
        depth++;
        kinds.push(this.braceIsObject());
      }
      if (p === '}') {
        if (depth === 0) throw this.err('unbalanced }');
        depth--;
        tok.objEnd = kinds.pop();
      }
      this.i += p.length;
      // A TypeScript non-null assertion (`x!`, `a[i]!`) ends an operand, so a / after it divides.
      if (p === '!' && this.last && (this.last.t === 'n' || this.last.t === 's' || this.last.t === 'tpl' ||
        (this.last.t === 'id' && !KEYWORDS_BEFORE_EXPR.has(this.last.v)) || (this.last.t === 'p' && (this.last.v === ')' ||
        this.last.v === ']')) || this.last.postfix)) {
        tok.postfix = true;
      }
      this.push(tok);
    }
  }

  readEscape() {
    // At the backslash.
    const s = this.s;
    const c = s[this.i + 1];
    this.i += 2;
    switch (c) {
      case 'n': return '\n';
      case 't': return '\t';
      case 'r': return '\r';
      case 'b': return '\b';
      case 'f': return '\f';
      case 'v': return '\v';
      case '0': return '\0';
      case '\r': if (s[this.i] === '\n') this.i++; return '';
      case '\n': case '\u2028': case '\u2029': return '';
      case 'x': {
        const h = s.slice(this.i, this.i + 2);
        if (!/^[0-9a-fA-F]{2}$/.test(h)) throw this.err('bad escape');
        this.i += 2;
        return String.fromCharCode(parseInt(h, 16));
      }
      case 'u': {
        if (s[this.i] === '{') {
          const e = s.indexOf('}', this.i);
          const h = s.slice(this.i + 1, e);
          if (e < 0 || !/^[0-9a-fA-F]{1,6}$/.test(h)) throw this.err('bad escape');
          this.i = e + 1;
          return String.fromCodePoint(parseInt(h, 16));
        }
        const h = s.slice(this.i, this.i + 4);
        if (!/^[0-9a-fA-F]{4}$/.test(h)) throw this.err('bad escape');
        this.i += 4;
        return String.fromCharCode(parseInt(h, 16));
      }
      case undefined: throw this.err('unterminated string');
      default: return c;
    }
  }

  readString(q) {
    const s = this.s;
    this.i++;
    let v = '';
    for (;;) {
      if (this.i >= this.n) throw this.err('unterminated string');
      const c = s[this.i];
      if (c === q) {
        this.i++;
        return v;
      }
      if (c === '\n' || c === '\r') throw this.err('unterminated string');
      if (c === '\\') {
        v += this.readEscape();
        continue;
      }
      v += c;
      this.i++;
    }
  }

  // A template: one token with the cooked text (PLACEHOLDER where a substitution stands), then the tokens of each
  // substitution between the punctuators ${ and }$.
  readTemplate() {
    const s = this.s;
    const tok = this.push({ t: 'tpl', v: '', subs: 0 });
    this.i++;
    let v = '';
    const pending = [];
    for (;;) {
      if (this.i >= this.n) throw this.err('unterminated template');
      const c = s[this.i];
      if (c === '`') {
        this.i++;
        break;
      }
      if (c === '\\') {
        v += this.readEscape();
        continue;
      }
      if (c === '$' && s[this.i + 1] === '{') {
        this.i += 2;
        v += PLACEHOLDER;
        tok.subs++;
        const sub = new Lexer(this.s, { jsx: this.jsx, astro: this.astro, starts: this.starts, offset: this.offset });
        sub.i = this.i;
        sub.n = this.n;
        sub.script(true);
        this.i = sub.i;
        pending.push(sub.out);
        continue;
      }
      v += c;
      this.i++;
    }
    tok.v = v;
    for (const toks of pending) {
      this.out.push({ t: 'p', v: '${', line: tok.line }, ...toks, { t: 'p', v: '}$', line: tok.line });
    }
    this.last = tok;
  }

  readIdent() {
    const s = this.s;
    let v = '';
    if (s[this.i] === '#') {
      v = '#';
      this.i++;
    }
    for (;;) {
      const c = s[this.i];
      if (c === undefined) break;
      if (c === '\\') {
        if (s[this.i + 1] !== 'u') throw this.err('bad name');
        v += this.readEscape();
        continue;
      }
      if (/[A-Za-z0-9_$]/.test(c) || c.charCodeAt(0) > 127) {
        v += c;
        this.i++;
        continue;
      }
      break;
    }
    if (v === '' || v === '#') throw this.err('bad name');
    return v;
  }

  readRegex() {
    const s = this.s;
    const start = this.i;
    this.i++;
    let cls = false;
    for (;;) {
      const c = s[this.i];
      if (c === undefined || c === '\n' || c === '\r') throw this.err('unterminated regular expression');
      if (c === '\\') {
        this.i += 2;
        continue;
      }
      if (c === '[') cls = true;
      else if (c === ']') cls = false;
      else if (c === '/' && !cls) {
        this.i++;
        break;
      }
      this.i++;
    }
    while (/[A-Za-z]/.test(s[this.i] || '')) this.i++;
    return s.slice(start, this.i);
  }

  // ---- JSX and Astro markup

  tagName() {
    const m = /^[A-Za-z_$][\w$.:-]*/.exec(this.s.slice(this.i, this.i + 200));
    if (!m) return '';
    this.i += m[0].length;
    return m[0];
  }

  ws() {
    while (/\s/.test(this.s[this.i] || '')) this.i++;
  }

  // An expression in braces, kept between the punctuators { and }.
  braced() {
    const line = this.line();
    this.i++;
    this.push({ t: 'p', v: '{', line });
    const before = this.out.length;
    const sub = new Lexer(this.s, { jsx: true, astro: this.astro, starts: this.starts, offset: this.offset });
    sub.i = this.i;
    sub.n = this.n;
    sub.script(true);
    this.i = sub.i;
    this.out.push(...sub.out);
    this.push({ t: 'p', v: '}' });
    return this.out.slice(before, this.out.length - 1);
  }

  // The opening tag at <. Returns the tag token; tok.selfClosed tells whether children follow.
  openTag() {
    const s = this.s;
    const line = this.line();
    this.i++;
    const name = this.tagName();
    if (!name) throw new Miss();
    const tag = this.push({ t: 'tag', name, attrs: [], line, selfClosed: false });
    for (;;) {
      this.ws();
      if (s.startsWith('/*', this.i) || s.startsWith('//', this.i)) {
        this.skip();
        continue;
      }
      if (this.i >= this.n) throw new Miss();
      if (s.startsWith('/>', this.i)) {
        this.i += 2;
        tag.selfClosed = true;
        return tag;
      }
      if (s[this.i] === '>') {
        this.i++;
        return tag;
      }
      if (s[this.i] === '{') {
        const toks = this.braced();
        tag.attrs.push({ name: '{}', value: null, expr: true, toks });
        continue;
      }
      const m = /^[A-Za-z_:@][\w:.@-]*/.exec(s.slice(this.i, this.i + 200));
      if (!m) throw new Miss();
      this.i += m[0].length;
      const attr = { name: m[0], value: null, expr: false };
      tag.attrs.push(attr);
      this.ws();
      if (s[this.i] !== '=') continue;
      this.i++;
      this.ws();
      const c = s[this.i];
      if (c === '"' || c === "'") {
        const e = s.indexOf(c, this.i + 1);
        if (e < 0) throw new Miss();
        attr.value = s.slice(this.i + 1, e);
        this.i = e + 1;
      } else if (c === '{') {
        attr.expr = true;
        attr.toks = this.braced();
      } else if (c === '`' && this.astro) {
        attr.expr = true;
        const before = this.out.length;
        this.readTemplate();
        attr.toks = this.out.slice(before);
      } else if (c === '<' && !this.astro) {
        attr.expr = true;
        this.element();
      } else if (this.astro) {
        const u = /^[^\s"'=<>`]+/.exec(s.slice(this.i, this.i + 2000));
        if (!u) throw new Miss();
        attr.value = u[0];
        this.i += u[0].length;
      } else {
        throw new Miss();
      }
    }
  }

  attrValue(tag, name) {
    const a = tag.attrs.find((x) => x.name.toLowerCase() === name);
    return a ? a : null;
  }

  // The body of an Astro <script> or <style>: raw text up to its closing tag.
  rawBody(tag) {
    const s = this.s;
    const lname = tag.name.toLowerCase();
    const rx = new RegExp(`</${lname}\\s*>`, 'ig');
    rx.lastIndex = this.i;
    const m = rx.exec(s);
    if (!m) throw this.err(`unclosed <${lname}>`);
    const body = s.slice(this.i, m.index);
    const bodyStart = this.i;
    this.i = m.index + m[0].length;
    const type = (this.attrValue(tag, 'type') || {}).value || '';
    if (lname === 'style' || /json|importmap/i.test(type)) {
      this.push({ t: 'raw', v: lname === 'style' ? body.replace(/\/\*[\s\S]*?\*\//g, '') : body, line: tag.line });
      return;
    }
    const sub = new Lexer(body, { jsx: false, starts: this.starts, offset: this.offset + bodyStart });
    sub.script(false);
    this.out.push(...sub.out);
    this.last = { t: 'jsx' };
  }

  // A JSX element (or an Astro element inside an expression), with its children.
  element() {
    const s = this.s;
    if (s[this.i + 1] === '>') {
      this.i += 2;
      this.children();
      return;
    }
    const tag = this.openTag();
    const lname = tag.name.toLowerCase();
    if (tag.selfClosed) return;
    if (this.astro && VOID_TAGS.has(lname)) return;
    if (this.astro && (lname === 'script' || lname === 'style')) {
      this.rawBody(tag);
      return;
    }
    this.children();
  }

  children() {
    const s = this.s;
    for (;;) {
      if (this.i >= this.n) throw new Miss();
      const c = s[this.i];
      if (c === '{') {
        this.braced();
        continue;
      }
      if (c === '<') {
        if (s[this.i + 1] === '/') {
          this.i += 2;
          this.ws();
          this.tagName();
          this.ws();
          if (s[this.i] !== '>') throw new Miss();
          this.i++;
          return;
        }
        if (s.startsWith('<!--', this.i)) {
          const e = s.indexOf('-->', this.i + 4);
          if (e < 0) throw new Miss();
          this.i = e + 3;
          continue;
        }
        this.element();
        continue;
      }
      let j = this.i;
      while (j < this.n && s[j] !== '{' && s[j] !== '<') j++;
      const text = s.slice(this.i, j);
      if (text.trim()) this.push({ t: 'jt', v: text });
      this.i = j;
    }
  }

  // The template part of an Astro file: tags are read flat, without nesting, because HTML allows tags that never close.
  markup() {
    const s = this.s;
    while (this.i < this.n) {
      const c = s[this.i];
      if (c === '{' && this.braces) {
        this.braced();
        continue;
      }
      if (c === '<') {
        if (s.startsWith('<!--', this.i)) {
          const e = s.indexOf('-->', this.i + 4);
          this.i = e < 0 ? this.n : e + 3;
          continue;
        }
        if (s[this.i + 1] === '!' || s[this.i + 1] === '/') {
          const e = s.indexOf('>', this.i);
          if (e < 0) throw this.err('unclosed tag');
          this.i = e + 1;
          continue;
        }
        if (/[A-Za-z]/.test(s[this.i + 1] || '')) {
          let tag;
          try {
            tag = this.openTag();
          } catch (e) {
            if (e instanceof Miss) throw this.err('a tag the guard cannot read');
            throw e;
          }
          const lname = tag.name.toLowerCase();
          if (!tag.selfClosed && (lname === 'script' || lname === 'style')) this.rawBody(tag);
          continue;
        }
      }
      let j = this.i + 1;
      while (j < this.n && (s[j] !== '{' || !this.braces) && s[j] !== '<') j++;
      const text = s.slice(this.i, j);
      if (text.trim()) this.push({ t: 'jt', v: text });
      this.i = j;
    }
  }
}

// Tokens of one file. Throws GuardError when the file cannot be read.
export function lex(text, file) {
  const ext = extOf(file);
  if (ext === '.astro') {
    const starts = lineStarts(text);
    const fm = /^\s*---[^\S\n]*\r?\n/.exec(text);
    let pos = 0;
    const out = [];
    if (fm) {
      const close = /\r?\n---[^\S\n]*(?:\r?\n|$)/g;
      close.lastIndex = fm[0].length - 1;
      const m = close.exec(text);
      if (!m) throw new GuardError('the front matter has no closing ---');
      const front = new Lexer(text.slice(0, m.index), { jsx: false, starts });
      front.i = fm[0].length;
      front.script(false);
      out.push(...front.out);
      pos = m.index + m[0].length;
    }
    const body = new Lexer(text, { jsx: true, astro: true, starts });
    body.i = pos;
    body.markup();
    out.push(...body.out);
    return out;
  }
  if (MARKUP_EXT.has(ext)) {
    const body = new Lexer(text, { jsx: ext === '.mdx', astro: true, braces: ext === '.mdx' });
    body.markup();
    return body.out;
  }
  const lx = new Lexer(text, { jsx: ext === '.tsx' || ext === '.jsx' });
  lx.script(false);
  return lx.out;
}

// ------------------------------------------------------------------------------------------------ the rules on tokens

function isLiteral(tok) {
  return tok && (tok.t === 's' || (tok.t === 'tpl' && tok.subs === 0));
}

function isRelative(spec) {
  return !/^[A-Za-z][A-Za-z0-9+.-]*:/.test(spec) && !spec.startsWith('//') && !spec.startsWith('\\');
}

// The first argument after the ( at index j: {kind: 'lit', value}, {kind: 'url', value} for new URL(lit, import.meta.url),
// or {kind: 'computed'}.
function firstArg(T, j) {
  const a = T[j + 1];
  const end = (k) => T[k] && T[k].t === 'p' && (T[k].v === ',' || T[k].v === ')');
  if (isLiteral(a) && end(j + 2)) return { kind: 'lit', value: a.v };
  if (a && a.t === 'id' && a.v === 'new' && T[j + 2] && T[j + 2].v === 'URL' && T[j + 3] && T[j + 3].v === '(' &&
    isLiteral(T[j + 4]) && T[j + 5] && T[j + 5].v === ',' && T[j + 6] && T[j + 6].v === 'import' && T[j + 7] &&
    T[j + 7].v === '.' && T[j + 8] && T[j + 8].v === 'meta' && T[j + 9] && T[j + 9].v === '.' && T[j + 10] &&
    T[j + 10].v === 'url' && T[j + 11] && T[j + 11].v === ')' && end(j + 12)) {
    return { kind: 'url', value: T[j + 4].v };
  }
  return { kind: 'computed' };
}

function isDot(tok) {
  return tok && tok.t === 'p' && (tok.v === '.' || tok.v === '?.');
}

function isPunct(tok, v) {
  return tok && tok.t === 'p' && tok.v === v;
}

// X['name'] and X?.['name'] read as X.name, so that a quoted name counts like a plain one.
function normalizeMembers(T) {
  const out = [];
  for (let i = 0; i < T.length; i++) {
    const t = T[i];
    const prev = out[out.length - 1];
    const prevIsObject = prev && ((prev.t === 'id' && !KEYWORDS_BEFORE_EXPR.has(prev.v)) || isPunct(prev, ')') ||
      isPunct(prev, ']') || isPunct(prev, '?.'));
    if (isPunct(t, '[') && prevIsObject && isLiteral(T[i + 1]) && isPunct(T[i + 2], ']') && /^[A-Za-z_$][\w$]*$/.test(T[i + 1].v)) {
      if (!isPunct(prev, '?.')) out.push({ t: 'p', v: '.', line: t.line });
      out.push({ t: 'id', v: T[i + 1].v, line: t.line, quoted: true });
      i += 2;
      continue;
    }
    out.push(t);
  }
  return out;
}

// True when the file binds this name itself (a function, a variable, a parameter in a destructuring or a method), so a
// bare call of it is not the global one.
function bindsName(T, name) {
  for (let i = 0; i < T.length; i++) {
    const t = T[i];
    if (t.t !== 'id' || t.v !== name) continue;
    const prev = T[i - 1];
    const next = T[i + 1];
    if (prev && prev.t === 'id' && ['function', 'const', 'let', 'var', 'class'].includes(prev.v)) return true;
    if (isPunct(prev, '[') || isPunct(prev, ',') || isPunct(prev, '{')) {
      if (isPunct(next, ',') || isPunct(next, ']') || isPunct(next, '}') || isPunct(next, ':') || isPunct(next, '=')) return true;
    }
    if (prev && prev.t === 'id' && ['async', 'get', 'set', 'static'].includes(prev.v) && isPunct(next, '(')) return true;
    // A method at the start of a class or object member: `open(x) {` or `open(x): T {`.
    if ((!prev || isPunct(prev, '{') || isPunct(prev, '}') || isPunct(prev, ';') || isPunct(prev, ',')) && isPunct(next, '(')) {
      let depth = 0;
      let k = i + 1;
      for (; k < T.length; k++) {
        if (isPunct(T[k], '(')) depth++;
        else if (isPunct(T[k], ')') && --depth === 0) break;
      }
      if (isPunct(T[k + 1], '{') || isPunct(T[k + 1], ':')) return true;
    }
  }
  return false;
}

function moduleApis(spec) {
  const apis = [];
  const clean = spec.split('?')[0];
  if (/^(?:https?:|\/\/|data:|blob:)/i.test(clean)) apis.push('import-remote');
  const bare = clean.replace(/^node:/, '');
  if (clean.startsWith('node:') || NODE_BUILTINS.has(bare) || NODE_BUILTINS.has(bare.split('/')[0])) apis.push('node-builtin');
  if (HTTP_CLIENTS.some((m) => clean === m || clean.startsWith(m + '/'))) apis.push('http-client');
  return apis;
}

function stmtIsTypeOnly(T, i) {
  // Walks back from `from` to the import or export keyword of the statement.
  for (let k = i - 1; k >= 0 && k > i - 400; k--) {
    const t = T[k];
    if (isPunct(t, ';')) return false;
    if (t.t === 'id' && (t.v === 'import' || t.v === 'export') && !isDot(T[k - 1])) {
      return T[k + 1] && T[k + 1].t === 'id' && T[k + 1].v === 'type' && !(T[k + 2] && T[k + 2].t === 'id' && T[k + 2].v === 'from');
    }
  }
  return false;
}

// A tag's URL attribute is relative only when it is one plain literal with a relative value: `src="/x.js"` or
// `src={'/x.js'}`. An expression (`src={'/' + '/host/x.js'}`, `src={url}`) is never known to be relative.
function tagUrlIsRelative(attr) {
  if (!attr) return true;
  if (attr.value !== null && !attr.expr) return isRelative(attr.value.trim());
  if (attr.expr && attr.toks) {
    const inner = attr.toks.filter((t) => t.t !== 'p' || (t.v !== '{' && t.v !== '}'));
    if (inner.length === 1 && isLiteral(inner[0])) {
      const v = inner[0].v.trim();
      return (v.startsWith('/') && !v.startsWith('//')) || v.startsWith('./') || v.startsWith('../');
    }
  }
  return false;
}

// True for an attribute whose expression value can name a URL that the browser loads (src-set).
function isUrlAttr(tag, name) {
  if (['src', 'srcset', 'poster', 'data', 'xlink:href', 'ping', 'background', 'codebase', 'imagesrcset'].includes(name)) return true;
  return name === 'href' && ['link', 'script', 'base', 'image', 'use', 'feimage'].includes(tag);
}

// True when the name at index i is defined here (function open() {}, a method `open(x) {`), not called.
function isDefinition(T, i) {
  const prev = T[i - 1];
  if (prev && prev.t === 'id' && ['function', 'async', 'get', 'set', 'static'].includes(prev.v)) return true;
  if (prev && !(isPunct(prev, '{') || isPunct(prev, '}') || isPunct(prev, ';') || isPunct(prev, ','))) return false;
  let depth = 0;
  let k = i + 1;
  for (; k < T.length; k++) {
    if (isPunct(T[k], '(')) depth++;
    else if (isPunct(T[k], ')') && --depth === 0) break;
  }
  return isPunct(T[k + 1], '{') || isPunct(T[k + 1], ':');
}

// True when the name at index i is a property key, a type member or a parameter with a type (`{ top: 1 }`,
// `interface R { top: number; }`, `(window: Image)`), or a declaration (`const window = ...`): not a read of the global.
function isKeyOrBinding(T, i) {
  const prev = T[i - 1];
  const next = T[i + 1];
  if (isPunct(next, ':') && (!prev || isPunct(prev, '{') || isPunct(prev, ',') || isPunct(prev, ';') || isPunct(prev, '('))) {
    return true;
  }
  if (isPunct(next, '?') && isPunct(T[i + 2], ':')) return true;
  return !!(prev && prev.t === 'id' && ['const', 'let', 'var', 'function', 'class', 'interface', 'type', 'declare',
    'namespace', 'module'].includes(prev.v));
}

// The object of the member at index i: the name before the dot, or the first name inside a parenthesised cast
// (`(globalThis as any).process` gives globalThis).
function memberBase(T, i) {
  const o = T[i - 2];
  if (!o || !isPunct(o, ')')) return o || null;
  let depth = 0;
  for (let k = i - 2; k >= 0; k--) {
    if (isPunct(T[k], ')')) depth++;
    else if (isPunct(T[k], '(') && --depth === 0) return T[k + 1] || null;
  }
  return null;
}

// The index of the token after the ) that closes the ( before index i (for `(window as any).x`), or -1.
function afterCloseParen(T, i) {
  let depth = 1;
  for (let k = i; k < T.length; k++) {
    if (isPunct(T[k], '(')) depth++;
    else if (isPunct(T[k], ')') && --depth === 0) return k + 1;
  }
  return -1;
}

// Counts per API for one file's tokens, with the line of each use.
export function findSites(tokens, file, resolveImport) {
  const T = normalizeMembers(tokens);
  const sites = new Map();
  const add = (api, line) => {
    if (!sites.has(api)) sites.set(api, []);
    sites.get(api).push(line);
  };
  const bound = new Map([...WINDOW_REFS].map((n) => [n, bindsName(T, n)]));
  const computedCalls = [];
  const importSpec = (spec, line) => {
    for (const api of moduleApis(spec)) add(api, line);
    if (resolveImport && resolveImport(spec)) add('import-outside', line);
  };
  for (let i = 0; i < T.length; i++) {
    const t = T[i];
    const prev = T[i - 1];
    const next = T[i + 1];
    if (isPunct(t, '[') && !(isLiteral(next) && isPunct(T[i + 2], ']'))) {
      // A computed member call (`x[name](...)`): it counts in a file that reaches another window (window-ref).
      let depth = 0;
      let k = i;
      for (; k < T.length; k++) {
        if (isPunct(T[k], '[')) depth++;
        else if (isPunct(T[k], ']') && --depth === 0) break;
      }
      if (isPunct(T[k + 1], '(') || (isPunct(T[k + 1], '?.') && isPunct(T[k + 2], '('))) computedCalls.push(t.line);
      // `Navigator.prototype[name]`: a computed name on a prototype reaches any method of it.
      if (prev && prev.t === 'id' && prev.v === 'prototype' && isDot(T[i - 2])) add('computed-global', t.line);
    }
    if (isPunct(t, '[') && isPunct(prev, ')') && !(isLiteral(next) && isPunct(T[i + 2], ']'))) {
      // `(window as any)[name]`: a computed name on a global object inside parentheses.
      let depth = 0;
      let k = i - 1;
      for (; k >= 0; k--) {
        if (isPunct(T[k], ')')) depth++;
        else if (isPunct(T[k], '(') && --depth === 0) break;
      }
      const inner = T[k + 1];
      if (k >= 0 && inner && inner.t === 'id' && GLOBAL_OBJECTS.has(inner.v) && !isDot(T[k + 2]) && !isPunct(T[k + 2], '[')) {
        add('computed-global', t.line);
      }
      continue;
    }
    if (t.t === 're' || t.t === 'jt') {
      // A second look: code that the lexer read as a regular expression or as markup text still counts when it calls a
      // network API. Plain prose does not write "fetch(".
      SUSPECT_RE.lastIndex = 0;
      let m;
      while ((m = SUSPECT_RE.exec(t.v))) add(NET_NAMES.get(m[1] || m[2]) || 'fetch', t.line);
      continue;
    }
    if (t.t === 'tag') {
      const lname = t.name.toLowerCase();
      const attr = (n) => t.attrs.find((a) => a.name.toLowerCase() === n) || null;
      if (lname === 'form' || attr('formaction')) add('form', t.line);
      if (lname === 'script' && attr('src') && !tagUrlIsRelative(attr('src'))) add('script-src', t.line);
      if (FRAME_TAGS.has(lname)) add('frame', t.line);
      let linkFetch = false;
      if (lname === 'link') {
        const rel = attr('rel');
        const rels = rel && rel.value !== null ? rel.value.toLowerCase().split(/\s+/) : null;
        if ((rels === null && rel) || (rels && rels.some((r) => FETCH_RELS.has(r)))) {
          linkFetch = true;
          if (!tagUrlIsRelative(attr('href')) || (rel && rel.expr)) add('link-fetch', t.line);
        }
      }
      // A URL attribute set from an expression (`<img src={u}>`, `<link rel="canonical" href={u}>`), and spread props on
      // a tag that loads (`<link {...{rel: 'prefetch', href}} />`): code decides the address.
      for (const a of t.attrs) {
        const an = a.name.toLowerCase();
        if (an === '{}' && FETCH_TAGS.has(lname)) add('src-set', t.line);
        else if (a.expr && isUrlAttr(lname, an) && !(lname === 'script' && an === 'src') && !(linkFetch && an === 'href')) {
          add('src-set', t.line);
        }
      }
      if (lname === 'meta') {
        const he = attr('http-equiv') || attr('httpequiv');
        if (he && (he.expr || /^\s*refresh\s*$/i.test(he.value || ''))) add('meta-refresh', t.line);
      }
      const type = attr('type');
      const jsonScript = lname === 'script' && type && type.value !== null && /^application\/(ld\+)?json$/i.test(type.value);
      if ((attr('set:html') || attr('srcdoc')) && !jsonScript) add('html-inject', t.line);
      if (attr('ping')) add('src-set', t.line);
      for (const a of t.attrs) {
        const an = a.name.toLowerCase();
        if (a.value === null || a.expr) continue;
        // An HTML event handler is code in a string; a javascript: address too.
        if (/^on[a-z]+$/.test(an) || (URL_ATTRS.has(an) && /^\s*javascript:/i.test(a.value))) add('inline-script', t.line);
      }
      continue;
    }
    if (t.t !== 'id') continue;
    const v = t.v;
    const member = isDot(prev);
    const obj = member ? T[i - 2] : null;
    if (NET_NAMES.has(v)) {
      // A method name inside an object or class, such as `postMessage(data) {`, still counts: the guard cannot tell.
      add(NET_NAMES.get(v), t.line);
      continue;
    }
    if (v === 'share' && member) {
      add('share', t.line);
      continue;
    }
    if (v === 'open') {
      // A bare open(...) counts whatever the file binds (a React state named open is common): the guard cannot tell a
      // local function from the global one. Only a definition (`function open() {}`, a method `open() {`) does not.
      const base = member ? memberBase(T, i) : null;
      if (member && base && base.t === 'id' && WINDOW_NAMES.has(base.v)) add('window.open', t.line);
      else if (!member && isPunct(next, '(') && !isDefinition(T, i)) add('window.open', t.line);
      continue;
    }
    if (member && obj && obj.t === 'id' && obj.v === 'navigation' && ['navigate', 'reload', 'traverseTo'].includes(v) &&
      isPunct(next, '(')) {
      add('navigate', t.line);
      continue;
    }
    if (member && (v === 'click' || v === 'dispatchEvent') && isPunct(next, '(')) {
      // A click from code on a link (`a.click()`, a dispatched click event) navigates like a person's click.
      add('synthetic-click', t.line);
      continue;
    }
    if (WINDOW_REFS.has(v) && (member || !isKeyOrBinding(T, i))) {
      // Another window (opener, parent, top, frames): postMessage to it is not governed by the CSP.
      const base = member ? memberBase(T, i) : null;
      if (member ? base && base.t === 'id' && GLOBAL_HOLDERS.has(base.v) : !bound.get(v)) add('window-ref', t.line);
      if (member) continue;
    }
    if (v === 'caches' && !member && !isKeyOrBinding(T, i)) {
      add('cache', t.line);
      continue;
    }
    if (v === 'constructor' && member && (isPunct(next, '(') || (isDot(next) && T[i + 2] && T[i + 2].v === 'constructor'))) {
      // [].constructor.constructor is Function: an eval without the name.
      add('eval', t.line);
      continue;
    }
    if (v === 'location') {
      const after = T[i + 2];
      if (next && next.t === 'p' && ASSIGN_OPS.has(next.v)) add('location', t.line);
      else if (isDot(next) && after && after.t === 'id' && T[i + 3] && T[i + 3].t === 'p' && ASSIGN_OPS.has(T[i + 3].v)) add('location', t.line);
      else if (isDot(next) && after && (after.v === 'assign' || after.v === 'replace') && isPunct(T[i + 3], '(')) add('location', t.line);
      else if (isPunct(next, '[')) add('location', t.line);
      continue;
    }
    const holder = member ? memberBase(T, i) : null;
    if (v === 'process' && (!member || (holder && holder.t === 'id' && GLOBAL_HOLDERS.has(holder.v)))) {
      add('process', t.line);
      continue;
    }
    if (v === 'import' && !member) {
      if (isPunct(next, '(')) {
        const a = firstArg(T, i + 1);
        if (a.kind === 'lit') importSpec(a.value, t.line);
        else add('import-computed', t.line);
      } else if (isDot(next) && T[i + 2] && T[i + 2].v === 'meta' && isDot(T[i + 3]) && T[i + 4] && T[i + 4].v === 'env') {
        add('import.meta.env', t.line);
      } else if (isDot(next) && T[i + 2] && T[i + 2].v === 'meta' && isDot(T[i + 3]) && T[i + 4] &&
        /^glob/.test(T[i + 4].v)) {
        // import.meta.glob reads files by a pattern, so a resolver of one address cannot check it.
        add('import-glob', t.line);
      } else if (isLiteral(next)) {
        importSpec(next.v, t.line);
      }
      continue;
    }
    if (v === 'from' && !member && isLiteral(next) && !stmtIsTypeOnly(T, i)) {
      importSpec(next.v, t.line);
      continue;
    }
    if (v === 'require' && !member && isPunct(next, '(')) {
      add('require', t.line);
      const a = firstArg(T, i + 1);
      if (a.kind === 'lit') importSpec(a.value, t.line);
      else add('import-computed', t.line);
      continue;
    }
    if (v === 'Function' && !member && (isPunct(next, '(') || (prev && prev.t === 'id' && prev.v === 'new'))) {
      add('eval', t.line);
      continue;
    }
    if ((v === 'setTimeout' || v === 'setInterval') && isPunct(next, '(') && isLiteral(T[i + 2])) {
      add('eval', t.line);
      continue;
    }
    if ((v === 'Worker' || v === 'SharedWorker') && prev && prev.t === 'id' && prev.v === 'new' && isPunct(next, '(')) {
      const a = firstArg(T, i + 1);
      if (!((a.kind === 'lit' || a.kind === 'url') && isRelative(a.value))) add('worker-url', t.line);
      continue;
    }
    if (v === 'register' && member && obj && obj.v === 'serviceWorker' && isPunct(next, '(')) {
      const a = firstArg(T, i + 1);
      if (!((a.kind === 'lit' || a.kind === 'url') && isRelative(a.value))) add('worker-url', t.line);
      continue;
    }
    if (v === 'Audio' && prev && prev.t === 'id' && prev.v === 'new') {
      add('media', t.line);
      continue;
    }
    if (member && URL_PROPS.has(v) && next && next.t === 'p' && ASSIGN_OPS.has(next.v)) {
      if (!(obj && obj.t === 'id' && obj.v === 'location')) add('src-set', t.line);
      continue;
    }
    if (v === 'assign' && member && obj && obj.t === 'id' && obj.v === 'Object' && isPunct(next, '(')) {
      // Object.assign(el, {src: u}) sets a URL property like el.src = u.
      let depth = 0;
      for (let k = i + 1; k < T.length; k++) {
        if (isPunct(T[k], '(') || isPunct(T[k], '{') || isPunct(T[k], '[')) depth++;
        else if (isPunct(T[k], ')') || isPunct(T[k], '}') || isPunct(T[k], ']')) {
          if (--depth === 0) break;
        } else if (T[k].t === 'id' && URL_PROPS.has(T[k].v) && depth >= 2 && !isDot(T[k - 1]) &&
          (isPunct(T[k + 1], ':') || isPunct(T[k + 1], ',') || isPunct(T[k + 1], '}'))) {
          add('src-set', t.line);
          break;
        }
      }
      continue;
    }
    if (member && (v === 'setAttribute' || v === 'setAttributeNS') && isPunct(next, '(')) {
      let j = i + 2;
      if (v === 'setAttributeNS') {
        while (j < T.length && !isPunct(T[j], ',') && !isPunct(T[j], ')')) j++;
        j++;
      }
      const a = T[j];
      if (!isLiteral(a) || URL_ATTRS.has(a.v.toLowerCase())) add('src-set', t.line);
      continue;
    }
    if (member && (v === 'innerHTML' || v === 'outerHTML') && next && next.t === 'p' && ASSIGN_OPS.has(next.v)) {
      add('html-inject', t.line);
      continue;
    }
    if (member && (v === 'write' || v === 'writeln') && obj && obj.v === 'document') {
      add('html-inject', t.line);
      continue;
    }
    if (member && (v === 'submit' || v === 'requestSubmit') && isPunct(next, '(')) {
      add('form-submit', t.line);
      continue;
    }
    if (v === 'connect' && member && obj && obj.v === 'navigator') {
      add('navigator.connect', t.line);
      continue;
    }
    if (GLOBAL_OBJECTS.has(v) && !member && isPunct(next, '[')) {
      add('computed-global', t.line);
      continue;
    }
    // A global object used as a value (`const w = window`, `f((globalThis))`, `return self`) can reach any API by a
    // computed name, so it counts. A member read (`window.x`, `window['x']`) and `typeof window` do not, nor a cast
    // whose result is read by a plain member (`(window as any).x`).
    if (ALIAS_OBJECTS.has(v) && !member && !isDot(next) && !isPunct(next, '[') && !isPunct(next, '(') &&
      !(prev && prev.t === 'id' && prev.v === 'typeof') && !isKeyOrBinding(T, i)) {
      let plain = false;
      if (next && next.t === 'id' && (next.v === 'as' || next.v === 'satisfies') && isPunct(prev, '(')) {
        const k = afterCloseParen(T, i + 1);
        plain = k > 0 && isDot(T[k]);
      }
      if (!plain) add('computed-global', t.line);
      continue;
    }
    if (v === 'Reflect' && !member) {
      add('computed-global', t.line);
      continue;
    }
  }
  if (sites.has('window-ref')) for (const line of computedCalls) add('computed-call', line);
  return sites;
}

// Hosts that one file names in strings, templates, markup text and attribute values, with lines. A template whose host is
// a substitution, such as `https://${host}/`, counts as the host "(computed)".
export function findHostsInTokens(tokens) {
  const hosts = new Map();
  const add = (h, line) => {
    if (!hosts.has(h)) hosts.set(h, []);
    hosts.get(h).push(line);
  };
  const scan = (text, line) => {
    for (const h of hostsInText(text)) add(h, line);
  };
  for (const t of tokens) {
    if (t.t === 's' || t.t === 'tpl') {
      scan(t.v, t.line);
      if (t.v.startsWith('//')) {
        const m = /^\/\/([^\s/'"`<>?#\\]+)/.exec(t.v);
        if (m) add(normalizeHost(m[1]), t.line);
      }
    } else if (t.t === 'jt') {
      scan(t.v, t.line);
    } else if (t.t === 'raw') {
      // A <style> body is CSS: url(//host) and "//host" in @import or image-set() load from that host too.
      for (const [h, lines] of hostsInRawText(t.v, '.css')) for (const l of lines) add(h, t.line + l - 1);
    } else if (t.t === 'tag') {
      for (const a of t.attrs) {
        if (a.value !== null && !a.expr) {
          scan(a.value, t.line);
          if (a.value.trim().startsWith('//')) {
            const m = /^\/\/([^\s/'"`<>?#\\]+)/.exec(a.value.trim());
            if (m) add(normalizeHost(m[1]), t.line);
          }
        }
      }
    }
  }
  return hosts;
}

// The host of a URL's authority, lower case, without user, port or a final dot. "(computed)" when code builds it
// (a template substitution) or when it is empty.
function normalizeHost(raw) {
  let h = raw;
  if (h.includes(PLACEHOLDER) || h.includes('${')) return '(computed)';
  h = h.slice(h.lastIndexOf('@') + 1);
  if (h.startsWith('[')) h = h.slice(0, h.indexOf(']') + 1);
  else h = h.replace(/:.*$/, '');
  h = h.replace(/\.+$/, '').toLowerCase();
  return h === '' ? '(computed)' : h;
}

export function hostsInText(text) {
  const out = [];
  HOST_RE.lastIndex = 0;
  let m;
  while ((m = HOST_RE.exec(text))) out.push(normalizeHost(m[1]));
  return out;
}

function hostsInRawText(text, ext) {
  let body = text;
  if (ext === '.css') body = body.replace(/\/\*[\s\S]*?\*\//g, '');
  if (ext === '.html' || ext === '.htm' || ext === '.svg' || ext === '.xml') body = body.replace(/<!--[\s\S]*?-->/g, '');
  const starts = lineStarts(body);
  const hosts = new Map();
  HOST_RE.lastIndex = 0;
  let m;
  while ((m = HOST_RE.exec(body))) {
    const h = normalizeHost(m[1]);
    if (!hosts.has(h)) hosts.set(h, []);
    hosts.get(h).push(lineAt(starts, m.index));
  }
  if (ext === '.css') {
    // Protocol-relative addresses: url(//host), and quoted "//host" in @import and image-set().
    const rel = /(?:url\(\s*['"]?|['"])\s*\/\/([^\s/'")]+)/gi;
    while ((m = rel.exec(body))) {
      const h = normalizeHost(m[1]);
      if (!hosts.has(h)) hosts.set(h, []);
      hosts.get(h).push(lineAt(starts, m.index));
    }
  }
  return hosts;
}

// ------------------------------------------------------------------------------------------------ the event table

// Reads `const NAME = [...] as const`, `const VALUES = {...}` and `const EVENTS = {...}` from the event table file.
// Returns {schema, problems}. schema is null when the table cannot be read.
export function readEventTable(tokens, external) {
  const T = tokens.filter((t) => t.t !== 'tpl' || t.subs === 0);
  const lists = new Map();
  const objects = new Map();
  const problems = [];
  const seen = new Map();
  for (let i = 0; i < T.length; i++) {
    const t = T[i];
    if (!(t.t === 'id' && (t.v === 'const' || t.v === 'let' || t.v === 'var'))) continue;
    const name = T[i + 1];
    if (!name || name.t !== 'id') continue;
    seen.set(name.v, (seen.get(name.v) || 0) + 1);
    let j = i + 2;
    if (isPunct(T[j], ':')) {
      // A type annotation: skip to the =.
      while (j < T.length && !isPunct(T[j], '=') && !isPunct(T[j], ';')) j++;
    }
    if (!isPunct(T[j], '=')) continue;
    j++;
    if (isPunct(T[j], '[')) {
      const values = [];
      let k = j + 1;
      let ok = true;
      for (; k < T.length && !isPunct(T[k], ']'); k++) {
        if (isLiteral(T[k])) values.push(T[k].v);
        else if (!isPunct(T[k], ',')) ok = false;
      }
      if (ok) lists.set(name.v, values);
    } else if (isPunct(T[j], '{')) {
      const entries = [];
      let k = j + 1;
      let depth = 0;
      let key = null;
      let val = [];
      const flush = () => {
        if (key !== null) entries.push({ key, val });
        key = null;
        val = [];
      };
      for (; k < T.length; k++) {
        const u = T[k];
        if (depth === 0 && isPunct(u, '}')) {
          flush();
          break;
        }
        if (isPunct(u, '{') || isPunct(u, '[') || isPunct(u, '(')) depth++;
        if (isPunct(u, '}') || isPunct(u, ']') || isPunct(u, ')')) depth--;
        if (depth === 0 && key === null && (u.t === 'id' || isLiteral(u)) && isPunct(T[k + 1], ':')) {
          key = u.v;
          k++;
          continue;
        }
        if (depth === 0 && isPunct(u, ',')) {
          flush();
          continue;
        }
        if (key !== null) val.push(u);
        else if (!isPunct(u, ',')) entries.push({ key: null, val: [u] });
      }
      objects.set(name.v, entries);
    }
  }
  for (const n of ['VALUES', 'EVENTS']) {
    if ((seen.get(n) || 0) > 1) return { schema: null, problems: [`the file declares ${n} more than once`] };
  }
  const valuesObj = objects.get('VALUES');
  const eventsObj = objects.get('EVENTS');
  if (!valuesObj || !eventsObj) return { schema: null, problems: ['the file has no VALUES and EVENTS objects'] };
  const values = {};
  for (const { key, val } of valuesObj) {
    if (key === null) {
      problems.push('VALUES holds an entry that is not "property: list"');
      continue;
    }
    const lit = val.length >= 2 && isPunct(val[0], '[') && isPunct(val[val.length - 1], ']');
    if (lit && val.slice(1, -1).every((u) => isLiteral(u) || isPunct(u, ','))) {
      values[key] = { list: val.slice(1, -1).filter(isLiteral).map((u) => u.v) };
    } else if (val.length === 1 && val[0].t === 'id' && lists.has(val[0].v)) {
      values[key] = { list: lists.get(val[0].v) };
    } else {
      const name = val.map((u) => u.v).join('');
      if (external.has(name)) values[key] = { external: name };
      else {
        problems.push(`property ${key} is not a fixed list (a literal list, a const list in this file or an approved source)`);
        values[key] = { unknown: name.slice(0, 60) };
      }
    }
  }
  const events = {};
  for (const { key, val } of eventsObj) {
    if (key === null) {
      problems.push('EVENTS holds an entry that is not "event: [properties]"');
      continue;
    }
    const lit = val.length >= 2 && isPunct(val[0], '[') && isPunct(val[val.length - 1], ']') &&
      val.slice(1, -1).every((u) => isLiteral(u) || isPunct(u, ','));
    if (!lit) {
      problems.push(`event ${key} does not list its properties as literal names`);
      continue;
    }
    const props = val.slice(1, -1).filter(isLiteral).map((u) => u.v);
    for (const p of props) if (!(p in values)) problems.push(`event ${key} names property ${p}, which VALUES does not hold`);
    events[key] = props;
  }
  return { schema: { events, values }, problems };
}

export function describeEventChange(before, after) {
  const lines = [];
  const b = before || { events: {}, values: {} };
  const a = after || { events: {}, values: {} };
  for (const e of Object.keys(a.events)) {
    if (!(e in b.events)) lines.push(`new event ${e} with properties ${a.events[e].join(', ') || '(none)'}`);
    else if (JSON.stringify(a.events[e]) !== JSON.stringify(b.events[e])) {
      lines.push(`event ${e}: properties ${b.events[e].join(', ')} -> ${a.events[e].join(', ')}`);
    }
  }
  for (const e of Object.keys(b.events)) if (!(e in a.events)) lines.push(`removed event ${e}`);
  const show = (v) => (v.list ? `[${v.list.join(', ')}]` : v.external ? v.external : `(${v.unknown})`);
  for (const p of Object.keys(a.values)) {
    if (!(p in b.values)) lines.push(`new property ${p}: ${show(a.values[p])}`);
    else if (JSON.stringify(a.values[p]) !== JSON.stringify(b.values[p])) {
      const bv = b.values[p];
      const av = a.values[p];
      if (bv.list && av.list) {
        const added = av.list.filter((x) => !bv.list.includes(x));
        const removed = bv.list.filter((x) => !av.list.includes(x));
        lines.push(`property ${p}: ${added.length ? 'added ' + added.join(', ') : ''}${added.length && removed.length ? '; ' : ''}` +
          `${removed.length ? 'removed ' + removed.join(', ') : ''}${!added.length && !removed.length ? 'order changed' : ''}`);
      } else {
        lines.push(`property ${p}: ${show(bv)} -> ${show(av)}`);
      }
    }
  }
  for (const p of Object.keys(b.values)) if (!(p in a.values)) lines.push(`removed property ${p}`);
  return lines;
}

// ------------------------------------------------------------------------------------------------ the allowlist

const SITE_APIS = new Set([...new Set(NET_NAMES.values()), 'share', 'window.open', 'location', 'process', 'import-remote',
  'import-computed', 'import-outside', 'import.meta.env', 'node-builtin', 'http-client', 'require', 'worker-url', 'media',
  'src-set', 'html-inject', 'form', 'form-submit', 'script-src', 'frame', 'link-fetch', 'navigator.connect',
  'computed-global', 'inline-script', 'navigate', 'synthetic-click', 'meta-refresh', 'window-ref', 'computed-call',
  'import-glob', 'cache', 'worklet']);
const HOST_KINDS = new Set(['site', 'connect', 'link', 'text-only']);

function needString(v, where, empty = false) {
  if (typeof v !== 'string' || (!empty && !v.trim())) fail(`${where} must be a ${empty ? '' : 'non-empty '}string`);
  return v;
}

function needPatterns(v, where) {
  if (!Array.isArray(v)) fail(`${where} must be a list of path patterns`);
  for (const p of v) {
    if (typeof p !== 'string' || !p || p.startsWith('/') || p.includes('\\') || p.split('/').some((s) => s === '' || s === '.' || s === '..')) {
      fail(`${where} holds a bad path pattern`);
    }
  }
  return v;
}

function needKeys(obj, allowed, where) {
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) fail(`${where} must be an object`);
  const bad = Object.keys(obj).filter((k) => !allowed.includes(k));
  if (bad.length) fail(`${where} has unknown keys: ${bad.join(', ')}`);
}

function approved(entry, where) {
  const a = needString(entry.approved, `${where}.approved`, true);
  if (a && !/^[A-Za-z0-9-]+ \d{4}-\d{2}-\d{2}$/.test(a)) fail(`${where}.approved must be "" or "<login> YYYY-MM-DD"`);
  return a;
}

// Reads and checks the allowlist. Any fault stops the guard (exit 2): a broken allowlist must never pass a change.
export function loadAllowlist(file) {
  let data;
  try {
    data = JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch (e) {
    fail(`the allowlist ${file} cannot be read (${e.code || e.name})`);
  }
  needKeys(data, ['schema', 'notes', 'require_approval', 'scope', 'sites', 'hosts', 'connect_origins', 'events', 'dist',
    'bundle_hosts'], 'allowlist');
  if (data.schema !== 1) fail('allowlist.schema must be 1');
  if (typeof data.require_approval !== 'boolean') fail('allowlist.require_approval must be true or false');
  needKeys(data.scope, ['include', 'exclude'], 'allowlist.scope');
  needPatterns(data.scope.include, 'allowlist.scope.include');
  needPatterns(data.scope.exclude, 'allowlist.scope.exclude');
  const pending = [];
  const sites = [];
  const seen = new Set();
  (Array.isArray(data.sites) ? data.sites : fail('allowlist.sites must be a list')).forEach((s, n) => {
    const where = `allowlist.sites[${n}]`;
    needKeys(s, ['file', 'api', 'max', 'reason', 'approved'], where);
    needPatterns([needString(s.file, `${where}.file`)], `${where}.file`);
    if (!SITE_APIS.has(s.api)) fail(`${where}.api is not an API the guard counts`);
    if (!Number.isInteger(s.max) || s.max < 1) fail(`${where}.max must be a whole number of 1 or more`);
    needString(s.reason, `${where}.reason`);
    const key = `${s.file}\u0000${s.api}`;
    if (seen.has(key)) fail(`${where} names a file and API twice`);
    seen.add(key);
    const ok = approved(s, where);
    if (!ok) pending.push(`${s.file} ${s.api}`);
    sites.push({ ...s, ok: !!ok });
  });
  const hosts = [];
  (Array.isArray(data.hosts) ? data.hosts : fail('allowlist.hosts must be a list')).forEach((h, n) => {
    const where = `allowlist.hosts[${n}]`;
    needKeys(h, ['host', 'kind', 'source', 'dist', 'reason', 'approved'], where);
    needString(h.host, `${where}.host`);
    if (h.host !== '(computed)' && !/^[a-z0-9.-]+$/.test(h.host)) fail(`${where}.host must be a lower-case host name or "(computed)"`);
    if (!HOST_KINDS.has(h.kind)) fail(`${where}.kind must be one of ${[...HOST_KINDS].join(', ')}`);
    needPatterns(h.source, `${where}.source`);
    needPatterns(h.dist, `${where}.dist`);
    needString(h.reason, `${where}.reason`);
    const ok = approved(h, where);
    if (!ok) pending.push(`host ${h.host}`);
    hosts.push({ ...h, ok: !!ok });
  });
  const connect = [];
  (Array.isArray(data.connect_origins) ? data.connect_origins : fail('allowlist.connect_origins must be a list')).forEach((c, n) => {
    const where = `allowlist.connect_origins[${n}]`;
    needKeys(c, ['origin', 'reason', 'approved'], where);
    if (!/^https:\/\/[a-z0-9.-]+$/.test(needString(c.origin, `${where}.origin`))) fail(`${where}.origin must be https://<host>`);
    needString(c.reason, `${where}.reason`);
    const ok = approved(c, where);
    if (!ok) pending.push(`connect origin ${c.origin}`);
    connect.push({ ...c, ok: !!ok });
  });
  needKeys(data.events, ['file', 'external'], 'allowlist.events');
  needString(data.events.file, 'allowlist.events.file');
  const external = new Map();
  (Array.isArray(data.events.external) ? data.events.external : fail('allowlist.events.external must be a list')).forEach((x, n) => {
    const where = `allowlist.events.external[${n}]`;
    needKeys(x, ['name', 'reason', 'approved'], where);
    needString(x.name, `${where}.name`);
    needString(x.reason, `${where}.reason`);
    const ok = approved(x, where);
    if (!ok) pending.push(`event source ${x.name}`);
    if (ok || !data.require_approval) external.set(x.name, x.reason);
  });
  const dist = [];
  (Array.isArray(data.dist) ? data.dist : fail('allowlist.dist must be a list')).forEach((d, n) => {
    const where = `allowlist.dist[${n}]`;
    needKeys(d, ['dir', 'csp_meta', 'bundles', 'licence_files', 'reason'], where);
    needPatterns([needString(d.dir, `${where}.dir`)], `${where}.dir`);
    if (typeof d.csp_meta !== 'boolean') fail(`${where}.csp_meta must be true or false`);
    needPatterns(d.bundles, `${where}.bundles`);
    needPatterns(d.licence_files, `${where}.licence_files`);
    for (const pat of d.licence_files) {
      if (!['.md', '.txt'].includes(extOf(pat))) fail(`${where}.licence_files may name only .md and .txt files`);
    }
    needString(d.reason, `${where}.reason`);
    dist.push(d);
  });
  const bundleHosts = new Map();
  (Array.isArray(data.bundle_hosts) ? data.bundle_hosts : fail('allowlist.bundle_hosts must be a list')).forEach((b, n) => {
    const where = `allowlist.bundle_hosts[${n}]`;
    needKeys(b, ['host', 'seen_in'], where);
    needString(b.host, `${where}.host`);
    needString(b.seen_in, `${where}.seen_in`);
    bundleHosts.set(b.host, b.seen_in);
  });
  const usable = (e) => e.ok || !data.require_approval;
  return {
    requireApproval: data.require_approval,
    scope: data.scope,
    sites: sites.filter(usable),
    hosts: hosts.filter(usable),
    connect: connect.filter(usable).map((c) => c.origin),
    events: { file: data.events.file, external },
    dist,
    bundleHosts,
    pending,
  };
}

function siteEntry(allow, file, api) {
  const exact = allow.sites.find((s) => s.api === api && s.file === file);
  if (exact) return exact;
  return allow.sites.find((s) => s.api === api && s.file !== file && globMatch(s.file, file)) || null;
}

function hostAllowed(allow, host, file, field) {
  return allow.hosts.some((h) => h.host === host && anyMatch(h[field], file));
}

// ------------------------------------------------------------------------------------------------ reports

class Report {
  constructor() {
    this.failures = [];
    this.notes = [];
    this.summary = [];
  }

  fail(rule, subject, detail = '') {
    if (!this.failures.some((f) => f[0] === rule && f[1] === subject && f[2] === detail)) this.failures.push([rule, subject, detail]);
  }

  note(text) {
    this.notes.push(text);
  }

  finish(okMessage) {
    // Every subject, detail, note and summary line may hold a file name: print it through safeText.
    const notes = this.notes.map(safeText);
    const summary = this.summary.map(safeText);
    const ok = safeText(okMessage);
    const lines = [`### ${CHECK}`, ''];
    let code;
    if (!this.failures.length) {
      console.log(`${CHECK}: pass (${ok})`);
      for (const n of notes) console.log('  ' + n);
      lines.push(`Pass: ${ok}.`, ...notes.map((n) => '- ' + n));
      code = 0;
    } else {
      console.log(`${CHECK}: fail (${this.failures.length})`);
      lines.push(`Fail: ${this.failures.length} rule(s).`, '', '| Rule | Path or subject | Detail |', '| --- | --- | --- |');
      for (const [rule, subject, detail] of this.failures) {
        const subj = safeText(subject);
        const det = safeText(detail);
        console.log(`FAIL ${rule} ${subj}${det ? ': ' + det : ''}`);
        lines.push(`| \`${rule}\` | \`${subj.replace(/`/g, '\\x60').replace(/\|/g, '\\x7c')}\` | ${(det || RULES[rule] || '').replace(/\|/g, '/')} |`);
      }
      for (const n of notes) console.log('  ' + n);
      lines.push('', ...notes.map((n) => '- ' + n));
      code = 1;
    }
    if (summary.length) {
      for (const s of summary) console.log('  ' + s);
      lines.push('', ...summary);
    }
    writeSummary(lines);
    return code;
  }
}

function writeSummary(lines) {
  const p = process.env.GITHUB_STEP_SUMMARY;
  if (!p) return;
  try {
    fs.appendFileSync(p, lines.join('\n') + '\n');
  } catch {
    // The summary is a convenience; the exit code is the result.
  }
}

// ------------------------------------------------------------------------------------------------ git

function git(repo, args, input) {
  const res = spawnSync('git', ['-c', 'core.quotepath=off', ...args], {
    cwd: repo,
    input,
    maxBuffer: 1 << 30,
    env: { ...process.env, GIT_TERMINAL_PROMPT: '0' },
  });
  if (res.error || res.status !== 0) fail(`git ${args[0]} failed`);
  return res.stdout;
}

function resolveCommit(repo, name, value) {
  if (!value) fail(`${name} is not set`);
  const res = spawnSync('git', ['rev-parse', '--verify', '--quiet', `${value}^{commit}`], { cwd: repo });
  if (res.status !== 0) fail(`${name} does not name a commit in this repository`);
  return res.stdout.toString().trim();
}

// Every blob of a commit's tree: [{path, mode, sha}].
function treeOf(repo, sha) {
  const out = git(repo, ['ls-tree', '-r', '-z', '--full-tree', sha]).toString('utf8');
  const entries = [];
  for (const rec of out.split('\0')) {
    if (!rec) continue;
    const tab = rec.indexOf('\t');
    const [mode, type, oid] = rec.slice(0, tab).split(' ');
    if (type !== 'blob' && type !== 'commit') continue;
    entries.push({ path: rec.slice(tab + 1), mode, sha: oid });
  }
  return entries;
}

function readBlobs(repo, shas) {
  const out = new Map();
  if (!shas.length) return out;
  const buf = git(repo, ['cat-file', '--batch'], shas.join('\n') + '\n');
  let pos = 0;
  while (pos < buf.length) {
    const nl = buf.indexOf(10, pos);
    const header = buf.slice(pos, nl).toString();
    const [oid, type, size] = header.split(' ');
    if (type !== 'blob') fail('git cat-file returned an object that is not a blob');
    const n = parseInt(size, 10);
    out.set(oid, buf.slice(nl + 1, nl + 1 + n));
    pos = nl + 1 + n + 1;
  }
  return out;
}

// ------------------------------------------------------------------------------------------------ source mode

function inScope(allow, p) {
  return anyMatch(allow.scope.include, p, true) && !anyMatch(allow.scope.exclude, p, false);
}

// An import that leaves the scope: a relative one, a root one (`/src/...`, which Vite resolves under apps/web) or one that
// names the disk (`/@fs/`, a file: address) or leaves the repository. A bare package name is not checked here.
function makeResolver(allow, file) {
  const dir = path.posix.dirname(file);
  return (spec) => {
    const clean = spec.split('?')[0].split('#')[0];
    if (/^file:/i.test(clean) || clean.startsWith('/@fs/') || clean.startsWith('/@id/')) return true;
    let target;
    if (clean.startsWith('.')) target = path.posix.normalize(path.posix.join(dir, clean));
    else if (clean.startsWith('/') && !clean.startsWith('//')) target = path.posix.normalize(VITE_ROOT + clean);
    else return false;
    if (target.startsWith('../') || target === '..') return true;
    const ext = extOf(target);
    const codeLike = ext === '' || CODE_EXT.has(ext);
    if (anyMatch(allow.scope.exclude, target, false)) return true;
    if (!codeLike) return false;
    return !anyMatch(allow.scope.include, target, true);
  };
}

// Scans the files of one tree. files: [{path, text, mode}]. Returns {sites: Map file->Map api->lines, hosts: Map
// file->Map host->lines, errors: [[file, message]], tokensOf: Map file->tokens (only the event file)}.
export function scanFiles(allow, files) {
  const sites = new Map();
  const hosts = new Map();
  const errors = [];
  let eventTokens = null;
  for (const f of files) {
    const ext = extOf(f.path);
    if (CODE_EXT.has(ext)) {
      let tokens;
      try {
        tokens = lex(f.text, f.path);
      } catch (e) {
        if (!(e instanceof GuardError)) throw e;
        errors.push([f.path, e.message]);
        continue;
      }
      const s = findSites(tokens, f.path, makeResolver(allow, f.path));
      if (s.size) sites.set(f.path, s);
      const h = findHostsInTokens(tokens);
      if (h.size) hosts.set(f.path, h);
      if (f.path === allow.events.file) eventTokens = tokens;
    } else if (TEXT_EXT.has(ext) || TEXT_NAMES.has(baseOf(f.path))) {
      const h = hostsInRawText(f.text, ext);
      if (h.size) hosts.set(f.path, h);
    }
  }
  return { sites, hosts, errors, eventTokens };
}

function checkScan(allow, scan, report) {
  for (const [file, msg] of scan.errors) report.fail('parse', file, msg);
  for (const [file, apis] of scan.sites) {
    for (const [api, lines] of apis) {
      const entry = siteEntry(allow, file, api);
      if (!entry) report.fail('site-new', `${file}:${lines[0]}`, `${api} (${lines.length} use${lines.length === 1 ? '' : 's'}, lines ${lines.join(', ')})`);
      else if (lines.length > entry.max) report.fail('site-count', `${file}:${lines[0]}`, `${api}: ${lines.length} uses, the allowlist permits ${entry.max}`);
    }
  }
  for (const [file, hs] of scan.hosts) {
    for (const [host, lines] of hs) {
      if (!hostAllowed(allow, host, file, 'source')) report.fail('host-new', `${file}:${lines[0]}`, `${host}`);
    }
  }
}

function eventSchemaOf(allow, tokens, label, report) {
  if (!tokens) {
    report.fail('event-fixed', allow.events.file, `the event table file is missing or unreadable at ${label}`);
    return null;
  }
  const { schema, problems } = readEventTable(tokens, allow.events.external);
  for (const p of problems) report.fail('event-fixed', allow.events.file, p);
  return schema;
}

function readTree(repo, sha, allow) {
  const entries = treeOf(repo, sha).filter((e) => inScope(allow, e.path) && (CODE_EXT.has(extOf(e.path)) ||
    TEXT_EXT.has(extOf(e.path)) || TEXT_NAMES.has(baseOf(e.path)) || e.path === allow.events.file));
  const regular = entries.filter((e) => e.mode === '100644' || e.mode === '100755');
  const blobs = readBlobs(repo, [...new Set(regular.map((e) => e.sha))]);
  const files = regular.map((e) => ({ path: e.path, mode: e.mode, text: blobs.get(e.sha).toString('utf8') }));
  // A symbolic link or a submodule in the scope could bring in code that the guard does not read.
  const odd = entries.filter((e) => e.mode !== '100644' && e.mode !== '100755').map((e) => e.path);
  return { files, odd };
}

function eventTokensAt(repo, sha, allow) {
  const out = spawnSync('git', ['cat-file', 'blob', `${sha}:${allow.events.file}`], { cwd: repo, maxBuffer: 1 << 26 });
  if (out.status !== 0) return null;
  try {
    return lex(out.stdout.toString('utf8'), allow.events.file);
  } catch {
    return null;
  }
}

function sourceMode(opts) {
  const allow = loadAllowlist(opts.allowlist);
  const repo = opts.repo;
  const head = resolveCommit(repo, 'HEAD_SHA', (process.env.HEAD_SHA || '').trim());
  const baseRaw = (process.env.BASE_SHA || '').trim();
  const base = baseRaw ? resolveCommit(repo, 'BASE_SHA', baseRaw) : null;
  const { files, odd } = readTree(repo, head, allow);
  const scan = scanFiles(allow, files);
  for (const p of odd) scan.errors.push([p, 'not a regular file (a symbolic link or a submodule)']);
  if (opts.counts) {
    const out = { sites: {}, hosts: {}, errors: scan.errors };
    for (const [file, apis] of scan.sites) out.sites[file] = Object.fromEntries([...apis].map(([a, l]) => [a, l.length]));
    for (const [file, hs] of scan.hosts) out.hosts[file] = [...hs.keys()];
    console.log(JSON.stringify(out, null, 2));
    return 0;
  }
  const report = new Report();
  checkScan(allow, scan, report);
  const headSchema = eventSchemaOf(allow, scan.eventTokens, 'the head', report);
  if (base && headSchema) {
    const baseTokens = eventTokensAt(repo, base, allow);
    const baseSchema = baseTokens ? readEventTable(baseTokens, allow.events.external).schema : null;
    const changes = describeEventChange(baseSchema, headSchema);
    if (JSON.stringify(baseSchema) !== JSON.stringify(headSchema)) {
      const okSha = (process.env.OWNER_OK_SHA || '').trim();
      let okFull = '';
      if (okSha) {
        const r = spawnSync('git', ['rev-parse', '--verify', '--quiet', `${okSha}^{commit}`], { cwd: repo });
        okFull = r.status === 0 ? r.stdout.toString().trim() : '';
      }
      report.summary.push('Event table change, in plain words:', ...(changes.length ? changes : ['the table was rewritten']).map((c) => '- ' + c),
        '- Before you add owner-ok: check that how.page.send.p still names every event (decision Y21).');
      if (okFull !== head) {
        report.fail('event-change', allow.events.file, okSha ? 'the owner-ok status is for another commit; a new push needs a new owner-ok' :
          'no owner-ok status on this head commit');
      } else {
        report.note('the event table changed with the owner-ok status on this head commit');
      }
    }
  }
  const nSites = [...scan.sites.values()].reduce((a, m) => a + m.size, 0);
  if (allow.pending.length) report.note(`${allow.pending.length} allowlist line(s) wait for the owner's approval line (eng/policy/README.md)`);
  return report.finish(`${files.length} files, ${nSites} allowed call sites, event table fixed`);
}

// ------------------------------------------------------------------------------------------------ dist mode

function walk(dir) {
  const out = [];
  const stack = [''];
  while (stack.length) {
    const rel = stack.pop();
    for (const ent of fs.readdirSync(path.join(dir, rel), { withFileTypes: true })) {
      const r = rel ? `${rel}/${ent.name}` : ent.name;
      if (ent.isDirectory()) stack.push(r);
      else if (ent.isFile()) out.push(r);
    }
  }
  return out.sort();
}

function decodeEntities(s) {
  return s.replace(/&quot;/g, '"').replace(/&#39;|&#x27;|&apos;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

// Checks the CSP meta tags of one page. Returns a list of [rule, detail].
export function checkCspMeta(html, connectOrigins) {
  const problems = [];
  const body = html.replace(/<!--[\s\S]*?-->/g, (m) => ' '.repeat(m.length));
  const metaRx = /<meta\b[^>]*>/gi;
  const metas = [];
  let m;
  while ((m = metaRx.exec(body))) {
    const tag = m[0];
    const he = /\bhttp-equiv\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(tag);
    if (!he || (he[1] ?? he[2] ?? he[3]).trim().toLowerCase() !== 'content-security-policy') continue;
    const ct = /\bcontent\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(tag);
    metas.push({ index: m.index, content: ct ? decodeEntities(ct[1] ?? ct[2] ?? ct[3]) : '' });
  }
  if (!metas.length) return [['csp-missing', 'no meta tag']];
  const first = Math.min(...metas.map((x) => x.index));
  const early = /<(script|link|style)\b/i.exec(body);
  if (early && early.index < first) problems.push(['csp-order', `a <${early[1].toLowerCase()}> comes before the policy`]);
  for (const meta of metas) {
    const dirs = new Map();
    for (const part of meta.content.split(';')) {
      const words = part.trim().split(/\s+/).filter(Boolean);
      if (words.length) dirs.set(words[0].toLowerCase(), words.slice(1));
    }
    if (!dirs.has('default-src')) problems.push(['csp-source', 'the policy has no default-src']);
    for (const d of CSP_LOAD_DIRECTIVES) {
      const bad = (dirs.get(d) || []).filter((src) => !CSP_SOURCES_OK.has(src.toLowerCase()));
      if (bad.length) problems.push(['csp-source', `${d} names ${bad.join(' ')}`]);
    }
    const sources = dirs.get('connect-src') || dirs.get('default-src');
    if (!sources) {
      problems.push(['csp-connect', 'the policy has no connect-src and no default-src']);
      continue;
    }
    const bad = sources.filter((src) => !["'self'", 'blob:'].includes(src.toLowerCase()) && !connectOrigins.includes(src.replace(/\/$/, '')));
    if (bad.length) problems.push(['csp-connect', `connect-src names ${bad.join(' ')}`]);
  }
  return problems;
}

function distMode(opts) {
  const allow = loadAllowlist(opts.allowlist);
  const report = new Report();
  const bundleSeen = new Map();
  let pages = 0;
  let files = 0;
  for (const d of allow.dist) {
    const dir = path.join(opts.root, ...d.dir.split('/'));
    if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) fail(`the built folder ${d.dir} does not exist; run pnpm build first`);
    const list = walk(dir);
    if (!list.length) fail(`the built folder ${d.dir} is empty`);
    for (const rel of list) {
      const ext = extOf(rel);
      // Source maps are not served to a page as code; licence files hold only third-party licence text.
      if (ext === '.map' || anyMatch(d.licence_files, rel)) continue;
      if (!DIST_TEXT_EXT.has(ext) && !TEXT_NAMES.has(baseOf(rel)) && !CODE_EXT.has(ext)) continue;
      files++;
      const text = fs.readFileSync(path.join(dir, ...rel.split('/')), 'utf8');
      const where = `${d.dir}/${rel}`;
      if (d.csp_meta && (ext === '.html' || ext === '.htm')) {
        pages++;
        for (const [rule, detail] of checkCspMeta(text, allow.connect)) report.fail(rule, where, detail);
      }
      const hosts = hostsInRawText(text, ext);
      const bundle = anyMatch(d.bundles, rel);
      for (const [host, lines] of hosts) {
        if (hostAllowed(allow, host, where, 'dist')) continue;
        if (bundle) {
          if (!bundleSeen.has(host)) bundleSeen.set(host, new Set());
          bundleSeen.get(host).add(`${d.dir}/${rel}`);
        } else {
          report.fail('dist-host', `${where}:${lines[0]}`, host);
        }
      }
    }
  }
  if (bundleSeen.size) {
    const hosts = [...bundleSeen.keys()].sort();
    const fresh = hosts.filter((h) => !allow.bundleHosts.has(h));
    report.summary.push('Hosts in third-party bundles, reported without a verdict (the CSP connect-src test in ci enforces):');
    report.summary.push(`- known (bundle_hosts): ${hosts.filter((h) => allow.bundleHosts.has(h)).join(', ') || 'none'}`);
    for (const h of fresh) report.summary.push(`- new: ${h} in ${[...bundleSeen.get(h)].sort().slice(0, 3).join(', ')}`);
  }
  return report.finish(`${pages} pages with the CSP meta tag, ${files} files read`);
}

// ------------------------------------------------------------------------------------------------ command line

function parseArgs(argv) {
  const opts = { mode: argv[0], repo: process.cwd(), root: process.cwd(), allowlist: DEFAULT_ALLOWLIST, counts: false };
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--repo') opts.repo = argv[++i];
    else if (a === '--root') opts.root = argv[++i];
    else if (a === '--allowlist') opts.allowlist = argv[++i];
    else if (a === '--counts') opts.counts = true;
    else fail(`unknown option ${a}`);
    if (opts.repo === undefined || opts.root === undefined || opts.allowlist === undefined) fail(`${a} needs a value`);
  }
  return opts;
}

export function main(argv) {
  try {
    const opts = parseArgs(argv);
    if (opts.mode === 'source') return sourceMode(opts);
    if (opts.mode === 'dist') return distMode(opts);
    fail('usage: privacy-guard.mjs source|dist [--repo DIR] [--root DIR] [--allowlist FILE] [--counts]');
  } catch (e) {
    const msg = e instanceof GuardError ? e.message : `${e.name}${e.stack ? ' at ' + (e.stack.split('\n')[1] || '').trim().replace(/\(.*\//, '(') : ''}`;
    console.log(`${CHECK}: error: ${msg}`);
    writeSummary([`### ${CHECK}`, '', `Error: ${msg}.`]);
    return 2;
  }
  return 2;
}

// Run when node starts this file, also through a symbolic link (macOS /var is /private/var). Never pass silently: when
// the file cannot tell, it runs.
function startedDirectly() {
  if (!process.argv[1]) return false;
  try {
    return fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return true;
  }
}

if (startedDirectly()) {
  process.exitCode = main(process.argv.slice(2));
}
