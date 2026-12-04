import { describe, expect, it } from "vitest";

import messages from "../../messages/id.json";
import {
  KNOWN_AUDIT_ACTIONS,
  localizeAuditAction,
  localizeAuditRecordType,
  summarizeAuditChange,
  type AuditTranslator,
} from "./auditLabels";
import type { DraftValuesTranslator } from "./formatPrinted";
import {
  localizeAcceptanceFlag,
  localizeCheckFindingDetail,
  localizeCoverageReason,
  localizeDocType,
  localizeDraftFindingDetail,
  localizeDropReason,
  localizeDroppedSubject,
  localizeFindingType,
  localizeNotComparedReason,
  localizeRoleSlug,
  localizeStepFailure,
  type Translator,
} from "./localizeReasons";

function resolveMessage(root: unknown, key: string, values?: Record<string, string>): string {
  let cur: unknown = root;
  for (const part of key.split(".")) {
    if (cur && typeof cur === "object" && part in cur) {
      cur = (cur as Record<string, unknown>)[part];
    } else {
      return key;
    }
  }
  if (typeof cur !== "string") return key;
  let text = cur;
  if (values) {
    for (const [k, v] of Object.entries(values)) {
      text = text.replaceAll(`{${k}}`, v);
    }
  }
  return text;
}

const uiT: Translator = (key, values) => resolveMessage(messages.ui, key, values);
const draftT: DraftValuesTranslator = (key, values) => resolveMessage(messages.draft, key, values);
const auditT: AuditTranslator = (key, values) => resolveMessage(messages.audit, key, values);

describe("localizeReasons — coverage.py (14 templates)", () => {
  it("localizes all 9 step_failure templates and preserves unknown failure verbatim", () => {
    expect(localizeStepFailure(uiT, "URS value not verified")).toBe(
      "nilai URS belum terverifikasi",
    );
    expect(localizeStepFailure(uiT, "value awaits confirmation")).toBe(
      "nilai menunggu konfirmasi",
    );
    expect(localizeStepFailure(uiT, "result does not meet the URS")).toBe(
      "hasil tidak memenuhi URS",
    );
    expect(localizeStepFailure(uiT, "condition 1: no Vendor Assessment")).toBe(
      "syarat 1: belum ada Penilaian Vendor",
    );
    expect(localizeStepFailure(uiT, "condition 1: no assessed area named")).toBe(
      "syarat 1: area penilaian tidak disebutkan",
    );
    expect(
      localizeStepFailure(uiT, "condition 1: scope 'Mechanical' not in vendor assessment"),
    ).toBe("syarat 1: lingkup 'Mechanical' tidak tercakup dalam Penilaian Vendor");
    expect(localizeStepFailure(uiT, "condition 2: date ambiguous, ask for confirmation")).toBe(
      "syarat 2: tanggal terbaca ganda, perlu konfirmasi",
    );
    expect(
      localizeStepFailure(
        uiT,
        "condition 2: protocol not approved by site before execution (CPOB 12.14)",
      ),
    ).toBe("syarat 2: protokol belum disetujui lokasi sebelum eksekusi (CPOB 12.14)");
    expect(localizeStepFailure(uiT, "condition 3: full URS range not tested")).toBe(
      "syarat 3: seluruh rentang URS belum diuji",
    );

    expect(localizeStepFailure(uiT, "alasan khusus kegagalan")).toBe("alasan khusus kegagalan");
    expect(localizeStepFailure(uiT, null)).toBe("");
  });

  it("localizes all 5 classify templates + partial multi-step reasons and preserves unknown strings", () => {
    expect(localizeCoverageReason(uiT, "DS-TP201 does not meet the URS")).toBe(
      "DS-TP201 tidak memenuhi URS",
    );
    expect(localizeCoverageReason(uiT, "cannot be tested by the vendor")).toBe(
      "tidak dapat diuji oleh vendor",
    );
    expect(localizeCoverageReason(uiT, "no FAT/SAT step addresses it")).toBe(
      "tidak ada langkah FAT/SAT yang membuktikannya",
    );
    expect(localizeCoverageReason(uiT, "proved by FAT-TP201, SAT-TP201")).toBe(
      "dibuktikan oleh FAT-TP201, SAT-TP201",
    );
    expect(
      localizeCoverageReason(
        uiT,
        "condition 4: transport-sensitive and not retested at SAT (CPOB 12.24)",
      ),
    ).toBe("syarat 4: sensitif transportasi dan belum diuji ulang saat SAT (CPOB 12.24)");

    expect(
      localizeCoverageReason(
        uiT,
        "FAT-M-02: result does not meet the URS; condition 4: transport-sensitive and not retested at SAT (CPOB 12.24)",
      ),
    ).toBe(
      "FAT-M-02: hasil tidak memenuhi URS; syarat 4: sensitif transportasi dan belum diuji ulang saat SAT (CPOB 12.24)",
    );

    expect(localizeCoverageReason(uiT, "alasan cakupan kustom")).toBe("alasan cakupan kustom");
  });
});

