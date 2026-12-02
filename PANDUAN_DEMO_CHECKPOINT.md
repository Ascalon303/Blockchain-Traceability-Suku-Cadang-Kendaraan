# Panduan demo: 12 checkpoint (bagian D) dan pemetaan CRUD (C.3)

Dokumen ini menjelaskan apa yang ditambahkan pada revisi 7, cara menjalankannya, dan langkah demo
untuk tiap checkpoint. Siapkan **dua jendela terlihat bersamaan**: browser (aplikasi web) dan terminal node (log blockchain).

## 1. Yang ditambahkan (dan di mana)

| Berkas | Isi | Ketentuan |
|---|---|---|
| `web_app.py` + `templates/` | Aplikasi web Flask. Klien HTTP ke SATU node; tidak menyimpan data dan tidak menandatangani | C.3, D1 |
| `state_db.py` | Basis data SQLite (`data_<port>/state.db`) yang **diturunkan dari rantai**; bisa dikosongkan lalu dibangun ulang | C.3 Read, D10 |
| `kontrak_traceability.py` (v1.1) | Metode baru `update` dan `deactivate` (soft delete); aturan: hanya produsen part, ditolak bila part sudah `INSTALLED` atau sudah nonaktif | C.3 Update/Delete, D5, D7 |
| `blockchain_core_...py` | Alamat contract (`CONTRACT_ADDRESS`), `verify_report()` (verifikasi per block), hook `on_chain_change`, log eksekusi contract | D6, D8, D9 |
| `node.py` | Endpoint baru `/db/*`, `/verify`, `/demo/tamper`, `/demo/restore`, `/demo/forge-block`; deploy contract dicetak saat start; tidak menyimpan `chain.json` bila rantai di memori rusak | D6-D12 |
| `uji_web.py` | Uji otomatis 12 checkpoint lewat aplikasi web (45 pemeriksaan) | |
| `uji_util.py`, `uji_core.py`, `uji_fork*.py`, `uji_kontrak.py` | Diperbaiki agar sesuai kontrak (sebelumnya sebagian gagal; lihat bagian 6) | |
| `Dockerfile`, `requirements.txt` | Tag image `python:3.12-slim` (sebelumnya `3.12-10` tidak valid), `flask` ditambahkan, `templates/` disalin | |

**Pemetaan CRUD ke blockchain (C.3)**

| Operasi | Di aplikasi | Transaksi kontrak | Efek |
|---|---|---|---|
| Create | Menu *+ Tambah* | `produce` | transaksi bertanda tangan, pool, ditambang, block baru |
| Read | Menu *Data*, halaman detail | (tanpa transaksi) | keadaan terkini dari SQLite + nomor block; riwayat ditelusuri dari rantai |
| Update | Tombol *Ubah*, tombol status | `update`, `ship`, `receive`, `install`, `recall` | selalu block baru; nilai lama tetap di rantai dan tampil di riwayat |
| Delete | Tombol *Nonaktifkan* | `deactivate` | soft delete: hilang dari daftar aktif, jejaknya tetap ada, tidak ada block dihapus |

## 2. Persiapan

```
pip install -r requirements.txt          # cryptography + flask
```
Hapus data lama bila ada (`data/`, `data_*/`): versi kontrak naik ke 1.1, sehingga `chain.json` lama tidak lagi sah
dan node akan mulai dari genesis.

## 3. Menjalankan (satu komputer, dua node)

```
# terminal 1 (node A)
python node.py --port 9001 --authors Produsen Distributor --peers 127.0.0.1:9002
# terminal 2 (node B)
python node.py --port 9002 --authors Dealer Bengkel --peers 127.0.0.1:9001
# terminal 3 (aplikasi web, terhubung ke node A)
python web_app.py --node 127.0.0.1:9001 --port 5000
```
Buka `http://127.0.0.1:5000`. **Terminal yang ditampilkan saat demo = terminal 1** (log node A). Untuk melihat node B
menerima block, tampilkan juga terminal 2 atau halaman *Jaringan*.

