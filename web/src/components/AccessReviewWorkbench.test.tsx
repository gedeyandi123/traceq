import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  AccessReviewListResponse,
  AccessReviewPreviewResponse,
} from "@/api/client";
import { ACCESS_REVIEW_REAUTH_STORAGE_KEY, ROSTER_MAX_BYTES } from "@/audit/rosterClient";
import type { Session, SigningAuthState } from "@/auth/session";

import messages from "../../messages/id.json";
import { AccessReviewWorkbench } from "./AccessReviewWorkbench";

const mockRefresh = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: mockRefresh, push: vi.fn() }),
}));

const APPROVER_SESSION: Session = {
  subject: "demo-dewi",
  issuer: "http://127.0.0.1:9000",
  name: "Dewi Anggraini Lestari",
  username: "dewi",
  mayDecide: false,
  mayApprove: true,
  mayExecute: false,
  mayWitness: false,
};

const READER_SESSION: Session = {
  ...APPROVER_SESSION,
  subject: "demo-citra",
  name: "Citra Maharani Putri",
  username: "citra",
  mayApprove: false,
};

const SAMPLE_PREVIEW: AccessReviewPreviewResponse = {
  from_at: "2026-11-01T00:00:00Z",
  to_at: "2026-12-01T23:59:59Z",
  review_note: "Tinjauan Q4",
  reconciliation_posture:
    "Daftar IdP dari http://127.0.0.1:8080/realms/traceq dilampirkan dan direkonsiliasi berdasarkan (issuer, subject), dengan peringatan kesegaran (exported_at lebih lama dari 24 jam).",
  roster: {
    issuer: "http://127.0.0.1:8080/realms/traceq",
    exported_at: "2026-11-28T06:00:00Z",
    roster_sha256: "c".repeat(64),
    user_count: 2,
    stale: true,
    stale_reason: "exported_at lebih lama dari 24 jam",
  },
  counts: {
    human_principals: 2,
    system_actors: 1,
    simultaneous_sod_conflicts: 1,
    role_change_sod_conflicts: 1,
    dormant_principals: 1,
    disabled_with_activity: 1,
    role_mismatches: 1,
    unmatched_in_roster: 0,
    total_audit_actions: 5,
    total_signatures_oidc: 1,
    total_signatures_demo: 0,
  },
  principals: [
    {
      subject: "sub-ayu",
      issuer: "http://127.0.0.1:8080/realms/traceq",
      display_name: "Ayu Kartika Sari",
      observed_roles: ["qualification-decider", "qualification-approver"],
      idp_roles: ["qualification-decider"],
      idp_enabled: false,
      in_idp_roster: true,
      audit_actions: 4,
      signatures_oidc: 1,
      signatures_demo: 0,
      first_seen: "2026-11-10T03:00:00Z",
      last_seen: "2026-11-20T09:00:00Z",
      dormant: false,
      disabled_with_activity: true,
      role_mismatch: true,
      unmatched_in_roster: false,
    },
    {
      subject: "sub-citra",
      issuer: "http://127.0.0.1:8080/realms/traceq",
      display_name: "Citra Maharani Putri",
      observed_roles: [],
      idp_roles: [],
      idp_enabled: true,
      in_idp_roster: true,
      audit_actions: 0,
      signatures_oidc: 0,
      signatures_demo: 0,
      first_seen: null,
      last_seen: null,
      dormant: true,
      disabled_with_activity: false,
      role_mismatch: false,
      unmatched_in_roster: false,
    },
  ],
  sod_findings: [
    {
      subject: "sub-ayu",
      issuer: "http://127.0.0.1:8080/realms/traceq",
      display_name: "Ayu Kartika Sari",
      conflict_kind: "simultaneous",
      role_a: "qualification-decider",
      role_b: "qualification-approver",
      source: "jwt_observation",
      first_detected_at: "2026-11-10T03:00:00Z",
      last_detected_at: "2026-11-10T03:00:00Z",
    },
    {
      subject: "sub-bima",
      issuer: "http://127.0.0.1:8080/realms/traceq",
      display_name: "Bima Arya Nugraha",
      conflict_kind: "in_period_role_change",
      role_a: "qualification-executor",
      role_b: "qualification-witness",
      source: "jwt_and_idp_roster",
      first_detected_at: "2026-11-12T04:00:00Z",
      last_detected_at: "2026-11-18T08:00:00Z",
    },
  ],
  system_actors: [
    {
      subject: "system-importer",
      issuer: "traceq-cli",
      display_name: "TraceQ CLI Importer",
      audit_actions: 2,
      first_seen: "2026-11-05T01:00:00Z",
      last_seen: "2026-11-05T01:05:00Z",
    },
  ],
  content_hash: "d".repeat(64),
};

