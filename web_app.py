# -*- coding: utf-8 -*-
"""
web_app.py -- APLIKASI WEB (Flask) untuk blockchain traceability suku cadang.   [BARU - C.3 dan D]

Aplikasi web TIDAK menyimpan data dan TIDAK menandatangani apa pun: ia hanya klien HTTP yang terhubung
ke SATU node (node.py). Semua operasi lewat node:

    Create -> POST /transactions/create (method produce)   -> pool -> POST /mine -> block baru
    Read   -> GET  /db/parts, /db/parts/<id>                (SQLite turunan rantai + riwayat dari rantai)
    Update -> POST /transactions/create (method update, atau ship/receive/install/recall)
    Delete -> POST /transactions/create (method deactivate) = SOFT DELETE, block lama tidak dihapus

Menjalankan (setelah node menyala):
    python web_app.py --node 127.0.0.1:9001 --port 5000
Lalu buka http://127.0.0.1:5000 . Siapkan DUA jendela: browser (aplikasi) dan terminal node (log blockchain).
"""
import argparse
import http.client
import json
import os
import time

from flask import Flask, flash, redirect, render_template, request, url_for

NODE = {"host": "127.0.0.1", "port": 9001}
FIELD_DETAIL = ("part_name", "origin", "destination", "vehicle_id")

app = Flask(__name__)
app.secret_key = "lab-traceability-bukan-untuk-produksi"


# ---------- klien HTTP ke node ----------

