"""Surface textures, as small bumps and dips added to the toy's surface.

Each pattern takes points p (N, 3) in design units and a scale (bumps per unit)
and returns a value between about -1 and 1. The engine multiplies it by the
texture depth and fades it out where it would stop the toy leaving the mould.
"""
from __future__ import annotations

import numpy as np


from numba import njit  # noqa: E402


@njit(cache=True, inline="always")
def _h(ix, iy, iz):
    h = (ix * 73856093) ^ (iy * 19349663) ^ (iz * 83492791)
    h = (h ^ (h >> 13)) * 1274126177
    h = h ^ (h >> 16)
    return (h & 0xFFFF) / 32767.5 - 1.0


@njit(cache=True)
def _value_noise(p):
    n = p.shape[0]
    out = np.empty(n)
    for k in range(n):
        fx, fy, fz = np.floor(p[k, 0]), np.floor(p[k, 1]), np.floor(p[k, 2])
        tx, ty, tz = p[k, 0] - fx, p[k, 1] - fy, p[k, 2] - fz
        tx, ty, tz = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty), tz * tz * (3 - 2 * tz)
        ix, iy, iz = np.int64(fx), np.int64(fy), np.int64(fz)
        acc = 0.0
        for dx in range(2):
            wx = tx if dx else 1 - tx
            for dy in range(2):
                wy = ty if dy else 1 - ty
                for dz in range(2):
                    wz = tz if dz else 1 - tz
                    acc += wx * wy * wz * _h(ix + dx, iy + dy, iz + dz)
        out[k] = acc
    return out


@njit(cache=True)
def _cells_kernel(q):
    n = q.shape[0]
    best = np.empty(n)
    second = np.empty(n)
    for k in range(n):
        fx, fy, fz = np.int64(np.floor(q[k, 0])), np.int64(np.floor(q[k, 1])), np.int64(np.floor(q[k, 2]))
        b1, b2 = 9.0, 9.0
        for dx in range(-1, 2):
            for dy in range(-1, 2):
                for dz in range(-1, 2):
                    cx, cy, cz = fx + dx, fy + dy, fz + dz
                    jx = 0.5 + 0.4 * _h(cx, cy, cz)
                    jy = 0.5 + 0.4 * _h(cy, cz, cx)
                    jz = 0.5 + 0.4 * _h(cz, cx, cy)
                    ddx, ddy, ddz = cx + jx - q[k, 0], cy + jy - q[k, 1], cz + jz - q[k, 2]
                    d = np.sqrt(ddx * ddx + ddy * ddy + ddz * ddz)
                    if d < b1:
                        b2 = b1
                        b1 = d
                    elif d < b2:
                        b2 = d
        best[k] = b1
        second[k] = b2
    return best, second


def value_noise(p):
    """Smooth random noise, about -1 to 1, one wobble per unit."""
    return _value_noise(np.ascontiguousarray(p, dtype=np.float64))


def fbm(p, octaves=3):
    total, amp, norm = 0.0, 1.0, 0.0
    for _ in range(octaves):
        total = total + amp * value_noise(p)
        norm += amp
        p = p * 2.03 + 17.1
        amp *= 0.5
    return total / norm


def _cells(p, s):
    """Distance to the nearest and second-nearest of a jittered grid of points."""
    return _cells_kernel(np.ascontiguousarray(p * s, dtype=np.float64))


def warm_up():
    """Compile the fast kernels once (cached on disk after the first run)."""
    p = np.zeros((4, 3))
    _value_noise(p)
    _cells_kernel(p)


def _sin(a):
    return np.sin(a)


def bumps(p, s):
    return np.maximum(_sin(s * p[:, 0]) * _sin(s * p[:, 1]) * _sin(s * p[:, 2]), 0) * 2 - 0.3


def dimples(p, s):
    return -bumps(p, s)


def ribs(p, s):
    return _sin(s * (p[:, 0] + p[:, 1]))


def rings(p, s):
    return _sin(s * np.sqrt(p[:, 0] ** 2 + p[:, 1] ** 2))


