import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { Profiler } from "react";
import { afterEach, expect, test, vi } from "vitest";

import type { DraftUploads, UploadJobView } from "@/api/client";

import messages from "../../messages/id.json";
import { DraftUploadView } from "./DraftUploadView";

const job = (over: Partial<UploadJobView>): UploadJobView => ({
  id: 1,
  equipment: "TP-201",
  job_kind: "draft_upload",
  rev: 0,
  sha256: "a".repeat(64),
  size_bytes: 1000,
  pages: 2,
  status: "queued",
  reserved_usd: 0.004,
  cost_usd: null,
  run_id: null,
  message: null,
  at: "2026-11-27T09:00:00Z",
  started_at: null,
  finished_at: null,
  name: "Ayu",
  ...over,
});

const initial = (jobs: UploadJobView[] = []): DraftUploads => ({
  equipment: "TP-201",
  max_bytes: 1000,
  max_pages: 40,
  live_budget_usd: 0,
  live_remaining_usd: 0,
  cloud_notice: "x",
  jobs,
  total: jobs.length,
  truncated: false,
});

function view(data: DraftUploads) {
  return render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <DraftUploadView initial={data} />
    </NextIntlClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

test("states before any file is chosen that Mode Cloud sends text out and only synthetic data is allowed", () => {
  view(initial());
  const note = screen.getByText(/Mode Cloud mengirim teks dokumen ke penyedia model eksternal/);
  expect(note.textContent).toMatch(/Hanya data sintetis/);
});

test("a file over the size cap is refused in the browser without a request", () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  view(initial());
  const file = new File([new Uint8Array(2000)], "d.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
  expect(screen.getByRole("alert").textContent).toMatch(/melebihi batas ukuran/);
  expect(fetchMock).not.toHaveBeenCalled();
});

test("an upload is sent as a PDF body and its job appears, then a refusal is shown", async () => {
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(job({ rev: 3, id: 9 })), { status: 202 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "no" }), { status: 402 }));
  vi.stubGlobal("fetch", fetchMock);
  view(initial());
  const file = new File([new Uint8Array(10)], "d.pdf", { type: "application/pdf" });
  const send = () => {
    fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
  };
  send();
  await screen.findByText("Revisi 3");
  expect(fetchMock).toHaveBeenCalledWith(
    "/api/equipment/TP-201/drafts",
    expect.objectContaining({
      method: "POST",
      body: file,
      headers: { "content-type": "application/pdf" },
    }),
  );
  send();
  await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/Anggaran/));
});

test("a succeeded job links to its draft and rounds; a failed one shows why", () => {
  view(
    initial([
      job({ id: 2, rev: 1, status: "succeeded", run_id: "r-1" }),
      job({ id: 1, rev: 0, status: "failed", message: "tidak ada rekaman" }),
    ]),
  );
  expect(screen.getByRole("link", { name: "Buka draf" }).getAttribute("href")).toBe(
    "/runs/r-1/draft",
  );
  expect(screen.getByRole("link", { name: "Buka draf" }).className).toContain("text-accent");
  expect(screen.getByRole("link", { name: "Buka ronde tinjauan" }).className).toContain(
    "text-accent",
  );
  // The server's English text, which can name server paths, is never shown to the uploader.
  expect(screen.queryByText("tidak ada rekaman")).toBeNull();
  expect(screen.getByText(/Pra-tinjauan gagal/)).toBeTruthy();
});

test("a refusal shows plain Indonesian, never the API detail or a server path", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "no recording at /srv/recordings/x.json" }), {
        status: 409,
      }),
    ),
  );
  view(initial());
  const file = new File([new Uint8Array(10)], "d.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).not.toMatch(/recording|srv/);
  expect(alert.textContent).toMatch(/revisi/i);
});

test("job status is a polite live region and the error alert is not inside one", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 413 })));
  view(initial([job({})]));
  expect(screen.getByRole("table").querySelector("[aria-live=polite]")).not.toBeNull();
  const file = new File([new Uint8Array(10)], "d.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
  const alert = await screen.findByRole("alert");
  expect(alert.closest("[aria-live]")).toBeNull();
});