describe("localizeReasons — rules.py (8 CheckFinding types)", () => {
  it("localizes all 8 CheckFinding detail templates", () => {
    expect(
      localizeCheckFindingDetail(
        uiT,
        "vendor_protocol_not_approved",
        "FAT-TP201 was executed on 12 May 2026, before the site approved it on 18 Aug 2026; its results cannot be used as Vendor Evidence.",
      ),
    ).toBe(
      "FAT-TP201 dieksekusi pada 12 Mei 2026, sebelum lokasi menyetujuinya pada 18 Agu 2026; hasilnya tidak dapat digunakan sebagai Bukti Vendor.",
    );

    expect(
      localizeCheckFindingDetail(
        uiT,
        "vendor_protocol_not_approved",
        "FAT-TP201 was executed with no site approval of the protocol; its results cannot be used as Vendor Evidence.",
      ),
    ).toBe(
      "FAT-TP201 dieksekusi tanpa persetujuan lokasi atas protokol; hasilnya tidak dapat digunakan sebagai Bukti Vendor.",
    );

    expect(
      localizeCheckFindingDetail(
        uiT,
        "missing_signature",
        "FAT-TP201: 'Disetujui' has no signature, date.",
      ),
    ).toBe("FAT-TP201: 'Disetujui' tidak memiliki tanda tangan, tanggal.");

    expect(
      localizeCheckFindingDetail(
        uiT,
        "impossible_date_order",
        "SAT-TP201: 'Disetujui' is dated 01 Oct 2026, before 'Disusun' on 05 Dec 2026.",
      ),
    ).toBe(
      "SAT-TP201: 'Disetujui' bertanggal 01 Okt 2026, mendahului 'Disusun' pada 05 Des 2026.",
    );

    expect(
      localizeCheckFindingDetail(
        uiT,
        "segregation_of_duties",
        "FAT-TP201: Budi Santoso both prepared and approved it.",
      ),
    ).toBe("FAT-TP201: Budi Santoso merangkap menyusun dan menyetujui.");

    expect(
      localizeCheckFindingDetail(
        uiT,
        "out_of_limit_marked_pass",
        "FAT-M-04 records 52 dB(A) against an Acceptance Criterion of <= 50 dB(A) and is marked Pass; it is a failed result to raise as a Deviation.",
      ),
    ).toBe(
      "FAT-M-04 mencatat 52 dB(A) terhadap Kriteria Penerimaan <= 50 dB(A) dan ditandai Lulus; ini adalah hasil gagal yang harus diangkat sebagai Deviasi.",
    );

    expect(
      localizeCheckFindingDetail(
        uiT,
        "failed_result_no_deviation",
        "FAT-M-05 is recorded as failed (75 rpm) and no Deviation is raised.",
      ),
    ).toBe("FAT-M-05 tercatat gagal (75 rpm) dan tidak ada Deviasi yang dibuka.");

    expect(
      localizeCheckFindingDetail(
        uiT,
        "expired_calibration",
        "SAT-TP201: Tachometer T-01 was used on 20 Oct 2026; its calibration was valid until 15 May 2026, so its results lack valid measurement Evidence.",
      ),
    ).toBe(
      "SAT-TP201: Tachometer T-01 digunakan pada 20 Okt 2026; kalibrasinya berlaku hingga 15 Mei 2026, sehingga hasilnya tidak memiliki Bukti pengukuran yang sah.",
    );

    expect(
      localizeCheckFindingDetail(
        uiT,
        "calculation_error",
        "FAT-TP201 FAT-M-08: the mean of the recorded values is 10.55, not the 10.2 stated.",
      ),
    ).toBe(
      "FAT-TP201 FAT-M-08: rata-rata dari nilai yang tercatat adalah 10.55, bukan 10.2 sebagaimana tercantum.",
    );
  });

  it("falls back verbatim on mismatched type, unknown type, or custom prose", () => {
    expect(
      localizeCheckFindingDetail(
        uiT,
        "missing_signature",
        "FAT-TP201: 'Disetujui' has no badge.",
      ),
    ).toBe("FAT-TP201: 'Disetujui' has no badge.");
    expect(
      localizeCheckFindingDetail(
        uiT,
        "inconsistent_data",
        "LLM free-form detail should never be altered.",
      ),
    ).toBe("LLM free-form detail should never be altered.");
  });
});

