# Dokumentasi smart contract "traceability" (revisi 6)

Kode kontrak: `kontrak_traceability.py`. Dipanggil oleh core (`blockchain_core_...py`) saat transaksi
masuk transaction pool dan saat block divalidasi. Pengujian: `uji_kontrak.py` (81 pemeriksaan).

## 1. Skema yang dipilih

**Kontrak bergaya chaincode / transaction family**, ditulis sebagai kode Python di dalam perangkat
lunak node, dipanggil lewat transaksi bertanda tangan, dan dijalankan identik oleh setiap node.

Alasan memilihnya dibanding skema lain:

| Skema | Penilaian untuk sistem ini |
|---|---|
| **Chaincode / transaction family (dipakai)** | Sistem sudah berbentuk state machine (PRODUCED, SHIPPED, RECEIVED, INSTALLED). Aturannya cukup dipindahkan dari `validate_transaction` ke modul kontrak. Aman karena tidak ada kode dari jaringan yang dieksekusi. Mudah diuji dan dijelaskan. |
| Kode kontrak di-*deploy* ke rantai dan dijalankan di sandbox (mirip mesin virtual) | Terlalu berat: perlu sandbox, batas langkah (gas), dan jaminan determinisme; menjalankan kode dari jaringan berisiko. |
| Kontrak di platform lain (Solidity atau chaincode Fabric) | Berdiri di luar node Python yang sudah ada; hanya bila tugas mewajibkan platform itu. |

## 2. Apakah ini smart contract?

Ya, untuk jaringan permissioned, karena memenuhi empat syarat berikut. Tiap syarat ada buktinya di `uji_kontrak.py`.

| Syarat | Implementasi | Bukti uji |
|---|---|---|
| Punya identitas, versi, dan dipanggil lewat metode dan argumen | Transaksi memuat `contract`, `version`, `method`, `args`, dan ikut ditandatangani | A4: versi atau kontrak asing ditolak |
| Eksekusi deterministik | Modul kontrak tanpa impor apa pun; satu-satunya sumber waktu adalah timestamp block | A1: tidak ada impor; A6: world state identik di node lain |
| State berasal dari rantai | `ChainState` dibangun ulang dari seluruh transaksi di rantai | A6 dan B6: state pulih setelah node restart |
| Pelanggaran ditolak oleh semua node | `contract.check` dijalankan di pool dan di `validate_block` | A7: block penambang curang ditolak |

Perbedaan dengan Ethereum: di sana kode kontrak disimpan di rantai dan siapa pun dapat men-*deploy*. Di sini
kode kontrak terpasang pada tiap node (jaringan permissioned), dan versinya ikut ditandatangani di setiap
transaksi agar semua node memakai aturan yang sama.

## 3. Acuan sistem yang sudah ada

- **Hyperledger Fabric (chaincode).** Dokumentasi resminya memiliki bab "Smart Contracts and Chaincode" dan
  "Fabric chaincode lifecycle" (`hyperledger-fabric.readthedocs.io`, bagian Key Concepts). Fabric menjalankan
  chaincode di peer, dan repositori contoh Fabric memuat pola serupa (kontrak `abac` untuk akses berbasis atribut,
  `abstore` untuk memindahkan nilai antar pihak).
- **Hyperledger Sawtooth (transaction family dan transaction processor).** Smart contract di Sawtooth adalah
  transaction family; validator memanggil metode `Apply()` pada transaction processor untuk tiap transaksi.
  Rujukan akademik: "Transactional Properties of Permissioned Blockchains", arXiv:1907.13218.
- Ethereum (Solidity, EVM) hanya sebagai pembanding.

Catatan: rujukan di atas ditelusuri saat dokumen ini disusun; periksa status dan versi proyek terkini sebelum
mengutipnya di laporan, dan pilih sumber resmi atau makalah, bukan blog.

**Pemetaan konsep:**

| Fabric / Sawtooth | Di sistem ini |
|---|---|
| Chaincode / transaction processor | `kontrak_traceability.py` |
| Invoke / transaksi | transaksi bertanda tangan dengan `method` dan `args` |
| `Apply()` | `contract.check()` lalu `contract.apply()` |
| World state | `ChainState.parts` (catatan tiap `part_id`) |
| Versi chaincode | `CONTRACT_VERSION`, ikut ditandatangani di tiap transaksi |
| Ledger | rantai block |

## 4. Kontrak `traceability` v1.0

Tiga kelompok aturan dalam satu kontrak.

| Metode | Boleh dipanggil | Argumen | Prasyarat | Efek pada state |
|---|---|---|---|---|
| `produce` | Produsen | - | part belum pernah ada | status PRODUCED, pemegang Produsen |
| `ship` | Distributor | `recipient` (Dealer atau Bengkel) | status PRODUCED, belum di-recall | status SHIPPED, penerima dicatat |
| `receive` | Dealer, Bengkel | - | status SHIPPED, pengirim = penerima yang dicatat, belum di-recall | status RECEIVED, pemegang = penerima |
| `install` | Bengkel | - | status RECEIVED, belum di-recall | status INSTALLED, `installed_at`, `warranty_until` |
| `recall` | Produsen (yang memproduksi part itu) | `reason` | part ada, belum di-recall | `recalled` = true, alasan dan waktu dicatat |