Dua laptop: pakai `docker-compose.laptop1.yml` dan `docker-compose.laptop2.yml` (lihat `PETUNJUK.md` bagian 9), lalu di
tiap laptop jalankan `python web_app.py --node 127.0.0.1:9001` (laptop 1) atau `--node 127.0.0.1:9002` (laptop 2).
Operasi Dealer/Bengkel dilakukan dari web di laptop 2 karena private key-nya hanya ada di sana.

## 4. Langkah demo per checkpoint

| No | Yang dilakukan | Yang terlihat |
|---|---|---|
| 1 | Nyalakan node A, node B, lalu web | Terminal: `[CONTRACT] DEPLOY ...`, `[SYNC]`. Web *Jaringan*: 2 node, ujung rantai sama (genesis identik). Beranda web menampilkan status node A |
| 2 | *+ Tambah*: isi form, centang "langsung tambang", kirim | Terminal A: `[TX] DITERIMA`, `[POOL] 1 transaksi pending`, `[MINING] mulai ... SELESAI nonce=...`, `[CHAIN] block #N masuk rantai lokal`. Terminal B: `[BLOCK] DITERIMA block #N` |
| 3 | Menu *Data* | Daftar terkini, kolom **Block** = nomor block tempat data dicatat |
| 4 | *Ubah* pada satu baris (ganti nama), isi alasan; buka halaman detail | Block baru; tabel *Riwayat*: nilai lama (dicoret merah) -> nilai baru (hijau) beserta waktu block |
| 5 | *Nonaktifkan* | Baris hilang dari *Data*; "Tampilkan juga data nonaktif" memunculkannya (NONAKTIF); menu *Chain* menampilkan transaksi `deactivate` sebagai penanda tidak aktif |
| 6 | Menu *Smart Contract*; lakukan satu siklus (`ship` dari halaman detail) | Terminal: alamat contract di baris DEPLOY dan `[CONTRACT] traceability@0x...` yang memuat pemanggilan dan state sesudahnya |
| 7 | *Smart Contract*: pilih aktor/metode yang melanggar (mis. Distributor `update`, `produce` untuk part yang sudah ada, `ship` dua kali, ubah part yang sudah terpasang) | Web: pesan DITOLAK beserta alasan; terminal `[CONTRACT] ... DITOLAK`; jumlah block tidak bertambah |
| 8 | Menu *Verifikasi* | "CHAIN VALID untuk seluruh block" dan tiap block berstatus VALID |
| 9 | *Verifikasi*, bagian demo: "Rusak-kan block 1" lalu buka verifikasi | "CHAIN TIDAK VALID, block rusak pertama #1" + alasan; block sesudahnya TIDAK DIPERIKSA; terminal `[MANIPULASI]` |
| 10 | *Pulihkan block* (chain valid lagi), lalu menu *Database*: *Kosongkan* -> cek *Data* (kosong) -> *Bangun ulang dari chain* | Tampilan *Data* dan riwayat kembali sama; terminal `[DB] dibangun ulang dari rantai` |
| 11 | Buat data di web; lihat *Jaringan*. Matikan node B (Ctrl+C), buat data lagi, nyalakan B, klik *Sinkron + resolve* | Node B menerima block; B yang sempat mati menyusul, kolom "Sama dengan node ini" kembali "sama" |
| 12 | *Jaringan*: "Kirim block tanpa PoW ke peer" | Web dan terminal: peer menjawab `DITOLAK HTTP 409: PoW tidak valid`; terminal B `[BLOCK] DITOLAK ...`; rantai B tidak bertambah |

Catatan urutan 9 lalu 10: pembangunan ulang basis data **sengaja ditolak** selama rantai rusak (basis data tidak
boleh dibangun dari rantai yang tidak valid), jadi pulihkan block dulu.

## 5. Keterbatasan (jujur, siapkan jawabannya)

