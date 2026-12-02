# -*- coding: utf-8 -*-
"""Uji SMART CONTRACT "traceability" (kontrak_traceability.py).

Jalankan: python uji_kontrak.py        (bagian jaringan memakai port 9231 dan 9232)

Bagian A (tanpa jaringan): hak akses per aktor, siklus, serah terima, argumen dan versi,
recall, garansi yang deterministik, serta PENEGAKAN di level block (block yang memuat
transaksi pelanggar kontrak tidak sah, walaupun penambangnya curang).
Bagian B (dua node, aktor dan peer seperti topologi dua laptop): kontrak ditegakkan di
jaringan, world state sama di semua node, garansi dihitung dari timestamp block, recall,
log [CONTRACT], dan world state pulih setelah node dimatikan.
"""
import ast
import copy
import os
import sys
import time

import blockchain_core_traceability_suku_cadang_kendaraan as core
import kontrak_traceability as kc
import uji_util as u
from uji_util import Node, cek

for a in core.ACTOR_ORDER:
    core.get_or_create_author(a)


def senyap(tag, pesan):
    pass


def ledger_baru():
    return core.Ledger(log=senyap)


def ttx(sender, part, method, **args):
    return core.make_transaction(sender, part, "Filter Oli", "Produsen", "Dealer", "VH-1",
                                 method=method, args=args)


def palsu(tx, **ubah):
    """Transaksi yang SAH secara kriptografi (tx_id dihitung ulang dan ditandatangani ulang oleh
    pemilik key yang sebenarnya) tetapi isi kontraknya diubah: mensimulasikan pengirim curang."""
    t = copy.deepcopy(tx)
    t.update(ubah)
    t["tx_id"] = core.tx_hash(t)
    priv, _ = core.AUTHOR_KEYS[t["sender"]]
    t["signature"] = core.sign_data(t["tx_id"], priv)
    return t


def alasan_pool(L, tx):
    st, alasan = L.add_to_pool(tx)
    return st, alasan


def mine_semua(L):
    while L.pool:
        L.mine_pending()


print("==================== BAGIAN A: ATURAN KONTRAK (TANPA JARINGAN) ====================")

print("== A1. Deskripsi kontrak ==")
d = kc.describe()
cek("kontrak punya id dan versi", d["id"] == "traceability" and d["version"] == "1.1", f"{d['id']} v{d['version']}")
cek("tujuh metode: lima siklus + update, deactivate (v1.1)", list(d["methods"]) == ["produce", "ship", "receive", "install", "recall", "update", "deactivate"])
cek("semua aktor berhak di kontrak adalah aktor berwenang sistem",
    all(a in core.AUTHORIZED_ACTORS for m in kc.METHODS.values() for a in m["roles"]))
cek("setiap aktor berwenang punya minimal satu metode", all(kc.methods_for_actor(a) for a in core.AUTHORIZED_ACTORS))
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "kontrak_traceability.py"), encoding="utf-8").read()
impor = [n for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.Import, ast.ImportFrom))]
cek("kontrak deterministik: tanpa impor apa pun (tanpa jam, acak, berkas, jaringan)", impor == [], f"{len(impor)} impor")

print("== A2. Hak akses: siapa boleh memanggil metode apa ==")
argumen = {"ship": {"recipient": "Dealer"}, "recall": {"reason": "cacat"},
           "update": {"reason": "koreksi"}, "deactivate": {"reason": "salah input"}}
for metode, spec in kc.METHODS.items():
    boleh, ditolak_hak = [], []
    for aktor in core.ACTOR_ORDER:
        ok, alasan = kc.check(ttx(aktor, "PX", metode, **argumen.get(metode, {})), {})
        (ditolak_hak if "tidak berhak" in alasan else boleh).append(aktor)
    cek(f"{metode}: hanya {', '.join(spec['roles'])} yang lolos pemeriksaan hak akses",
        tuple(boleh) == tuple(a for a in core.ACTOR_ORDER if a in spec["roles"]), f"lolos hak akses: {boleh}")

