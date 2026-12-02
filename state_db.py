# -*- coding: utf-8 -*-
"""
state_db.py -- BASIS DATA STATE (SQLite) yang diturunkan dari rantai.   [BARU - ketentuan C.3]

Prinsip: RANTAI adalah sumber kebenaran, SQLite hanya "tampilan" (cache) agar Read cepat
dan mudah dikueri. Isi basis data SELALU dapat dibuang lalu dibangun ulang dari rantai:

    wipe()     -> kosongkan semua tabel (mensimulasikan basis data rusak/hilang)
    rebuild()  -> putar ulang SELURUH transaksi di rantai (urut block) lewat smart contract
                  dan isi ulang tabel; hasilnya identik dengan sebelum dikosongkan.

Pemetaan CRUD (C.3):
    Create -> transaksi produce            -> baris baru di `parts`, 1 baris di `part_history`
    Read   -> SELECT dari `parts`; riwayat dari `part_history` (ditelusuri dari rantai)
    Update -> transaksi update/ship/...    -> block BARU; `parts` berubah, `part_history` bertambah
                                              (nilai lama + nilai baru + waktu block tetap tersimpan)
    Delete -> transaksi deactivate         -> soft delete: active=0; baris dan riwayatnya tetap ada,
                                              block tidak pernah dihapus

Hanya pustaka standar (sqlite3, json, threading). Rebuild hanya dilakukan dari rantai yang VALID.
"""
import copy
import json
import sqlite3
import threading
import time

import kontrak_traceability as contract

DETAIL_FIELDS = ("part_name", "origin", "destination", "vehicle_id")   # data domain (terenkripsi di envelope)
PLACEHOLDER = "-"                                                       # "tidak diisi" pada CREATE_TX

