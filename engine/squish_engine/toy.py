"""Builds the toy surface from a design: squish, textures, the fill that lets it leave
a two-part mould, and the closed triangle mesh in millimetres."""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field

import numpy as np
from scipy import ndimage
from skimage.measure import marching_cubes

from . import textures as tx
from .field import evaluate, bounds, normalise

DEFAULT_RES = 84  # cells along the toy's longest side


@dataclass
class Toy:
    verts: np.ndarray            # (V, 3) float, mm
    faces: np.ndarray            # (F, 3) int
    seam_z: float                # height of the parting line, mm
    top_map: np.ndarray          # highest point of the toy per column, mm (nan = empty)
    top_xy: tuple                # (x0, y0, cell) to map top_map indices to mm
    stats: dict = dc_field(default_factory=dict)
    warnings: list = dc_field(default_factory=list)


def _grid(lo, hi, cell):
    n = np.maximum(np.ceil((hi - lo) / cell).astype(int) + 1, 2)
    axes = [lo[i] + np.arange(n[i]) * cell for i in range(3)]
    return axes, n


def _points(axes):
    X, Y, Z = np.meshgrid(*[np.asarray(a, np.float32) for a in axes], indexing="ij")
    return np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)


class _Squish:
    """Presses the toy down by ``s`` while it bulges at the sides and keeps its volume."""

    def __init__(self, s, lo, hi):
        self.s = s
        self.a = 1.0 - 0.5 * s                  # height factor
        self.bulge = 0.35 * s
        self.zc = lo[2]                          # pressed against the table
        self.H = max(hi[2] - lo[2], 1e-6)
        self.cx = 0.5 * (lo[0] + hi[0])
        self.cy = 0.5 * (lo[1] + hi[1])
        self.c = 1.0                             # volume correction, set by calibrate()

    def _g(self, zn):
        # Side scale at relative height zn (0 bottom, 1 top): widest around the middle.
        return (1.0 / np.sqrt(self.a)) * (1.0 + self.bulge * 4 * zn * (1 - zn)) / (1.0 + self.bulge * 2 / 3)

    def inverse(self, pts):
        """Pressed-space points -> design-space points."""
        p = pts / self.c
        z = (p[:, 2] - self.zc) / self.a + self.zc
        zn = np.clip((z - self.zc) / self.H, 0, 1)
        g = self._g(zn)
        x = (p[:, 0] - self.cx) / g + self.cx
        y = (p[:, 1] - self.cy) / g + self.cy
        return np.stack([x, y, z], axis=1)

    def forward_bounds(self, lo, hi):
        gmax = self._g(0.5) * 1.02
        w = (hi[:2] - lo[:2]) * 0.5 * gmax
        c = np.array([self.cx, self.cy])
        nlo = np.array([*(c - w), self.zc])
        nhi = np.array([*(c + w), self.zc + self.H * self.a])
        return nlo * self.c, nhi * self.c


def _occupied_volume(nd, lo, hi, n, warp=None):
    cell = float(np.max(hi - lo)) / n
    axes, _ = _grid(lo, hi, cell)
    pts = _points(axes)
    if warp is not None:
        pts = warp(pts)
    return float(np.count_nonzero(evaluate(nd, pts) < 0)) * cell ** 3


def _tight_bounds(nd, lo, hi, warp=None, n=34):
    cell = float(np.max(hi - lo)) / n
    axes, shape = _grid(lo - cell, hi + cell, cell)
    pts = _points(axes)
    if warp is not None:
        pts = warp(pts)
    occ = (evaluate(nd, pts) < cell * 0.9).reshape(shape)
    if not occ.any():
        raise ValueError("the design has no solid part")
    idx = np.argwhere(occ)
    tlo = np.array([axes[i][idx[:, i].min()] for i in range(3)]) - cell
    thi = np.array([axes[i][idx[:, i].max()] for i in range(3)]) + cell
    return tlo, thi


def _upsample(c, F):
    """Linear upsampling by an integer factor along every axis (exact at coarse points)."""
    out = c
    for ax in range(3):
        m = out.shape[ax]
        t = np.arange((m - 1) * F + 1) / F
        i0 = np.minimum(np.floor(t).astype(int), m - 2)
        w = (t - i0).reshape([-1 if k == ax else 1 for k in range(3)])
        out = np.take(out, i0, axis=ax) * (1 - w) + np.take(out, i0 + 1, axis=ax) * w
    return out


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