describe("localizeReasons — draft_rules.py (5 DraftCheckFinding types)", () => {
  const noiseLimit = {
    type: "range" as const,
    min: null,
    max: 60,
    unit: "dB(A)",
    min_exclusive: false,
    max_exclusive: false,
  };

  it("composes Indonesian detail from structured fields + formatPrinted for all 5 draft rule types", () => {
    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "ac_deviates_from_urs",
        test_step: "OQ-03",
        requirement: "URS-TP201-020",
        ac: { ...noiseLimit, max: 65 },
        urs_limit: noiseLimit,
        detail: "OQ-03 accepts at most 65 dB(A), which URS-TP201-020 rejects: it requires at most 60 dB(A).",
      }),
    ).toBe(
      "OQ-03 menerima ≤ 65 dB(A), yang ditolak oleh URS-TP201-020: persyaratannya adalah ≤ 60 dB(A).",
    );

    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "requirement_not_tested",
        row: "URS-TP201-031",
        requirement: "URS-TP201-031",
        detail:
          "The traceability table lists URS-TP201-031 under OQ-21, OQ-22, but the draft has no such Test Step: the requirement is not tested.",
      }),
    ).toBe(
      "Tabel ketertelusuran mencantumkan URS-TP201-031 pada OQ-21, OQ-22, tetapi draf tidak memiliki Langkah Uji tersebut: persyaratan belum diuji.",
    );

    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "ac_outside_documented_capability",
        test_step: "OQ-03",
        requirement: "URS-TP201-001",
        ac: { type: "range", min: 105, max: null, unit: "kN", min_exclusive: false, max_exclusive: false },
        capability: { type: "number", value: 100, unit: "kN" },
        detail:
          "OQ-03 requires at least 105 kN, above the maximum 100 kN the Datasheet DS-TP201 states: the limit may not be reachable.",
      }),
    ).toBe(
      "OQ-03 mensyaratkan ≥ 105 kN, di atas batas maksimum 100 kN yang tercantum di Datasheet DS-TP201: batas ini mungkin tidak dapat dicapai.",
    );

    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "ac_outside_documented_capability",
        test_step: "OQ-04",
        requirement: "URS-TP201-002",
        ac: { type: "range", min: 10, max: 90, unit: "rpm", min_exclusive: false, max_exclusive: false },
        capability: { type: "range", min: 20, max: 80, unit: "rpm", min_exclusive: false, max_exclusive: false },
        detail:
          "OQ-04 requires 10 to 90 rpm, outside the span 20 to 80 rpm the Datasheet DS-TP201 states: the limit may not be reachable.",
      }),
    ).toBe(
      "OQ-04 mensyaratkan 10–90 rpm, di luar rentang 20–80 rpm yang tercantum di Datasheet DS-TP201: batas ini mungkin tidak dapat dicapai.",
    );

    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "ac_outside_documented_capability",
        test_step: "OQ-05",
        requirement: "URS-TP201-003",
        ac: { type: "range", min: null, max: 0.2, unit: "%", min_exclusive: false, max_exclusive: false },
        capability: { type: "range", min: null, max: 0.5, unit: "%", min_exclusive: false, max_exclusive: false },
        detail:
          "OQ-05 requires at most 0.2 %, tighter than the at most 0.5 % accuracy the Datasheet DS-TP201 states: the limit may not be reachable.",
      }),
    ).toBe(
      "OQ-05 mensyaratkan ≤ 0,2 %, lebih ketat daripada akurasi ≤ 0,5 % yang tercantum di Datasheet DS-TP201: batas ini mungkin tidak dapat dicapai.",
    );

    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "unit_error",
        test_step: "OQ-06",
        requirement: "URS-TP201-010",
        ac: { ...noiseLimit, max: 18, unit: "cm" },
        urs_limit: { ...noiseLimit, max: 18, unit: "mm" },
        detail:
          "OQ-06 prints at most 18 cm where URS-TP201-010 says at most 18 mm: the number is the URS number and the unit is off by a factor of 10.",
      }),
    ).toBe(
      "OQ-06 mencantumkan ≤ 18 cm sementara URS-TP201-010 mensyaratkan ≤ 18 mm: angkanya sama dengan angka URS tetapi satuannya meleset sebesar faktor 10.",
    );

    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "unit_error",
        test_step: "OQ-07",
        requirement: "URS-TP201-011",
        ac: { type: "number", value: 300, unit: "m²/jam" },
        urs_limit: { type: "number", value: 300, unit: "m³/jam" },
        detail:
          "OQ-07 prints 300 m²/jam where URS-TP201-011 says 300 m³/jam: the number is the URS number and the unit has other dimensions.",
      }),
    ).toBe(
      "OQ-07 mencantumkan 300 m²/jam sementara URS-TP201-011 mensyaratkan 300 m³/jam: angkanya sama dengan angka URS tetapi satuannya berdimensi lain.",
    );

    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "outdated_reference",
        test_step: "OQ-08",
        requirement: "URS-TP201-020",
        detail:
          "OQ-08 cites SOP-VAL-002 Rev. 1 in its method, but the register holds SOP-VAL-002 at Rev. 2: the citation may be superseded.",
      }),
    ).toBe(
      "OQ-08 mengutip SOP-VAL-002 Rev. 1 pada bagian metode, sedangkan daftar dokumen menyimpan SOP-VAL-002 Rev. 2: acuan ini mungkin sudah kedaluwarsa.",
    );
  });

  it("falls back verbatim when structured fields are missing or template does not match", () => {
    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "ac_deviates_from_urs",
        test_step: "OQ-03",
        requirement: "URS-TP201-020",
        ac: null,
        urs_limit: null,
        detail: "Raw fallback detail",
      }),
    ).toBe("Raw fallback detail");
    expect(
      localizeDraftFindingDetail(uiT, draftT, {
        type: "outdated_reference",
        requirement: "URS-TP201-020",
        detail: "Custom non-matching text",
      }),
    ).toBe("Custom non-matching text");
  });
});