SKEMA = """
CREATE TABLE IF NOT EXISTS parts (
    part_id        TEXT PRIMARY KEY,
    part_name      TEXT, origin TEXT, destination TEXT, vehicle_id TEXT,
    status         TEXT, producer TEXT, holder TEXT, recipient TEXT,
    active         INTEGER NOT NULL, deactivate_reason TEXT, deactivated_at REAL,
    recalled       INTEGER NOT NULL, recall_reason TEXT,
    installed_at   REAL, warranty_until REAL,
    revision       INTEGER NOT NULL,
    created_block  INTEGER NOT NULL, last_block INTEGER NOT NULL,
    created_at     REAL, updated_at REAL,
    detail_visible INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS part_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    part_id     TEXT NOT NULL, seq INTEGER NOT NULL,
    block_index INTEGER NOT NULL, block_hash TEXT NOT NULL, block_time REAL NOT NULL,
    tx_id       TEXT NOT NULL, tx_time REAL NOT NULL,
    sender      TEXT NOT NULL, method TEXT NOT NULL, status TEXT NOT NULL,
    args        TEXT NOT NULL, changes TEXT NOT NULL, detail_visible INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_hist_part ON part_history(part_id, seq);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class StateDB:
    def __init__(self, path, decrypt):
        """`decrypt(tx)` -> dict detail atau None bila node ini tak memegang key pengirim."""
        self.path = path
        self.decrypt = decrypt
        self.lock = threading.RLock()
        self._cache = {}            # tx_id -> detail (hasil dekripsi RSA mahal; transaksi tak pernah berubah)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.executescript(SKEMA)
            self.conn.commit()

    # ---------- bangun / kosongkan ----------

    def wipe(self):
        with self.lock:
            self.conn.executescript("DELETE FROM part_history; DELETE FROM parts; DELETE FROM meta;")
            self.conn.commit()

    def _detail(self, tx):
        if tx["tx_id"] not in self._cache:
            try:
                self._cache[tx["tx_id"]] = self.decrypt(tx)
            except Exception:
                self._cache[tx["tx_id"]] = None
        return self._cache[tx["tx_id"]]

    def rebuild(self, chain):
        """Putar ulang seluruh rantai (list Block) dan isi ulang tabel dalam SATU transaksi SQL.
        Return ringkasan. Pemanggil bertanggung jawab memastikan rantai valid."""
        parts, data, seq = {}, {}, {}
        rows_hist = []
        created_block = {}
        for blk in chain:
            for tx in blk.transactions:
                pid = tx["part_id"]
                before = copy.deepcopy(parts.get(pid))
                contract.apply(tx, parts, blk.timestamp)
                after = parts[pid]
                det = self._detail(tx)
                cur = data.setdefault(pid, {k: None for k in DETAIL_FIELDS})
                changes = []
                if before is None:
                    created_block[pid] = blk.index
                for f in ("status", "holder", "recipient", "active", "recalled"):
                    lama = None if before is None else before.get(f)
                    baru = after.get(f)
                    if lama != baru:
                        changes.append({"field": f, "old": lama, "new": baru})
                if det is not None:
                    for f in DETAIL_FIELDS:
                        v = det.get(f)
                        if isinstance(v, str) and v != PLACEHOLDER and v != cur[f]:
                            changes.append({"field": f, "old": cur[f], "new": v})
                            cur[f] = v
                seq[pid] = seq.get(pid, 0) + 1
                rows_hist.append((pid, seq[pid], blk.index, blk.hash, blk.timestamp, tx["tx_id"],
                                  tx["timestamp"], tx["sender"], tx["method"], tx["status"],
                                  json.dumps(tx["args"], sort_keys=True), json.dumps(changes),
                                  1 if det is not None else 0))
                after["_last_block"] = blk.index
        with self.lock:
            cur_ = self.conn.cursor()
            cur_.execute("DELETE FROM part_history")
            cur_.execute("DELETE FROM parts")
            cur_.execute("DELETE FROM meta")
            for pid, rec in parts.items():
                d = data[pid]
                vis = 1 if d["part_name"] is not None else 0
                cur_.execute(
                    "INSERT INTO parts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pid, d["part_name"], d["origin"], d["destination"], d["vehicle_id"],
                     rec["status"], rec["producer"], rec["holder"], rec["recipient"],
                     1 if rec["active"] else 0, rec["deactivate_reason"], rec["deactivated_at"],
                     1 if rec["recalled"] else 0, rec["recall_reason"],
                     rec["installed_at"], rec["warranty_until"], rec["revision"],
                     created_block[pid], rec["_last_block"], rec["created_at"], rec["updated_at"], vis))
            cur_.executemany("INSERT INTO part_history (part_id,seq,block_index,block_hash,block_time,tx_id,"
                             "tx_time,sender,method,status,args,changes,detail_visible) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows_hist)
            tip = chain[-1]
            cur_.executemany("INSERT INTO meta VALUES (?,?)",
                             [("tip_index", str(tip.index)), ("tip_hash", tip.hash),
                              ("rebuilt_at", str(time.time()))])
            self.conn.commit()
        aktif = sum(1 for r in parts.values() if r["active"])
        return {"blocks": len(chain) - 1, "parts": len(parts), "aktif": aktif,
                "nonaktif": len(parts) - aktif, "riwayat": len(rows_hist)}

    # ---------- Read ----------

    def _row(self, r):
        d = dict(r)
        for k in ("active", "recalled", "detail_visible"):
            d[k] = bool(d[k])
        return d

    def list_parts(self, include_inactive=False):
        sql = "SELECT * FROM parts" + ("" if include_inactive else " WHERE active=1") + " ORDER BY created_block, part_id"
        with self.lock:
            return [self._row(r) for r in self.conn.execute(sql)]

    def get_part(self, part_id):
        with self.lock:
            r = self.conn.execute("SELECT * FROM parts WHERE part_id=?", (part_id,)).fetchone()
        return self._row(r) if r else None

    def history(self, part_id):
        with self.lock:
            rows = self.conn.execute("SELECT * FROM part_history WHERE part_id=? ORDER BY seq", (part_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["args"] = json.loads(d["args"])
            d["changes"] = json.loads(d["changes"])
            d["detail_visible"] = bool(d["detail_visible"])
            out.append(d)
        return out

    def counts(self):
        with self.lock:
            n = lambda sql: self.conn.execute(sql).fetchone()[0]
            meta = {r["key"]: r["value"] for r in self.conn.execute("SELECT * FROM meta")}
            return {"parts": n("SELECT COUNT(*) FROM parts"),
                    "aktif": n("SELECT COUNT(*) FROM parts WHERE active=1"),
                    "nonaktif": n("SELECT COUNT(*) FROM parts WHERE active=0"),
                    "riwayat": n("SELECT COUNT(*) FROM part_history"),
                    "tip_index": int(meta["tip_index"]) if "tip_index" in meta else None,
                    "tip_hash": meta.get("tip_hash"), "file": self.path}