print("== A3. Siklus dan serah terima (custody) ==")
L = ledger_baru()
L.add_to_pool(ttx("Produsen", "SP-1", "produce"))
st, _ = L.add_to_pool(ttx("Distributor", "SP-1", "ship", recipient="Bengkel"))
cek("Distributor mengirim SP-1 ke Bengkel", st == "NEW")
st, alasan = alasan_pool(L, ttx("Dealer", "SP-1", "receive"))
cek("Dealer TIDAK boleh menerima kiriman yang dituju ke Bengkel", st == "REJECT" and "dikirim ke 'Bengkel'" in alasan, alasan)
st, alasan = alasan_pool(L, ttx("Bengkel", "SP-1", "install"))
cek("install sebelum receive ditolak (urutan siklus)", st == "REJECT" and "butuh status RECEIVED" in alasan, alasan)
mine_semua(L)
st, _ = L.add_to_pool(ttx("Bengkel", "SP-1", "receive"))
cek("Bengkel (penerima yang dituju) boleh menerima", st == "NEW")
st, _ = L.add_to_pool(ttx("Bengkel", "SP-1", "install"))
cek("lalu Bengkel boleh memasang (siklus tersambung dalam pool)", st == "NEW")
mine_semua(L)
r = L.part_info("SP-1")
cek("state: INSTALLED, pemegang Bengkel, penerima Bengkel, produsen Produsen",
    r["status"] == "INSTALLED" and r["holder"] == "Bengkel" and r["recipient"] == "Bengkel" and r["producer"] == "Produsen")

L.add_to_pool(ttx("Produsen", "SP-2", "produce"))
L.add_to_pool(ttx("Distributor", "SP-2", "ship", recipient="Dealer"))
mine_semua(L)
st, alasan = alasan_pool(L, ttx("Bengkel", "SP-2", "receive"))
cek("kiriman ke Dealer tidak bisa diterima Bengkel", st == "REJECT" and "dikirim ke 'Dealer'" in alasan, alasan)
L.add_to_pool(ttx("Produsen", "SP-3", "produce")); mine_semua(L)       # part baru: yang diuji murni aturan penerima
ditolak = []
for penerima in ("Penyusup", "Distributor", "Produsen"):
    st, alasan = alasan_pool(L, ttx("Distributor", "SP-3", "ship", recipient=penerima))
    ditolak.append(st == "REJECT" and "penerima" in alasan and "tidak valid" in alasan)
cek("penerima di luar {Dealer, Bengkel} ditolak (Penyusup, Distributor, Produsen)", all(ditolak))

print("== A4. Argumen, versi kontrak, dan keselarasan status ==")
L = ledger_baru()
L.add_to_pool(ttx("Produsen", "SP-1", "produce")); mine_semua(L)
st, alasan = alasan_pool(L, ttx("Distributor", "SP-1", "ship"))
cek("ship tanpa recipient ditolak", st == "REJECT" and "argumen ship harus tepat" in alasan, alasan)
st, alasan = alasan_pool(L, ttx("Produsen", "SP-9", "produce", warna="merah"))
cek("produce dengan argumen asing ditolak", st == "REJECT" and "argumen produce harus tepat" in alasan, alasan)
st, alasan = alasan_pool(L, ttx("Produsen", "SP-1", "recall"))
cek("recall tanpa reason ditolak", st == "REJECT" and "argumen recall harus tepat" in alasan, alasan)
dasar = ttx("Produsen", "SP-9", "produce")
for judul, tx, kata in [
    ("versi kontrak tidak dikenal (9.9)", palsu(dasar, version="9.9"), "versi kontrak"),
    ("kontrak lain ('pembayaran')", palsu(dasar, contract="pembayaran"), "tidak dikenal"),
    ("metode tidak ada ('burn')", palsu(dasar, method="burn"), "tidak ada"),
    ("status tidak sesuai metode (produce tetapi SHIPPED)", palsu(dasar, status="SHIPPED"), "tidak sesuai metode"),
]:
    st, alasan = alasan_pool(L, tx)
    cek(f"transaksi bertanda tangan sah tetapi {judul} -> DITOLAK", st == "REJECT" and kata in alasan, alasan)
ubah = copy.deepcopy(dasar); ubah["method"] = "install"
st, alasan = alasan_pool(L, ubah)
cek("method diubah tanpa tanda tangan ulang -> DITOLAK (tx_id tidak cocok)", st == "REJECT" and "dimanipulasi" in alasan, alasan)

print("== A5. Recall ==")
L = ledger_baru()
L.add_to_pool(ttx("Produsen", "SP-1", "produce")); L.add_to_pool(ttx("Produsen", "SP-2", "produce"))
mine_semua(L)
st, _ = L.add_to_pool(ttx("Produsen", "SP-1", "recall", reason="rem cacat"))
cek("Produsen boleh me-recall part yang diproduksinya", st == "NEW")
mine_semua(L)
r = L.part_info("SP-1")
cek("state: recalled, alasan tercatat, status siklus tidak berubah",
    r["recalled"] and r["recall_reason"] == "rem cacat" and r["status"] == "PRODUCED" and r["recalled_at"] is not None)