describe("localizeReasons — draft.py not_compared & not_parsed (6 templates)", () => {
  it("localizes all 6 draft.py templates + composite ';' joins without splitting step_names_other", () => {
    expect(localizeNotComparedReason(uiT, "not in the traceability table")).toBe(
      "tidak tercantum dalam tabel ketertelusuran",
    );
    expect(
      localizeNotComparedReason(
        uiT,
        "the Test Step names URS-TP201-009; the traceability table lists it under URS-TP201-002",
      ),
    ).toBe(
      "langkah uji menyebut URS-TP201-009; tabel ketertelusuran mencantumkannya di bawah URS-TP201-002",
    );
    expect(localizeNotComparedReason(uiT, "acceptance criterion: number reads two ways")).toBe(
      "kriteria penerimaan: angka terbaca ganda",
    );
    expect(localizeNotComparedReason(uiT, "acceptance criterion: not read as a limit")).toBe(
      "kriteria penerimaan: tidak terbaca sebagai batas",
    );
    expect(localizeNotComparedReason(uiT, "URS limit: requirement not read from the URS")).toBe(
      "batas URS: persyaratan tidak terbaca dari URS",
    );
    expect(localizeNotComparedReason(uiT, "number reads two ways")).toBe("angka terbaca ganda");
    expect(localizeNotComparedReason(uiT, "not read as a limit")).toBe("tidak terbaca sebagai batas");
    expect(localizeNotComparedReason(uiT, "requirement not read from the URS")).toBe(
      "persyaratan tidak terbaca dari URS",
    );

    expect(
      localizeNotComparedReason(
        uiT,
        "no number; the URS states a two-sided range",
      ),
    ).toBe("tidak ada angka; URS menyatakan rentang dua sisi");

    expect(localizeNotComparedReason(uiT, "alasan tak dikenal")).toBe("alasan tak dikenal");
  });
});

