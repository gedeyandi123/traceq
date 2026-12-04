import { describe, expect, test } from "vitest";

import messages from "../../messages/id.json";

function collectMatches(
  node: unknown,
  path: string,
  pattern: RegExp,
  out: Array<{ path: string; value: string }>,
) {
  if (typeof node === "string") {
    if (pattern.test(node)) {
      out.push({ path, value: node });
    }
    return;
  }
  if (Array.isArray(node)) {
    node.forEach((item, idx) => collectMatches(item, `${path}[${idx}]`, pattern, out));
    return;
  }
  if (node && typeof node === "object") {
    for (const [key, val] of Object.entries(node)) {
      collectMatches(val, path ? `${path}.${key}` : key, pattern, out);
    }
  }
}

// Note: Slice 2 (#569) will add guards for internal dev tokens (`ADR 0001`/`ADR 0007`, `#245`,
// `pra-Langkah 8`, `basi`, `Prinsipal Manusia`, `(Present)`) once `id.json` practitioner copy is updated.
const FORBIDDEN_RULES: ReadonlyArray<{ name: string; pattern: RegExp }> = [
  {
    name: "raw 'Draft' protocol status (use 'Sedang Disusun')",
    pattern: /\bDraft\b/,
  },
  {
    name: "unverified compliance or time/round-saving claims (ADR 0007/0010/0012)",
    pattern: /\b(?:compliant|compliance|time\s+saved|rounds?\s+saved)\b/i,
  },
  {
    name: "capitalized 'Terverifikasi' badge wording (use neutral 'Hash cocok' / 'Rantai hash cocok')",
    pattern: /\bTerverifikasi\b/,
  },
  {
    name: "unfinished placeholder markers (TODO/FIXME/WIP/XXX)",
    pattern: /\b(?:TODO|FIXME|WIP|XXX)\b/,
  },
  {
    name: "internal engineering jargon or URLs in UI copy",
    pattern:
      /\b(?:debug|stack\s*trace|localhost|undefined|null|FastAPI|Next\.js|Tailwind|Radix|worktree)\b|https?:\/\//i,
  },
];

describe("id.json terminology guard", () => {
  test("collectMatches catches forbidden patterns and passes clean practitioner copy", () => {
    const sample = {
      bad: "Status Draft — TODO check localhost and compliant claim",
      ok: "Sedang Disusun — Hash cocok",
    };
    const hits: Array<{ path: string; value: string }> = [];
    for (const rule of FORBIDDEN_RULES) {
      collectMatches(sample, "", rule.pattern, hits);
    }
    expect(hits.map((h) => h.path)).toEqual(["bad", "bad", "bad", "bad"]);
  });

  test.each(FORBIDDEN_RULES)("contains zero $name", ({ pattern }) => {
    const matches: Array<{ path: string; value: string }> = [];
    collectMatches(messages, "", pattern, matches);
    expect(matches).toEqual([]);
  });
});