st, alasan = alasan_pool(L, ttx("Distributor", "SP-1", "ship", recipient="Dealer"))
cek("part yang di-recall tidak bisa dikirim", st == "REJECT" and "di-recall" in alasan and "diblokir" in alasan, alasan)
st, alasan = alasan_pool(L, ttx("Produsen", "SP-1", "recall", reason="lagi"))
cek("recall dua kali ditolak", st == "REJECT" and "sudah di-recall" in alasan, alasan)
st, alasan = alasan_pool(L, ttx("Produsen", "SP-404", "recall", reason="x"))
cek("recall part yang belum ada ditolak", st == "REJECT" and "belum ada" in alasan, alasan)
st, alasan = alasan_pool(L, ttx("Distributor", "SP-2", "recall", reason="x"))
cek("recall oleh aktor selain Produsen ditolak", st == "REJECT" and "tidak berhak" in alasan, alasan)
L.add_to_pool(ttx("Distributor", "SP-2", "ship", recipient="Dealer")); L.add_to_pool(ttx("Dealer", "SP-2", "receive"))
mine_semua(L)
L.add_to_pool(ttx("Produsen", "SP-2", "recall", reason="seri cacat")); mine_semua(L)
st, alasan = alasan_pool(L, ttx("Bengkel", "SP-2", "install"))
cek("part yang di-recall sebelum dipasang: install DIBLOKIR", st == "REJECT" and "di-recall" in alasan, alasan)

print("== A6. Garansi: dihitung dari timestamp block, deterministik ==")
L1 = ledger_baru()
L1.add_to_pool(ttx("Produsen", "SP-1", "produce")); L1.add_to_pool(ttx("Produsen", "SP-5", "produce"))
L1.add_to_pool(ttx("Distributor", "SP-1", "ship", recipient="Dealer")); L1.add_to_pool(ttx("Dealer", "SP-1", "receive"))
mine_semua(L1)
L1.add_to_pool(ttx("Bengkel", "SP-1", "install")); blk = L1.mine_pending()[0]
r = L1.part_info("SP-1", now=blk.timestamp + 1)
cek("installed_at = timestamp block yang memuat install (bukan jam node)", r["installed_at"] == blk.timestamp, f"{r['installed_at']}")
cek("warranty_until = installed_at + 365 hari", r["warranty_until"] == blk.timestamp + kc.WARRANTY_SECONDS)
cek("garansi AKTIF sesaat setelah dipasang", r["warranty_status"] == "AKTIF")
cek("garansi KEDALUWARSA setelah 365 hari + 1 detik",
    L1.part_info("SP-1", now=blk.timestamp + kc.WARRANTY_SECONDS + 1)["warranty_status"] == "KEDALUWARSA")
cek("part yang belum dipasang: BELUM_DIPASANG", L1.part_info("SP-5", now=blk.timestamp)["warranty_status"] == "BELUM_DIPASANG")
L2 = ledger_baru()
hasil = [L2.receive_block(b)[0] for b in L1.chain_dicts()[1:]]
cek("node lain menerima semua block yang sama", all(h == "ADDED" for h in hasil), str(hasil))
cek("world state IDENTIK di node lain (determinisme)", L1.parts_info(now=blk.timestamp) == L2.parts_info(now=blk.timestamp))
cek("state dibangun ulang dari rantai selalu sama",
    core.state_of_chain(L1.chain).parts == core.state_of_chain(L1.chain).parts == core.state_of_chain(L2.chain).parts)

print("== A7. Penegakan di level BLOCK (penambang curang tidak bisa menyelundupkan pelanggaran) ==")
curang = ttx("Dealer", "SP-66", "produce")                  # Dealer tidak berhak produce; tanda tangan SAH
st, alasan = alasan_pool(ledger_baru(), curang)
cek("pelanggaran hak akses ditolak di pool", st == "REJECT" and "tidak berhak" in alasan, alasan)
G = ledger_baru()
tip = G.tip()
blok = core.Block(tip.index + 1, [curang], tip.hash)
core.mine_with_retry(blok)
cek("block curang memenuhi PoW, hash, dan Merkle (hanya kontrak yang dilanggar)",
    blok.hash == core.compute_hash(blok) and core.verify_pow(blok))
