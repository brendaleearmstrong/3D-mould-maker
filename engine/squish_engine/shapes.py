"""Signed distance functions for the starter shapes.

Every function takes points ``q`` of shape (N, 3) in the shape's own space,
where the shape is roughly one unit in radius, and returns distances (N,).
Negative is inside. Values are close to true distances near the surface,
which is all the engine needs.
"""
from __future__ import annotations

import numpy as np

SQRT2 = np.sqrt(2.0)


def _len(*parts):
    s = parts[0] * parts[0]
    for p in parts[1:]:
        s = s + p * p
    return np.sqrt(s)


def ball(q):
    return _len(q[:, 0], q[:, 1], q[:, 2]) - 1.0


def egg(q):
    # Taller and narrower on top, rounder on the bottom.
    z = q[:, 2]
    zs = np.where(z > 0, z / 1.3, z / 0.95)
    return (_len(q[:, 0], q[:, 1], zs) - 1.0) * 0.95


def capsule(q):
    z = np.clip(q[:, 2], -0.5, 0.5)
    return _len(q[:, 0], q[:, 1], q[:, 2] - z) - 0.5


def rounded_box(q, half=0.8, r=0.25):
    d = np.abs(q) - (half - r)
    outside = _len(*[np.maximum(d[:, i], 0) for i in range(3)])
    inside = np.minimum(np.max(d, axis=1), 0)
    return outside + inside - r


def doughnut(q, R=0.68, r=0.32):
    ring = _len(q[:, 0], q[:, 1]) - R
    return _len(ring, q[:, 2]) - r


def cylinder(q, h=0.8, r=0.8, round_=0.15):
    dr = _len(q[:, 0], q[:, 1]) - (r - round_)
    dz = np.abs(q[:, 2]) - (h - round_)
    outside = _len(np.maximum(dr, 0), np.maximum(dz, 0))
    inside = np.minimum(np.maximum(dr, dz), 0)
    return outside + inside - round_


def cone(q, h=1.0, r=0.85):
    # Rounded cone with its base at z=-h/2... approximated by a round cone.
    return _round_cone(q, np.array([0, 0, -0.55]), np.array([0, 0, 0.75]), r, 0.12)


def drop(q):
    # A ball with a soft point on top.
    return _round_cone(q, np.array([0, 0, -0.3]), np.array([0, 0, 0.75]), 0.7, 0.08)


def dome(q):
    b = ball(q + np.array([0, 0, 0.35]))
    cut = -(q[:, 2] + 0.35)  # keep z > -0.35
    # Rounded intersection so the rim is soft.
    k = 0.12
    h = np.clip(0.5 - 0.5 * (cut - b) / k, 0, 1)
    return cut * (1 - h) + b * h + k * h * (1 - h)


def _round_cone(q, a, b, ra, rb):
    """Distance to a cone with round ends between points a (radius ra) and b (radius rb)."""
    ba = b - a
    l2 = ba @ ba
    pa = q - a
    t = np.clip((pa @ ba) / l2, 0, 1)
    r = ra + (rb - ra) * t
    closest = a + t[:, None] * ba
    return _len(*(q - closest).T) - r


def _heart2d(x, y):
    """Inigo Quilez's heart, x across, y up from 0 to about 1."""
    x = np.abs(x)
    a = x + y > 1.0
    d1 = np.sqrt((x - 0.25) ** 2 + (y - 0.75) ** 2) - SQRT2 / 4.0
    m = 0.5 * np.maximum(x + y, 0.0)
    d2 = np.sqrt(np.minimum(x * x + (y - 1.0) ** 2, (x - m) ** 2 + (y - m) ** 2)) * np.sign(x - y)
    return np.where(a, d1, d2)


def _extrude(d2, z, half, r):
    w0 = d2 + r
    w1 = np.abs(z) - (half - r)
    outside = _len(np.maximum(w0, 0), np.maximum(w1, 0))
    inside = np.minimum(np.maximum(w0, w1), 0)
    return outside + inside - r


def heart(q):
    # Heart faces the viewer (drawn in the x/z plane), with thickness along y.
    x = q[:, 0] / 1.15
    y = (q[:, 2] + 0.95) / 1.15 * 0.95
    d2 = _heart2d(x, y) * 1.15
    return _extrude(d2, q[:, 1], 0.45, 0.3)


def _star2d(x, y, r=1.0, rf=0.5):
    k1x, k1y = 0.809016994375, -0.587785252292
    k2x, k2y = -k1x, k1y
    x = np.abs(x)
    d = np.maximum(k1x * x + k1y * y, 0)
    x, y = x - 2 * d * k1x, y - 2 * d * k1y
    d = np.maximum(k2x * x + k2y * y, 0)
    x, y = x - 2 * d * k2x, y - 2 * d * k2y
    x = np.abs(x)
    y = y - r
    bax, bay = rf * -k1y - 0.0, rf * k1x - 1.0
    h = np.clip((x * bax + y * bay) / (bax * bax + bay * bay), 0, r)
    return np.sqrt((x - bax * h) ** 2 + (y - bay * h) ** 2) * np.sign(y * bax - x * bay)


def star(q):
    d2 = _star2d(q[:, 0], q[:, 2], 1.0, 0.5)
    return _extrude(d2, q[:, 1], 0.42, 0.3)


def limb(q, points, radii):
    """A tube through ``points`` whose thickness follows ``radii``: arms, tails, smiles."""
    pts = np.asarray(points, float)
    rad = np.asarray(radii, float)
    d = np.full(len(q), np.inf)
    for i in range(len(pts) - 1):
        d = np.minimum(d, _round_cone(q, pts[i], pts[i + 1], rad[i], rad[i + 1]))
    return d


SHAPES = {
    "ball": ball,
    "egg": egg,
    "capsule": capsule,
    "rounded_box": rounded_box,
    "doughnut": doughnut,
    "heart": heart,
    "star": star,
    "cylinder": cylinder,
    "cone": cone,
    "drop": drop,
    "dome": dome,
}

# Radius of a sphere around each shape in its own space, used for bounds.
REACH = {"ball": 1.02, "egg": 1.32, "capsule": 1.02, "rounded_box": 1.42, "doughnut": 1.02,
         "heart": 1.25, "star": 1.15, "cylinder": 1.16, "cone": 1.45, "drop": 1.02, "dome": 1.15}
