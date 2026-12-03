import { describe, expect, it } from "vitest";

import {
  ACCESS_REVIEW_REAUTH_STORAGE_KEY,
  parseAndValidateRosterFile,
  parseAndValidateRosterJson,
  restoreAccessReviewReauthDraft,
  ROSTER_MAX_BYTES,
  saveAccessReviewReauthDraft,
} from "./rosterClient";

const VALID_ROSTER = {
  schema_version: 1,
  issuer: "http://127.0.0.1:8080/realms/traceq",
  exported_at: "2026-12-03T06:00:00Z",
  users: [
    {
      subject: "sub-dewi",
      display_name: "Dewi Anggraini Lestari",
      enabled: true,
      roles: ["qualification-approver"],
    },
  ],
};

describe("rosterClient", () => {
  it("accepts valid schema_version=1 IdP roster JSON", () => {
    const res = parseAndValidateRosterJson(JSON.stringify(VALID_ROSTER), "roster.json");
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.roster.issuer).toBe("http://127.0.0.1:8080/realms/traceq");
      expect(res.roster.users).toHaveLength(1);
    }
  });

  it("rejects files larger than 512 KB without crashing", async () => {
    const oversizedText = "x".repeat(ROSTER_MAX_BYTES + 1);
    const resSync = parseAndValidateRosterJson(oversizedText, "big.json");
    expect(resSync).toEqual({ ok: false, kind: "tooLarge", bytes: ROSTER_MAX_BYTES + 1 });

    const bigFile = new File([oversizedText], "big.json", { type: "application/json" });
    const resFile = await parseAndValidateRosterFile(bigFile);
    expect(resFile).toEqual({ ok: false, kind: "tooLarge", bytes: ROSTER_MAX_BYTES + 1 });
  });

  it("rejects raw realm exports with extra keys like credentials or naive timestamps", () => {
    const withCreds = parseAndValidateRosterJson(
      JSON.stringify({ ...VALID_ROSTER, credentials: [{ secret: "no" }] }),
      "realm.json",
    );
    expect(withCreds.ok).toBe(false);
    if (!withCreds.ok && withCreds.kind === "invalidSchema") {
      expect(withCreds.reason).toContain("credentials");
    }

    const naiveTs = parseAndValidateRosterJson(
      JSON.stringify({ ...VALID_ROSTER, exported_at: "2026-12-03T06:00:00" }),
      "naive.json",
    );
    expect(naiveTs.ok).toBe(false);
  });

  it("rejects duplicate subjects and non-boolean enabled values", () => {
    const dup = parseAndValidateRosterJson(
      JSON.stringify({
        ...VALID_ROSTER,
        users: [VALID_ROSTER.users[0], VALID_ROSTER.users[0]],
      }),
      "dup.json",
    );
    expect(dup.ok).toBe(false);

    const badBool = parseAndValidateRosterJson(
      JSON.stringify({
        ...VALID_ROSTER,
        users: [{ ...VALID_ROSTER.users[0], enabled: "true" }],
      }),
      "bool.json",
    );
    expect(badBool.ok).toBe(false);
  });

  it("persists and restores re-auth draft cleanly and reports storage errors explicitly", () => {
    const store = new Map<string, string>();
    const mockStorage = {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => {
        store.set(k, v);
      },
      removeItem: (k: string) => {
        store.delete(k);
      },
    };

    const draft = {
      period_from: "2026-11-01T00:00:00Z",
      period_to: "2026-12-01T23:59:59Z",
      review_note: "Tinjauan Q4",
      roster_filename: "roster.json",
      roster_json: JSON.stringify(VALID_ROSTER),
      expected_preview_hash: "a".repeat(64),
    };

    expect(saveAccessReviewReauthDraft(mockStorage, draft)).toEqual({ ok: true });
    expect(store.has(ACCESS_REVIEW_REAUTH_STORAGE_KEY)).toBe(true);

    expect(restoreAccessReviewReauthDraft(mockStorage)).toEqual({ kind: "ok", draft });
    expect(restoreAccessReviewReauthDraft(mockStorage)).toEqual({ kind: "none" });

    const failingStorage = {
      getItem: () => {
        throw new Error("quota/security");
      },
      setItem: () => {
        throw new Error("quota exceeded");
      },
      removeItem: () => {},
    };
    expect(saveAccessReviewReauthDraft(failingStorage, draft)).toEqual({
      ok: false,
      reason: "quota exceeded",
    });
    expect(restoreAccessReviewReauthDraft(failingStorage)).toEqual({
      kind: "error",
      reason: "quota/security",
    });
  });
});