st, alasan = G.receive_block(core.block_to_dict(blok))
cek("block yang memuat pelanggaran kontrak DITOLAK node", st == "REJECT" and "kontrak" in alasan, alasan)
ok, alasan = core.is_chain_valid([tip, blok])
cek("rantai yang memuatnya TIDAK SAH (is_chain_valid)", not ok and "kontrak" in alasan, alasan)
urutan = core.Block(1, [ttx("Distributor", "SP-77", "ship", recipient="Dealer"), ttx("Produsen", "SP-77", "produce")],
                    core.GENESIS_HASH)
core.mine_with_retry(urutan)
st, alasan = ledger_baru().receive_block(core.block_to_dict(urutan))
cek("block dengan urutan transaksi melanggar siklus (ship sebelum produce) DITOLAK", st == "REJECT" and "kontrak" in alasan, alasan)
bagus = core.Block(1, [ttx("Produsen", "SP-77", "produce"), ttx("Distributor", "SP-77", "ship", recipient="Dealer")],
                   core.GENESIS_HASH)
core.mine_with_retry(bagus)
st, alasan = ledger_baru().receive_block(core.block_to_dict(bagus))
cek("urutan yang benar dalam satu block DITERIMA", st == "ADDED", alasan)

print("\n==================== BAGIAN B: KONTRAK DI JARINGAN (2 NODE) ====================")
P1, P2 = 9231, 9232
N1 = Node("N1", P1, ["Produsen", "Distributor"], [f"127.0.0.1:{P2}"])
N2 = Node("N2", P2, ["Dealer", "Bengkel"], [f"127.0.0.1:{P1}"])


def tunggu(kondisi, detik=8.0):
    batas = time.time() + detik
    while time.time() < batas:
        if kondisi():
            return True
        time.sleep(0.2)
    return False


def part(node, pid):
    return node.req("GET", f"/parts/{pid}")


