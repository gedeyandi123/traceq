# Panduan Menyeluruh Sistem TraceQ (Walkthrough & Pegangan Gladi)

Panduan ringkas berbahasa Indonesia yang menjelaskan gambaran besar TraceQ secara utuh — mulai dari nilai guna, pembagian tugas **AI vs. kode deterministik**, peta navigasi dan 5 persona, alur otomatis **Pipeline "Jalankan Analisis" (Tahap 1–5)**, alur **Kerja Manusia (Tahap 1–5)** hingga **Audit Trail**, serta evaluasi jujur kesiapan gladi dibanding pabrik sungguhan.

> **Peta SSOT terkait (jangan diduplikasi):**
> - Langkah teknis menyalakan demo & kasus uji `K1–K84`: [`docs/demo-runbook.md`](demo-runbook.md)
> - Naskah presentasi 30 menit & jawaban siap praktisi (`J1–J6`): [`docs/review/practitioner-session-pack.md`](review/practitioner-session-pack.md)
> - Celah & kesiapan pabrik sungguhan: [`docs/pilot-readiness.md`](pilot-readiness.md)
> - Keputusan arsitektur (ADR 0001–0014): [`docs/adr/`](adr/)

---

## 1. Nilai Guna Inti, Posisi Regulasi & Batas Klaim Demo

- **Masalah yang diselesaikan:** Menyatukan dokumen kualifikasi peralatan farmasi (URS, VMP, SOP, VA, RA, DQ, Datasheet, FDS, FAT, SAT, Sertifikat Kalibrasi/Material) dalam satu ruang kerja ketertelusuran dengan tautan bukti yang membuka PDF asli tepat di halamannya (`PdfCitationModal`).
- **Posisi Regulasi ([ADR 0009](adr/0009-non-critical-human-in-the-loop-under-draft-annex-22.md)):** TraceQ diposisikan sebagai **alat bantu non-kritis berbasis *human-in-the-loop*** sesuai draf **EU GMP Annex 22 (Juli 2025)** dan **CPOB Annex 7 (PerBPOM 7/2024)**. Klaim resminya adalah *"dirancang mengacu pada draf Annex 22 & Annex 11; naskah final menunggu terbit"*.
- **3 Lapisan Anti-Halusinasi:**
  1. **AI hanya memberi saran (*advisory*):** Seluruh usulan dimulai dari status *Belum diputuskan* dan wajib diputuskan manusia (anti-*automation bias*).
  2. **Citation Check (kode deterministik):** Klaim AI otomatis dibuang jika kutipan tidak ada persis di halaman dokumen atau skor OCR di bawah `0.9`.
  3. **Tab *Yang Tidak Dimasukkan*:** Menampilkan secara transparan klaim yang dibuang, kriteria penerimaan yang diserahkan ke manusia, dan teks URS yang tidak dikutip.
- **Yang TIDAK boleh diklaim saat demo ([`docs/demo-runbook.md`](demo-runbook.md) §1):**
  - Jangan mengklaim *"hemat waktu / hemat putaran"* atau *"sudah GMP compliant"*.
  - Tiga jenis temuan baru draf OQ (`ac_outside_documented_capability`, `unit_error`, `outdated_reference`) wajib berlabel *"Belum ditinjau praktisi"*.
  - Biaya live demo adalah **`$0`** (angka `0,039 USD` di layar eval adalah biaya historis saat rekaman `haiku-r11` dibuat).

---

## 2. Di Mana AI Digunakan vs. Kode Deterministik — dan Mengapa Harus Pakai AI?

Prinsip inti ([ADR 0002](adr/0002-ai-advisory-only.md) & [ADR 0013](adr/0013-execution-results-judged-by-code-deviations-opened-by-code.md)): **AI hanya dipakai untuk membaca dokumen tak terstruktur dan memberi usulan; seluruh penilaian kritis, kepatuhan, lulus/gagal, pemisahan tugas, dan pencatatan resmi 100% dikerjakan kode deterministik + keputusan manusia.**

