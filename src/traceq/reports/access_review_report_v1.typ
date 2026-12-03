#let data = json(bytes(sys.inputs.at("snapshot")))

#set page(
  paper: "a4",
  margin: (x: 16mm, y: 18mm),
  footer: context [
    #set text(font: "Libertinus Serif", size: 8pt, fill: luma(90))
    #grid(
      columns: (1fr, auto),
      [TraceQ — Laporan Tinjauan Akses Pengguna | #raw(data.from_at) s.d. #raw(data.to_at)],
      [Halaman #counter(page).display() dari #counter(page).final().first()],
    )
  ],
)

#set text(font: "Libertinus Serif", size: 9.5pt, fill: luma(25))
#set heading(numbering: "1.")
#show raw: set text(font: "DejaVu Sans Mono", size: 8pt)

#let conflict_label(k) = {
  if k == "simultaneous" { "Simultan" }
  else if k == "in_period_role_change" { "Perubahan Peran dalam Periode" }
  else { k }
}

#let source_label(s) = {
  if s == "jwt_observation" { "Observasi JWT" }
  else if s == "idp_roster" { "Daftar IdP" }
  else if s == "jwt_and_idp_roster" { "Observasi JWT & Daftar IdP" }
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
  #text(size: 15pt, weight: "bold")[Laporan Tinjauan Akses Pengguna Periodik (Access Review)]
  #v(4pt)
  #grid(
    columns: (auto, 1fr, auto, 1fr),
    gutter: 6pt,
    [*Periode Awal (UTC):*], [#raw(data.from_at)],
    [*Periode Akhir (UTC):*], [#raw(data.to_at)],
    [*Peninjau:*], [#data.reviewer_name (#raw(data.reviewer_subject))],
    [*Dibuat (UTC):*], [#raw(data.generated_at)],
  )
]

#v(6pt)

// ADR 0007 Posture & Electronic Signature Block
#block(
  width: 100%,
  inset: 8pt,
  fill: luma(250),
  stroke: (left: 2.5pt + luma(80), rest: 0.5pt + luma(210)),
)[
  #text(size: 8.5pt)[
    *Catatan Tata Kelola & Tanda Tangan Elektronik (ADR 0007):* \
    1. *Status Tinjauan:* #data.approval_note \
    2. *Postur Rekonsiliasi IdP:* #data.reconciliation_posture \
    3. *Catatan Peninjau:* #if data.review_note != none { data.review_note } else { "-" }
    #if data.electronic_signature != none [
      \
      4. *Penandatangan:* #data.electronic_signature.signer_name (#raw(data.electronic_signature.signer_subject)) — #data.electronic_signature.signer_issuer \
      5. *Makna Tanda Tangan:* #raw(data.electronic_signature.signature_meaning) | *Auth Time (UTC):* #raw(data.electronic_signature.auth_time) | *Waktu Tanda Tangan (UTC):* #raw(data.electronic_signature.signed_at) \
      6. *Hash Konten Terikat:* #raw(data.electronic_signature.content_hash)
    ]
  ]
]

= Ringkasan Periode & Rekonsiliasi IdP

#let c = data.counts

