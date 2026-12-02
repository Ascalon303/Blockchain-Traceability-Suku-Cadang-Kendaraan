# -*- coding: utf-8 -*-
"""
SMART CONTRACT "traceability" -- aturan siklus suku cadang kendaraan.

Skema: kontrak bergaya chaincode / transaction family (Hyperledger Fabric dan
Sawtooth). Kode kontrak dipasang di perangkat lunak setiap node (jaringan
permissioned), dipanggil lewat TRANSAKSI bertanda tangan yang memuat
(kontrak, versi, metode, argumen), dan dijalankan IDENTIK oleh semua node:

  - saat transaksi masuk transaction pool  -> check()  (ditolak bila melanggar)
  - saat block divalidasi                  -> check() lalu apply() (ubah state)

Block yang memuat satu transaksi yang melanggar kontrak TIDAK SAH di semua node.

Prinsip yang dijaga modul ini:
  - DETERMINISTIK: tanpa jam lokal, angka acak, berkas, atau jaringan. Satu-satunya
    sumber waktu adalah `block_time` (timestamp header block) yang diberikan pemanggil.
  - STATE DARI RANTAI: "world state" (catatan tiap part_id) dibangun ulang dari
    seluruh transaksi di rantai oleh core (ChainState.apply -> apply() di sini).
  - MURNI: check() tidak mengubah apa pun; apply() hanya mengubah `parts` yang diberikan.

Empat kelompok aturan dalam satu kontrak:
  1. Siklus + hak akses : produce -> ship -> receive -> install, tiap metode hanya
                          boleh dipanggil aktor tertentu.
  2. Serah terima       : ship mencatat penerima (recipient); receive hanya sah dari
                          aktor penerima itu.
  3. Garansi + recall   : install memulai masa garansi (dari timestamp block);
                          recall (Produsen) memblokir kelanjutan siklus part itu.
  4. Ubah + nonaktifkan : (v1.1, pemetaan CRUD ke blockchain) update mengubah data part
                          sebagai block BARU; deactivate = SOFT DELETE (part ditandai
                          tidak aktif, block lama tidak pernah dihapus). Keduanya hanya
                          oleh produsen part dan ditolak setelah part terpasang (INSTALLED).

Versi kontrak (CONTRACT_VERSION) ikut ditandatangani di tiap transaksi; node menolak
versi yang tidak dikenalnya, sehingga semua node dipastikan menjalankan aturan yang sama.
"""

CONTRACT_ID = "traceability"
CONTRACT_VERSION = "1.1"

WARRANTY_DAYS = 365
WARRANTY_SECONDS = WARRANTY_DAYS * 24 * 3600     # masa garansi sejak instalasi
ARG_MAX_LEN = 200                                # batas panjang nilai argumen

# Aktor yang boleh menjadi penerima kiriman (argumen `recipient` pada `ship`).
RECEIVERS = ("Dealer", "Bengkel")

# Daftar metode: siapa yang boleh memanggil (roles), status hasil, dan argumen wajib.
# Status "RECALLED", "UPDATED", "DEACTIVATED" hanya label transaksi; status siklus part
# pada state tidak berubah.
METHODS = {
    "produce": {"roles": ("Produsen",),    "status": "PRODUCED",  "args": ()},
    "ship":    {"roles": ("Distributor",), "status": "SHIPPED",   "args": ("recipient",)},
    "receive": {"roles": RECEIVERS,        "status": "RECEIVED",  "args": ()},
    "install": {"roles": ("Bengkel",),     "status": "INSTALLED", "args": ()},
    "recall":  {"roles": ("Produsen",),    "status": "RECALLED",  "args": ("reason",)},
    # --- v1.1: Update dan Delete (soft delete) pada pemetaan CRUD -> blockchain ---
    "update":     {"roles": ("Produsen",), "status": "UPDATED",     "args": ("reason",)},
    "deactivate": {"roles": ("Produsen",), "status": "DEACTIVATED", "args": ("reason",)},
}