| Bagian Sistem | Pakai AI (LLM)? | Apa yang Dikerjakan | Mengapa AI Dibutuhkan / Mengapa Harus Deterministik |
|---|---|---|---|
| **Ingest & OCR** (Tahap 1) | **Tidak** | Baca PDF digital (`Docling`), Excel (`openpyxl`), scan (`RapidOCR` lokal CPU) | Ekstraksi teks & skor OCR harus deterministik dan `$0` tanpa mengirim gambar ke LLM |
| **Bedah URS & Fakta Vendor** (Tahap 2: `SEGMENT`, `EXTRACT`, `FACTS`, `ASSESSMENT`) | **Ya (AI)** | Pecah kalimat URS, ambil target nilai, ekstrak fakta FAT/SAT/DS/MTC/VA/RA | Tata letak tabel, istilah, dan format dokumen tiap vendor berbeda-beda; regex/parser kaku akan patah |
| **Pencocokan Bukti & Transport** (Tahap 2: `LINK`, `TRANSPORT`) | **Ya (AI)** | Usulkan kaitan bukti vendor ke syarat URS & nilai apakah FAT-saja sensitif transportasi | Membutuhkan pemahaman makna teknis lintas-dokumen (misal `120.000 tablet/jam` vs `throughput 122.400 tab/hr`) |
| **Citation Check & Kelas Cakupan** (Tahap 2) | **Tidak (Kode)** | Cek kutipan verbatim di halaman + skor OCR ≥ `0.9`; tentukan kelas cakupan lewat `coverage.py` | Mencegah halusinasi AI dan menjamin aturan status cakupan konsisten 100% |
| **Pra-Tinjauan** (Tahap 3: `REQUIRED`, `RULES`, `RECORD`, `AI_REVIEW`, `DRAFT_PROMPT`) | **Hibrida** | AI membaca isi VMP/SOP/rekaman & PDF draf OQ; **Kode** jalankan aturan deterministik (`check`); AI usulkan ketidakkonsistenan semantik (`ai`) | Aturan wajib (dokumen hilang, kalibrasi) harus deterministik; konflik makna lintas-dokumen (misal tooling EU D vs EU B) butuh pemahaman konteks AI |
| **Rancangan Langkah Uji** (Tahap 4: `DRAFT`) | **Ya (AI)** | Menyusun draf awal narasi langkah uji untuk syarat yang belum *Dicakup vendor* | Membantu engineer tidak mulai dari kosong; angka kriteria tidak boleh dikarang (tanpa kutipan → *"Harus ditetapkan oleh manusia"*) |
| **Seluruh Alur Kerja Manusia** (Keputusan, Diff, Protokol, Eksekusi Lulus/Gagal, Deviasi, SoD, TTE, PDF, Audit Trail) | **Tidak (100% Kode)** | Validasi alasan, diff ronde, SHA-256, `409 pinned_behind`, penilaian eksak tanpa pembulatan, cek kalibrasi UTC, 4-way SoD, TTE, Typst PDF, Audit Trail | Draf **EU GMP Annex 22** melarang LLM pada keputusan GMP kritis; kepatuhan, lulus/gagal, dan integritas data wajib 100% deterministik & dapat diaudit |

---

## 3. Peta 5 Persona, Pemisahan Tugas (SoD) & Navigasi 3+1

### 5 Persona (Ditegakkan di API, Bukan Sekadar Menyembunyikan Tombol)

| Persona | Peran | Wewenang Utama | Penolakan Server (API) |
|---|---|---|---|
| **Ayu Kartika Sari** | Pemutus & Pelaksana | Unggah, putuskan Matriks/Temuan, susun & ajukan Protokol, catat Eksekusi, investigasi & ajukan Deviasi | Setujui Protokol (`403`), Konfirmasi Saksi (`403`), Tutup Deviasi / Terbitkan Laporan (`403`) |
| **Bima Arya Nugraha** | Pemutus & Pelaksana (Pemutus Kedua) | Sama seperti Ayu; dipakai untuk memperagakan **"Putuskan ulang"** (wajib alasan, keputusan Ayu tetap tersimpan) | Sama seperti Ayu (`403`) |
| **Dewi Anggraini Lestari** | QA Approver (Penyetuju) | Setujui / Kembalikan Protokol, Kembalikan / Tutup Deviasi, Terbitkan Laporan Kualifikasi | Putuskan Matriks/Temuan (`403`), Eksekusi (`403`), atau menyetujui jika pernah terlibat (**SoD `409`**) |
| **Eko Prasetyo Wijaya** | Saksi (*Witness*) | Konfirmasi hasil percobaan langkah uji sebagai Saksi | Catat hasil / putuskan Matriks / Setujui Protokol (`403`) |
| **Citra Maharani Putri** | Baca Saja (*Read-only*) | Melihat semua layar, mengunduh PDF laporan, meninjau `/audit` | Seluruh aksi tulis ditolak **`403`** (tanpa token ditolak **`401`**) |

### Peta Navigasi Sederhana (Meringkas 11 Menu Sidebar)

1. **PERIKSA:** Dokumen Acuan → **Matriks** (prioritas tampilan nilai teramati: *Gagal > Ambigu > Lulus*) → **Temuan Pra-Tinjauan** → *(Opsional)* **Draf Protokol & Dokumen/Ronde**.
2. **SAHKAN:** **Protokol (disusun di TraceQ)** (Ayu ajukan → Dewi setujui → lencana *"Hash cocok"* + PDF Protokol Disetujui).
3. **JALANKAN:** **Eksekusi & Deviasi** (Ayu/Bima isi hasil + Eko saksi + Dewi tutup deviasi) → **Laporan Kualifikasi** (Dewi terbitkan PDF `v3.0.0`) & **Daftar Equipment** (`/equipment`).
4. **RUANG BUKTI *(bukan langkah kerja)*:** *Yang Tidak Dimasukkan*, *Hasil Evaluasi*, dan **Audit Trail** (`/audit`).

