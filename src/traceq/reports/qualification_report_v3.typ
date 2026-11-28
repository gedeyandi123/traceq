#let data = json(bytes(sys.inputs.at("snapshot")))

#set page(
  paper: "a4",
  margin: (x: 16mm, y: 18mm),
  footer: context [
    #set text(font: "Libertinus Serif", size: 8pt, fill: luma(90))
    #grid(
      columns: (1fr, auto),
      [TraceQ — Laporan Kualifikasi (IQ/OQ) | #data.equipment | Revisi #data.revision_number],
      [Halaman #counter(page).display() dari #counter(page).final().first()],
    )
  ],
)

#set text(font: "Libertinus Serif", size: 9.5pt, fill: luma(25))
#set heading(numbering: "1.")
#show raw: set text(font: "DejaVu Sans Mono", size: 8pt)

#let conclusion_label(c) = {
  if c == "qualified" { "Memenuhi Syarat (Qualified)" }
  else if c == "qualified_with_deviations" { "Memenuhi Syarat dengan Deviasi (Qualified with Deviations)" }
  else if c == "not_qualified" { "Tidak Memenuhi Syarat (Not Qualified)" }
  else { c }
}

#let verdict_label(v) = {
  if v == "pass" { "Lulus" }
  else if v == "fail" { "Gagal" }
  else if v == none { "-" }
  else { v }
}

#let cause_label(c) = {
  if c == "failed" { "Hasil Gagal" }
  else if c == "no_calibrated_instrument" { "Tanpa Instrumen Terkalibrasi" }
  else if c == "manual" { "Manual" }
  else { c }
}

#let class_label(c) = {
  if c == "minor" { "Minor" }
  else if c == "major" { "Major" }
  else if c == "critical" { "Kritis (Critical)" }
  else if c == none { "-" }
  else { c }
}

#let dev_status_label(s) = {
  if s == "open" { "Terbuka" }
  else if s == "submitted" { "Diajukan" }
  else if s == "closed" { "Ditutup" }
  else { s }
}