test("polling stops and says the session is invalid on 401", async () => {
  vi.useFakeTimers();
  try {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    view(initial([job({})]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("alert").textContent).toMatch(/Sesi tidak valid/);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
  }
});

test("polling does not fetch while the tab is hidden and resumes when it shows", async () => {
  vi.useFakeTimers();
  try {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify(job({})), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const state = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    view(initial([job({})]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6100);
    });
    expect(fetchMock).not.toHaveBeenCalled();
    state.mockReturnValue("visible");
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    state.mockRestore();
  } finally {
    vi.useRealTimers();
  }
});

test("polling gives up after repeated non-401 failures instead of polling forever", async () => {
  vi.useFakeTimers();
  try {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 500 }));
    vi.stubGlobal("fetch", fetchMock);
    view(initial([job({})]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(5);
    expect(screen.getByRole("alert").textContent).toMatch(/dihentikan/);
  } finally {
    vi.useRealTimers();
  }
});

test("a 401 on the upload itself stops polling and says the session is invalid", async () => {
  vi.useFakeTimers();
  try {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    view(initial([job({})]));
    const file = new File([new Uint8Array(10)], "d.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
    });
    expect(screen.getByRole("alert").textContent).toMatch(/Sesi tidak valid/);
    const calls = fetchMock.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetchMock.mock.calls.length).toBe(calls);
  } finally {
    vi.useRealTimers();
  }
});

test("the upload screen renders devOnly with EvidenceLabelPill and status pills with leading icons", () => {
  view(
    initial([
      job({ id: 4, rev: 3, status: "queued" }),
      job({ id: 3, rev: 2, status: "running" }),
      job({ id: 2, rev: 1, status: "succeeded", run_id: "r-1" }),
      job({ id: 1, rev: 0, status: "failed" }),
    ]),
  );
  const devOnly = screen.getByText(/hanya data pengembangan/i);
  expect(devOnly.className).toContain("bg-warn-soft");

  for (const label of ["Antre", "Berjalan", "Selesai", "Gagal"]) {
    const pill = screen.getByText(label).closest("span.rounded-full")!;
    expect(pill.querySelector("svg")).not.toBeNull();
  }
});

test("polling backs off, and stops with a notice after the job deadline", async () => {
  vi.useFakeTimers();
  try {
    const fetchMock = vi
      .fn()
      .mockImplementation(async () => new Response(JSON.stringify(job({})), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    view(initial([job({})]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    // Fixed 2 s polling would have made 30 calls in a minute.
    expect(fetchMock.mock.calls.length).toBeLessThan(15);
    // At 31 minutes (1_860_000 ms), polling should still be active (deadline is 45 min / 2700 s).
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_800_000);
    });
    expect(screen.queryByRole("alert")).toBeNull();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(900_000);
    });
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toMatch(/Tidak ada kabar/);
    expect(alert.textContent).toMatch(/45 menit/);
    const calls = fetchMock.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100_000);
    });
    expect(fetchMock.mock.calls.length).toBe(calls);
  } finally {
    vi.useRealTimers();
  }
});

test("an unchanged poll result does not re-render the view", async () => {
  vi.useFakeTimers();
  try {
    const fetchMock = vi
      .fn()
      .mockImplementation(async () => new Response(JSON.stringify(job({})), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    let commits = 0;
    render(
      <NextIntlClientProvider locale="id" messages={messages}>
        <Profiler id="v" onRender={() => (commits += 1)}>
          <DraftUploadView initial={initial([job({})])} />
        </Profiler>
      </NextIntlClientProvider>,
    );
    const before = commits;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(commits).toBe(before);
    // A changed status does render.
    fetchMock.mockImplementation(
      async () => new Response(JSON.stringify(job({ status: "running" })), { status: 200 }),
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3100);
    });
    expect(commits).toBeGreaterThan(before);
  } finally {
    vi.useRealTimers();
  }
});