const SAMPLE_EXPORTS: AccessReviewListResponse = {
  items: [
    {
      id: 7,
      at: "2026-12-01T10:00:00Z",
      subject: "demo-dewi",
      issuer: "http://127.0.0.1:9000",
      name: "Dewi Anggraini Lestari",
      from_at: "2026-11-01T00:00:00Z",
      to_at: "2026-11-30T23:59:59Z",
      review_note: "Ekspor November",
      approval_note: "Demo signature",
      reconciliation_posture: "Tanpa roster",
      roster: null,
      counts: SAMPLE_PREVIEW.counts,
      snapshot_hash: "e".repeat(64),
      pdf_sha256: "f".repeat(64),
      template_version: "1.0.0",
      typst_version: "0.14.2",
      electronic_signature: {
        id: 12,
        at: "2026-12-01T10:00:00Z",
        record_type: "access_review",
        signature_meaning: "reviewed",
        content_hash: "d".repeat(64),
        hash_scheme_version: 1,
        signer_subject: "demo-dewi",
        signer_issuer: "http://127.0.0.1:9000",
        signer_name: "Dewi Anggraini Lestari",
        auth_time: "2026-12-01T09:59:30Z",
        is_demo: true,
        label: "Demo signature",
        verified: true,
      },
    },
  ],
  has_more: false,
  next_before_id: null,
};

function renderWorkbench({
  session = APPROVER_SESSION,
  signingAuth = {
    oidcMode: false,
    reauthAuthTime: null,
    signer: { name: session.name, username: session.username },
  },
  initialReauthTarget = null,
  initialRosterExpected = false,
  initialReauthError = null,
  initialExports = SAMPLE_EXPORTS,
}: {
  session?: Session;
  signingAuth?: SigningAuthState;
  initialReauthTarget?: string | null;
  initialRosterExpected?: boolean;
  initialReauthError?: string | null;
  initialExports?: AccessReviewListResponse;
} = {}) {
  const issueAction = vi.fn(async () => ({ ok: true, submittedAt: Date.now() }));
  const rendered = render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <AccessReviewWorkbench
        initialExports={initialExports}
        session={session}
        signingAuth={signingAuth}
        initialReauthTarget={initialReauthTarget}
        initialRosterExpected={initialRosterExpected}
        initialReauthError={initialReauthError}
        issueAction={issueAction}
      />
    </NextIntlClientProvider>,
  );
  return { ...rendered, issueAction };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
  mockRefresh.mockReset();
});

