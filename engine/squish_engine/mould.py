"""Two-part mould from a toy: block, cavity, split at the widest edge, one-way pins,
pour funnel and air vents. Every result is checked before it is returned."""
from __future__ import annotations

import time
from dataclasses import dataclass, field as dc_field

import manifold3d as mf
import numpy as np
from scipy import ndimage

from .toy import Toy, build_toy

PIN_CLEARANCE_MM = 0.3
VOLUME_TOLERANCE = 0.01          # cast volume: cavity vs the toy on screen
SURFACE_LIMIT = 0.02             # surface accuracy hard limit (target 1%)


class MouldError(RuntimeError):
    pass


@dataclass
class Half:
    name: str
    manifold: mf.Manifold
    verts: np.ndarray = None
    faces: np.ndarray = None


@dataclass
class Mould:
    toy: Toy
    toy_manifold: mf.Manifold
    halves: list
    facts: dict
    checks: dict
    warnings: list = dc_field(default_factory=list)


def wall_mm(size_mm: float) -> float:
    return round(max(5.0, 0.12 * size_mm), 2)


def to_manifold(verts, faces) -> mf.Manifold:
    v = np.ascontiguousarray(verts, dtype=np.float32)
    f = np.ascontiguousarray(faces, dtype=np.uint32)
    # Make sure the triangles face outwards.
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    if np.einsum("ij,ij->i", a, np.cross(b, c)).sum() < 0:
        f = f[:, ::-1].copy()
    m = mf.Manifold(mf.Mesh(vert_properties=v, tri_verts=f))
    if m.status() != mf.Error.NoError:
        mesh = mf.Mesh(vert_properties=v, tri_verts=f)
        mesh.merge()
        m = mf.Manifold(mesh)
    if m.status() != mf.Error.NoError:
        raise MouldError(f"toy surface is not closed: {m.status()}")
    return m


def _box(lo, hi):
    return mf.Manifold.cube(tuple(float(x) for x in hi - lo)).translate(tuple(float(x) for x in lo))


def _cyl(x, y, z0, h, r0, r1=None, seg=24, twist=7.31):
    # The small twist keeps cylinder edges off the toy's grid lines, so no two corners
    # land on the same spot (an STL file cannot tell such corners apart).
    return mf.Manifold.cylinder(float(h), float(r0), float(r0 if r1 is None else r1), seg).rotate(
        (0.0, 0.0, float(twist))).translate((float(x), float(y), float(z0)))


def plan_block(toy_lo, toy_hi, size_mm):
    w = wall_mm(size_mm)
    lo = toy_lo - w
    hi = toy_hi + w
    return lo, hi, w


def pin_layout(lo, hi, w):
    """Three pins in three corners: the halves only close one way."""
    i = w / 2
    r = min(w * 0.22, 4.0)
    h = min(w * 0.55, 6.0)
    corners = [(lo[0] + i, lo[1] + i), (hi[0] - i, lo[1] + i), (lo[0] + i, hi[1] - i)]
    return corners, r, h


def half_sizes(lo, hi, w):
    _, _, pin_h = pin_layout(lo, hi, w)
    footprint = (float(hi[0] - lo[0]), float(hi[1] - lo[1]))
    return {"top": (*footprint, float(hi[2])), "bottom": (*footprint, float(-lo[2] + pin_h))}


def fits(sizes: dict, bed) -> bool:
    X, Y, Z = bed
    for (bx, by, bz) in sizes.values():
        flat = (bx <= X and by <= Y) or (bx <= Y and by <= X)
        if not (flat and bz <= Z):
            return False
    return True


def largest_size(toy_lo, toy_hi, size_mm, bed) -> float:
    """Biggest toy (longest side, mm) whose mould halves still fit the printer."""
    ratio_lo, ratio_hi = toy_lo / size_mm, toy_hi / size_mm

    def ok(s):
        lo, hi, w = plan_block(ratio_lo * s, ratio_hi * s, s)
        return fits(half_sizes(lo, hi, w), bed)

    a, b = 5.0, 400.0
    if not ok(a):
        return 0.0
    if ok(b):
        return b
    for _ in range(40):
        m = (a + b) / 2
        a, b = (m, b) if ok(m) else (a, m)
    return float(np.floor(a))


