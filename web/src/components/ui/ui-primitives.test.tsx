import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CopyHashButton } from "./CopyHashButton";
import { DirtyGuardBanner } from "./DirtyGuardBanner";
import { Disclosure } from "./Disclosure";
import { DrawerNavHeader } from "./DrawerNavHeader";
import { EvidenceLabelPill } from "./EvidenceLabelPill";
import { FileInput } from "./FileInput";
import { FilterBar } from "./FilterBar";
import { FormField } from "./FormField";
import { SignedOutAlert } from "./SignedOutAlert";
import { StatusPill, SubtleTag } from "./StatusPill";
import { SurfaceCard } from "./SurfaceCard";
import { WitnessBadge } from "./WitnessBadge";

afterEach(() => {
  cleanup();
});

describe("shared UI primitives", () => {
  it("renders DirtyGuardBanner as alertdialog and triggers discard/keep callbacks", () => {
    const onDiscard = vi.fn();
    const onKeep = vi.fn();
    render(
      <DirtyGuardBanner
        message="Perubahan belum disimpan."
        discardLabel="Buang perubahan"
        keepLabel="Tetap menyunting"
        onDiscard={onDiscard}
        onKeep={onKeep}
      />,
    );

    const dialog = screen.getByRole("alertdialog", { name: "Perubahan belum disimpan." });
    expect(dialog).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Buang perubahan" }));
    expect(onDiscard).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Tetap menyunting" }));
    expect(onKeep).toHaveBeenCalledTimes(1);
  });

  it("renders FilterBar pills with aria-pressed and invokes onSelect", () => {
    const onSelect = vi.fn();
    render(
      <FilterBar
        ariaLabel="Filter baris"
        options={[
          { id: "all", label: "Semua", count: 10 },
          { id: "blocking", label: "Memblokir", count: 2 },
        ]}
        activeId="all"
        onSelect={onSelect}
      />,
    );

    const allBtn = screen.getByRole("button", { name: /Semua/ });
    const blockBtn = screen.getByRole("button", { name: /Memblokir/ });
    expect(allBtn.getAttribute("aria-pressed")).toBe("true");
    expect(blockBtn.getAttribute("aria-pressed")).toBe("false");

    fireEvent.click(blockBtn);
    expect(onSelect).toHaveBeenCalledWith("blocking");
  });

  it("renders DrawerNavHeader with prev/next bounds and counter", () => {
    const onPrev = vi.fn();
    const onNext = vi.fn();
    const { rerender } = render(
      <DrawerNavHeader
        index={0}
        total={3}
        prevLabel="Sebelumnya"
        nextLabel="Berikutnya"
        onPrev={onPrev}
        onNext={onNext}
      />,
    );
    expect((screen.getByRole("button", { name: "Sebelumnya" }) as HTMLButtonElement).disabled).toBe(true);
    const nextBtn = screen.getByRole("button", { name: "Berikutnya" }) as HTMLButtonElement;
    expect(nextBtn.disabled).toBe(false);
    expect(screen.getByText("1 / 3")).toBeDefined();
    fireEvent.click(nextBtn);
    expect(onNext).toHaveBeenCalledTimes(1);

    rerender(
      <DrawerNavHeader
        index={2}
        total={3}
        prevLabel="Sebelumnya"
        nextLabel="Berikutnya"
        positionLabel="3 dari 3"
        onPrev={onPrev}
        onNext={onNext}
      />,
    );
    expect(screen.getByText("3 dari 3")).toBeDefined();
    expect((screen.getByRole("button", { name: "Berikutnya" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Sebelumnya" }));
    expect(onPrev).toHaveBeenCalledTimes(1);

    // UX-05: index === -1 (filtered out) must never display "0 / N"
    rerender(
      <DrawerNavHeader
        index={-1}
        total={3}
        prevLabel="Sebelumnya"
        nextLabel="Berikutnya"
        onPrev={onPrev}
        onNext={onNext}
      />,
    );
    expect(screen.queryByText("0 / 3")).toBeNull();
    expect(screen.getByText("— / 3")).toBeDefined();
  });

  it("renders WitnessBadge for required, confirmed, and voided at 11px minimum", () => {
    render(
      <div>
        <WitnessBadge kind="required" label="Wajib Saksi" />
        <WitnessBadge kind="confirmed" label="Disaksikan" />
        <WitnessBadge kind="voided" label="Dibatalkan" />
      </div>,
    );
    const req = screen.getByText("Wajib Saksi").parentElement!;
    const conf = screen.getByText("Disaksikan").parentElement!;
    const voided = screen.getByText("Dibatalkan").parentElement!;
    expect(req.className).toContain("text-[11px]");
    expect(req.className).toContain("bg-info-soft");
    expect(conf.className).toContain("bg-pass-soft");
    expect(voided.className).toContain("bg-warn-soft");
  });

  it("renders EvidenceLabelPill matching docs/DESIGN.md §4a semantic tokens and notice variant", () => {
    render(
      <div>
        <EvidenceLabelPill kind="devOnly">Hanya pengembangan</EvidenceLabelPill>
        <EvidenceLabelPill kind="notReviewed">Belum ditinjau praktisi</EvidenceLabelPill>
        <EvidenceLabelPill kind="awaitingPractitioner">Menunggu jawaban praktisi (#245)</EvidenceLabelPill>
        <EvidenceLabelPill kind="devOnly" variant="notice">
          Pemberitahuan multi-baris pengembangan
        </EvidenceLabelPill>
      </div>,
    );
    expect(screen.getByText("Hanya pengembangan").className).toContain("bg-warn-soft");
    expect(screen.getByText("Hanya pengembangan").className).toContain("whitespace-normal");
    expect(screen.getByText("Belum ditinjau praktisi").className).toContain("bg-warn-soft");
    expect(screen.getByText("Menunggu jawaban praktisi (#245)").className).toContain("bg-info-soft");
    const notice = screen.getByText("Pemberitahuan multi-baris pengembangan");
    expect(notice.className).toContain("w-full");
    expect(notice.className).toContain("whitespace-normal");
  });

  it("renders CopyHashButton with whitespace-nowrap shrink-0", () => {
    render(<CopyHashButton value="abc123" copyLabel="Salin hash" copiedLabel="Disalin" />);
    const btn = screen.getByRole("button", { name: "Salin hash" });
    expect(btn.className).toContain("whitespace-nowrap");
    expect(btn.className).toContain("shrink-0");
  });

  it("renders SignedOutAlert with message and primary sign-in CTA", () => {
    render(
      <SignedOutAlert
        message="Anda belum masuk."
        signInHref="/signin?next=/equipment/TP-201/upload"
        signInLabel="Masuk dengan Keycloak"
      />,
    );
    expect(screen.getByText("Anda belum masuk.")).toBeDefined();
    const link = screen.getByRole("link", { name: "Masuk dengan Keycloak" });
    expect(link.getAttribute("href")).toBe("/signin?next=/equipment/TP-201/upload");
  });

  it("renders SurfaceCard with tone, padding, and semantic element variants", () => {
    render(
      <SurfaceCard as="section" tone="sunken" padding="sm" aria-label="Ringkasan">
        Isi kartu
      </SurfaceCard>,
    );
    const region = screen.getByRole("region", { name: "Ringkasan" });
    expect(region.className).toContain("bg-sunken/70");
    expect(region.className).toContain("p-3");
    expect(region.className).toContain("min-w-0");
  });

  it("renders StatusPill and SubtleTag at >= 11px with semantic tokens", () => {
    render(
      <div>
        <StatusPill tone="fail" size="sm">
          Gagal
        </StatusPill>
        <SubtleTag tone="info" title="Khusus Lokasi">
          Khusus Lokasi
        </SubtleTag>
      </div>,
    );
    const pill = screen.getByText("Gagal").parentElement!;
    expect(pill.className).toContain("bg-fail-soft");
    expect(pill.className).toContain("text-xs");

    const tag = screen.getByText("Khusus Lokasi").parentElement!;
    expect(tag.className).toContain("bg-info-soft/70");
    expect(tag.className).toContain("text-[11px]");
    expect(tag.getAttribute("title")).toBe("Khusus Lokasi");
  });

  it("renders Disclosure collapsed by default and toggles content via summary", () => {
    render(
      <Disclosure title="Daftar Sumber" count={31} meta="28 dipetakan">
        <p>Detail isi salinan</p>
      </Disclosure>,
    );
    const details = screen.getByText("Daftar Sumber").closest("details")!;
    expect(details.open).toBe(false);
    expect(screen.getByText("31")).toBeDefined();
    expect(screen.getByText("28 dipetakan")).toBeDefined();
    fireEvent.click(screen.getByText("Daftar Sumber"));
    expect(details.open).toBe(true);
  });

  it("renders FormField with accessible label, hint, and alert error", () => {
    render(
      <FormField
        htmlFor="sample-input"
        label="Berkas PDF"
        hint="Maksimal 10 MB"
        hintId="sample-hint"
        error="Berkas wajib diisi."
        errorId="sample-err"
        required
      >
        <input id="sample-input" aria-describedby="sample-hint sample-err" />
      </FormField>,
    );
    expect(screen.getByLabelText(/Berkas PDF/)).toBeDefined();
    expect(screen.getByText("Maksimal 10 MB").id).toBe("sample-hint");
    expect(screen.getByRole("alert").textContent).toBe("Berkas wajib diisi.");
  });

  it("renders FileInput as styled type=file control with file:* classes and onChange", () => {
    const onChange = vi.fn();
    render(<FileInput id="upload-pdf" aria-label="Pilih PDF" accept=".pdf" onChange={onChange} />);
    const input = screen.getByLabelText("Pilih PDF") as HTMLInputElement;
    expect(input.type).toBe("file");
    expect(input.className).toContain("file:");
    expect(input.className).toContain("border-input-border");
    const file = new File(["pdf"], "draft.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });
    expect(onChange).toHaveBeenCalledTimes(1);
  });
});
