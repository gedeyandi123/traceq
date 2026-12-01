// The shared UI primitives of spec #135: what a person sees and can do with each.
import { render, screen, within } from "@testing-library/react";

import { Alert } from "./Alert";
import {
  Button,
  buttonClasses,
  DataTable,
  EmptyState,
  ModeBadge,
  PageHeader,
  SectionHeading,
} from "./ui";

test("a button keeps its name, variant, size, and standardized radius", () => {
  render(
    <form>
      <Button variant="primary">Masuk</Button>
      <Button variant="secondary" size="sm" type="button">
        Kembali
      </Button>
      <Button variant="soft" name="decision" value="accepted">
        Terima
      </Button>
      <Button variant="quiet" type="button">
        Batal
      </Button>
    </form>,
  );
  const submit = screen.getByRole("button", { name: "Masuk" }) as HTMLButtonElement;
  expect(submit.type).toBe("submit");
  expect(submit.className).toContain("rounded-md");
  expect(submit.className).toContain("min-h-8");

  const secondary = screen.getByRole("button", { name: "Kembali" });
  expect(secondary.className).toContain("border-border-strong");
  expect(secondary.className).toContain("min-h-7");
  expect(buttonClasses("secondary", "sm")).toContain("border-border-strong");

  const accept = screen.getByRole("button", { name: "Terima" });
  expect(accept.getAttribute("name")).toBe("decision");
  expect(accept.getAttribute("value")).toBe("accepted");
  expect(screen.getByRole("button", { name: "Batal" }).getAttribute("type")).toBe("button");
});

test("PageHeader renders h1 with home/run sizing, optional lead, and optional trailing slot", () => {
  const { rerender } = render(
    <PageHeader
      title="Daftar Equipment"
      lead="Ringkasan siklus kualifikasi."
      trailing={<button type="button">Aksi</button>}
    />,
  );
  const homeH1 = screen.getByRole("heading", { level: 1, name: "Daftar Equipment" });
  expect(homeH1.className).toContain("text-xl");
  expect(screen.getByText("Ringkasan siklus kualifikasi.")).toBeDefined();
  expect(screen.getByRole("button", { name: "Aksi" })).toBeDefined();

  rerender(<PageHeader title="Matriks" size="run" />);
  const runH1 = screen.getByRole("heading", { level: 1, name: "Matriks" });
  expect(runH1.className).toContain("text-lg");
});

test("a section heading is a level-2 heading with its count and note", () => {
  render(
    <SectionHeading id="ai" title="Temuan AI (saran)" count={3} note="Perlu keputusan manusia." />,
  );
  const heading = screen.getByRole("heading", { level: 2, name: "Temuan AI (saran)" });
  expect(heading.id).toBe("ai");
  expect(screen.getByText("3")).toBeDefined();
  expect(screen.getByText("Perlu keputusan manusia.")).toBeDefined();
});

test("a mode badge shows the run's mode", () => {
  render(<ModeBadge>Putar ulang</ModeBadge>);
  expect(screen.getByText("Putar ulang")).toBeDefined();
});

test("an empty state says what is missing and why", () => {
  render(<EmptyState title="Belum ada run">Jalankan traceq run lalu traceq serve.</EmptyState>);
  expect(screen.getByText("Belum ada run")).toBeDefined();
  expect(screen.getByText("Jalankan traceq run lalu traceq serve.")).toBeDefined();
});

test("a data table is a table with its accessible name, density, and rows", () => {
  const { rerender } = render(
    <DataTable aria-label="Run analisis">
      <thead>
        <tr>
          <th>Peralatan</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td>TP-201</td>
        </tr>
      </tbody>
    </DataTable>,
  );
  const table = screen.getByRole("table", { name: "Run analisis" });
  expect(within(table).getAllByRole("row")).toHaveLength(2);
  expect(table.className).toContain("text-sm");
  expect(table.className).toContain("[&_tbody_tr:hover_td]:bg-sunken/40");
  expect(table.className).toContain("[&_tbody_tr:hover_th]:bg-sunken/40");

  rerender(
    <DataTable aria-label="Run analisis" density="dense" hover={false} framed={false}>
      <thead>
        <tr>
          <th>Peralatan</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td>TP-201</td>
        </tr>
      </tbody>
    </DataTable>,
  );
  const denseTable = screen.getByRole("table", { name: "Run analisis" });
  expect(denseTable.className).toContain("text-xs");
  expect(denseTable.className).not.toContain("[&_tbody_tr:hover_td]:bg-sunken/40");
  expect(denseTable.parentElement?.className).not.toContain("border-border");
});

test("Alert allows title-only usage without rendering an empty body div", () => {
  render(<Alert tone="fail" role="alert" title="Berkas ditolak." />);
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toBe("Berkas ditolak.");
  const contentCol = alert.querySelector(".min-w-0");
  expect(contentCol?.children).toHaveLength(1);
});
