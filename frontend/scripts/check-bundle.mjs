#!/usr/bin/env node
// Scans the production bundle (dist/) for things that must never ship to a browser:
//   * localhost / loopback API URLs (a build made without VITE_API_BASE_URL silently points at the visitor's own machine)
//   * secret-looking values (API keys, private keys, JWT secrets, connection strings with passwords)
// Usage: node scripts/check-bundle.mjs [dist-dir] [--expect-api-url https://api.example.com]
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, extname } from "node:path";

const args = process.argv.slice(2);
const expectIdx = args.indexOf("--expect-api-url");
const expectUrl = expectIdx >= 0 ? args[expectIdx + 1] : null;
const dir = args.find((a, i) => !a.startsWith("--") && (expectIdx < 0 || i !== expectIdx + 1)) ?? "dist";

const SECRET_PATTERNS = [
  ["private key block", /-----BEGIN [A-Z ]*PRIVATE KEY-----/],
  ["OpenAI/Anthropic-style key", /\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}/],
  ["Google API key", /\bAIza[0-9A-Za-z_-]{35}\b/],
  ["Tavily key", /\btvly-[A-Za-z0-9_-]{16,}/],
  ["Resend key", /\bre_[A-Za-z0-9]{20,}/],
  ["AWS access key id", /\bAKIA[0-9A-Z]{16}\b/],
  ["connection string with a password", /\b(?:postgres(?:ql)?(?:\+\w+)?|mysql|redis|amqp):\/\/[^\s:@/"']+:[^\s@/"']+@/],
  ["JWT secret assignment", /JWT_SECRET[_A-Z]*\s*[:=]\s*["'][^"']{8,}["']/],
];
// A bare `http://localhost` string literal (no port, no path) is react-router's dummy base for parsing relative URLs, not a
// destination. Anything with a port or a path is a real target and is reported.
const LOCAL = /https?:\/\/(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d+|\/[^\s`"']*)/g;

function* walk(d) {
  for (const n of readdirSync(d)) {
    const p = join(d, n);
    if (statSync(p).isDirectory()) yield* walk(p);
    else if ([".js", ".mjs", ".css", ".html", ".json", ".map", ".txt"].includes(extname(p))) yield p;
  }
}

const problems = [];
let files = 0;
let sawExpected = !expectUrl;
for (const f of walk(dir)) {
  files += 1;
  const text = readFileSync(f, "utf8");
  for (const m of text.matchAll(LOCAL)) problems.push(`${f}: loopback URL ${m[0]}`);
  for (const [label, re] of SECRET_PATTERNS) if (re.test(text)) problems.push(`${f}: looks like a ${label}`);
  if (expectUrl && text.includes(expectUrl)) sawExpected = true;
}
if (!files) problems.push(`no files found in ${dir}: build first (npm run build)`);
if (!sawExpected) problems.push(`the expected API URL ${expectUrl} is not in the bundle: VITE_API_BASE_URL was not applied`);

if (problems.length) {
  console.error(`Bundle check FAILED (${problems.length}):\n - ${[...new Set(problems)].join("\n - ")}`);
  process.exit(1);
}
console.log(`Bundle check OK: ${files} files scanned, no loopback URLs, no secret-looking values${expectUrl ? `, API URL ${expectUrl} present` : ""}.`);