test("the polling alert sits after the table; an upload error sits before it", async () => {
  vi.useFakeTimers();
  try {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 500 })));
    view(initial([job({})]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toMatch(/dihentikan/);
    const table = screen.getByRole("table");
    expect(table.compareDocumentPosition(alert) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 413 })));
  const file = new File([new Uint8Array(10)], "d.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
  const upload = await screen.findByText(/melebihi batas ukuran/);
  const table = screen.getByRole("table");
  expect(table.compareDocumentPosition(upload) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
});

test("a new upload after the polling deadline is polled again", async () => {
  vi.useFakeTimers();
  try {
    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? new Response(JSON.stringify(job({ id: 9, rev: 1 })), { status: 202 })
        : new Response(JSON.stringify(job({ id: Number(url.split("/").pop()) })), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    view(initial([job({})]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_800_000);
    });
    expect(screen.getByRole("alert").textContent).toMatch(/Tidak ada kabar/);
    const file = new File([new Uint8Array(10)], "d.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
    });
    expect(screen.queryByRole("alert")).toBeNull();
    const calls = fetchMock.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    expect(fetchMock.mock.calls.length).toBeGreaterThan(calls);
  } finally {
    vi.useRealTimers();
  }
});

test("a 429 refusal shows the Indonesian rate/cap message without leaking detail", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "you already have 2 open upload job(s)" }), {
        status: 429,
        headers: { "retry-after": "12" },
      }),
    ),
  );
  view(initial());
  const file = new File([new Uint8Array(10)], "d.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Berkas PDF"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: /Unggah/ }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toMatch(/Batas unggahan tercapai/);
  expect(alert.textContent).not.toMatch(/open upload job/);
});

test("in-workspace mode shows demo preset helper buttons, protocol-locked 409 alert, and latest run CTA", async () => {
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(
      new Response(JSON.stringify(job({ id: 21, rev: 0, status: "succeeded", run_id: "new-run-99" })), {
        status: 202,
      }),
    )
    .mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: "Equipment TP-201 has a submitted or approved Protocol; return it to Draft",
        }),
        { status: 409 },
      ),
    );
  vi.stubGlobal("fetch", fetchMock);
  render(
    <NextIntlClientProvider locale="id" messages={messages}>
      <DraftUploadView
        initial={initial()}
        demoPresets={{
          enabled: true,
          equipment: "TP-201",
          corpus_document_count: 5,
          draft_revisions: [0, 1],
        }}
        inWorkspace
        currentRunId="old-run-1"
      />
    </NextIntlClientProvider>,
  );

  fireEvent.click(screen.getByRole("button", { name: "Muat contoh Draf OQ (Rev 0)" }));
  const latestLink = await screen.findByRole("link", {
    name: /Buka Hasil Pra-Tinjauan \(Analisis Terbaru\)/,
  });
  expect(latestLink.getAttribute("href")).toBe("/runs/new-run-99/draft");
  expect(fetchMock).toHaveBeenCalledWith(
    "/api/equipment/TP-201/drafts/demo-preset",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ rev: 0 }),
    }),
  );

  fireEvent.click(screen.getByRole("button", { name: "Muat contoh Draf OQ (Rev 1)" }));
  const lockedAlert = await screen.findByRole("alert");
  expect(lockedAlert.textContent).toMatch(/Protokol yang sudah diajukan atau disetujui/);
});

test("displays fractional and whole MiB upload caps without truncating sub-1 MB caps to 0", () => {
  const { unmount } = view({ ...initial(), max_bytes: 512 * 1024 });
  expect(screen.getByText(/Maksimal 0,5 MB/)).toBeTruthy();
  unmount();

  const { unmount: unmountTiny } = view({ ...initial(), max_bytes: 1000 });
  expect(screen.getByText(/Maksimal <0,01 MB/)).toBeTruthy();
  unmountTiny();

  view({ ...initial(), max_bytes: 10 * 1024 * 1024 });
  expect(screen.getByText(/Maksimal 10 MB/)).toBeTruthy();
});