- **Detail terenkripsi lintas node.** `part_name`, `origin`, `destination`, `vehicle_id` dienkripsi dengan public key
  pengirim (desain yang sudah ada). Web hanya bisa menampilkan detail transaksi aktor yang private key-nya dipegang node
  yang terhubung; selain itu tampil "(terenkripsi)". Data master (nama, kendaraan) dibuat Produsen, jadi tetap terbaca di node Produsen.
- **Update dan Delete hanya oleh Produsen part**, dan terkunci setelah part `INSTALLED` (keputusan desain agar jejak
  garansi tidak berubah). Ini bisa diubah di `kontrak_traceability.check`.
- **Demo manipulasi (checkpoint 9) mengubah memori node**, bukan berkas. Itu setara dengan mengubah data lalu memverifikasi.
  Penyimpanan ke disk dihentikan selama rantai rusak supaya `chain.json` yang sehat tidak tertimpa.
- **Endpoint demo (`/demo/*`) tanpa autentikasi**, sama seperti seluruh endpoint node (jaringan lab tertutup).
  Jangan membuka port node ke jaringan umum.
- **Aplikasi web tanpa login dan tanpa proteksi CSRF.** Cukup untuk localhost; bukan untuk produksi.
- **Basis data dibangun ulang penuh** setiap rantai berubah (mudah dijelaskan dan selalu konsisten; cukup untuk skala tugas).
- **Nilai tambah (checkpoint 11 lintas laptop) belum diuji di sini**: hanya diuji dua node pada satu komputer. Uji di
  dua laptop sungguhan sebelum hari-H (firewall port 9001/9002, jaringan sama; lihat `PETUNJUK.md` bagian 9).
- Konstanta terkait `cryptography`: ketentuan menyebut pustaka inti `hashlib, json, time, uuid`. Tanda tangan RSA dan enkripsi
  sudah memakai `cryptography` sejak revisi sebelumnya (bukan pustaka blockchain); pastikan itu diizinkan dosen. `uuid` dipakai
  pada demo block palsu. Flask dan sqlite3 sesuai ketentuan.

## 6. Pengujian

```
python uji_web.py       # 45 pemeriksaan: ke-12 checkpoint lewat aplikasi web (port 9401, 9402)
python uji_core.py  python uji_kontrak.py  python uji_node.py  python uji_3node.py
python uji_4node.py python uji_2laptop.py  python uji_fork.py  python uji_fork_2v3.py
```
Semua lulus pada akhir revisi ini. Sebelum revisi ini sebagian uji lama sudah gagal karena helper `uji_util.buat_tx` dan
beberapa skenario belum mengikuti kontrak (mis. `ship` tanpa `recipient`, Dealer men-`produce`); itu diperbaiki di
helper/uji, bukan dengan melonggarkan aturan kontrak.

## 7. Untuk laporan: penggunaan bantuan AI dan pembagian tugas

Ketentuan C.4 mewajibkan semua referensi dan penggunaan AI dicantumkan, dan setiap anggota mampu menjelaskan bagiannya.
Revisi 7 (aplikasi web, `state_db.py`, metode `update`/`deactivate`, endpoint verifikasi/demo, `uji_web.py`, dokumen ini)
dibuat dengan bantuan asisten AI (Claude, Anthropic) atas permintaan kelompok. Cantumkan itu di laporan, tuliskan
siapa yang menjelaskan bagian mana, dan **pastikan tiap anggota membaca dan bisa menjelaskan** minimal bagian berikut:

1. `kontrak_traceability.py`: aturan `update`/`deactivate` dan alasan tiap penolakan.
2. `state_db.py`: `rebuild()` (memutar ulang rantai lewat `contract.apply`, menghitung nilai lama/baru) dan mengapa DB adalah turunan.
3. `blockchain_core...py`: `verify_report()` dan `contract_address()`.
4. `node.py`: `bangun_ulang_db`, `demo_blok_palsu`, endpoint baru.
5. `web_app.py`: alur `kirim_tx` (create tx -> pool -> mine) dan satu route per operasi CRUD.