describe("AccessReviewWorkbench", () => {
  it("renders preview tables (stale warning, principals flags, Simultaneous vs Role-Change SoD, System actors) and reviewed signature dialog for approver", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(JSON.stringify(SAMPLE_PREVIEW), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }),
    );

    renderWorkbench({ session: APPROVER_SESSION });

    fireEvent.click(screen.getByRole("button", { name: "Buat Pratinjau" }));

    expect(await screen.findByText("Peringatan kesegaran daftar IdP")).toBeDefined();
    expect(screen.getAllByText("Ayu Kartika Sari").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Pemutus").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("Penyetuju")).toBeDefined();
    expect(screen.getByText("Pemutus ↔ Penyetuju")).toBeDefined();
    expect(screen.getByTitle("qualification-decider ↔ qualification-approver")).toBeDefined();
    expect(screen.getByText("Pelaksana ↔ Saksi")).toBeDefined();
    expect(screen.getByText("Nonaktif tapi aktif")).toBeDefined();
    expect(screen.getByText("Peran tidak cocok")).toBeDefined();
    expect(screen.getByText("Tidak aktif (dormant)")).toBeDefined();
    expect(screen.getByText("Konflik Simultan (1)")).toBeDefined();
    expect(screen.getByText("Perubahan Peran dalam Periode (1)")).toBeDefined();
    expect(screen.getByText("TraceQ CLI Importer")).toBeDefined();

    // Approver opens ElectronicSignatureDialog with signatureMeaning = reviewed
    const signBtn = screen.getByRole("button", { name: "Tandatangani & Terbitkan PDF" });
    fireEvent.click(signBtn);

    const dialog = await screen.findByRole("dialog", undefined, { timeout: 5000 });
    expect(within(dialog).getByText("Ditinjau (reviewed)")).toBeDefined();
    expect(within(dialog).getByText("dddddddddddddddd…")).toBeDefined();
  });

  it("hides signing CTA for non-approver and renders history PDF download & SignatureBadge", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(JSON.stringify({ ...SAMPLE_PREVIEW, roster: null }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }),
    );

    renderWorkbench({ session: READER_SESSION });

    // Immutable history renders SignatureBadge (reviewed) + PDF download link
    expect(screen.getByText("Ekspor November")).toBeDefined();
    expect(screen.getByText("Ditinjau (reviewed)")).toBeDefined();
    const pdfLink = screen.getByRole("link", { name: "Unduh PDF" });
    expect(pdfLink.getAttribute("href")).toBe("/api/audit/access-reviews/7/pdf");

    fireEvent.click(screen.getByRole("button", { name: "Buat Pratinjau" }));
    expect(
      await screen.findByText(/tanpa daftar IdP terlampir, rekonsiliasi status akun aktif\/nonaktif/),
    ).toBeDefined();
    expect(
      screen.getByText(/Hanya peran Penyetuju yang dapat menandatangani/),
    ).toBeDefined();
    expect(screen.queryByRole("button", { name: "Tandatangani & Terbitkan PDF" })).toBeNull();
  });

  it("rejects oversized (>512 KB) and raw realm IdP roster files client-side", async () => {
    renderWorkbench();

    const input = screen.getByLabelText("Daftar Pengguna IdP JSON (opsional, maks. 512 KB)");

    const oversized = new File(["x".repeat(ROSTER_MAX_BYTES + 1)], "huge.json", {
      type: "application/json",
    });
    fireEvent.change(input, { target: { files: [oversized] } });
    expect(await screen.findByRole("alert")).toBeDefined();
    expect(screen.getByRole("alert").textContent).toContain("512 KB");

    const rawRealm = new File(
      [
        JSON.stringify({
          schema_version: 1,
          issuer: "http://127.0.0.1:8080/realms/traceq",
          exported_at: "2026-12-03T06:00:00Z",
          credentials: [{ type: "password" }],
          users: [],
        }),
      ],
      "realm.json",
      { type: "application/json" },
    );
    fireEvent.change(input, { target: { files: [rawRealm] } });
    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("credentials");
    });
  });

  it("blocks signing with explicit error when returning from OIDC re-auth with roster_expected=1 and sessionStorage restore fails", async () => {
    window.sessionStorage.clear();

    renderWorkbench({
      session: APPROVER_SESSION,
      signingAuth: {
        oidcMode: true,
        reauthAuthTime: Math.floor(Date.now() / 1000),
        signer: { name: APPROVER_SESSION.name, username: APPROVER_SESSION.username },
      },
      initialReauthTarget: "access_review",
      initialRosterExpected: true,
    });

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(
      "Penandatanganan diblokir: daftar IdP gagal dipulihkan setelah autentikasi ulang",
    );
    expect(alert.textContent).toContain("roster_expected=1");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("restores roster and re-opens signature dialog when returning from OIDC re-auth with matching content_hash", async () => {
    const validRoster = {
      schema_version: 1,
      issuer: "http://127.0.0.1:8080/realms/traceq",
      exported_at: "2026-12-03T06:00:00Z",
      users: [],
    };
    window.sessionStorage.setItem(
      ACCESS_REVIEW_REAUTH_STORAGE_KEY,
      JSON.stringify({
        period_from: SAMPLE_PREVIEW.from_at,
        period_to: SAMPLE_PREVIEW.to_at,
        review_note: "Tinjauan Q4",
        roster_filename: "roster.json",
        roster_json: JSON.stringify(validRoster),
        expected_preview_hash: SAMPLE_PREVIEW.content_hash,
      }),
    );

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(JSON.stringify(SAMPLE_PREVIEW), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }),
    );

    renderWorkbench({
      session: APPROVER_SESSION,
      signingAuth: {
        oidcMode: true,
        reauthAuthTime: Math.floor(Date.now() / 1000),
        signer: { name: APPROVER_SESSION.name, username: APPROVER_SESSION.username },
      },
      initialReauthTarget: "access_review",
      initialRosterExpected: true,
    });

    const dialog = await screen.findByRole("dialog", undefined, { timeout: 5000 });
    expect(within(dialog).getByText("Ditinjau (reviewed)")).toBeDefined();
    expect(within(dialog).getByText("dddddddddddddddd…")).toBeDefined();
  });

  it("warns and does not auto-open signature dialog when restored preview hash changed, and surfaces sessionStorage save error", async () => {
    const validRoster = {
      schema_version: 1,
      issuer: "http://127.0.0.1:8080/realms/traceq",
      exported_at: "2026-12-03T06:00:00Z",
      users: [],
    };
    window.sessionStorage.setItem(
      ACCESS_REVIEW_REAUTH_STORAGE_KEY,
      JSON.stringify({
        period_from: SAMPLE_PREVIEW.from_at,
        period_to: SAMPLE_PREVIEW.to_at,
        review_note: "Tinjauan Q4",
        roster_filename: "roster.json",
        roster_json: JSON.stringify(validRoster),
        expected_preview_hash: "0".repeat(64),
      }),
    );

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(JSON.stringify(SAMPLE_PREVIEW), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }),
    );

    renderWorkbench({
      session: APPROVER_SESSION,
      signingAuth: {
        oidcMode: true,
        reauthAuthTime: null,
        signer: { name: APPROVER_SESSION.name, username: APPROVER_SESSION.username },
      },
      initialReauthTarget: "access_review",
      initialRosterExpected: true,
    });

    await screen.findByText(/Hash konten pratinjau berubah/);
    expect(screen.queryByRole("dialog")).toBeNull();

    // Open dialog and trigger onBeforeReauth when sessionStorage.setItem throws
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota exceeded");
    });
    fireEvent.click(screen.getByRole("button", { name: "Tandatangani & Terbitkan PDF" }));
    const dialog = await screen.findByRole("dialog", undefined, { timeout: 5000 });
    const reauthBtn = within(dialog).getByRole("button", {
      name: "Autentikasi Ulang dengan Keycloak",
    });
    // Prevent jsdom navigation error when handleReauthClick runs
    const assignSpy = vi.fn();
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { assign: assignSpy },
    });
    fireEvent.click(reauthBtn);
    await waitFor(() => {
      expect(screen.getAllByRole("alert").some((a) => a.textContent?.includes("quota exceeded"))).toBe(
        true,
      );
    });
  });

  it("keeps signature dialog closed on reauth mismatch and restores WIB calendar dates without UTC day shift", async () => {
    window.sessionStorage.setItem(
      ACCESS_REVIEW_REAUTH_STORAGE_KEY,
      JSON.stringify({
        period_from: "2026-10-31T17:00:00Z", // 2026-11-01 00:00 WIB
        period_to: "2026-12-01T16:59:59Z", // 2026-12-01 23:59 WIB
        review_note: "Mismatch check",
        roster_filename: null,
        roster_json: null,
        expected_preview_hash: SAMPLE_PREVIEW.content_hash,
      }),
    );

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(JSON.stringify({ ...SAMPLE_PREVIEW, roster: null }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }),
    );

    renderWorkbench({
      session: APPROVER_SESSION,
      signingAuth: {
        oidcMode: true,
        reauthAuthTime: Math.floor(Date.now() / 1000),
        signer: { name: APPROVER_SESSION.name, username: APPROVER_SESSION.username },
      },
      initialReauthTarget: "access_review",
      initialReauthError: "mismatch",
    });

    await screen.findByText(/Identitas autentikasi ulang Keycloak tidak cocok/);
    await waitFor(() => {
      expect((screen.getByLabelText("Dari tanggal") as HTMLInputElement).value).toBe("2026-11-01");
      expect((screen.getByLabelText("Sampai tanggal") as HTMLInputElement).value).toBe("2026-12-01");
    });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