1. **Siklus dan hak akses.** Tiap metode hanya boleh dipanggil aktor tertentu, dan urutannya harus
   produce, ship, receive, install. Sebelumnya sistem hanya memeriksa urutan status dan bahwa aktornya terdaftar.
2. **Serah terima.** `ship` mencatat penerima. `receive` hanya sah dari aktor yang dituju. Penerima yang
   valid hanya `Dealer` atau `Bengkel` (konstanta `RECEIVERS`).
3. **Garansi dan recall.** `install` memulai garansi 365 hari **dari timestamp block** yang memuat transaksi
   (bukan jam node). `recall` menandai part sehingga `ship`, `receive`, dan `install` untuknya diblokir.
   Part yang sudah terpasang tetap dapat di-recall (hanya ditandai; status siklus dan garansi tidak berubah).

Semua alasan penolakan dari kontrak diawali `kontrak: ` sehingga mudah dikenali di log dan respons.

## 4b. Revisi 7 -- kontrak v1.1: Update dan Delete (pemetaan CRUD)

| Metode | Boleh dipanggil | Argumen | Prasyarat | Efek |
|---|---|---|---|---|
| `update` | Produsen (produsen part itu) | `reason` | part ada, aktif, belum `INSTALLED` | `revision` naik; detail baru ada di envelope; block lama tetap |
| `deactivate` | Produsen (produsen part itu) | `reason` | part ada, aktif, belum `INSTALLED` | **soft delete**: `active` = false, alasan dan waktu dicatat; semua metode lain untuk part itu diblokir |

Status transaksi `UPDATED` dan `DEACTIVATED` hanya label; status siklus part tidak berubah. Versi kontrak naik ke
`1.1` (ikut alamat contract). Alamat contract = `0x` + 40 hex pertama SHA-256(id|versi|hash kode `kontrak_traceability.py`),
dicetak saat node start (`[CONTRACT] DEPLOY ...`) dan pada `GET /contract`, `GET /status`.

## 5. World state (catatan tiap part)

| Field | Arti |
|---|---|
| `status` | status siklus terakhir (PRODUCED, SHIPPED, RECEIVED, INSTALLED) |
| `producer` | aktor yang memproduksi (satu-satunya yang boleh me-recall) |
| `holder` | pemegang terakhir |
| `recipient` | penerima yang dituju pada `ship` |
| `installed_at`, `warranty_until` | waktu instalasi dan akhir garansi (dari timestamp block) |
| `recalled`, `recall_reason`, `recalled_at` | status recall |

`GET /parts` menambahkan `warranty_status` (BELUM_DIPASANG, AKTIF, KEDALUWARSA) yang dihitung dari waktu saat
dibaca; itu hanya pembacaan dan tidak ikut konsensus.

## 6. Alur eksekusi

1. Pengirim memanggil metode (menu 1 atau `POST /transactions/create`); node membuat dan menandatangani transaksi.
2. `Ledger.add_to_pool` memverifikasi bentuk, `tx_id`, tanda tangan, duplikat, lalu **`contract.check`**. Lolos:
   log `[CONTRACT] ... LOLOS`. Melanggar: log `[CONTRACT] ... DITOLAK -> alasan`, HTTP 409.
3. Penambang membentuk block dari pool (hanya transaksi yang valid berurutan, `contract.check` dijalankan lagi
   terhadap state yang bergerak maju).
4. Node penerima block menjalankan `validate_block`: tiap transaksi diperiksa `contract.check` lalu state
   dimajukan dengan `contract.apply(tx, parts, block.timestamp)`. Satu pelanggaran berarti block tidak sah.
5. State kontrak selalu dapat dibangun ulang dari rantai (`state_of_chain`), termasuk setelah node restart.

## 7. Format transaksi dan versi

Tambahan field (semuanya ikut `tx_id` dan ditandatangani): `contract`, `version`, `method`, `args`.
Field `status` dipertahankan sebagai turunan metode dan diperiksa kontrak agar selalu selaras.
`args` terlihat oleh semua node karena aturan kontrak membutuhkannya; detail lain (`part_name`, `origin`,
`destination`, `vehicle_id`) tetap terenkripsi di `envelope`.

Format `chain.json` naik ke versi 3. Berkas versi lama otomatis dicadangkan menjadi
`chain.json.format-lama.bak` dan node mulai dari genesis.

## 8. Antarmuka

| Cara | Fungsi |
|---|---|
| Menu 1 | pilih pengirim, isi data, pilih metode (semua metode tampil beserta aktor yang berhak), isi argumen |
| Menu 10 | status tiap suku cadang: status, pemegang, penerima, garansi, recall |
| `GET /contract` | id, versi, metode, aktor yang berhak, argumen |
| `GET /parts`, `GET /parts/<id>` | world state kontrak (404 bila part belum ada) |
| `POST /transactions/create` | `{"sender","part_id","method","args":{...}}`; detail opsional |
| `GET /status` | memuat `kontrak` (id dan versi) |

