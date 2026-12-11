"""Squishie Lab engine service.

* Takes mould jobs from the database queue (claim_job), makes and checks the mould,
  writes the STL files, reads them back, and saves the result (complete_job).
* Deletes files whose rows were deleted (file_deletions).
* Keeps the files of each design's 3 newest moulds only.
* Answers the API on 127.0.0.1:7801: drawing photo -> design piece, and the shape catalog.

Run several copies to share the work: the queue never gives two engines the same job.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import psycopg  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from squish_engine import ENGINE_VERSION  # noqa: E402
from squish_engine.catalog import catalog  # noqa: E402
from squish_engine.drawing import DrawingError, convert  # noqa: E402
from squish_engine.field import DesignError  # noqa: E402
from squish_engine.mould import MouldError, make_mould, verify_stl, write_stl  # noqa: E402

MOULD_DIR = os.environ.get("SQUISHIE_MOULDS", os.path.join(ROOT, "moulds", "jobs"))
PORT = int(os.environ.get("ENGINE_PORT", 7801))
KEEP_PER_DESIGN = 3
WORKER = f"{socket.gethostname()}:{os.getpid()}"


def conninfo():
    return (f"host={os.environ.get('PGHOST', '/tmp')} port={os.environ.get('PGPORT', '5432')} "
            f"dbname={os.environ.get('PGDATABASE', 'squishie_lab')} "
            f"user={os.environ.get('PGUSER', os.environ.get('USER', 'root'))}")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ jobs

def run_job(conn, job) -> None:
    jid = str(job["id"])
    with conn.cursor() as cur:
        cur.execute("""SELECT r.spec, r.design_id, p.bed_x_mm, p.bed_y_mm, p.bed_z_mm
                         FROM design_revisions r, printer_profiles p
                        WHERE r.id = %s AND p.id = %s""", (job["revision_id"], job["printer_profile_id"]))
        row = cur.fetchone()
        spec, design_id = row["spec"], row["design_id"]
        bx, by, bz = row["bed_x_mm"], row["bed_y_mm"], row["bed_z_mm"]
    conn.commit()
    design = dict(spec)
    design["size_mm"] = float(job["size_mm"])
    t0 = time.perf_counter()
    try:
        m = make_mould(design, printer_bed=(float(bx), float(by), float(bz)))
    except (MouldError, DesignError, ValueError) as e:
        with conn.cursor() as cur:
            cur.execute("SELECT fail_job(%s, %s, %s, false)", (jid, WORKER, str(e)))
        conn.commit()
        log("job", jid[:8], "could not be made:", e)
        return
    folder = os.path.join(MOULD_DIR, jid)
    os.makedirs(folder, exist_ok=True)
    parts = []
    for name, verts, faces, vol in (
        [(h.name, h.verts, h.faces, h.manifold.volume()) for h in m.halves] +
        [("toy", m.toy.verts, m.toy.faces, m.toy_manifold.volume())]
    ):
        path = os.path.join(folder, f"{name}.stl")
        write_stl(path, verts, faces)
        rb = verify_stl(path, vol)
        parts.append({"part": name, "file_path": path, "bytes": os.path.getsize(path),
                      "triangles": int(len(faces)), "volume_mm3": round(vol, 1),
                      "watertight": bool(m.checks.get(f"{name}_closed", {"ok": True})["ok"] and rb["watertight"]),
                      "read_back_ok": bool(rb["ok"])})
    ms = int((time.perf_counter() - t0) * 1000)
    facts = json.loads(json.dumps(m.facts, default=float))
    checks = json.loads(json.dumps(m.checks, default=float))
    with conn.cursor() as cur:
        cur.execute("SELECT complete_job(%s, %s, %s, %s, %s, %s, %s)",
                    (jid, WORKER, Jsonb(facts), Jsonb(checks), Jsonb(m.warnings), ms, Jsonb(parts)))
        # Keep the files of each design's newest moulds only.
        cur.execute("""DELETE FROM mould_jobs WHERE id IN (
                         SELECT j.id FROM mould_jobs j JOIN design_revisions r ON r.id = j.revision_id
                          WHERE r.design_id = %s AND j.status IN ('done', 'failed')
                          ORDER BY j.created_at DESC OFFSET %s)""", (design_id, KEEP_PER_DESIGN))
    conn.commit()
    log("job", jid[:8], "done in", ms, "ms")


def clean_files(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT id, path FROM file_deletions WHERE done_at IS NULL ORDER BY id LIMIT 200")
        rows = cur.fetchall()
        for fid, path in rows:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            folder = os.path.dirname(path)
            try:
                if folder.startswith(MOULD_DIR) and not os.listdir(folder):
                    os.rmdir(folder)
            except OSError:
                pass
            cur.execute("UPDATE file_deletions SET done_at = now() WHERE id = %s", (fid,))
    conn.commit()


def worker_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            with psycopg.connect(conninfo(), row_factory=psycopg.rows.dict_row) as conn, \
                 psycopg.connect(conninfo(), autocommit=True) as listen:
                listen.execute("LISTEN mould_queued")
                log("engine", WORKER, "waiting for jobs")
                while not stop.is_set():
                    with conn.cursor() as cur:
                        cur.execute("SELECT * FROM claim_job(%s)", (WORKER,))
                        job = cur.fetchone()
                    conn.commit()
                    if job:
                        try:
                            run_job(conn, job)
                        except Exception as e:  # engine bug: let another try, up to max_attempts
                            conn.rollback()
                            traceback.print_exc()
                            with conn.cursor() as cur:
                                cur.execute("SELECT fail_job(%s, %s, %s, true)", (str(job["id"]), WORKER, f"engine error: {e}"))
                            conn.commit()
                        continue
                    clean_files(conn)
                    for _ in listen.notifies(timeout=2.0, stop_after=1):
                        pass
        except psycopg.OperationalError as e:
            log("database not reachable, retrying:", e)
            time.sleep(2)


# ------------------------------------------------------------------ local HTTP for the API

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            return self._send(200, {"ok": True, "engine_version": ENGINE_VERSION, "worker": WORKER})
        if self.path == "/catalog":
            return self._send(200, catalog())
        return self._send(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if self.path != "/drawing":
            return self._send(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length", 0))
        if n <= 0 or n > 12 * 1024 * 1024:
            return self._send(413, {"error": "The photo must be smaller than 12 MB."})
        data = self.rfile.read(n)   # kept in memory only; never written to disk
        try:
            piece = convert(data)
        except DrawingError as e:
            return self._send(422, {"error": str(e)})
        finally:
            del data
        return self._send(200, {"piece": piece})

    def log_message(self, *a):
        pass


def main():
    from squish_engine.textures import warm_up
    from squish_engine.mould import make_mould as mm
    warm_up()
    mm({"size_mm": 40, "pieces": [{"shape": "ball", "size": 0.8}]})   # first-use costs, before any child waits
    stop = threading.Event()
    t = threading.Thread(target=worker_loop, args=(stop,), daemon=True)
    t.start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    log(f"engine {ENGINE_VERSION} listening on 127.0.0.1:{PORT}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()
