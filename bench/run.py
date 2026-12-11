"""Benchmark: seeded random designs -> two-part moulds -> STL files read back and checked.

Pass rules (all must hold for every design):
  * both halves closed, one piece each, STL-safe, and read back watertight by trimesh
  * cast volume: cavity = toy on screen within 1%
  * surface accuracy: toy mesh vs the shape's field within 2% (target 1%, reported)
  * halves do not overlap, walls intact, toy releases from the mould
  * each design, from seed to both STL files on disk, in under 1 second

Usage: python3 bench/run.py [--count N] [--workers W] [--keep K] [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor

for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(var, "1")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

from squish_engine.mould import make_mould, verify_stl, write_stl  # noqa: E402
from squish_engine.seeds import bench_seeds, random_design  # noqa: E402

LIMIT_S = 1.0

WARM_UP_DESIGN = {"size_mm": 40, "texture": {"name": "stone"}, "pieces": [
    {"shape": "ball", "size": 0.8, "soft": 0.2},
    {"shape": "limb", "at": [0.5, 0, 0], "points": [[0, 0, 0], [0.5, 0, 0.3]], "radii": [0.15, 0.1], "soft": 0.1}]}


def warm_up():
    """Each worker makes one throwaway mould first, as the live engine does when it starts,
    so first-use costs (loading compiled code) are not charged to a benchmark design.
    It is not one of the counted designs."""
    from squish_engine.textures import warm_up as tw
    tw()
    make_mould(WARM_UP_DESIGN)
    make_mould(dict(WARM_UP_DESIGN, squish=0.4))


def one(args):
    i, seed, out_dir, keep = args
    rec = {"i": i, "seed": seed}
    try:
        design = random_design(seed)
        rec.update(texture=bool(design.get("texture")) or any(p.get("texture") for p in design["pieces"]),
                   squish=float(design.get("squish", 0)), pieces=len(design["pieces"]),
                   size_mm=design["size_mm"])
        t0 = time.perf_counter()
        m = make_mould(design)
        paths = []
        for h in m.halves:
            p = os.path.join(out_dir, f"{seed}-{'a' if h.name == 'top' else 'b'}.stl")
            write_stl(p, h.verts, h.faces)
            paths.append((p, h.manifold.volume()))
        rec["seconds"] = time.perf_counter() - t0
        rec["timing_ms"] = m.facts["timing_ms"]
        rec["volume_pct"] = m.checks["volume"]["diff_pct"]
        rec["surface_volume_pct"] = m.checks["surface_volume"]["diff_pct"]
        rec["fill_added_pct"] = m.facts.get("fill_added_pct", 0)
        rec["readback"] = [verify_stl(p, v) for p, v in paths]
        rec["engine_ok"] = all(v["ok"] for v in m.checks.values() if isinstance(v, dict))
        rec["readback_ok"] = all(r["ok"] for r in rec["readback"])
        rec["fast"] = rec["seconds"] < LIMIT_S
        rec["ok"] = rec["engine_ok"] and rec["readback_ok"] and rec["fast"]
        rec["warnings"] = len(m.warnings)
        if i >= keep:
            for p, _ in paths:
                os.remove(p)
    except Exception as e:  # a crash is a failure, recorded with its reason
        rec.update(ok=False, error=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-800:])
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=10000)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) * 3 // 4))
    ap.add_argument("--keep", type=int, default=50, help="keep the STL files of the first K designs")
    ap.add_argument("--out", default=os.path.join(ROOT, "moulds", "bench"))
    ap.add_argument("--report", default=os.path.join(ROOT, "bench", "results"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.report, exist_ok=True)
    seeds = bench_seeds()[: args.count]
    jobs = [(i, s, args.out, args.keep) for i, s in enumerate(seeds)]
    started = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=args.workers, initializer=warm_up) as ex:
        for n, rec in enumerate(ex.map(one, jobs, chunksize=4), 1):
            results.append(rec)
            if not rec["ok"]:
                why = rec.get("error") or ("slow" if not rec.get("fast") else "check/read-back")
                print(f"  FAIL seed {rec['seed']} i={rec['i']}: {why} {round(rec.get('seconds', 0), 3)}s", flush=True)
            if n % 500 == 0 or n == len(jobs):
                bad = sum(not r["ok"] for r in results)
                print(f"  {n}/{len(jobs)} done, {bad} failed, {time.time() - started:.0f}s", flush=True)
    wall = time.time() - started
    summary = summarise(results, wall, args)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    with open(os.path.join(args.report, f"run-{stamp}-{args.count}.json"), "w") as fh:
        json.dump({"summary": summary, "results": results}, fh)
    with open(os.path.join(args.report, f"latest-{args.count}.json"), "w") as fh:
        json.dump(summary, fh, indent=2)
    print(json.dumps(summary, indent=2))
    sys.exit(0 if summary["passed"] else 1)


def summarise(results, wall, args):
    import numpy as np
    secs = np.array([r["seconds"] for r in results if "seconds" in r])
    halves = sum(2 for r in results if r.get("readback_ok"))
    failures = [r for r in results if not r["ok"]]
    vol = np.array([r["volume_pct"] for r in results if "volume_pct" in r])
    svol = np.array([r["surface_volume_pct"] for r in results if "surface_volume_pct" in r])
    fill = np.array([r["fill_added_pct"] for r in results if "fill_added_pct" in r])
    return {
        "designs": len(results),
        "passed": len(failures) == 0,
        "designs_passed": len(results) - len(failures),
        "watertight_halves_read_back": halves,
        "slowest_ms": round(float(secs.max()) * 1000) if len(secs) else None,
        "median_ms": round(float(np.median(secs)) * 1000) if len(secs) else None,
        "p99_ms": round(float(np.percentile(secs, 99)) * 1000) if len(secs) else None,
        "over_1s": int((secs >= LIMIT_S).sum()),
        "worst_cavity_volume_pct": round(float(vol.max()), 4) if len(vol) else None,
        "worst_surface_volume_pct": round(float(svol.max()), 4) if len(svol) else None,
        "surface_within_1pct": int((svol <= 1.0).sum()),
        "fill_added": {"designs_over_1pct": int((fill > 1).sum()), "max_pct": round(float(fill.max()), 2) if len(fill) else None},
        "textured": sum(1 for r in results if r.get("texture")),
        "squished": sum(1 for r in results if r.get("squish")),
        "workers": args.workers,
        "timing_note": "each design is timed from seed to both STL files written, with the workers running side by side; each worker makes one uncounted warm-up mould first",
        "wall_seconds": round(wall, 1),
        "failures": [{k: r.get(k) for k in ("seed", "error", "seconds", "engine_ok", "readback_ok")} for r in failures[:30]],
    }


if __name__ == "__main__":
    main()