METHOD_FOR_STATUS = {m["status"]: name for name, m in METHODS.items()}
KNOWN_STATUSES = tuple(METHOD_FOR_STATUS)
LIFECYCLE_STATUSES = ("PRODUCED", "SHIPPED", "RECEIVED", "INSTALLED")

PREFIX = "kontrak: "          # semua alasan penolakan dari kontrak diawali ini


def methods_for_actor(actor):
    """Daftar metode yang BOLEH dipanggil `actor` (untuk menu dan dokumentasi)."""
    return [name for name, m in METHODS.items() if actor in m["roles"]]


def describe():
    """Ringkasan kontrak untuk endpoint GET /contract."""
    return {
        "id": CONTRACT_ID, "version": CONTRACT_VERSION,
        "warranty_days": WARRANTY_DAYS, "receivers": list(RECEIVERS),
        "methods": {n: {"roles": list(m["roles"]), "status": m["status"], "args": list(m["args"])}
                    for n, m in METHODS.items()},
    }


def new_record(producer):
    """Catatan satu suku cadang pada world state."""
    return {
        "status": "PRODUCED", "producer": producer, "holder": producer, "recipient": None,
        "installed_at": None, "warranty_until": None,
        "recalled": False, "recall_reason": None, "recalled_at": None,
        # v1.1: CRUD. active=False = soft delete (data tetap ada di rantai).
        "active": True, "deactivated_at": None, "deactivate_reason": None,
        "revision": 1, "created_at": None, "updated_at": None,
    }


def check(tx, parts):
    """Terapkan aturan kontrak pada transaksi `tx` terhadap `parts` (world state).
    Return (ok, alasan). TIDAK mengubah `parts`. Bentuk umum transaksi (field, tipe)
    sudah dicek core; di sini hanya aturan kontrak."""
    if tx["contract"] != CONTRACT_ID:
        return False, f"{PREFIX}kontrak '{tx['contract']}' tidak dikenal (hanya '{CONTRACT_ID}')"
    if tx["version"] != CONTRACT_VERSION:
        return False, (f"{PREFIX}versi kontrak '{tx['version']}' tidak didukung node ini "
                       f"(versi node: {CONTRACT_VERSION})")
    method = tx["method"]
    spec = METHODS.get(method)
    if spec is None:
        return False, f"{PREFIX}metode '{method}' tidak ada (pilihan: {', '.join(METHODS)})"
    if tx["status"] != spec["status"]:
        return False, f"{PREFIX}status '{tx['status']}' tidak sesuai metode {method} (seharusnya {spec['status']})"

    args = tx["args"]
    if set(args) != set(spec["args"]):
        perlu = ", ".join(spec["args"]) or "(tanpa argumen)"
        return False, f"{PREFIX}argumen {method} harus tepat: {perlu}"
    for k, v in args.items():
        if not isinstance(v, str) or not (1 <= len(v) <= ARG_MAX_LEN):
            return False, f"{PREFIX}argumen '{k}' harus string 1..{ARG_MAX_LEN} karakter"

    sender, part_id = tx["sender"], tx["part_id"]
    # --- 1. hak akses ---
    if sender not in spec["roles"]:
        return False, (f"{PREFIX}aktor '{sender}' tidak berhak memanggil {method} "
                       f"(hanya: {', '.join(spec['roles'])})")

    rec = parts.get(part_id)
    if method == "produce":
        if rec is not None:
            return False, f"{PREFIX}part '{part_id}' sudah pernah diproduksi (status {rec['status']})"
        return True, ""

    if rec is None:
        return False, f"{PREFIX}part '{part_id}' belum ada (belum diproduksi)"

    # --- 4. soft delete: part yang sudah dinonaktifkan tidak dapat diubah lagi oleh metode apa pun ---
    if not rec["active"]:
        return False, (f"{PREFIX}part '{part_id}' sudah dinonaktifkan (soft delete "
                       f"alasan: {rec['deactivate_reason']}); {method} diblokir")

    # --- 4. update / deactivate: hanya produsen part, dan hanya sebelum terpasang ---
    if method in ("update", "deactivate"):
        if rec["producer"] != sender:
            return False, f"{PREFIX}{method} hanya boleh oleh produsen part ('{rec['producer']}')"
        if rec["status"] == "INSTALLED":
            return False, (f"{PREFIX}{method} ditolak: part '{part_id}' sudah terpasang (INSTALLED), "
                           f"datanya dikunci demi jejak garansi")
        return True, ""

    # --- 3. recall ---
    if method == "recall":
        if rec["recalled"]:
            return False, f"{PREFIX}part '{part_id}' sudah di-recall"
        if rec["producer"] != sender:
            return False, f"{PREFIX}recall hanya boleh oleh produsen part ('{rec['producer']}')"
        return True, ""
    if rec["recalled"]:
        return False, f"{PREFIX}part '{part_id}' sudah di-recall; {method} diblokir"

    # --- 1. urutan siklus ---
    if method == "ship":
        if rec["status"] != "PRODUCED":
            return False, f"{PREFIX}ship butuh status PRODUCED, status part sekarang {rec['status']}"
        # --- 2. serah terima: penerima harus aktor yang berhak menerima ---
        if args["recipient"] not in RECEIVERS:
            return False, (f"{PREFIX}penerima '{args['recipient']}' tidak valid "
                           f"(pilihan: {', '.join(RECEIVERS)})")
    elif method == "receive":
        if rec["status"] != "SHIPPED":
            return False, f"{PREFIX}receive butuh status SHIPPED, status part sekarang {rec['status']}"
        # --- 2. serah terima: hanya penerima yang dituju yang boleh menerima ---
        if sender != rec["recipient"]:
            return False, (f"{PREFIX}part '{part_id}' dikirim ke '{rec['recipient']}', "
                           f"bukan ke '{sender}'")
    elif method == "install":
        if rec["status"] != "RECEIVED":
            return False, f"{PREFIX}install butuh status RECEIVED, status part sekarang {rec['status']}"
    return True, ""