def _vent_points(toy: Toy, pour_xy, pour_r, max_vents=8, nudge=0.0):
    tm = toy.top_map
    x0, y0, cell = toy.top_xy
    filled = np.where(np.isnan(tm), -1e9, tm)
    k = max(3, int(round(6.0 / cell)) | 1)
    peaks = (filled == ndimage.maximum_filter(filled, size=k, mode="constant", cval=-1e9)) & (filled > 1.0)
    idx = np.argwhere(peaks)
    pts = []
    for ix, iy in idx:
        x, y = x0 + (ix + 0.29 + nudge) * cell, y0 + (iy + 0.43 - nudge) * cell
        if np.hypot(x - pour_xy[0], y - pour_xy[1]) < pour_r * 2.5:
            continue
        pts.append((float(tm[ix, iy]), float(x), float(y)))
    pts.sort(reverse=True)
    chosen = []
    for z, x, y in pts:
        if all(np.hypot(x - cx, y - cy) > 6.0 for _, cx, cy in chosen):
            chosen.append((z, x, y))
        if len(chosen) >= max_vents:
            break
    return chosen


def make_mould(design: dict, printer_bed=None, res=None, keep_meshes=True) -> Mould:
    """Design -> checked two-part mould."""
    return _make_once(design, printer_bed, res, keep_meshes)


def toy_surface_check(toy: Toy, toy_m: mf.Manifold) -> dict:
    fv = toy.stats["field_volume_mm3"]
    v = toy_m.volume()
    rel = abs(fv - v) / fv
    return {"ok": rel <= SURFACE_LIMIT, "within_target": rel <= VOLUME_TOLERANCE, "field_mm3": fv,
            "mesh_mm3": round(v, 1), "diff_pct": round(rel * 100, 4)}


def build_checked_toy(design: dict, res=None):
    """Builds the toy and checks its surface keeps the shape's volume within 1%.
    Very thin parts (and the fill under thin overhangs) can lose more on the normal grid;
    above the 2% limit the toy alone is rebuilt once on a finer grid, keeping the mould direction."""
    from .toy import DEFAULT_RES
    toy = build_toy(design, **({"res": res} if res else {}))
    toy_m = to_manifold(toy.verts, toy.faces)
    first = toy_surface_check(toy, toy_m)
    if not first["ok"]:
        toy = build_toy(design, res=int((res or DEFAULT_RES) * 1.3), frame=toy.frame)
        toy_m = to_manifold(toy.verts, toy.faces)
        toy.stats["finer_grid"] = True
    return toy, toy_m


def _drop_slivers(m: mf.Manifold, facts: dict, name: str) -> mf.Manifold:
    """Loose crumbs of mould plastic (cut free between the funnel, vents and toy) would just
    fall out of a print, so they are removed and counted. Anything bigger than 0.5% of the
    half is kept, and then the half fails its one-piece check: that would be a real split."""
    parts = m.decompose()
    if len(parts) <= 1:
        return m
    limit_mm3 = max(2.0, 0.005 * max(p.volume() for p in parts))
    keep = [p for p in parts if p.volume() >= limit_mm3]
    if len(keep) == len(parts):
        return m
    facts.setdefault("removed_slivers", {})[name] = len(parts) - len(keep)
    return mf.Manifold.batch_boolean(keep, mf.OpType.Add) if len(keep) > 1 else keep[0]