def call(metode, path, obj=None, host=None, port=None, timeout=20):
    """Panggil endpoint node. Return (status_http, dict). Node mati -> (0, {type: ERROR})."""
    host, port = host or NODE["host"], port or NODE["port"]
    try:
        c = http.client.HTTPConnection(host, port, timeout=timeout)
        isi = json.dumps(obj).encode("utf-8") if obj is not None else None
        c.request(metode, path, body=isi, headers={"Content-Type": "application/json"} if isi else {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data.decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException) as e:
        return 0, {"type": "ERROR", "reason": f"node {host}:{port} tidak terjangkau ({e})"}


@app.template_filter("waktu")
def f_waktu(ts):
    if not ts:
        return "-"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


@app.template_filter("nilai")
def f_nilai(v):
    if v is None:
        return "(kosong)"
    if v is True:
        return "ya"
    if v is False:
        return "tidak"
    return str(v)


@app.context_processor
def konteks():
    st, s = call("GET", "/status", timeout=3)
    return {"node_addr": f"{NODE['host']}:{NODE['port']}", "node_status": s if st == 200 else None}


def aktor_lokal():
    st, s = call("GET", "/status", timeout=5)
    return s.get("aktor_lokal", []) if st == 200 else []


def kirim_tx(sender, part_id, method, args=None, detail=None, tambang=True):
    """Buat transaksi di node (ditandatangani), lalu (opsional) tambang. Hasil ditampilkan lewat flash.
    Return True bila transaksi masuk pool."""
    body = {"sender": sender, "part_id": part_id, "method": method, "args": args or {}}
    body.update({k: v for k, v in (detail or {}).items() if v})
    st, r = call("POST", "/transactions/create", body)
    if st != 201:
        flash(f"DITOLAK ({st}): {r.get('reason', r)} -- tidak ada block yang dibuat.", "err")
        return False
    flash(f"Transaksi {method}({part_id}) oleh {sender} ditandatangani dan masuk pool (tx {r['tx_id'][:12]}...).", "ok")
    if tambang:
        st, m = call("POST", "/mine", {}, timeout=600)
        if st == 201:
            b = m["block"]
            flash(f"Block #{b['index']} berhasil ditambang (nonce={b['nonce']}, {m['percobaan']:,} percobaan, "
                  f"{m['detik']} detik) dan disiarkan ke peer.", "ok")
        else:
            flash(f"Penambangan gagal: {m.get('reason', m)}", "err")
    else:
        flash("Transaksi menunggu di pool; tambang dari halaman Pool.", "info")
    return True


# ---------- beranda ----------

@app.route("/")
def index():
    st, s = call("GET", "/status")
    return render_template("index.html", s=s if st == 200 else None, galat=None if st == 200 else s.get("reason"))


# ---------- READ ----------

@app.route("/parts")
def parts():
    semua = request.args.get("inactive") == "1"
    st, r = call("GET", "/db/parts" + ("?inactive=1" if semua else ""))
    if st != 200:
        flash(r.get("reason", "gagal membaca basis data"), "err")
    return render_template("parts.html", parts=r.get("parts", []), semua=semua)


@app.route("/parts/<pid>")
def part_detail(pid):
    st, r = call("GET", "/db/parts/" + pid)
    if st != 200:
        flash(f"{r.get('reason', 'part tidak ditemukan')} (cek basis data di menu Database)", "err")
        return redirect(url_for("parts"))
    return render_template("part_detail.html", p=r["part"], hist=r["history"], aktor=aktor_lokal())


# ---------- CREATE ----------

@app.route("/parts/new", methods=["GET", "POST"])
def part_new():
    if request.method == "POST":
        f = request.form
        detail = {k: f.get(k, "").strip() for k in FIELD_DETAIL}
        pid = f.get("part_id", "").strip()
        if not pid or not all(detail.values()):
            flash("Semua field wajib diisi.", "err")
        elif kirim_tx(f.get("sender", "Produsen"), pid, "produce", detail=detail, tambang=bool(f.get("tambang"))):
            return redirect(url_for("parts"))
    return render_template("part_form.html", mode="new", p={}, aktor=aktor_lokal())


# ---------- UPDATE ----------

@app.route("/parts/<pid>/edit", methods=["GET", "POST"])
def part_edit(pid):
    st, r = call("GET", "/db/parts/" + pid)
    if st != 200:
        flash(r.get("reason", "part tidak ditemukan"), "err")
        return redirect(url_for("parts"))
    p = r["part"]
    if request.method == "POST":
        f = request.form
        detail = {k: f.get(k, "").strip() for k in FIELD_DETAIL}
        alasan = f.get("reason", "").strip()
        if not alasan or not all(detail.values()):
            flash("Semua field dan alasan perubahan wajib diisi.", "err")
        elif kirim_tx(f.get("sender", "Produsen"), pid, "update", args={"reason": alasan}, detail=detail,
                      tambang=bool(f.get("tambang"))):
            return redirect(url_for("part_detail", pid=pid))
    return render_template("part_form.html", mode="edit", p=p, aktor=aktor_lokal())


@app.route("/parts/<pid>/status", methods=["POST"])
def part_status(pid):
    """Pembaruan siklus (ship/receive/install/recall) -- juga operasi Update pada state part."""
    f = request.form
    metode, sender = f.get("method"), f.get("sender")
    st, r = call("GET", "/db/parts/" + pid)
    p = r.get("part", {}) if st == 200 else {}
    args, detail = {}, {}
    if metode == "ship":
        args["recipient"] = f.get("recipient", "Dealer")
        detail = {"origin": p.get("holder"), "destination": args["recipient"]}
    elif metode in ("receive", "install"):
        detail = {"origin": p.get("holder"), "destination": sender}
    elif metode == "recall":
        args["reason"] = f.get("reason", "").strip() or "cacat produksi"
    kirim_tx(sender, pid, metode, args=args, detail=detail, tambang=bool(f.get("tambang")))
    return redirect(url_for("part_detail", pid=pid))


# ---------- DELETE (soft delete) ----------

@app.route("/parts/<pid>/deactivate", methods=["POST"])
def part_deactivate(pid):
    f = request.form
    alasan = f.get("reason", "").strip() or "data tidak dipakai lagi"
    ok = kirim_tx(f.get("sender", "Produsen"), pid, "deactivate", args={"reason": alasan}, tambang=bool(f.get("tambang")))
    return redirect(url_for("parts") if ok else url_for("part_detail", pid=pid))


# ---------- smart contract ----------

@app.route("/kontrak", methods=["GET", "POST"])
def kontrak():
    if request.method == "POST":
        f = request.form
        metode = f.get("method")
        args = {}
        if metode == "ship":
            args["recipient"] = f.get("recipient", "Dealer")
        if metode in ("recall", "update", "deactivate"):
            args["reason"] = f.get("reason", "").strip() or "-"
        detail = {k: f.get(k, "").strip() for k in FIELD_DETAIL} if metode in ("produce", "update") else {}
        kirim_tx(f.get("sender"), f.get("part_id", "").strip(), metode, args=args, detail=detail,
                 tambang=bool(f.get("tambang")))
        return redirect(url_for("kontrak"))
    st, c = call("GET", "/contract")
    st2, ps = call("GET", "/parts")
    return render_template("kontrak.html", c=c if st == 200 else None, ps=ps.get("parts", {}), aktor=aktor_lokal())


# ---------- pool dan chain ----------

@app.route("/pool", methods=["GET", "POST"])
def pool():
    if request.method == "POST":
        st, m = call("POST", "/mine", {}, timeout=600)
        if st == 201:
            b = m["block"]
            flash(f"Block #{b['index']} ditambang (nonce={b['nonce']}, {m['percobaan']:,} percobaan, {m['detik']} detik).", "ok")
        else:
            flash(f"Penambangan gagal: {m.get('reason', m)}", "err")
        return redirect(url_for("pool"))
    st, r = call("GET", "/transactions")
    return render_template("pool.html", txs=r.get("transactions", []))


@app.route("/chain")
def chain():
    st, r = call("GET", "/chain")
    return render_template("chain.html", blocks=r.get("blocks", []))


# ---------- integritas: verifikasi, manipulasi, database ----------

@app.route("/verifikasi", methods=["GET", "POST"])
def verifikasi():
    if request.method == "POST":
        aksi = request.form.get("aksi")
        if aksi == "rusak":
            try:
                idx = int(request.form.get("index", "1"))
            except ValueError:
                idx = 1
            st, r = call("POST", "/demo/tamper", {"index": idx})
            flash(f"Data block #{idx} DIUBAH langsung (part_id '{r.get('asli')}' -> '{r.get('diubah')}'). Jalankan verifikasi."
                  if st == 200 else f"Gagal: {r.get('reason')}", "info" if st == 200 else "err")
        elif aksi == "pulihkan":
            st, r = call("POST", "/demo/restore", {})
            flash(f"Block {r.get('dipulihkan')} dipulihkan ke isi asli.", "ok")
        return redirect(url_for("verifikasi"))
    st, r = call("GET", "/verify")
    return render_template("verifikasi.html", v=r if st == 200 else None, galat=None if st == 200 else r.get("reason"))


@app.route("/database", methods=["GET", "POST"])
def database():
    if request.method == "POST":
        aksi = request.form.get("aksi")
        if aksi == "kosongkan":
            st, r = call("POST", "/db/wipe", {})
            flash(f"Basis data DIKOSONGKAN: {r['sebelum']['parts']} part / {r['sebelum']['riwayat']} riwayat -> "
                  f"{r['sesudah']['parts']} / {r['sesudah']['riwayat']}. Rantai tidak disentuh.", "info")
        elif aksi == "bangun":
            st, r = call("POST", "/db/rebuild", {})
            if st == 200:
                s = r["ringkasan"]
                flash(f"Basis data dibangun ulang dari rantai: {s['blocks']} block -> {s['parts']} part "
                      f"({s['aktif']} aktif, {s['nonaktif']} nonaktif), {s['riwayat']} baris riwayat.", "ok")
            else:
                flash(f"Gagal: {r.get('reason')}", "err")
        return redirect(url_for("database"))
    st, r = call("GET", "/db/status")
    st2, p = call("GET", "/db/parts?inactive=1")
    return render_template("database.html", db=r.get("db"), parts=p.get("parts", []))


# ---------- jaringan ----------

@app.route("/jaringan", methods=["GET", "POST"])
def jaringan():
    if request.method == "POST":
        aksi = request.form.get("aksi")
        if aksi == "resolve":
            st, r = call("POST", "/nodes/resolve", {}, timeout=120)
            if st == 200:
                tj = ", ".join(f"{h['peer']}={'terjangkau' if h['terjangkau'] else 'MATI'}" for h in r["hasil"])
                flash(f"Resolve selesai: {r['jumlah_block']} block di node ini; fork ditangani: {r['fork_ditangani']}; {tj}", "ok")
            else:
                flash(f"Resolve gagal: {r.get('reason')}", "err")
        elif aksi == "peer":
            st, r = call("POST", "/peers", {"peer": request.form.get("peer", "").strip()})
            flash(f"Peer ditambahkan: {r.get('peers')}" if st in (200, 201) else f"Gagal: {r.get('reason')}",
                  "ok" if st in (200, 201) else "err")
        elif aksi == "serang":
            st, r = call("POST", "/demo/forge-block", {}, timeout=60)
            if st == 200:
                for h in r["hasil"]:
                    flash(f"Block palsu #{r['index']} (tanpa PoW, nonce={r['nonce']}) -> {h['peer']}: "
                          f"{'DITERIMA (!)' if h['diterima'] else 'DITOLAK'} HTTP {h['http_status']}: {h['alasan']}",
                          "err" if h["diterima"] else "ok")
            else:
                flash(f"Gagal: {r.get('reason')}", "err")
        return redirect(url_for("jaringan"))
    st, s = call("GET", "/status")
    baris = []
    if st == 200:
        baris.append({"alamat": f"{NODE['host']}:{NODE['port']} (node ini)", "ok": True, "s": s})
        for peer in s.get("peers", []):
            h, _, p = peer.rpartition(":")
            ps, r = call("GET", "/status", host=h, port=int(p), timeout=3)
            baris.append({"alamat": peer, "ok": ps == 200, "s": r if ps == 200 else None, "galat": r.get("reason")})
    return render_template("jaringan.html", baris=baris, self_status=s if st == 200 else None)


def main():
    ap = argparse.ArgumentParser(description="Aplikasi web traceability suku cadang (klien dari satu node).")
    ap.add_argument("--node", default=os.environ.get("NODE_ADDR", "127.0.0.1:9001"), help="alamat node host:port")
    ap.add_argument("--port", type=int, default=5000, help="port aplikasi web")
    ap.add_argument("--host", default="127.0.0.1", help="alamat bind web (127.0.0.1 = hanya laptop ini)")
    a = ap.parse_args()
    h, _, p = a.node.rpartition(":")
    NODE["host"], NODE["port"] = h or "127.0.0.1", int(p)
    print(f"[WEB] Aplikasi web di http://{a.host}:{a.port}  terhubung ke node {NODE['host']}:{NODE['port']}")
    app.run(host=a.host, port=a.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