describe("localizeReasons — dictionaries & dropped subjects", () => {
  it("localizes dropped subjects for ai_finding and preserves others", () => {
    expect(localizeDroppedSubject(uiT, "ai_finding", "outdated_reference 1")).toBe(
      "Acuan dokumen dengan revisi lebih lama dari revisi terkini #1",
    );
    expect(localizeDroppedSubject(uiT, "ai_finding", "inconsistent_data 2")).toBe(
      "Data tidak konsisten #2",
    );
    expect(localizeDroppedSubject(uiT, "ai_finding", "ai_review")).toBe("Tinjauan AI");
    expect(localizeDroppedSubject(uiT, "requirement", "URS-TP201-001")).toBe("URS-TP201-001");
    expect(localizeDroppedSubject(uiT, "ai_finding", "unknown_probe 1")).toBe("unknown_probe 1");
  });

  it("localizes docTypes, findingTypes, role slugs, and drop/acceptance flags with verbatim fallback", () => {
    expect(localizeDocType(uiT, "URS")).toBe("URS");
    expect(localizeDocType(uiT, "risk_assessment")).toBe("Penilaian Risiko");
    expect(localizeDocType(uiT, "pump_manual")).toBe("pump_manual");

    expect(localizeFindingType(uiT, "outdated_reference")).toBe(
      "Acuan dokumen dengan revisi lebih lama dari revisi terkini",
    );
    expect(localizeFindingType(uiT, "custom_type")).toBe("custom_type");

    expect(localizeRoleSlug(uiT, "qualification-decider")).toBe("Pemutus");
    expect(localizeRoleSlug(uiT, "qualification-approver")).toBe("Penyetuju");
    expect(localizeRoleSlug(uiT, "qualification-executor")).toBe("Pelaksana");
    expect(localizeRoleSlug(uiT, "qualification-witness")).toBe("Saksi");
    expect(localizeRoleSlug(uiT, "custom-role")).toBe("custom-role");

    expect(localizeDropReason(uiT, "unknown context")).toBe("Konteks referensi tidak dikenal");
    expect(localizeDropReason(uiT, "raw custom reason")).toBe("raw custom reason");
    expect(
      localizeAcceptanceFlag(uiT, "to be set by a human: quote not on the page"),
    ).toBe("kutipan tidak ditemukan di halaman");
  });
});

describe("auditLabels — upload_job actions & PERUBAHAN summary", () => {
  it("localizes all 10 upload_job audit actions and all known audit actions", () => {
    const uploadActions = [
      "draft uploaded",
      "draft upload succeeded",
      "draft upload failed",
      "draft upload interrupted",
      "draft upload cancelled",
      "vault analysis queued",
      "vault analysis succeeded",
      "vault analysis failed",
      "vault analysis interrupted",
      "vault analysis cancelled",
    ];
    for (const action of uploadActions) {
      const localized = localizeAuditAction(auditT, action);
      expect(localized).not.toBe(action);
    }
    for (const action of KNOWN_AUDIT_ACTIONS) {
      expect(localizeAuditAction(auditT, action)).not.toBe(action);
    }
    expect(localizeAuditAction(auditT, "custom_action")).toBe("custom_action");
    expect(localizeAuditRecordType(auditT, "upload_job")).toBe("Pekerjaan Unggahan / Analisis");
    expect(localizeAuditRecordType(auditT, "unknown_record")).toBe("unknown_record");
  });

  it("summarizes old_value / new_value in Indonesian and preserves unknown keys verbatim", () => {
    expect(
      summarizeAuditChange(
        auditT,
        { status: "running" },
        {
          status: "succeeded",
          equipment: "TP-201",
          sha256: "deadbeef",
        },
        "—",
      ),
    ).toBe("status: Sedang berjalan → Selesai; peralatan: — → TP-201");

    expect(
      summarizeAuditChange(
        auditT,
        null,
        { sha256: "abc123", equipment: "TP-201", job_kind: "vault_analysis" },
        "—",
      ),
    ).toBe("peralatan: TP-201, jenis: Analisis Dokumen Acuan");

    expect(summarizeAuditChange(auditT, { custom_key: "foo" }, { custom_key: "bar" }, "—")).toBe(
      "custom_key: foo → bar",
    );
  });
});
