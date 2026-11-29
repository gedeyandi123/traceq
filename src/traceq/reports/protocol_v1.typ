#let data = json(bytes(sys.inputs.at("snapshot")))

#set page(
  paper: "a4",
  margin: (x: 16mm, y: 18mm),
  footer: context [
    #set text(font: "Libertinus Serif", size: 8pt, fill: luma(90))
    #grid(
      columns: (1fr, auto),
      [TraceQ — Protokol Kualifikasi Disetujui (IQ/OQ) | #data.equipment | Protokol \##data.protocol_id],
      [Halaman #counter(page).display() dari #counter(page).final().first()],
    )
  ],
)

#set text(font: "Libertinus Serif", size: 9pt, fill: luma(25))
#set heading(numbering: "1.")
#show raw: set text(font: "DejaVu Sans Mono", size: 7.5pt)

// Header dokumen
#block(
  width: 100%,
  inset: 10pt,
  fill: luma(246),
  stroke: 0.75pt + luma(190),
  radius: 3pt,
)[
  #text(size: 14pt, weight: "bold")[Protokol Kualifikasi Peralatan Disetujui (IQ/OQ)]
  #v(4pt)
  #grid(
    columns: (auto, 1fr, auto, 1fr),
    gutter: 6pt,
    [*Peralatan:*], [#data.equipment],
    [*ID Run:*], [#raw(data.run_id)],
    [*ID Protokol:*], [Protokol \##data.protocol_id],
    [*Status:*], [*#data.status_label*],
    [*Waktu Pengajuan (UTC):*], [#raw(data.submitted_at)],
    [*Waktu Persetujuan (UTC):*], [#raw(data.approved_at)],
    [*Hash Pengajuan (SHA-256):*], grid.cell(colspan: 3, [#raw(data.submission_hash)]),
    ..if data.draft_source != none {
      (
        [*Sumber Draf (Salinan v2):*],
        grid.cell(colspan: 3, [
          #raw(data.draft_source.doc) rev #data.draft_source.rev · run #raw(data.draft_source.run_id) \
          SHA-256 Draf: #raw(data.draft_source.sha256)
        ]),
      )
    },
  )
]

#v(6pt)

// Blok Kepatuhan & Tanda Tangan Elektronik (ADR 0007)
#block(
  width: 100%,
  inset: 8pt,
  fill: luma(250),
  stroke: (left: 2.5pt + luma(80), rest: 0.5pt + luma(210)),
)[
  #text(size: 8.5pt)[
    *Blok Tanda Tangan & Batasan (ADR 0007):* \
    1. *Penyusun (`prepared`):* #data.preparer_name (#raw(data.preparer_subject)) — #data.preparer_issuer
    #if data.prepared_signature != none [
      \ #h(10pt) Label: #data.prepared_signature.label
      \ #h(10pt) Hash Konten Terikat: #raw(data.prepared_signature.content_hash) | Auth Time (UTC): #raw(data.prepared_signature.auth_time) | Waktu Tanda Tangan (UTC): #raw(data.prepared_signature.signed_at)
      \ #h(10pt) Verifikasi Hash: #if data.prepared_signature.hash_verified == true [Hash cocok — terikat pada isi Protokol ini] else if data.prepared_signature.hash_verified == false [*Hash tidak cocok — tanda tangan ini TIDAK terikat pada isi Protokol ini*]
    ] \
    2. *Penyetuju (`approved`):* #data.approver_name (#raw(data.approver_subject)) — #data.approver_issuer
    #if data.approved_signature != none [
      \ #h(10pt) Label: #data.approved_signature.label
      \ #h(10pt) Penandatangan: #data.approved_signature.signer_name (#raw(data.approved_signature.signer_subject)) — #data.approved_signature.signer_issuer
      \ #h(10pt) Hash Konten Terikat: #raw(data.approved_signature.content_hash) | Auth Time (UTC): #raw(data.approved_signature.auth_time) | Waktu Tanda Tangan (UTC): #raw(data.approved_signature.signed_at)
      \ #h(10pt) Verifikasi Hash: #if data.approved_signature.hash_verified == true [Hash cocok — terikat pada isi Protokol ini] else if data.approved_signature.hash_verified == false [*Hash tidak cocok — tanda tangan ini TIDAK terikat pada isi Protokol ini*]
    ] else [
      \ #h(10pt) Status Persetujuan: #data.approval_note
    ]
  ]
]

= Baris Protokol (Sesuai Urutan Salinan Beku)

#if data.rows.len() == 0 [
  _Tidak ada baris persyaratan pada salinan beku protokol ini._
] else [
  #{
    set text(size: 8pt)
    table(
      columns: (1.05fr, 1.45fr, 0.8fr, 0.75fr, 0.5fr, 1.45fr, 1.05fr),
      inset: 4.5pt,
      stroke: 0.5pt + luma(190),
      fill: (x, y) => if y == 0 { luma(236) },
      [*ID Persyaratan*],
      [*Teks Persyaratan*],
      [*Sumber Baris*],
      [*Tahap*],
      [*Wajib Saksi*],
      [*Metode & Instrumen*],
      [*Kriteria Penerimaan*],
      ..data.rows.map(r => {
        let method_cell = if r.kind == "vendor_reference" [
          #if r.evidence.len() > 0 [
            *Bukti Vendor:* \
            #for ev in r.evidence [
              • #ev \
            ]
          ] else [
            \-
          ]
        ] else [
          #if r.description != none [*Langkah:* #r.description \ ]
          #if r.method != none [*Metode:* #r.method \ ]
          *Instrumen:* #if r.instrument != none { r.instrument } else { "Tidak disebut" }
        ]
        (
          [#raw(r.requirement)],
          [#r.text],
          [#r.source_label],
          [#r.stage_label],
          [#if r.witness_required { "Ya" } else { "Tidak" }],
          method_cell,
          [#if r.acceptance_text != none { r.acceptance_text } else { "-" }],
        )
      }).flatten(),
    )
  }
]

#if data.missed_numbers.len() > 0 [
  = Ringkasan Nomor Persyaratan Terlewat
  #{
    set text(size: 8pt)
    table(
      columns: (1fr, 0.9fr, 0.45fr, 1.15fr, 1.6fr, 0.9fr),
      inset: 4.5pt,
      stroke: 0.5pt + luma(190),
      fill: (x, y) => if y == 0 { luma(236) },
      [*Nomor*], [*Dokumen*], [*Hlm.*], [*Disposisi*], [*Justifikasi*], [*Diputuskan oleh*],
      ..data.missed_numbers.map(m => (
        [#raw(m.number)],
        [#raw(m.doc) rev #m.rev],
        [#m.page],
        [#m.disposition_kind],
        [#m.justification],
        [#m.decided_by],
      )).flatten(),
    )
  }
]

#if data.draft_source != none [
  = Ringkasan Pemetaan & Penyaringan Langkah Draf (Salinan v2)
  #if data.draft_source.mapped_steps.len() == 0 and data.draft_source.dropped_steps.len() == 0 [
    _Tidak ada langkah draf yang dipetakan secara manual atau dibuang._
  ] else [
    #if data.draft_source.mapped_steps.len() > 0 [
      *Langkah Draf Dipetakan:*
      #for item in data.draft_source.mapped_steps [
        \ • #item
      ]
      #v(4pt)
    ]
    #if data.draft_source.dropped_steps.len() > 0 [
      *Langkah Draf Dibuang / Ditolak:*
      #for item in data.draft_source.dropped_steps [
        \ • #item
      ]
    ]
  ]
  #v(4pt)
  _Catatan (dev only): jalur penyusunan protokol dari draf bersifat hanya pengembangan dan menunggu validasi praktisi (\#245)._
]

#block(breakable: false)[
  = Tanda Tangan Basah Opsional (Pelaksanaan Hibrida — CPOB 2024 Bab 10.1 & Aneks 7 §8)
  #text(size: 8pt, fill: luma(80))[
    Tabel berikut bersifat opsional untuk pelaksanaan hibrida di lapangan (CPOB 2024 Bab 10.1 & Aneks 7 §8); catatan tanda tangan di TraceQ tercantum pada blok tanda tangan & batasan di atas.
  ]
  #v(4pt)
  #table(
    columns: (1fr, 1.3fr, 1.1fr, 1.3fr, 0.9fr),
    inset: (x: 6pt, y: 7pt),
    stroke: 0.5pt + luma(170),
    fill: (x, y) => if y == 0 { luma(236) },
    [*Peran*], [*Nama*], [*Jabatan*], [*Tanda Tangan*], [*Tanggal*],
    [*Disusun oleh*], [#v(14pt)], [], [], [],
    [*Ditinjau oleh*], [#v(14pt)], [], [], [],
    [*Disetujui oleh*], [#v(14pt)], [], [], [],
  )
]
