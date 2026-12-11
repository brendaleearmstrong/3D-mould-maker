"""Turns a design into a distance field: negative inside the toy, positive outside.

Design format (version 1), all lengths in design units (the toy is about 2 units across):

    {
      "size_mm": 60,                      # longest side of the finished toy
      "squish": 0.0,                      # 0 to 0.8, whole-toy squish that keeps volume
      "texture": {"name": "fur", "depth": 0.018, "scale": 22} | null,
      "pieces": [
        {"shape": "ball", "at": [0,0,0], "size": [1,1,1], "turn": [0,0,0],
         "soft": 0.15,                    # how melted its joins are; 0 = crisp
         "mode": "add" | "press",         # press = pushed into the toy (ears, pads, eyes)
         "mirror": "x" | null,            # also add a mirrored copy
         "texture": {...} | null},        # texture for this piece only
        {"shape": "limb", "at": [0,0,0], "points": [[..],[..]], "radii": [0.1, 0.05]}
      ]
    }

Merging is order-independent: every soft piece is blended at once with a
log-sum-exp blend, so adding pieces in another order gives the same toy.
"""
from __future__ import annotations

import math

import numpy as np

from .shapes import REACH, SHAPES, limb

MAX_PIECES = 40
# Far from a piece, its bounding-sphere distance stands in for the exact one. That stand-in
# must never reach the zone where the surface is built or textures push it (about 0.1 units
# on a toy 2 units across), so exact distances are used within this margin.
CULL_MARGIN = 0.2


class DesignError(ValueError):
    pass


def _rot(turn):
    rx, ry, rz = (math.radians(a) for a in turn)
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def _size3(v):
    if v is None:
        return np.ones(3)
    if isinstance(v, (int, float)):
        return np.full(3, float(v))
    a = np.asarray(v, float)
    if a.shape != (3,):
        raise DesignError("size must be a number or [x, y, z]")
    return a


def normalise(design: dict) -> dict:
    """Checks a design and fills in defaults. Mirrored pieces are expanded here."""
    if not isinstance(design, dict):
        raise DesignError("design must be an object")
    pieces = design.get("pieces") or []
    if not pieces:
        raise DesignError("a design needs at least one piece")
    out = []
    for raw in pieces:
        shape = raw.get("shape")
        if shape not in SHAPES and shape not in ("limb", "drawing"):
            raise DesignError(f"unknown shape: {shape}")
        p = {
            "shape": shape,
            "at": np.asarray(raw.get("at", [0, 0, 0]), float),
            "size": _size3(raw.get("size", 1.0)),
            "turn": np.asarray(raw.get("turn", [0, 0, 0]), float),
            "soft": float(raw.get("soft", 0.12)),
            "mode": raw.get("mode", "add"),
            "texture": raw.get("texture"),
        }
        if p["mode"] not in ("add", "press"):
            raise DesignError("mode must be add or press")
        if np.any(p["size"] <= 0.01):
            raise DesignError("sizes must be above 0.01")
        if not 0 <= p["soft"] <= 0.6:
            raise DesignError("soft must be between 0 and 0.6")
        if shape == "limb":
            pts = np.asarray(raw.get("points"), float)
            rad = np.asarray(raw.get("radii"), float)
            if pts.ndim != 2 or pts.shape[1] != 3 or len(pts) < 2 or len(rad) != len(pts):
                raise DesignError("a limb needs 2+ points and one radius per point")
            p["points"], p["radii"] = pts, rad
        if shape == "drawing":
            from . import drawing
            for k in ("outline", "lines", "puff", "line_depth", "line_width"):
                if k in raw:
                    p[k] = raw[k]
            p["_drawing"] = drawing.prepare(p)
        out.append(p)
        if raw.get("mirror") == "x":
            m = dict(p)
            m["at"] = p["at"] * np.array([-1, 1, 1])
            m["turn"] = p["turn"] * np.array([1, -1, -1])
            if shape == "limb":
                m["points"] = p["points"] * np.array([-1, 1, 1])
            out.append(m)
    if len(out) > MAX_PIECES:
        raise DesignError(f"at most {MAX_PIECES} pieces")
    if not any(p["mode"] == "add" for p in out):
        raise DesignError("a design needs at least one piece that adds material")
    for p in out:
        R = _rot(p["turn"])
        p["Rt"] = R.T
        if p["shape"] == "limb":
            reach = float(np.max(np.linalg.norm(p["points"], axis=1) + p["radii"]))
        elif p["shape"] == "drawing":
            reach = 1.15 * 1.415 + 0.05
        else:
            reach = REACH[p["shape"]]
        p["reach"] = reach * float(np.max(p["size"])) + p["soft"]
    squish = float(design.get("squish", 0) or 0)
    if not 0 <= squish <= 0.8:
        raise DesignError("squish must be between 0 and 0.8")
    size_mm = float(design.get("size_mm", 60))
    if not 10 <= size_mm <= 400:
        raise DesignError("size_mm must be between 10 and 400")
    return {"pieces": out, "squish": squish, "texture": design.get("texture"), "size_mm": size_mm}