_UPS = [np.array(v, float) / np.linalg.norm(v) for v in
        [(0, 0, 1), (1, 0, 0), (0, 1, 0), (1, 1, 1), (1, 1, -1), (1, -1, 1), (-1, 1, 1)]]


def _frame(up):
    """Rotation whose third row is ``up``: design point p sits at R @ p in the mould."""
    a = np.array([1.0, 0, 0]) if abs(up[0]) < 0.9 else np.array([0, 1.0, 0])
    e1 = np.cross(a, up)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(up, e1)
    return np.stack([e1, e2, up])


def _fill_share(nd, lo, hi, R, n=26):
    c = (lo + hi) / 2
    r = float(np.linalg.norm(hi - lo)) / 2
    cm = R @ c
    cell = 2 * r / n
    axes, shape = _grid(cm - r, cm + r, cell)
    pts = _points(axes) @ R
    occ = (evaluate(nd, pts) < 0).reshape(shape)
    total = occ.sum()
    if total == 0:
        return 1e9
    k0 = int(np.argmax(occ.sum(axis=(0, 1))))
    up = np.logical_or.accumulate(occ[:, :, k0:][:, :, ::-1], axis=2)
    down = np.logical_or.accumulate(occ[:, :, :k0], axis=2)
    return (up.sum() + down.sum() - total) / total


def _best_frame(nd, lo, hi):
    """Turn the toy so that a two-part mould needs as little filling as possible."""
    best, best_R = None, np.eye(3)
    for i, up in enumerate(_UPS):
        R = _frame(up) if i else np.eye(3)
        f = _fill_share(nd, lo, hi, R)
        if best is None or f < best - 0.002:
            best, best_R = f, R
        if i == 0 and f < 0.003:
            break
    return best_R