---

## 4. Alur Otomatis: Pipeline "Jalankan Analisis" (Tahap 1–5)

| Tahap | Nama | Ringkasan Proses | Catatan Arsitektur |
|---|---|---|---|
| **1** | **Ingest & Cache** | Ambil revisi terbaru di Vault → cek hash di cache `ingest/` → baca PDF digital (`Docling`), Excel (`openpyxl`), PDF scan (`RapidOCR` lokal CPU) | Tanpa AI (`$0`), **tanpa RAG/Vector DB** (dokumen 1 mesin wajib dibaca utuh agar tidak ada syarat terlewat *top-k*) |
| **2** | **Bedah URS & Cocokkan Bukti** (*Traceability*) | Pecah URS → ambil target → baca fakta FAT/SAT/DS/MTC/VA → Citation Check + aturan ambiguitas → kaitan AI → `coverage.py` tentukan kelas cakupan → Cek Kelengkapan URS | Menangkap *missed printed numbers* & teks URS tidak dikutip |
| **3** | **Pra-Tinjauan** (*Pre-Review*) | Baca VMP & SOP → Temuan Aturan (100% deterministik, 1 fakta = 1 temuan + dokumen wajib hilang) → Temuan AI + Citation Check | Klaim tanpa kutipan sah otomatis dibuang |
| **4** | **Rancangan Langkah Uji Awal** (*Drafts*) | Buat rancangan langkah uji awal untuk syarat yang belum *Dicakup vendor* | Angka kriteria hanya diisi dari kutipan sah; selain itu → *"Harus ditetapkan oleh manusia"* |
| **5** | **Simpan & Impor ke DB** (*Outputs & Import*) | Tulis 6 file JSON (`matrix`, `completeness`, `findings`, `drafts`, `run`, `submission`) → impor ke PostgreSQL dalam 1 transaksi (idempoten) | Membuat baris `proposals`, `review_rounds`, dan entri `run imported` di `audit_trail` |

---

## 5. Alur Kerja Manusia (Pasca-Analisis, Tahap 1–5)

| Tahap | Tujuan & Aksi Utama di Layar | Mekanisme API & PostgreSQL | Batas Scope & Celah Pabrik |
|---|---|---|---|
| **1. Matriks & Temuan** | Cek sitasi PDF (`PdfCitationModal`); **Terima** / **Ubah kelas** (Matriks); **Terima** / **Tolak** (Temuan); **Putuskan ulang** (Bima) | `POST .../decisions` cek `may_decide`; wajib alasan (Ubah/Tolak/Putuskan ulang); `proposal_decisions` *append-only* + `audit_trail` dalam 1 transaksi | Matriks tanpa tombol Tolak (pakai Ubah kelas); menerima temuan tidak otomatis membuat CAPA/revisi; belum ada re-auth TTE di layar ini |
| **2. *(Opsional)* Draf OQ & Ronde** | Unggah PDF `rev 0` → putuskan temuan draf → unggah `rev 1` → cek **Diff Lintas-Ronde** (*Selesai*, *Bertahan*, *Bertahan berubah*, *Baru*) → terbitkan **Laporan Pra-Tinjauan PDF `v2.0.0`** | `upload_jobs` diproses subprocess terisolasi (`traceq_worker`, maks `10 MB` / `40 hal` / `2700s`); keputusan tak berubah **Terbawa**, berubah **Terbuka ulang**; `report_exports` *immutable* | Diff tidak menggantikan baca ulang draf. Job macet dibatalkan operator via `traceq uploads cancel`. Subprocess belum punya batas RAM/CPU OS; rate limiter masih *in-memory* |
| **3. Protokol IQ/OQ** | Mulai dari Matriks atau Hibrida Draf → nolkan pemblokir → **Ajukan** (Ayu) → **Setujui** / **Kembalikan** (Dewi) → unduh **PDF Protokol Disetujui** | **Salinan Beku** + hash **SHA-256**; proteksi **`409 pinned_behind`** bila ada revisi draf lebih baru; **SoD** (penyetuju ≠ penyusun/penulis/pengunggah); opsi **Keycloak OIDC** wajib re-auth **60 detik** (`auth_time`, `jti`) | Draft/Diajukan tidak bisa dicetak PDF Disetujui; belum ada versi baru pasca-Disetujui (*step 6*); tanda tangan demo bukan TTE; TTE OIDC *not validated* |
| **4. Eksekusi, Saksi, Deviasi & Laporan** | Catat nilai + ID instrumen + kedaluwarsa kalibrasi; **Koreksi** (`v2`) / **Uji ulang**; **Eko** konfirmasi Saksi; **Deviasi + Investigasi + CAPA**; Dewi tutup Deviasi & terbitkan **Laporan Kualifikasi PDF `v3.0.0`** | Penilaian eksak tanpa pembulatan; tolak `409` jika kalibrasi lewat UTC; **anti-*testing into compliance*** (koreksi Gagal → Lulus **tidak** menutup Deviasi otomatis, [ADR 0013](adr/0013-execution-results-judged-by-code-deviations-opened-by-code.md)); **4-way SoD** tutup Deviasi; SoD Laporan; **Salinan Beku Eksekusi** + `report_exports` *immutable* | Tidak dukung transkripsi kertas; tanpa master instrumen kalibrasi; bukti berupa teks; *Retest* tanpa izin awal; penyelesaian eksekusi adalah status tercatat (tanpa TTE); query `/equipment` perlu optimasi skala pabrik |
| **5. Audit Trail (`/audit`)** | Filter waktu (**WIB**), pelaku, aksi, tipe/ID rekaman; paginasi kursor; drawer JSON (`old_value`, `new_value`, `reason`) | `GET /audit` baca saja; `audit.append()` satu transaksi dgn perubahan; `traceq_app` hanya `SELECT`/`INSERT`; trigger `stamp_database_clock()` (UTC) & `refuse_change()` tolak `UPDATE`/`DELETE`/`TRUNCATE` | **ADR 0007 Fase 3 belum dibangun** (*hash chain*, ekspor *chain head* ke luar DB, tinjauan akses berkala) → belum mendeteksi manipulasi DBA |

