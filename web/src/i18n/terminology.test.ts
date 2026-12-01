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

describe("id.json terminology guard", () => {
  test("contains zero raw 'Draft' protocol status strings (use 'Sedang Disusun')", () => {
    const matches: Array<{ path: string; value: string }> = [];
    collectMatches(messages, "", /\bDraft\b/, matches);
    expect(matches).toEqual([]);
  });
});