#table(
  columns: (2fr, 1fr, 2fr, 1fr),
  inset: 5pt,
  stroke: 0.5pt + luma(190),
  fill: (x, y) => if y == 0 { luma(236) },
  [*Indikator*], [*Jumlah*], [*Indikator*], [*Jumlah*],
  [Pengguna Manusia Teramati / Terdaftar], [#c.human_principals],
  [Aktor Sistem & CLI], [#c.system_actors],
  [Konflik SoD Simultan], [#c.simultaneous_sod_conflicts],
  [Konflik SoD Perubahan Peran], [#c.role_change_sod_conflicts],
  [Akun Aktif Tanpa Aktivitas (Dormant)], [#c.dormant_principals],
  [Akun Nonaktif dengan Aktivitas], [#c.disabled_with_activity],
  [Ketidakcocokan Peran (JWT vs IdP)], [#c.role_mismatches],
  [Pengguna Tidak Ada di Daftar IdP], [#c.unmatched_in_roster],
  [Total Aksi Audit], [#c.total_audit_actions],
  [Tanda Tangan OIDC / Demo], [#c.total_signatures_oidc / #c.total_signatures_demo],
)

#if data.roster != none [
  #v(4pt)
  #block(
    width: 100%,
    inset: 7pt,
    fill: luma(248),
    stroke: 0.5pt + luma(200),
    radius: 2pt,
  )[
    #text(size: 8.5pt)[
      *Lampiran Daftar IdP:* Issuer #raw(data.roster.issuer) | Diekspor (UTC): #raw(data.roster.exported_at) | Pengguna: #data.roster.user_count \
      *SHA-256 Daftar:* #raw(data.roster.roster_sha256)
      #if data.roster.stale [
        \ *Peringatan Kesegaran Daftar:* Basi / di luar periode — #if data.roster.stale_reason != none { data.roster.stale_reason } else { "periksa waktu ekspor IdP" }
      ]
    ]
  ]
]

= Temuan Konflik Pemisahan Tugas (SoD)

#let sim_findings = data.sod_findings.filter(f => f.conflict_kind == "simultaneous")
#let chg_findings = data.sod_findings.filter(f => f.conflict_kind == "in_period_role_change")

== Konflik Simultan
#if sim_findings.len() == 0 [
  _Tidak ada konflik pemisahan tugas simultan pada periode ini._
] else [
  #{
    set text(size: 8pt)
    table(
      columns: (1.4fr, 1.3fr, 1.3fr, 1fr, 1.1fr),
      inset: 4.5pt,
      stroke: 0.5pt + luma(190),
      fill: (x, y) => if y == 0 { luma(236) },
      [*Pengguna*], [*Peran A*], [*Peran B*], [*Sumber*], [*Terdeteksi (UTC)*],
      ..sim_findings.map(f => (
        [#f.display_name \ #raw(f.subject)],
        [#raw(f.role_a)],
        [#raw(f.role_b)],
        [#source_label(f.source)],
        [#if f.last_detected_at != none { raw(f.last_detected_at) } else { "-" }],
      )).flatten(),
    )
  }
]

== Konflik Perubahan Peran dalam Periode
#if chg_findings.len() == 0 [
  _Tidak ada konflik pemisahan tugas akibat perubahan peran dalam periode ini._
] else [
  #{
    set text(size: 8pt)
    table(
      columns: (1.4fr, 1.3fr, 1.3fr, 1fr, 1.1fr),
      inset: 4.5pt,
      stroke: 0.5pt + luma(190),
      fill: (x, y) => if y == 0 { luma(236) },
      [*Pengguna*], [*Peran A*], [*Peran B*], [*Sumber*], [*Rentang Terdeteksi (UTC)*],
      ..chg_findings.map(f => (
        [#f.display_name \ #raw(f.subject)],
        [#raw(f.role_a)],
        [#raw(f.role_b)],
        [#source_label(f.source)],
        [#if f.first_detected_at != none { raw(f.first_detected_at) } else { "-" } s.d. #if f.last_detected_at != none { raw(f.last_detected_at) } else { "-" }],
      )).flatten(),
    )
  }
]

= Daftar Pengguna Manusia & Aktivitas

#if data.principals.len() == 0 [
  _Tidak ada aktivitas atau observasi pengguna manusia pada periode ini._
] else [
  #{
    set text(size: 7.5pt)
    table(
      columns: (1.3fr, 1.2fr, 1.1fr, 0.7fr, 0.8fr, 1.2fr),
      inset: 4pt,
      stroke: 0.5pt + luma(190),
      fill: (x, y) => if y == 0 { luma(236) },
      [*Pengguna & Subject*], [*Peran JWT Teramati*], [*Peran IdP & Status*], [*Aksi Audit*], [*TTD OIDC / Demo*], [*Penanda & Waktu Terakhir*],
      ..data.principals.map(p => {
        let flags = ()
        if p.dormant { flags.push("Dormant") }
        if p.disabled_with_activity { flags.push("Nonaktif Beraktivitas") }
        if p.role_mismatch { flags.push("Peran Tidak Cocok") }
        if p.unmatched_in_roster { flags.push("Tidak di Daftar IdP") }
        let idp_cell = if not p.in_idp_roster [
          \-
        ] else [
          #if p.idp_roles != none and p.idp_roles.len() > 0 { p.idp_roles.join(", ") } else { "(kosong)" }
          \ Status: #if p.idp_enabled == true { "Aktif" } else if p.idp_enabled == false { "Nonaktif" } else { "-" }
        ]
        (
          [#p.display_name \ #raw(p.subject) \ #raw(p.issuer)],
          [#if p.observed_roles.len() > 0 { p.observed_roles.join(", ") } else { "-" }],
          idp_cell,
          [#p.audit_actions],
          [#p.signatures_oidc / #p.signatures_demo],
          [#if flags.len() > 0 { flags.join("; ") } else { "Normal" } \ #if p.last_seen != none { raw(p.last_seen) } else { "-" }],
        )
      }).flatten(),
    )
  }
]

= Aktor Sistem & CLI

#if data.system_actors.len() == 0 [
  _Tidak ada aktivitas aktor sistem atau CLI pada periode ini._
] else [
  #{
    set text(size: 8pt)
    table(
      columns: (1.5fr, 1fr, 0.8fr, 1.3fr, 1.3fr),
      inset: 4.5pt,
      stroke: 0.5pt + luma(190),
      fill: (x, y) => if y == 0 { luma(236) },
      [*Aktor Sistem*], [*Issuer*], [*Aksi Audit*], [*Pertama Terlihat (UTC)*], [*Terakhir Terlihat (UTC)*],
      ..data.system_actors.map(a => (
        [#a.display_name \ #raw(a.subject)],
        [#raw(a.issuer)],
        [#a.audit_actions],
        [#if a.first_seen != none { raw(a.first_seen) } else { "-" }],
        [#if a.last_seen != none { raw(a.last_seen) } else { "-" }],
      )).flatten(),
    )
  }
]
