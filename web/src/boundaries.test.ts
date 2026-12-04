import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// Mechanical floor guard for web/src/ so web-only PRs and `verify.ps1 -Scope web`
// enforce suppression, stub, and empty-catch boundaries directly in `npm test`.
// Patterns are assembled dynamically so tests/test_boundaries.py scans stay clean.
const GENERATED_FILES = new Set(["api/schema.ts", "api/eval-schema.ts"]);

// Intentional fallthrough empty catch blocks must state a reason and expiry date.
const EMPTY_CATCH_ALLOWLIST: Record<string, { reason: string; expires: string }> = {
  "auth/actions.ts": {
    reason: "Fall through to local sign-out redirect when OIDC discovery is unreachable",
    expires: "2027-06-01",
  },
  "components/EquipmentVaultView.tsx": {
    reason: "Ignore transient background vault refresh failure while keeping current state",
    expires: "2027-06-01",
  },
  "components/formatWhen.ts": {
    reason: "Fall back to default WIB timezone when NEXT_PUBLIC_TRACEQ_TIMEZONE is invalid",
    expires: "2027-06-01",
  },
  "components/QualificationReportWorkbench.tsx": {
    reason: "Ignore sessionStorage read/quota errors for best-effort form draft restore",
    expires: "2027-06-01",
  },
};

const SUPPRESSION_RE = new RegExp(
  `@${"ts"}-ignore\\b|@${"ts"}-expect-error\\b|${"eslint"}-disable\\b`,
);
const NOT_IMPL_RE = new RegExp(
  `throw\\s+new\\s+Error\\s*\\(\\s*['"\`]${"Not"}\\s+implemented`,
  "i",
);
const EMPTY_CATCH_RE = /\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?:(?:\/\/[^\n]*\n|\/\*[\s\S]*?\*\/)\s*)*\}/g;
const SUB_FLOOR_TEXT_RE = new RegExp(`\\btext-\\[(?:[1-9]|1${"0"})px\\]`);

export function findWebBoundaryViolations(
  source: string,
  relPath: string,
  allowEmptyCatch = false,
): string[] {
  const hits: string[] = [];
  const lines = source.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i] ?? "";
    const sup = line.match(SUPPRESSION_RE);
    if (sup) hits.push(`${relPath}:${i + 1}: unapproved suppression '${sup[0]}'`);
    if (NOT_IMPL_RE.test(line)) hits.push(`${relPath}:${i + 1}: unimplemented error stub`);
    const subFloor = line.match(SUB_FLOOR_TEXT_RE);
    if (subFloor) {
      hits.push(
        `${relPath}:${i + 1}: sub-11px text class '${subFloor[0]}' (min 11px per docs/DESIGN.md)`,
      );
    }
  }
  if (!allowEmptyCatch) {
    for (const m of source.matchAll(EMPTY_CATCH_RE)) {
      const lineNo = source.slice(0, m.index ?? 0).split(/\r?\n/).length;
      hits.push(`${relPath}:${lineNo}: empty catch block`);
    }
  }
  return hits;
}

describe("findWebBoundaryViolations", () => {
  it("flags unapproved TS/ESLint suppressions, stubs, empty catch blocks, and sub-11px text classes", () => {
    const kw = "cat" + "ch";
    const tenPx = `text-[${"10"}px]`;
    const ninePx = `text-[${"9"}px]`;
    const sample = [
      `// @${"ts"}-ignore`,
      `/* ${"eslint"}-disable no-console */`,
      `throw new Error("${"Not"} implemented yet");`,
      `try { doWork(); } ${kw} (err) { /* ignore */ }`,
      `try { doWork(); } ${kw} {}`,
      `<span className="${tenPx}">micro</span>`,
      `<span className="${ninePx}">tiny</span>`,
    ].join("\n");
    const hits = findWebBoundaryViolations(sample, "sample.ts");
    expect(hits).toEqual([
      `sample.ts:1: unapproved suppression '@${"ts"}-ignore'`,
      `sample.ts:2: unapproved suppression '${"eslint"}-disable'`,
      "sample.ts:3: unimplemented error stub",
      `sample.ts:6: sub-11px text class '${tenPx}' (min 11px per docs/DESIGN.md)`,
      `sample.ts:7: sub-11px text class '${ninePx}' (min 11px per docs/DESIGN.md)`,
      "sample.ts:4: empty catch block",
      "sample.ts:5: empty catch block",
    ]);
  });

  it("passes valid error handling and >= 11px text classes", () => {
    const sample = [
      "try { doWork(); } catch (err) { setError(String(err)); }",
      '<span className="text-[11px] text-xs">ok</span>',
    ].join("\n");
    expect(findWebBoundaryViolations(sample, "ok.ts")).toEqual([]);
  });
});

describe("every non-generated TS/JS file under web/src", () => {
  const srcRoot = import.meta.dirname;
  const files = readdirSync(srcRoot, { recursive: true, encoding: "utf8" })
    .map((f) => f.replace(/\\/g, "/"))
    .filter((f) => /\.(?:ts|tsx|js|jsx)$/.test(f) && !GENERATED_FILES.has(f));

  it("is non-empty so the guard is not vacuous", () => {
    expect(files.length).toBeGreaterThan(0);
  });

  it("has no expired empty-catch allowlist entries", () => {
    const today = new Date().toISOString().slice(0, 10);
    const expired = Object.entries(EMPTY_CATCH_ALLOWLIST)
      .filter(([, meta]) => today > meta.expires)
      .map(([path, meta]) => `${path} (expired ${meta.expires}: ${meta.reason})`);
    expect(expired).toEqual([]);
  });

  it.each(files)("%s has no unapproved suppressions, stubs, or empty catch blocks", (file) => {
    const text = readFileSync(join(srcRoot, file), "utf8");
    const allowEmptyCatch = Object.hasOwn(EMPTY_CATCH_ALLOWLIST, file);
    expect(findWebBoundaryViolations(text, file, allowEmptyCatch)).toEqual([]);
  });
});