def _make_once(design: dict, printer_bed=None, res=None, keep_meshes=True) -> Mould:
    t0 = time.perf_counter()
    toy, toy_m = build_checked_toy(design, res)
    t1 = time.perf_counter()
    size = float(design.get("size_mm", 60))
    bb = toy_m.bounding_box()
    tlo, thi = np.array(bb[:3]), np.array(bb[3:])
    lo, hi, w = plan_block(tlo, thi, size)
    sizes = half_sizes(lo, hi, w)

    facts = {
        "size_mm": round(size, 1),
        "toy_mm": [round(float(x), 1) for x in thi - tlo],
        "fill_ml": round(toy_m.volume() / 1000.0, 2),
        "wall_mm": w,
        "halves_mm": {k: [round(x, 1) for x in v] for k, v in sizes.items()},
        "seam": "widest edge",
        **{k: v for k, v in toy.stats.items()},
    }
    if printer_bed is not None:
        facts["fits_printer"] = fits(sizes, printer_bed)
        if not facts["fits_printer"]:
            facts["largest_size_mm"] = largest_size(tlo, thi, size, printer_bed)
            raise MouldError(
                f"Too big for this printer. The largest size that fits is {facts['largest_size_mm']:.0f} mm.")

    block = _box(lo, hi)
    cavity_block = block - toy_m
    top_plain = cavity_block.trim_by_plane((0, 0, 1), 0.0)
    bottom_plain = cavity_block.trim_by_plane((0, 0, -1), 0.0)

    tm = toy.top_map
    x0, y0, cell = toy.top_xy
    ix, iy = np.unravel_index(np.nanargmax(tm), tm.shape)
    rf = float(np.clip(0.06 * size, 2.5, 6.0))
    funnel_h = min(w * 0.6, 8.0)
    rv = float(max(0.8, 0.012 * size))
    corners, pr, ph = pin_layout(lo, hi, w)

    def halves_for(attempt):
        # Each attempt turns the cylinders and nudges the holes a little, in case a corner
        # of a cutter lands exactly on a corner of the toy (rare; caught by the STL check).
        tw = 7.31 + 13.7 * attempt
        nud = 0.37 + 0.19 * attempt
        pins = [_cyl(x, y, 0, ph, pr, pr * 0.85, twist=tw) for (x, y) in corners]
        holes = [_cyl(x, y, -0.01, ph + 0.5, pr + PIN_CLEARANCE_MM, pr * 0.85 + PIN_CLEARANCE_MM, twist=tw)
                 for (x, y) in corners]
        bottom = mf.Manifold.batch_boolean([bottom_plain, *pins], mf.OpType.Add)
        # Pour funnel over the toy's highest point, and air vents over every other high
        # spot, so no air is trapped in a pocket.
        px, py, pz = x0 + (ix + nud) * cell, y0 + (iy + 0.21 + 0.11 * attempt) * cell, float(tm[ix, iy])
        cutters = holes + [
            _cyl(px, py, pz - 1.5, hi[2] - pz + 2.0, rf, twist=tw),
            _cyl(px, py, hi[2] - funnel_h, funnel_h + 0.01, rf, rf * 2.0, twist=tw),
        ]
        vents = _vent_points(toy, (px, py), rf, nudge=0.13 * attempt)
        for vz, vx, vy in vents:
            cutters.append(_cyl(vx, vy, vz - 1.0, hi[2] - vz + 2.0, rv, rv, 12, twist=tw))
        top = _drop_slivers(top_plain - mf.Manifold.batch_boolean(cutters, mf.OpType.Add), facts, "top")
        return top, bottom, (px, py), vents

    for attempt in range(3):
        top, bottom, (px, py), vents = halves_for(attempt)
        if _stl_safe(top)["ok"] and _stl_safe(bottom)["ok"]:
            break
    facts["cutter_attempts"] = attempt + 1
    t2 = time.perf_counter()

    halves = [Half("top", top), Half("bottom", bottom)]
    checks = run_checks(toy, toy_m, block, top_plain, bottom_plain, top, bottom, lo, hi)
    failed = [k for k, v in checks.items() if isinstance(v, dict) and not v.get("ok")]
    t3 = time.perf_counter()
    facts.update({
        "pour": {"x": round(px, 1), "y": round(py, 1), "radius_mm": rf},
        "vents": len(vents),
        "pins": {"count": 3, "radius_mm": round(pr, 2), "height_mm": round(ph, 2), "clearance_mm": PIN_CLEARANCE_MM},
        "timing_ms": {"toy": round((t1 - t0) * 1000), "mould": round((t2 - t1) * 1000),
                      "checks": round((t3 - t2) * 1000), "total": round((t3 - t0) * 1000)},
    })
    if failed:
        raise MouldError("mould failed checks: " + ", ".join(failed))
    if keep_meshes:
        for h in halves:
            mesh = h.manifold.to_mesh()
            h.verts = np.asarray(mesh.vert_properties)[:, :3]
            h.faces = np.asarray(mesh.tri_verts)
    return Mould(toy=toy, toy_manifold=toy_m, halves=halves, facts=facts, checks=checks,
                 warnings=list(toy.warnings))


def run_checks(toy, toy_m, block, top_plain, bottom_plain, top, bottom, lo, hi) -> dict:
    out = {}
    # 1. Each half is closed and in one piece.
    for name, m in (("top", top), ("bottom", bottom)):
        ok = m.status() == mf.Error.NoError and not m.is_empty() and m.volume() > 0
        pieces = len(m.decompose()) if ok else 0
        out[f"{name}_closed"] = {"ok": bool(ok and pieces == 1), "pieces": pieces,
                                 "triangles": m.num_tri()}
    # 2. The cavity holds the same volume as the toy (within 1%).
    cavity = block.volume() - top_plain.volume() - bottom_plain.volume()
    toy_v = toy_m.volume()
    rel = abs(cavity - toy_v) / toy_v
    out["volume"] = {"ok": rel <= VOLUME_TOLERANCE, "toy_mm3": round(toy_v, 1),
                     "cavity_mm3": round(cavity, 1), "diff_pct": round(rel * 100, 4)}
    out["surface_volume"] = toy_surface_check(toy, toy_m)
    # 3. The halves do not overlap.
    overlap = (top ^ bottom).volume()
    out["no_overlap"] = {"ok": overlap < 1e-3, "overlap_mm3": round(overlap, 5)}
    # 4. Walls: the cavity never comes through the outside of the block.
    tb = toy_m.bounding_box()
    min_wall = float(min(np.min(np.array(tb[:3]) - lo), np.min(hi - np.array(tb[3:]))))
    out["walls"] = {"ok": min_wall >= 4.9, "min_wall_mm": round(min_wall, 2)}
    # 5. Safe to save as STL: no two corners share a position once written as 32-bit floats.
    for name, m in (("top", top), ("bottom", bottom)):
        out[f"{name}_stl_safe"] = _stl_safe(m)
    # 6. The cavity opens upward from the seam in the top half and downward in the bottom,
    #    so the toy can be lifted out (checked on the toy's own surface).
    out["releases"] = _release_check(toy_m)
    return out