def waves(p, s):
    return _sin(s * p[:, 0] + 1.5 * _sin(s * 0.5 * p[:, 1]))


def knit(p, s):
    # Rows of little Vs, like a jumper.
    v = np.abs(np.mod(s * p[:, 0] / np.pi, 2.0) - 1.0)
    return _sin(s * (p[:, 1] + 0.35 * v * np.pi / s)) * 0.8


def weave(p, s):
    a, b = _sin(s * p[:, 0]), _sin(s * p[:, 1])
    over = np.sign(_sin(s * 0.5 * p[:, 0]) * _sin(s * 0.5 * p[:, 1]))
    return np.where(over > 0, a, b)


def quilt(p, s):
    u = np.abs(_sin(s * 0.5 * (p[:, 0] + p[:, 1])))
    v = np.abs(_sin(s * 0.5 * (p[:, 0] - p[:, 1])))
    return np.minimum(u, v) * 2 - 1


def waffle(p, s):
    u = np.abs(_sin(s * p[:, 0]))
    v = np.abs(_sin(s * p[:, 1]))
    return 1 - 2 * np.minimum(u, v) ** 0.5


def fur(p, s):
    q = p * np.array([s * 0.6, s * 0.6, s * 2.5])
    return fbm(q, 2)


def hair(p, s):
    q = p * np.array([s * 3.0, s * 0.4, s * 0.4])
    return fbm(q, 2)


def curls(p, s):
    q = p * s
    return _sin(q[:, 0] + 2.0 * _sin(q[:, 1])) * _sin(q[:, 1] + 2.0 * _sin(q[:, 0]))


def stone(p, s):
    a, b = _cells(p, s * 0.25)
    return np.clip((b - a) * 3 - 0.6, -1, 1)


def scales(p, s):
    a, _ = _cells(p, s * 0.3)
    return 1 - 2 * np.clip(a, 0, 1)


def cracks(p, s):
    a, b = _cells(p, s * 0.2)
    return np.where(b - a < 0.08, -1.0, 0.15)


def bark(p, s):
    q = p * np.array([s * 1.5, s * 1.5, s * 0.2])
    return fbm(q, 3)


def crumpled(p, s):
    return np.abs(fbm(p * s * 0.5, 3)) * -2 + 0.5


def sponge(p, s):
    n = fbm(p * s * 0.6, 2)
    return np.where(n > 0.15, -1.0, 0.2)


def sprinkles(p, s):
    a, _ = _cells(p, s * 0.35)
    return np.where(a < 0.22, 1.0, 0.0)


def seeds(p, s):
    a, _ = _cells(p, s * 0.3)
    return np.where(a < 0.18, -1.0, 0.0)


def crust(p, s):
    return fbm(p * s * 0.4, 3) * 0.8


def leather(p, s):
    a, b = _cells(p, s * 0.45)
    return np.clip((b - a) * 4, 0, 1) - 0.5


def feathers(p, s):
    q = p * s
    return _sin(q[:, 0] * 0.5) * np.abs(_sin(q[:, 1] + 0.6 * np.abs(_sin(q[:, 0] * 0.5))))


def wrinkles(p, s):
    return np.abs(_sin(s * p[:, 2] + 2 * fbm(p * s * 0.3, 2))) * -2 + 1


PATTERNS = {
    # soft
    "fur": fur, "hair": hair, "curls": curls, "knit": knit, "weave": weave, "quilt": quilt,
    # animal
    "leather": leather, "scales": scales, "feathers": feathers, "wrinkles": wrinkles,
    # food
    "waffle": waffle, "crust": crust, "sponge": sponge, "seeds": seeds, "sprinkles": sprinkles,
    # patterns and nature
    "ribs": ribs, "rings": rings, "bumps": bumps, "dimples": dimples, "waves": waves,
    "crumpled": crumpled, "bark": bark, "stone": stone, "cracks": cracks,
}

# Default bumps per design unit and depth (fraction of the toy's size).
DEFAULT_SCALE = 22.0
DEFAULT_DEPTH = 0.018
