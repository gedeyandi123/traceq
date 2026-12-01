import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";

import { DirtyGuardBanner } from "./DirtyGuardBanner";
import { DrawerNavHeader } from "./DrawerNavHeader";
import { EvidenceLabelPill } from "./EvidenceLabelPill";
import { FilterBar } from "./FilterBar";
import { SignedOutAlert } from "./SignedOutAlert";
import { WitnessBadge } from "./WitnessBadge";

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

  it("renders EvidenceLabelPill matching docs/DESIGN.md §4a semantic tokens", () => {
    render(
      <div>
        <EvidenceLabelPill kind="devOnly">Hanya pengembangan</EvidenceLabelPill>
        <EvidenceLabelPill kind="notReviewed">Belum ditinjau praktisi</EvidenceLabelPill>
        <EvidenceLabelPill kind="awaitingPractitioner">Menunggu jawaban praktisi (#245)</EvidenceLabelPill>
      </div>,
    );
    expect(screen.getByText("Hanya pengembangan").className).toContain("bg-warn-soft");
    expect(screen.getByText("Belum ditinjau praktisi").className).toContain("bg-warn-soft");
    expect(screen.getByText("Menunggu jawaban praktisi (#245)").className).toContain("bg-info-soft");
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
});