def _f32(p):
    if "_f32" not in p:
        p["_f32"] = (p["at"].astype(np.float32), p["Rt"].astype(np.float32), p["size"].astype(np.float32))
    return p["_f32"]


def piece_distance(p, pts, margin=None):
    """Distance to one piece. Points further than ``margin`` outside its bounding sphere
    get the distance to that sphere instead: a safe lower bound that is far too large
    to change the blend, and much cheaper."""
    if margin is not None:
        at = _f32(p)[0] if pts.dtype == np.float32 else p["at"]
        rc = np.sqrt(((pts - at) ** 2).sum(axis=1)) - np.float32(p["reach"])
        near = rc < margin
        if near.mean() < 0.85:
            out = rc
            if near.any():
                out[near] = piece_distance(p, pts[near])
            return out
    at, Rt, size = _f32(p) if pts.dtype == np.float32 else (p["at"], p["Rt"], p["size"])
    q = (pts - at) @ Rt.T
    q = q / size
    if p["shape"] == "limb":
        d = limb(q, p["points"], p["radii"])
    elif p["shape"] == "drawing":
        from .drawing import distance as drawing_distance
        d = drawing_distance(q, p)
    else:
        d = SHAPES[p["shape"]](q)
    return d * float(np.min(p["size"]))


def bounds(nd):
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for p in nd["pieces"]:
        if p["mode"] != "add":
            continue
        lo = np.minimum(lo, p["at"] - p["reach"])
        hi = np.maximum(hi, p["at"] + p["reach"])
    return lo, hi


def evaluate(nd, pts, want_weights=False):
    """Distance at each point. With want_weights, also how much each piece owns each point
    (used for per-piece textures)."""
    adds = [p for p in nd["pieces"] if p["mode"] == "add"]
    presses = [p for p in nd["pieces"] if p["mode"] == "press"]
    soft = [p for p in adds if p["soft"] > 0]
    crisp = [p for p in adds if p["soft"] == 0]

    d = np.full(len(pts), np.inf)
    weights = {}
    if soft:
        ds = np.stack([piece_distance(p, pts, margin=12 * p["soft"] * 0.5 + CULL_MARGIN) for p in soft])
        ks = np.array([p["soft"] for p in soft])[:, None] * 0.5
        m = ds.min(axis=0)
        w = np.exp(-(ds - m) / ks)
        f = w.sum(axis=0)
        kbar = (w * ks).sum(axis=0) / f
        d = m - kbar * np.log(f)
        if want_weights:
            for i, p in enumerate(soft):
                weights[id(p)] = w[i] / f
    for p in crisp:
        dc = piece_distance(p, pts, margin=CULL_MARGIN)
        if want_weights:
            wins = dc < d
            for k in weights:
                weights[k] = np.where(wins, 0.0, weights[k])
            weights[id(p)] = wins.astype(float)
        d = np.minimum(d, dc)
    if presses:
        dp = np.full(len(pts), np.inf)
        for p in presses:
            dp = np.minimum(dp, piece_distance(p, pts, margin=p["soft"] + CULL_MARGIN))
        k = max(np.mean([p["soft"] for p in presses]) * 0.5, 1e-4)
        # smooth max(d, -dp)
        h = np.clip(0.5 - 0.5 * (d + dp) / k, 0, 1)
        d = d * (1 - h) + (-dp) * h + k * h * (1 - h)
    if want_weights:
        return d, weights
    return d
