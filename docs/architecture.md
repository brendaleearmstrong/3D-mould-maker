# How Squishie Lab fits together

```
 Browser (React + Three.js)          Node API (Express)                 PostgreSQL squishie_lab
 ─────────────────────────           ──────────────────                 ───────────────────────
 build / drawing / surprise  ──JSON──▶ /api/designs  ──────────────────▶ designs, design_revisions
 every change (0.45 s pause) ──JSON──▶ /api/moulds  ── INSERT job ────▶ mould_jobs ── NOTIFY ──┐
                                        waits for NOTIFY mould_done ◀─── complete_job / fail_job │
 3D view, downloads          ◀─STL──── /api/moulds/:id/files                                    │
 drawing photo (memory only) ─────────▶ /api/drawings ──▶ engine HTTP 127.0.0.1:7801 /drawing     │
                                                                                                 ▼
                                                           Python engine service (engine/service.py)
                                                           claim_job → make_mould → STL → read back → complete_job
```

## Engine stages (`engine/squish_engine`)

1. **Design → field** (`field.py`, `shapes.py`, `drawing.py`): each piece is a distance function (11 shapes, bendy limbs, drawings). Soft pieces are blended all at once with a log-sum-exp blend, so the order pieces are added never matters. Crisp pieces join with a hard edge. Pressed-in pieces are carved out with a smooth edge.
2. **Squish** (`toy.py`): presses the whole toy down while it bulges at the sides; the volume is measured before and after and corrected so it stays the same.
3. **Mould direction**: up to 7 directions are tried on a coarse grid; the one needing the least fill wins.
4. **Seam**: the widest slice of the toy, so neither half has a ledge.
5. **Textures** (`textures.py`, 24 patterns): added as small bumps, faded out on steep sides and at the seam, where they would lock the toy in.
6. **Fill**: above the seam every column is made solid down to the seam, below it up to the seam, so the toy always releases from a two-part mould. How much this added is reported (`fill_added_pct`).
7. **Surface** (`skimage` marching cubes, narrow band): the exact field is only computed near the surface; a coarse pass settles the rest.
8. **Mould** (`mould.py`, Manifold): block with ≥ 5 mm walls, toy cut out, split at the seam, 3 pins in 3 corners (fits one way, 0.3 mm clearance), pour funnel over the highest point, air vents over every other high spot.
9. **Checks** (all must pass): each half closed and in one piece; cast volume = toy volume within 1%; toy surface vs shape within 2% (target 1%); halves don't overlap; walls intact; STL-safe (no two corners on the same spot); the toy releases (vertical ray test). Then the STL files are read back from disk by a second program (trimesh) and checked for watertightness and volume.

## Benchmark (`bench/run.py`)

10,000 fixed seeds (`bench_seeds()`), each a random design with 1–8 extra pieces, limbs, mirroring, pressed-in parts, textures on about 60% (all over or per piece) and squish on about 20%. Each design is timed from seed to both STL files written, with 2 designs running side by side on this 2-core machine. A design passes only if every check passes, both files read back watertight, and it took under 1 second.

Not in the benchmark: uploaded drawings (tested separately) and the database round trip.
