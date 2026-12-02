# -*- coding: utf-8 -*-
"""Uji end-to-end aplikasi web terhadap ke-12 checkpoint demo (bagian D).

Jalankan: python uji_web.py     (node di port 9401 dan 9402, aplikasi web lewat test client Flask)

Node A (9401) memegang Produsen + Distributor; node B (9402) memegang Dealer + Bengkel; keduanya saling
peer. Aplikasi web terhubung ke node A. Semua operasi lewat form/route web, bukan lewat curl.
"""
import re
import sys
import time

import uji_util as u
from uji_util import Node, cek

import web_app

PA, PB = 9401, 9402
A = Node("A", PA, ["Produsen", "Distributor"], [f"127.0.0.1:{PB}"])
B = Node("B", PB, ["Dealer", "Bengkel"], [f"127.0.0.1:{PA}"])


def tunggu(kondisi, detik=10.0):
    batas = time.time() + detik
    while time.time() < batas:
        if kondisi():
            return True
        time.sleep(0.2)
    return False


def halaman(klien, path, **kw):
    r = klien.get(path, **kw)
    return r.status_code, r.get_data(as_text=True)


def kirim(klien, path, data=None):
    r = klien.post(path, data=data or {}, follow_redirects=True)
    return r.status_code, r.get_data(as_text=True)