---

## 6. Peran Eval Screen vs. Pemakaian Pabrik Nyata & Change Control

- **Eval Screen (`8001`):** Alat ukur laboratorium pengembang & transparansi demo (menunjukkan skor `29/38`, kutipan `117/117`, `0` fabrikasi pada `TP-201`).
- **Di pabrik sungguhan:** Eval Screen **tidak dibutuhkan**, dan tab *Hasil evaluasi* bertuliskan *"Run ini belum dinilai"* adalah kondisi normal. Untuk mengkualifikasi 10+ mesin baru, tim langsung memakai aplikasi tanpa perlu membuat kunci jawaban per mesin.
- **Pilot 1 kali sebelum adopsi:** Cukup lakukan uji coba pada **1–3 sampel dokumen real** yang mewakili variasi format vendor dan kualitas scan pabrik untuk mengukur akurasi Docling/OCR, ketepatan istilah AI, serta beban koreksi engineer.
- **Change Control Model & Prompt ([ADR 0009](adr/0009-non-critical-human-in-the-loop-under-draft-annex-22.md)):** Setiap perubahan prompt atau versi model mengubah `prompt_hash` sehingga wajib diperlakukan sebagai peristiwa *change control* yang dievaluasi ulang sebelum dirilis.

---

## 7. Ringkasan Jujur: Siap Gladi vs. Siap Pabrik Sungguhan

- **Siap untuk gladi / validasi konsep ke praktisi: YA.** Hal yang diketahui salah pada `haiku-r11` (misal *false positive* `DQ-TP201`; angka lintas-lokal `URS-TP201-005` `20,4 kN` sudah diperbaiki di `#566`) serta daftar pertanyaan diskusi praktisi sudah terdokumentasi di [`docs/demo-runbook.md`](demo-runbook.md) §6 & §9.
- **Belum siap langsung dipakai produksi pabrik tanpa tahap lanjutan** (rincian lengkap di [`docs/pilot-readiness.md`](pilot-readiness.md)):
  1. Validasi akurasi pada dokumen asli pabrik, batas unggahan konfigurabel, dan tinjauan praktisi atas 3 jenis temuan draf baru.
  2. Fitur GMP lapangan: *re-versioning* protokol pasca-Disetujui, pemisahan IQ/OQ/PQ bila disyaratkan SOP, master instrumen kalibrasi, lampiran bukti file, serta **Audit Trail hash chain Fase 3**.
  3. Membuka dan mengukur performa **Mode Pabrik (`--llm pabrik`)** di Web UI untuk kebutuhan privasi data *on-premise*.
  4. *Hardening* infrastruktur: SSO/IdP pabrik + TLS + MFA (menghilangkan *demo issuer*), batas RAM/CPU worker tingkat OS, rate limiter terdistribusi, dan optimasi query `/equipment`.
  5. **Validasi Sistem Terkomputerisasi (CSV)** terhadap CPOB Annex 7 / EU Annex 11 oleh QA/IT pabrik.