def apply(tx, parts, block_time):
    """Ubah `parts` (world state) sesuai transaksi yang SUDAH lolos check().
    `block_time` = timestamp header block yang memuat transaksi (satu-satunya
    sumber waktu, agar hasilnya sama di semua node)."""
    method, part_id, sender = tx["method"], tx["part_id"], tx["sender"]
    if method == "produce":
        parts[part_id] = new_record(sender)
        parts[part_id]["created_at"] = parts[part_id]["updated_at"] = block_time
        return
    rec = parts[part_id]
    rec["updated_at"] = block_time
    if method == "update":
        rec["revision"] += 1
    elif method == "deactivate":
        rec["active"] = False
        rec["deactivate_reason"] = tx["args"]["reason"]
        rec["deactivated_at"] = block_time
    elif method == "ship":
        rec["status"], rec["holder"], rec["recipient"] = "SHIPPED", sender, tx["args"]["recipient"]
    elif method == "receive":
        rec["status"], rec["holder"] = "RECEIVED", sender
    elif method == "install":
        rec["status"], rec["holder"] = "INSTALLED", sender
        rec["installed_at"] = block_time
        rec["warranty_until"] = block_time + WARRANTY_SECONDS
    elif method == "recall":
        rec["recalled"] = True
        rec["recall_reason"] = tx["args"]["reason"]
        rec["recalled_at"] = block_time


def warranty_status(rec, now):
    """Status garansi sebuah part pada waktu `now` (hanya untuk pembacaan/kueri):
    BELUM_DIPASANG | AKTIF | KEDALUWARSA."""
    if rec is None or rec["warranty_until"] is None:
        return "BELUM_DIPASANG"
    return "AKTIF" if now <= rec["warranty_until"] else "KEDALUWARSA"