try:
    print("== 1. Jaringan node dan aplikasi web ==")
    A.start()
    B.start()
    time.sleep(1.5)
    web_app.NODE.update({"host": "127.0.0.1", "port": PA})
    w = web_app.app.test_client()
    cek("dua node aktif dengan genesis identik", A.status()["ujung_hash"] == B.status()["ujung_hash"])
    s, h = halaman(w, "/")
    cek("web terhubung ke node A (beranda menampilkan aktor dan alamat contract)",
        s == 200 and "Produsen" in h and A.status()["alamat_kontrak"] in h)
    cek("kedua node memakai kode kontrak yang sama (alamat contract identik)",
        A.status()["alamat_kontrak"] == B.status()["alamat_kontrak"])
    cek("log node mencetak alamat contract saat DEPLOY",
        "DEPLOY traceability v1.1 -> alamat contract 0x" in A.log())

    print("== 2. Create lewat form web ==")
    s, h = kirim(w, "/parts/new", {"sender": "Produsen", "part_id": "SP-001", "part_name": "Filter Oli Beat",
                                    "vehicle_id": "VH-10", "origin": "Produsen", "destination": "Distributor",
                                    "tambang": "1"})
    cek("form Create berhasil (flash: transaksi masuk pool dan block ditambang)",
        "masuk pool" in h and "berhasil ditambang" in h)
    log = A.log()
    cek("log node: transaksi diterima ke pool", "[TX] DITERIMA" in log and "[POOL] 1 transaksi pending" in log)
    cek("log node: proses proof of work", "[MINING] mulai block #1" in log and "[MINING] SELESAI block #1" in log)
    cek("log node: block baru diterima rantai", "[CHAIN] block #1 masuk rantai lokal" in log)

    print("== 3. Read ==")
    s, h = halaman(w, "/parts")
    cek("daftar terkini menampilkan SP-001 beserta nomor block #1", "SP-001" in h and "Filter Oli Beat" in h and "#1" in h)

    print("== 4. Update: block baru, riwayat nilai lama dan baru ==")
    n_sebelum = A.status()["jumlah_block"]
    kirim(w, "/parts/SP-001/edit", {"sender": "Produsen", "part_name": "Filter Oli Honda Beat", "vehicle_id": "VH-10",
                                     "origin": "Produsen", "destination": "Distributor",
                                     "reason": "koreksi nama", "tambang": "1"})
    cek("update menambah satu block baru", A.status()["jumlah_block"] == n_sebelum + 1)
    s, h = halaman(w, "/parts/SP-001")
    cek("riwayat memuat nilai lama dan nilai baru beserta waktu",
        "Filter Oli Beat" in h and "Filter Oli Honda Beat" in h and re.search(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", h) is not None)
    cek("data lama tetap ada di rantai (block 1 masih memuat transaksi produce SP-001)",
        any(t["method"] == "produce" for t in A.req("GET", "/chain")[1]["blocks"][1]["transactions"]))
    # siklus penuh lintas node: ship (A), receive dan install (B) agar part terpasang
    kirim(w, "/parts/SP-001/status", {"sender": "Distributor", "method": "ship", "recipient": "Dealer", "tambang": "1"})
    cek("block hasil operasi web diterima node B", tunggu(lambda: B.status()["jumlah_block"] == A.status()["jumlah_block"]))

    print("== 5. Delete = soft delete ==")
    kirim(w, "/parts/new", {"sender": "Produsen", "part_id": "SP-DEL", "part_name": "Busi", "vehicle_id": "VH-11",
                             "origin": "Produsen", "destination": "Distributor", "tambang": "1"})
    s, h = halaman(w, "/parts")
    cek("SP-DEL muncul di daftar aktif", "SP-DEL" in h)
    n_blok = A.status()["jumlah_block"]
    kirim(w, "/parts/SP-DEL/deactivate", {"sender": "Produsen", "reason": "salah input", "tambang": "1"})
    s, h = halaman(w, "/parts")
    cek("SP-DEL hilang dari daftar aktif", "SP-DEL" not in h)
    s, h = halaman(w, "/parts?inactive=1")
    cek("SP-DEL tetap tercatat (NONAKTIF) bila ditampilkan", "SP-DEL" in h and "NONAKTIF" in h)
    blk = A.req("GET", "/chain")[1]["blocks"]
    cek("jejak tetap ada di rantai: tidak ada block dihapus, ada penanda DEACTIVATED",
        len(blk) - 1 == n_blok + 1 and any(t["status"] == "DEACTIVATED" for t in blk[-1]["transactions"]))
    s, h = halaman(w, "/chain")
    cek("halaman chain menampilkan penanda tidak aktif", "penanda tidak aktif" in h)

    print("== 6-7. Smart contract: dieksekusi dan aturan bisnis ==")
    log = A.log()
    cek("log menampilkan eksekusi contract dengan alamat dan state part",
        re.search(r"\[CONTRACT\] traceability@0x[0-9a-f]{10}\.\.\. dieksekusi di block #\d+: produce\(SP-001\)", log) is not None)
    cek("pemanggilan fungsi mengubah state (ship -> SHIPPED, pemegang Distributor)",
        "ship(SP-001, recipient=Dealer)" in log and "status=SHIPPED pemegang=Distributor" in log)
    n_blok = A.status()["jumlah_block"]
    # Produsen mencoba produce part yang sudah ada, dan Distributor mencoba update
    s, h = kirim(w, "/kontrak", {"sender": "Produsen", "method": "produce", "part_id": "SP-001", "part_name": "X",
                                  "vehicle_id": "V", "origin": "a", "destination": "b", "tambang": "1"})
    cek("pelanggaran (produce ganda) DITOLAK beserta alasan", "DITOLAK" in h and "sudah pernah diproduksi" in h)
    s, h = kirim(w, "/kontrak", {"sender": "Distributor", "method": "update", "part_id": "SP-001", "reason": "x",
                                  "part_name": "X", "vehicle_id": "V", "origin": "a", "destination": "b", "tambang": "1"})
    cek("aktor tak berhak (Distributor update) DITOLAK beserta alasan", "tidak berhak memanggil update" in h)
    s, h = kirim(w, "/kontrak", {"sender": "Distributor", "method": "ship", "part_id": "SP-001", "recipient": "Dealer",
                                  "tambang": "1"})
    cek("urutan siklus salah (ship dua kali) DITOLAK", "ship butuh status PRODUCED" in h)
    s, h = kirim(w, "/parts/SP-DEL/edit", {"sender": "Produsen", "part_name": "X", "vehicle_id": "V",
                                            "origin": "a", "destination": "b", "reason": "x", "tambang": "1"})
    cek("part nonaktif tidak bisa diubah lagi", "sudah dinonaktifkan" in h)
    cek("operasi yang ditolak tidak menghasilkan block", A.status()["jumlah_block"] == n_blok)
    cek("log node memuat [CONTRACT] ... DITOLAK", "oleh Distributor DITOLAK" in A.log())
    # Dealer/Bengkel di node B: terima dan pasang, lalu data terkunci
    B.req("POST", "/transactions/create", {"sender": "Dealer", "part_id": "SP-001", "method": "receive"})
    B.tambang()
    B.req("POST", "/transactions/create", {"sender": "Bengkel", "part_id": "SP-001", "method": "install"})
    B.tambang()
    tunggu(lambda: A.status()["jumlah_block"] == B.status()["jumlah_block"])
    s, h = kirim(w, "/parts/SP-001/edit", {"sender": "Produsen", "part_name": "X", "vehicle_id": "V",
                                            "origin": "a", "destination": "b", "reason": "x", "tambang": "1"})
    cek("part terpasang (INSTALLED) datanya dikunci: update DITOLAK", "sudah terpasang" in h)

    print("== 8. Verifikasi chain lewat menu ==")
    s, h = halaman(w, "/verifikasi")
    cek("verifikasi: seluruh block VALID", "CHAIN VALID untuk seluruh block" in h and "TIDAK VALID" not in h)

    print("== 9. Manipulasi data pada block lama ==")
    snap_db = [p["part_id"] for p in A.req("GET", "/db/parts?inactive=1")[1]["parts"]]
    kirim(w, "/verifikasi", {"aksi": "rusak", "index": "1"})
    s, h = halaman(w, "/verifikasi")
    cek("verifikasi melaporkan chain tidak valid disertai index block pertama yang rusak",
        "CHAIN TIDAK VALID" in h and "block rusak pertama: <b>#1</b>" in h)
    cek("block setelahnya ditandai TIDAK DIPERIKSA (rantai terputus)", "TIDAK DIPERIKSA" in h)
    cek("log node mencetak [MANIPULASI]", "[MANIPULASI] data block #1 DIUBAH" in A.log())
    s, h = kirim(w, "/database", {"aksi": "bangun"})
    cek("basis data TIDAK dibangun dari rantai rusak", "rantai tidak valid" in h)

    print("== 10. Rebuild state dari chain ==")
    kirim(w, "/verifikasi", {"aksi": "pulihkan"})
    s, h = halaman(w, "/verifikasi")
    cek("setelah dipulihkan chain valid lagi", "CHAIN VALID untuk seluruh block" in h)
    s, sebelum = halaman(w, "/parts?inactive=1")
    kirim(w, "/database", {"aksi": "kosongkan"})
    s, h = halaman(w, "/parts")
    cek("basis data dikosongkan: daftar data kosong", "SP-001" not in h and "Belum ada data" in h)
    cek("rantai tidak disentuh saat DB dikosongkan", A.req("GET", "/verify")[1]["valid"])
    s, h = kirim(w, "/database", {"aksi": "bangun"})
    cek("diisi ulang dari rantai", "dibangun ulang dari rantai" in h)
    s, sesudah = halaman(w, "/parts?inactive=1")
    tabel = lambda t: re.findall(r"<td><a href=\"/parts/([^\"]+)\"", t)
    cek("tampilan data kembali sama seperti sebelumnya", tabel(sebelum) == tabel(sesudah) and len(tabel(sesudah)) == 2,
        f"{tabel(sesudah)}")
    s, h = halaman(w, "/parts/SP-001")
    cek("riwayat (nilai lama/baru) juga pulih", "Filter Oli Beat" in h and "Filter Oli Honda Beat" in h)

    print("== 11. Sinkronisasi antar-node ==")
    cek("node B memiliki block yang sama dengan A", A.status()["ujung_hash"] == B.status()["ujung_hash"])
    B.kill()
    time.sleep(0.5)
    s, h = halaman(w, "/jaringan")
    cek("halaman jaringan menandai node B MATI", "MATI" in h)
    kirim(w, "/parts/new", {"sender": "Produsen", "part_id": "SP-NEW", "part_name": "Kampas", "vehicle_id": "VH-12",
                             "origin": "Produsen", "destination": "Distributor", "tambang": "1"})
    n_a = A.status()["jumlah_block"]
    B.start()
    s, h = kirim(w, "/jaringan", {"aksi": "resolve"})
    cek("node yang sempat mati menyusul lewat resolve", tunggu(lambda: B.status()["jumlah_block"] == n_a) and "Resolve selesai" in h)
    cek("ujung rantai A dan B sama kembali", A.status()["ujung_hash"] == B.status()["ujung_hash"])

    print("== 12. Penolakan block tidak sah ==")
    n_b = B.status()["jumlah_block"]
    s, h = kirim(w, "/jaringan", {"aksi": "serang"})
    cek("peer menolak block tanpa PoW beserta status HTTP 409 dan alasan",
        "DITOLAK HTTP 409" in h and "PoW tidak valid" in h, h[h.find("Block palsu"):][:160])
    cek("log node B: block ditolak karena PoW tidak valid", "DITOLAK block #" in B.log() and "PoW tidak valid" in B.log())
    cek("rantai B tidak bertambah", B.status()["jumlah_block"] == n_b)
finally:
    A.stop()
    B.stop()
sys.exit(u.ringkasan())