def build_toy(design: dict, res: int = DEFAULT_RES, turn_to_fit: bool = True, frame=None) -> Toy:
    nd = normalise(design)
    lo, hi = bounds(nd)
    lo, hi = _tight_bounds(nd, lo, hi)
    warp = None
    stats = {}
    R = np.eye(3)
    if turn_to_fit and nd["squish"] == 0:
        R = frame if frame is not None else _best_frame(nd, lo, hi)
        if not np.allclose(R, np.eye(3)):
            c = (lo + hi) / 2
            r = float(np.linalg.norm(hi - lo)) / 2
            warp = (lambda Rm: (lambda p: p @ Rm))(R)
            lo, hi = _tight_bounds(nd, R @ c - r, R @ c + r, warp=warp)
            stats["mould_up"] = [round(float(x), 3) for x in R[2]]
    if nd["squish"] > 0:
        sq = _Squish(nd["squish"], lo, hi)
        v0 = _occupied_volume(nd, lo, hi, 40)
        blo, bhi = sq.forward_bounds(lo, hi)
        v1 = _occupied_volume(nd, blo, bhi, 40, warp=sq.inverse)
        sq.c = (v0 / max(v1, 1e-12)) ** (1 / 3)
        blo, bhi = sq.forward_bounds(lo, hi)
        lo, hi = _tight_bounds(nd, blo, bhi, warp=sq.inverse)
        warp = sq.inverse
        stats["squish_volume_factor"] = round(sq.c ** 3, 4)

    tex_global = nd["texture"]
    tex_pieces = [p for p in nd["pieces"] if p.get("texture") and p["mode"] == "add"]
    has_tex = bool(tex_global) or bool(tex_pieces)
    max_depth = max([float((t or {}).get("depth", tx.DEFAULT_DEPTH)) for t in
                     [tex_global] + [p["texture"] for p in tex_pieces] if t] or [0.0])
    extent = float(np.max(hi - lo))
    margin = max_depth * extent * 1.5
    lo, hi = lo - margin, hi + margin
    if has_tex:
        res = int(res * 1.12)
    cell = float(np.max(hi - lo)) / res
    # Narrow band: a coarse pass (every 3rd point) settles inside/outside everywhere;
    # the exact field is only computed close to the surface.
    F = 3
    n = np.ceil((hi - lo + 4 * cell) / cell).astype(int) + 1
    n = ((n - 1 + F - 1) // F) * F + 1
    lo0 = lo - 2 * cell
    axes = [lo0[i] + np.arange(n[i]) * cell for i in range(3)]
    shape = tuple(int(x) for x in n)
    caxes = [a[::F] for a in axes]
    cpts = _points(caxes)
    if warp is not None:
        cpts = warp(cpts)
    coarse = evaluate(nd, cpts).astype(np.float64).reshape(tuple(len(a) for a in caxes))
    approx = _upsample(coarse, F)
    tex_band = 1.8 * max_depth * extent if has_tex else 0.0
    # Linear interpolation of a 1-Lipschitz field over a coarse cell is off by at most
    # about F*cell*sqrt(3)/2; the exact zone must cover 2 cells plus the texture depth.
    band_w = (F * cell * 0.9 + 2 * cell + tex_band) / (sq.a if nd["squish"] > 0 else 1.0)
    band = np.flatnonzero(np.abs(approx.ravel()) < band_w)
    grid_pts = _points(axes)
    eval_pts = grid_pts[band]
    if warp is not None:
        eval_pts = warp(eval_pts)
    d_band, weights = evaluate(nd, eval_pts, want_weights=True)
    d_band = d_band.astype(np.float64)
    flat = approx.ravel().copy()
    flat[band] = d_band
    d = flat.reshape(shape)
    stats["band_share"] = round(len(band) / flat.size, 3)

    # Parting line: the widest slice of the toy, so neither half has a ledge.
    occ0 = d < 0
    area = occ0.sum(axis=(0, 1))
    best = area.max()
    near = np.flatnonzero(area >= best * 0.985)
    k0 = int(near[len(near) // 2])

    if has_tex:
        surface = np.abs(d) < 1.8 * max_depth * extent + 2 * cell
        gx, gy, gz = np.gradient(d, cell)
        gn = np.sqrt(gx * gx + gy * gy + gz * gz) + 1e-9
        nz = np.abs(gz / gn)
        zdist = np.abs(axes[2] - axes[2][k0])[None, None, :] * np.ones(shape)
        seam_band = 0.07 * extent
        fade = _smoothstep(0.35, 0.8, nz) * _smoothstep(0.0, seam_band, zdist)
        inband = np.zeros(d.size, bool)
        inband[band] = True
        want = surface.ravel() & (fade.ravel() > 1e-3) & inband
        pos = np.full(d.size, -1, np.int64)
        pos[band] = np.arange(len(band))
        sel = np.flatnonzero(want)
        if len(sel):
            bi = pos[sel]
            p = eval_pts[bi]
            disp = np.zeros(len(sel))
            fdl = fade.ravel()[sel]
            if tex_global:
                disp += _pattern(tex_global, p, extent)
            for piece in tex_pieces:
                w = weights.get(id(piece))
                if w is not None:
                    disp += _pattern(piece["texture"], p, extent) * w[bi]
            flat = d.ravel().copy()
            flat[sel] -= disp * fdl
            d = flat.reshape(shape)
        stats["textured"] = True

    # Fill anything a two-part mould could not release: above the seam, every column is
    # solid down to the seam from its highest point; below, up to the seam from its lowest.
    occ_design = int(np.count_nonzero(d < 0))
    up = np.minimum.accumulate(d[:, :, k0:][:, :, ::-1], axis=2)[:, :, ::-1]
    down = np.minimum.accumulate(d[:, :, : k0 + 1], axis=2)
    filled = d.copy()
    filled[:, :, k0:] = up
    filled[:, :, : k0 + 1] = np.minimum(filled[:, :, : k0 + 1], down)
    filled[:, :, k0] = np.minimum(up[:, :, 0], down[:, :, -1])
    occ = filled < 0
    occ_filled = int(np.count_nonzero(occ))
    stats["fill_added_pct"] = round(100.0 * (occ_filled - occ_design) / max(occ_design, 1), 3)

    # Keep only the biggest connected piece: a floating crumb cannot be cast.
    lab, nlab = ndimage.label(occ)
    if nlab > 1:
        sizes = np.bincount(lab.ravel())
        sizes[0] = 0
        keep = sizes.argmax()
        dropped = int(sizes.sum() - sizes[keep])
        occ = lab == keep
        near_keep = ndimage.binary_dilation(occ, iterations=2)
        filled = np.where(occ, filled, np.where(near_keep, np.maximum(filled, 0.05 * cell), np.maximum(filled, 2 * cell)))
        stats["dropped_voxels"] = dropped

    # No grid point may sit exactly on the surface: there, two neighbouring triangles can
    # each put a corner on the same spot, which an STL file can't tell apart. Nudging such
    # values outward moves the surface by under 0.1% of a cell.
    eps = 1e-3 * cell
    filled = np.where(np.abs(filled) < eps, eps, filled)
    verts, faces, _, _ = marching_cubes(filled, level=0.0, spacing=(cell, cell, cell))
    verts = verts + np.array([axes[0][0], axes[1][0], axes[2][0]])
    seam = axes[2][k0]

    vmin, vmax = verts.min(axis=0), verts.max(axis=0)
    scale = nd["size_mm"] / float(np.max(vmax - vmin))
    origin = np.array([(vmin[0] + vmax[0]) / 2, (vmin[1] + vmax[1]) / 2, seam])
    verts = (verts - origin) * scale

    # Top height map for air vents (mm), on the same columns.
    has = occ.any(axis=2)
    top_idx = np.where(has, shape[2] - 1 - np.argmax(occ[:, :, ::-1], axis=2), 0)
    top_map = np.where(has, (axes[2][top_idx] - seam) * scale, np.nan)
    top_xy = ((axes[0][0] - origin[0]) * scale, (axes[1][0] - origin[1]) * scale, cell * scale)

    cell_mm = cell * scale
    # Independent volume: integrate the field itself (each cell counts the part of it
    # that is inside), so the mesh can be checked against the shape it came from.
    gx, gy, gz = np.gradient(filled, cell)
    gl = np.maximum(np.sqrt(gx * gx + gy * gy + gz * gz), 0.2)
    frac = np.clip(0.5 - filled / (cell * gl), 0.0, 1.0)
    stats["field_volume_mm3"] = round(float(frac.sum()) * cell_mm ** 3, 1)
    warnings = []
    thin = _thin_parts(occ, cell_mm)
    if thin:
        warnings.append(thin)
    if stats.get("dropped_voxels"):
        warnings.append("A small loose bit was not joined to the toy and was left out.")
    stats.update({"cell_mm": round(cell_mm, 3), "grid": list(map(int, shape)),
                  "design_volume_mm3": round(occ_design * cell_mm ** 3, 1)})
    toy = Toy(verts=verts, faces=faces.astype(np.uint32), seam_z=0.0, top_map=top_map,
              top_xy=top_xy, stats=stats, warnings=warnings)
    toy.frame = R
    return toy


def _pattern(t, p, extent):
    name = t.get("name")
    fn = tx.PATTERNS.get(name)
    if fn is None:
        raise ValueError(f"unknown texture: {name}")
    depth = float(t.get("depth", tx.DEFAULT_DEPTH)) * extent
    s = float(t.get("scale", tx.DEFAULT_SCALE)) / max(extent / 2, 1e-6)
    return fn(p, s) * depth


MIN_THICK_MM = 1.6


def _thin_parts(occ, cell_mm):
    """Warn about real spikes and threads: material thinner than MIN_THICK_MM that sticks
    out more than a little way from the solid core. A tapered rim (a pillow's edge, a
    rounded corner) stays close to the core and is not reported."""
    r = int(np.ceil(MIN_THICK_MM / 2 / cell_mm))
    if r < 1:
        return None
    st = ndimage.generate_binary_structure(3, 1)
    core = ndimage.binary_opening(occ, structure=st, iterations=r)
    lost = occ & ~core
    if np.count_nonzero(lost) < 20:
        return None
    if not core.any():
        return (f"The whole toy is thinner than {MIN_THICK_MM} mm in places and may tear. Make it thicker.")
    far = ndimage.distance_transform_edt(~core) > (2 * r + 2)
    spikes = np.count_nonzero(lost & far)
    if spikes * cell_mm ** 3 > 1.0:  # more than about 1 mm3 of thin material far from the core
        return (f"Some parts are thinner than {MIN_THICK_MM} mm and may tear or not fill. "
                "Make thin arms, tails or lines thicker.")
    return None