try:
    print("== B1. Deskripsi kontrak lewat HTTP ==")
    N1.start(); N2.start()
    time.sleep(1.5)
    s1, c1 = N1.req("GET", "/contract")
    s2, c2 = N2.req("GET", "/contract")
    cek("GET /contract -> 200, id dan versi kontrak", s1 == 200 and c1["id"] == "traceability" and c1["version"] == "1.1")
    cek("kedua node menjalankan kontrak yang sama", c1 == c2)
    cek("GET /status menyebut kontrak yang dijalankan", N1.status()["kontrak"] == "traceability v1.1")

    print("== B2. Kontrak ditegakkan di jaringan ==")
    st, r = N2.buat_tx("Dealer", "SP-1", method="produce")
    cek("Dealer memanggil produce -> 409 (tidak berhak)", st == 409 and "tidak berhak" in r.get("reason", ""), r.get("reason"))
    cek("log node mencatat [CONTRACT] DITOLAK", "[CONTRACT]" in N2.log() and "DITOLAK" in N2.log())
    st, r = N1.buat_tx("Distributor", "SP-1", status="SHIPPED")
    cek("ship sebelum produce -> 409", st == 409 and "belum ada" in r.get("reason", ""), r.get("reason"))
    st, r = N1.buat_tx("Produsen", "SP-1", method="produce")
    cek("Produsen produce SP-1 -> 201", st == 201)
    st, r = N1.buat_tx("Distributor", "SP-1", method="ship", args={"recipient": "Bengkel"})
    cek("Distributor mengirim SP-1 ke Bengkel -> 201", st == 201)
    cek("kedua transaksi sampai ke pool node lain", tunggu(lambda: N2.status()["pool"] == 2))
    st, r = N2.buat_tx("Dealer", "SP-1", method="receive")
    cek("Dealer menerima kiriman yang dituju ke Bengkel -> 409", st == 409 and "dikirim ke 'Bengkel'" in r.get("reason", ""), r.get("reason"))
    st, r = N2.buat_tx("Bengkel", "SP-1", method="receive")
    cek("Bengkel menerima kiriman yang dituju kepadanya -> 201", st == 201)
    st, r = N2.tambang()
    cek("N2 menambang block berisi 3 transaksi (produce, ship, receive)", st == 201 and len(r["block"]["transactions"]) == 3, str(st))
    cek("kedua node punya 1 block", tunggu(lambda: N1.status()["jumlah_block"] == 1 and N2.status()["jumlah_block"] == 1))

    print("== B3. World state sama di semua node (GET /parts) ==")
    s1, a = part(N1, "SP-1"); s2, b = part(N2, "SP-1")
    cek("GET /parts/SP-1 -> 200 di kedua node", s1 == 200 and s2 == 200)
    cek("catatan part identik di kedua node", a["part"] == b["part"])
    cek("state: RECEIVED, pemegang Bengkel, penerima Bengkel",
        a["part"]["status"] == "RECEIVED" and a["part"]["holder"] == "Bengkel" and a["part"]["recipient"] == "Bengkel")
    s3, e = part(N1, "SP-404")
    cek("GET /parts/<part tidak ada> -> 404", s3 == 404 and e["type"] == "ERROR", str(s3))
    cek("DELETE /parts/SP-1 -> 405", N1.req("DELETE", "/parts/SP-1")[0] == 405)

    print("== B4. Garansi dari timestamp block ==")
    st, r = N2.buat_tx("Bengkel", "SP-1", method="install")
    cek("Bengkel install SP-1 -> 201", st == 201)
    st, r = N1.tambang()
    cek("N1 menambang block 2 (install)", st == 201 and r["block"]["index"] == 2)
    ts_block = r["block"]["timestamp"]
    cek("kedua node punya 2 block", tunggu(lambda: N2.status()["jumlah_block"] == 2))
    pa, pb = part(N1, "SP-1")[1]["part"], part(N2, "SP-1")[1]["part"]
    cek("installed_at = timestamp block yang memuat install, sama di kedua node",
        pa["installed_at"] == ts_block and pb["installed_at"] == ts_block)
    cek("warranty_until = installed_at + 365 hari", pa["warranty_until"] == ts_block + 365 * 24 * 3600)
    cek("garansi AKTIF", pa["warranty_status"] == "AKTIF" and pb["warranty_status"] == "AKTIF")

    print("== B5. Recall ==")
    N1.buat_tx("Produsen", "SP-2", method="produce"); N1.tambang()
    st, r = N1.buat_tx("Produsen", "SP-2", method="recall", args={"reason": "cacat material"})
    cek("Produsen me-recall SP-2 -> 201", st == 201)
    N2.tambang()
    pr = part(N2, "SP-2")[1]["part"]
    cek("recall tercatat di kedua node (dibaca dari node yang menambang)", pr["recalled"] and pr["recall_reason"] == "cacat material")
    st, r = N1.buat_tx("Distributor", "SP-2", method="ship", args={"recipient": "Dealer"})
    cek("SP-2 yang di-recall tidak bisa dikirim -> 409", st == 409 and "di-recall" in r.get("reason", ""), r.get("reason"))
    st, r = N1.buat_tx("Produsen", "SP-1", method="recall", args={"reason": "cacat setelah dipasang"})
    cek("part yang SUDAH terpasang tetap bisa di-recall (ditandai) -> 201", st == 201)
    N2.tambang()
    pc = part(N1, "SP-1")[1]["part"]
    cek("SP-1: tetap INSTALLED tetapi ditandai recalled, garansi tetap tercatat",
        pc["status"] == "INSTALLED" and pc["recalled"] and pc["warranty_until"] == ts_block + 365 * 24 * 3600)

    print("== B6. Konsistensi, log, dan pemulihan ==")
    sp1, sp2 = N1.req("GET", "/parts")[1]["parts"], N2.req("GET", "/parts")[1]["parts"]
    cek("GET /parts: dua suku cadang, identik di kedua node", set(sp1) == {"SP-1", "SP-2"} and sp1 == sp2)
    cek("chain valid di kedua node", N1.status()["chain_valid"] and N2.status()["chain_valid"])
    cek("log N1 memuat [CONTRACT] LOLOS", "[CONTRACT] traceability v1.1 produce(SP-1) oleh Produsen LOLOS" in N1.log())
    cek("log N1 memuat pemanggilan dengan argumen", "ship(SP-1, recipient=Bengkel)" in N1.log())
    sebelum = N2.req("GET", "/parts")[1]["parts"]
    time.sleep(2.5)
    N2.stop()
    N2 = Node("N2", P2, ["Dealer", "Bengkel"], [f"127.0.0.1:{P1}"], data_dir=N2.data_dir, tmp=N2.tmp).start()
    time.sleep(1.0)
    cek("setelah node dimatikan dan dinyalakan lagi, world state pulih dari rantai",
        N2.req("GET", "/parts")[1]["parts"] == sebelum)
finally:
    N1.stop()
    try:
        N2.stop()
    except Exception:
        pass
sys.exit(u.ringkasan())
