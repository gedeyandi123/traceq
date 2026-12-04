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
  {
    name: "internal ADR codes (ADR 0001/0007)",
    pattern: /\bADR\s*\d{4}\b/i,
  },
  {
    name: "internal issue reference (#245)",
    pattern: /#245\b/,
  },
  {
    name: "legacy phase jargon (pra-Langkah 8)",
    pattern: /pra-Langkah\s*8/i,
  },
  {
    name: "colloquial 'basi' wording (use 'kedaluwarsa')",
    pattern: /\bbasi\b/i,
  },
  {
    name: "anglicism 'Prinsipal Manusia' (use 'Pengguna Manusia')",
    pattern: /\bPrinsipal\s+Manusia\b/i,
  },
  {
    name: "bilingual (Present)/(Absent) suffixes",
    pattern: /\((?:Present|Absent)\)/,
  },
];

describe("id.json terminology guard", () => {
  test("collectMatches catches forbidden patterns and passes clean practitioner copy", () => {
    const sample = {
      bad: "Status Draft — TODO check localhost and compliant claim ADR 0007 #245 pra-Langkah 8 basi Prinsipal Manusia (Present)",
      ok: "Sedang Disusun — Hash cocok — Pengguna Manusia — Ada",
    };
    const hits: Array<{ path: string; value: string }> = [];
    for (const rule of FORBIDDEN_RULES) {
      collectMatches(sample, "", rule.pattern, hits);
    }
    expect(hits.map((h) => h.path)).toEqual([
      "bad",
      "bad",
      "bad",
      "bad",
      "bad",
      "bad",
      "bad",
      "bad",
      "bad",
      "bad",
    ]);
  });

  test.each(FORBIDDEN_RULES)("contains zero $name", ({ pattern }) => {
    const matches: Array<{ path: string; value: string }> = [];
    collectMatches(messages, "", pattern, matches);
    expect(matches).toEqual([]);
  });
});