// Header
#block(
  width: 100%,
  inset: 10pt,
  fill: luma(246),
  stroke: 0.75pt + luma(190),
  radius: 3pt,
)[
  #text(size: 15pt, weight: "bold")[Laporan Kualifikasi Peralatan (Qualification Report)]
  #v(4pt)
  #grid(
    columns: (auto, 1fr, auto, 1fr),
    gutter: 6pt,
    [*Peralatan:*], [#data.equipment],
    [*ID Run:*], [#raw(data.run_id)],
    [*Protokol / Eksekusi:*], [Protokol \##data.protocol_id / Eksekusi \##data.execution_id],
    [*Revisi Laporan:*], [Revisi #data.revision_number],
    [*Kesimpulan Teknis:*], [*#conclusion_label(data.technical_conclusion)*],
    [*Dibuat (UTC):*], [#raw(data.generated_at)],
  )
]

#v(6pt)

// ADR 0007 Compliance & Signature Block
#block(
  width: 100%,
  inset: 8pt,
  fill: luma(250),
  stroke: (left: 2.5pt + luma(80), rest: 0.5pt + luma(210)),
)[
  #text(size: 8.5pt)[
    *Catatan Kepatuhan (ADR 0007):* \
    1. *Status Persetujuan:* #data.approval_note \
    2. *Hash Protokol Disetujui:* #raw(data.protocol_submission_hash) \
    3. *Hash Salinan Eksekusi:* #raw(data.execution_copy_hash)
    #if data.electronic_signature != none [
      \
      4. *Penandatangan:* #data.electronic_signature.signer_name (#raw(data.electronic_signature.signer_subject)) — #data.electronic_signature.signer_issuer \
      5. *Makna Tanda Tangan:* #raw(data.electronic_signature.signature_meaning) | *Auth Time (UTC):* #raw(data.electronic_signature.auth_time) | *Waktu Tanda Tangan (UTC):* #raw(data.electronic_signature.signed_at) \
      6. *Hash Konten Terikat:* #raw(data.electronic_signature.content_hash)
    ]
  ]
]

= Ringkasan Eksekusi & Persetujuan

#let c = data.counts

#table(
  columns: (2fr, 1fr, 1fr, 1fr),
  inset: 5pt,
  stroke: 0.5pt + luma(190),
  fill: (x, y) => if y == 0 { luma(236) },
  [*Tahap / Kategori*], [*Total*], [*Lulus*], [*Gagal*],
  [IQ (Installation Qualification)], [#c.iq_total], [#c.iq_passed], [#c.iq_failed],
  [OQ (Operational Qualification)], [#c.oq_total], [#c.oq_passed], [#c.oq_failed],
  [IQ/OQ (Belum Dipisah)], [#c.unsplit_total], [#c.unsplit_passed], [#c.unsplit_failed],
  [Referensi Vendor], [#c.vendor_reference_count], [-], [-],
)

#v(4pt)
#grid(
  columns: (auto, 1fr),
  gutter: 6pt,
  [*Diselesaikan oleh:*], [#data.completer_name (#raw(data.completed_at))],
  [*Disetujui oleh:*], [#data.approver_name (#raw(data.approver_subject))],
  [*Total Deviasi:*], [#c.total_deviations],
  [*Catatan Kesimpulan:*], [#if data.conclusion_note != none { data.conclusion_note } else { "-" }],
  [*Rekualifikasi Berikutnya:*], [#if data.next_requalification_date != none { raw(data.next_requalification_date) } else { "-" }],
)

= Rincian Persyaratan & Hasil Pengujian

#if data.rows.len() == 0 [
  _Tidak ada baris persyaratan pada eksekusi ini._
] else [
  #{
    set text(size: 8pt)
    table(
      columns: (0.8fr, 1.85fr, 0.7fr, 1.45fr, 1.35fr, 0.75fr),
      inset: 4.5pt,
      stroke: 0.5pt + luma(190),
      fill: (x, y) => if y == 0 { luma(236) },
      [*ID*], [*Persyaratan & Kriteria Penerimaan*], [*Tahap*], [*Hasil & Nilai Teramati*], [*Instrumen & Referensi Bukti*], [*Saksi*],
      ..data.rows.map(r => {
        let acc = r.at("acceptance_text", default: none)
        let obs = r.at("observed_text", default: none)
        let insts = r.at("instruments", default: ())
        let evs = r.at("evidence", default: ())
        let req_cell = [
          #r.text
          #if acc != none [ \ *Kriteria:* #acc ]
        ]
        let res_cell = if r.kind == "vendor_reference" [
          Referensi Vendor
        ] else [
          *#verdict_label(r.latest_verdict)* (#r.attempt_count percobaan)
          #if obs != none [ \ *Teramati:* #obs ]
        ]
        let inst_cell = if r.kind == "vendor_reference" [
          \-
        ] else [
          #if insts.len() > 0 [
            *Instrumen:* #insts.join(", ")
          ] else [
            *Instrumen:* -
          ]
          #if evs.len() > 0 [
            \ *Bukti:* #evs.join(", ")
          ] else [
            \ *Bukti:* -
          ]
        ]
        (
          [#raw(r.requirement)],
          req_cell,
          [#r.stage_label],
          res_cell,
          inst_cell,
          [#if r.witness_names.len() > 0 { r.witness_names.join(", ") } else if r.witness_required { "Wajib" } else { "-" }],
        )
      }).flatten(),
    )
  }
]

= Ringkasan Deviasi, Investigasi & CAPA

#if data.deviations.len() == 0 [
  _Tidak ada deviasi yang tercatat pada eksekusi ini._
] else [
  #for d in data.deviations {
    let rc = d.at("investigation_root_cause", default: none)
    let imp = d.at("investigation_impact", default: none)
    let capa = d.at("capa", default: none)
    block(
      width: 100%,
      inset: 7pt,
      below: 6pt,
      breakable: false,
      stroke: 0.5pt + luma(190),
      radius: 2pt,
    )[
      #text(size: 8.5pt)[
        *Deviasi \##d.deviation_number*
        #if d.requirement != none [ | *Persyaratan:* #raw(d.requirement)]
        | *Penyebab:* #cause_label(d.cause)
        | *Kelas:* #class_label(d.deviation_class)
        | *Status:* #dev_status_label(d.status)
        \ *Deskripsi:* #d.description
        #if rc != none and imp != none [
          \ *Akar Masalah:* #rc
          \ *Dampak:* #imp
        ] else if rc != none [
          \ *Investigasi (Akar Masalah & Dampak):* #rc
        ] else if imp != none [
          \ *Dampak:* #imp
        ]
        \ *CAPA:* #if capa != none { capa } else { "-" }
      ]
    ]
  }
]