def _stl_safe(m) -> dict:
    mesh = m.to_mesh()
    v = np.asarray(mesh.vert_properties, np.float32)[:, :3]
    f = np.asarray(mesh.tri_verts, np.int64)
    key = np.ascontiguousarray(v).view(np.dtype((np.void, 12))).ravel()
    _, inv = np.unique(key, return_inverse=True)
    inv = inv.ravel().astype(np.int64)
    ff = inv[f]
    degenerate = int(np.count_nonzero((ff[:, 0] == ff[:, 1]) | (ff[:, 1] == ff[:, 2]) | (ff[:, 0] == ff[:, 2])))
    e = np.sort(np.concatenate([ff[:, [0, 1]], ff[:, [1, 2]], ff[:, [2, 0]]]), axis=1)
    _, counts = np.unique(e[:, 0] * (len(v) + 1) + e[:, 1], return_counts=True)
    bad_edges = int(np.count_nonzero(counts != 2))
    return {"ok": bad_edges == 0 and degenerate == 0, "bad_edges": bad_edges, "degenerate": degenerate}


def _release_check(toy_m) -> dict:
    """Shoot vertical rays through the toy: above the seam each ray must enter once,
    and below once, or the toy would be locked in by an overhang."""
    bb = toy_m.bounding_box()
    xs = np.linspace(bb[0], bb[3], 23)[1:-1]
    ys = np.linspace(bb[1], bb[4], 23)[1:-1]
    X, Y = np.meshgrid(xs, ys)
    n = X.size
    top = bb[5] + 1
    bot = bb[2] - 1
    origins = np.stack([X.ravel(), Y.ravel(), np.full(n, top)], 1)
    ends = np.stack([X.ravel(), Y.ravel(), np.full(n, bot)], 1)
    bad = 0
    for o, e in zip(origins, ends):
        z = np.sort([h.position[2] for h in toy_m.ray_cast(tuple(o), tuple(e))])
        if len(z) > 1:
            z = z[np.concatenate([[True], np.diff(z) > 1e-3])]
        if len(z) > 2:
            bad += 1
    return {"ok": bad == 0, "columns": int(n), "locked_columns": bad}


def read_stl(path):
    with open(path, "rb") as fh:
        data = fh.read()
    n = int(np.frombuffer(data[80:84], np.uint32)[0])
    rec = np.frombuffer(data[84:84 + n * 50], dtype=[("n", "<f4", 3), ("a", "<f4", 3), ("b", "<f4", 3), ("c", "<f4", 3), ("attr", "<u2")])
    return rec


def verify_stl(path, expected_mm3):
    """Second opinion from a different program: trimesh reads the file back from disk."""
    import trimesh
    m = trimesh.load_mesh(path, file_type="stl", process=True)
    vol = float(m.volume)
    rel = abs(vol - expected_mm3) / expected_mm3
    return {"ok": bool(m.is_watertight and m.is_winding_consistent and rel < 1e-3),
            "watertight": bool(m.is_watertight), "winding_ok": bool(m.is_winding_consistent),
            "volume_mm3": round(vol, 1), "diff_pct": round(rel * 100, 5),
            "euler": int(m.euler_number)}


def write_stl(path, verts, faces):
    v = np.asarray(verts, np.float32)
    f = np.asarray(faces, np.int64)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.where(ln > 0, n / np.maximum(ln, 1e-20), 0).astype(np.float32)
    rec = np.zeros(len(f), dtype=[("n", "<f4", 3), ("a", "<f4", 3), ("b", "<f4", 3), ("c", "<f4", 3), ("attr", "<u2")])
    rec["n"], rec["a"], rec["b"], rec["c"] = n, a, b, c
    with open(path, "wb") as fh:
        fh.write(b"Squishie Lab mould half".ljust(80, b" "))
        fh.write(np.uint32(len(f)).tobytes())
        fh.write(rec.tobytes())