Contoh siklus lengkap (tiap perintah ke node yang memegang aktornya):

```
curl -X POST localhost:9001/transactions/create -H "Content-Type: application/json" -d '{"sender":"Produsen","part_id":"SP-1","method":"produce"}'
curl -X POST localhost:9002/transactions/create -H "Content-Type: application/json" -d '{"sender":"Distributor","part_id":"SP-1","method":"ship","args":{"recipient":"Dealer"}}'
curl -X POST localhost:9003/transactions/create -H "Content-Type: application/json" -d '{"sender":"Dealer","part_id":"SP-1","method":"receive"}'
curl -X POST localhost:9004/transactions/create -H "Content-Type: application/json" -d '{"sender":"Bengkel","part_id":"SP-1","method":"install"}'
curl -X POST localhost:9001/mine
curl localhost:9001/parts/SP-1
curl -X POST localhost:9001/transactions/create -H "Content-Type: application/json" -d '{"sender":"Produsen","part_id":"SP-1","method":"recall","args":{"reason":"cacat"}}'
```
Pelanggaran dapat diperagakan dengan memanggil metode oleh aktor yang salah (mis. Dealer memanggil `produce`):
jawabannya HTTP 409 dan log node mencetak `[CONTRACT] ... DITOLAK`.

## 9. Pengujian (`uji_kontrak.py`, 81 pemeriksaan)

| Bagian | Isi |
|---|---|
| A1 | deskripsi kontrak; semua aktor punya metode; kontrak tanpa impor (deterministik) |
| A2 | matriks hak akses: tiap metode hanya lolos untuk aktor yang berhak |
| A3 | siklus dan serah terima: kiriman ke Bengkel tidak bisa diterima Dealer; penerima di luar {Dealer, Bengkel} ditolak |
| A4 | argumen salah, versi atau kontrak asing, metode tidak ada, status tidak sesuai metode (transaksi ditandatangani ulang dengan sah, tetap ditolak) |
| A5 | recall: hak, ganda, part tidak ada, blokir `ship` dan `install`, part terpasang tetap bisa di-recall |
| A6 | garansi dari timestamp block, kedaluwarsa, world state identik di node lain |
| A7 | penegakan di level block: block penambang curang (PoW dan hash benar, kontrak dilanggar) ditolak |
| B1-B6 | dua node: `GET /contract`, penolakan di jaringan, state sama di semua node, 404 dan 405, garansi, recall, log `[CONTRACT]`, state pulih setelah restart |

## 10. Dampak ke bagian lain

- **Privasi.** `args` (mis. penerima) terbuka bagi semua node; detail barang tetap terenkripsi.
- **Percobaan fork (`uji_fork.py`, `uji_fork_2v3.py`).** Karena hanya Produsen yang boleh `produce`, dua node
  terpisah yang masing-masing membangun siklus dari nol harus memegang identitas aktor yang sama. Skripnya
  menyalin file key sebelum node kedua menyala (`Node.salin_key`). Di jaringan nyata satu aktor tetap satu node.
- **Skrip lain.** `demo_hash.py` dan skrip eksperimen tidak berubah perilakunya (membuat transaksi `produce`).
  `contoh_transaksi.json` memakai format baru (`method` dan `args`).

## 11. Keterbatasan

- Kode kontrak terpasang di perangkat lunak node. Mengubah aturan berarti memperbarui semua node (naikkan
  `CONTRACT_VERSION`); node berversi lain menolak transaksi satu sama lain.
- Timestamp block tidak divalidasi terhadap jam, sehingga penambang dapat memengaruhi `installed_at` dan
  `warranty_until`. Pada aturan saat ini tidak ada keputusan yang bergantung pada waktu (garansi hanya dicatat
  dan dikueri), jadi dampaknya terbatas pada nilai garansi.
- Hak akses ditetapkan statis per nama aktor (satu aktor satu peran). Tidak ada pendaftaran aktor baru.
- Belum ada metode klaim garansi; masa garansi hanya dicatat dan dapat dikueri.
- Eksekusi kontrak dipercaya penuh (tanpa sandbox atau batas langkah) karena kodenya milik pengelola jaringan,
  bukan kode dari pihak luar.
- `POST /transactions/create` dan `POST /mine` tidak memakai autentikasi (cukup untuk jaringan lab).

## 12. Menambah metode baru

1. Tambahkan entri di `METHODS` (aktor yang berhak, status hasil, argumen).
2. Tambahkan aturan di `check()` dan perubahan state di `apply()`; jangan memakai waktu, acak, atau I/O.
3. Naikkan `CONTRACT_VERSION` jika aturan lama berubah, tambahkan pengujian di `uji_kontrak.py`, lalu pasang
   versi yang sama di semua node.
