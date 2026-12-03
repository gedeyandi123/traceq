import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AuditChainHeadView } from "@/api/client";

import messages from "../../messages/id.json";
import { AuditIntegrityBar } from "./AuditIntegrityBar";

function renderBar(chainHead: AuditChainHeadView) {
  return render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <AuditIntegrityBar chainHead={chainHead} />
    </NextIntlClientProvider>,
  );
}

const HEAD: AuditChainHeadView = {
  chain_seq: 42,
  entry_id: 42,
  entry_at: "2026-11-16T09:30:00Z",
  entry_hash: "b".repeat(64),
  hash_scheme_version: 1,
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("AuditIntegrityBar", () => {
  it("renders initial chain_head summary and neutral badge + ShieldCheck when chain matches", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          in_db_chain_valid: true,
          checked_rows: 42,
          head_chain_seq: 42,
          head_entry_hash: "b".repeat(64),
          first_broken_seq: null,
          off_db_anchor_checked: false,
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    );

    renderBar(HEAD);

    expect(screen.getByText(/#42 · v1/)).toBeDefined();
    expect(screen.getByTitle("b".repeat(64))).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Periksa integritas rantai hash" }));

    const badge = await screen.findByTestId("audit-integrity-badge");
    expect(badge.closest('[role="status"]')).not.toBeNull();
    expect(badge.textContent).toContain("Rantai hash cocok");
    // Must stay neutral per docs/DESIGN.md §4a — never green pass, never Terverifikasi/compliant.
    expect(badge.className).toContain("text-ink-muted");
    expect(badge.className).not.toContain("pass");
    expect(badge.className).not.toContain("emerald");
    expect(badge.textContent).not.toMatch(/terverifikasi|compliant|patuh/i);
    expect(badge.querySelector("svg")).not.toBeNull();

    expect(screen.getByText("42 entri diperiksa")).toBeDefined();
    expect(screen.getByText(/traceq audit verify/)).toBeDefined();
    expect(fetchSpy).toHaveBeenCalledWith("/api/audit/integrity", {
      method: "GET",
      cache: "no-store",
    });
  });

  it("renders red fail alert with first_broken_seq when chain verification fails", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          in_db_chain_valid: false,
          checked_rows: 42,
          head_chain_seq: 42,
          head_entry_hash: "b".repeat(64),
          first_broken_seq: 17,
          off_db_anchor_checked: false,
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    );

    renderBar(HEAD);
    fireEvent.click(screen.getByRole("button", { name: "Periksa integritas rantai hash" }));

    const alert = await screen.findByRole("alert");
    expect(alert.className).toContain("bg-fail-soft");
    expect(alert.className).toContain("text-fail");
    expect(alert.textContent).toContain("Rantai hash rusak");
    expect(alert.textContent).toContain("Urutan rusak pertama: #17");
  });

  it("handles 401, 503 timeout, and network errors explicitly", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockRejectedValueOnce(new Error("network down"));

    renderBar({
      chain_seq: 0,
      entry_id: null,
      entry_at: null,
      entry_hash: "0".repeat(64),
      hash_scheme_version: 1,
    });
    expect(screen.getByText("Belum ada entri audit di rantai hash.")).toBeDefined();

    const btn = screen.getByRole("button", { name: "Periksa integritas rantai hash" });

    fireEvent.click(btn);
    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("401");
    });

    fireEvent.click(btn);
    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("503");
      expect(screen.getByRole("alert").textContent).toContain("traceq audit verify");
    });

    fireEvent.click(btn);
    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("Gagal memeriksa integritas");
    });

    expect(fetchSpy).toHaveBeenCalledTimes(3);
  });
});
