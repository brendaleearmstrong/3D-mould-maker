"""Seeded random designs: the same seed always gives the same squishie."""
from __future__ import annotations

import numpy as np

from .textures import PATTERNS

BASIC = ["ball", "egg", "capsule", "rounded_box", "doughnut", "heart", "star",
         "cylinder", "cone", "drop", "dome"]
TEXTURES = sorted(PATTERNS)


def random_design(seed: int, squish_share: float = 0.2, texture_share: float = 0.45) -> dict:
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFFFFFFFFFF)
    pieces = []
    body = rng.choice(["ball", "egg", "rounded_box", "capsule", "heart", "star", "dome", "drop"])
    pieces.append({"shape": str(body), "at": [0, 0, 0],
                   "size": [float(x) for x in rng.uniform(0.6, 0.95, 3)],
                   "turn": [0, 0, float(rng.uniform(-30, 30))], "soft": float(rng.uniform(0.08, 0.25))})
    n = int(rng.integers(1, 8))
    for _ in range(n):
        kind = rng.random()
        mirror = rng.random() < 0.4
        # Stick each piece onto the body, the way a child would.
        u = rng.normal(0, 1, 3)
        u /= np.linalg.norm(u) + 1e-9
        if mirror:
            u[0] = abs(u[0]) + 0.2
            u /= np.linalg.norm(u)
        body_r = np.array(pieces[0]["size"]) * 0.8
        at = [float(x) for x in u * body_r * rng.uniform(0.75, 1.0)]
        if kind < 0.18:
            # A limb: arm, tail, horn or antenna.
            k = int(rng.integers(2, 4))
            pts = [[0.0, 0.0, 0.0]]
            d = u.copy()
            for _ in range(k - 1):
                d = d + rng.normal(0, 0.4, 3)
                d /= np.linalg.norm(d) + 1e-9
                pts.append([float(a + b * rng.uniform(0.25, 0.45)) for a, b in zip(pts[-1], d)])
            r0 = float(rng.uniform(0.09, 0.18))
            radii = [float(r0 * (1 - 0.35 * i / (k - 1))) for i in range(k)]
            pieces.append({"shape": "limb", "at": at, "points": pts, "radii": radii,
                           "soft": float(rng.uniform(0.05, 0.15)), "mirror": "x" if mirror else None})
        else:
            shape = str(rng.choice(BASIC))
            press = rng.random() < 0.15
            size = [float(x) for x in rng.uniform(0.18, 0.5, 3)]
            if press:
                size = [s * 0.5 for s in size]
            p = {"shape": shape, "at": at, "size": size,
                 "turn": [float(x) for x in rng.uniform(-90, 90, 3)],
                 "soft": 0.0 if rng.random() < 0.1 else float(rng.uniform(0.04, 0.2)),
                 "mode": "press" if press else "add", "mirror": "x" if mirror else None}
            if press and p["soft"] == 0:
                p["soft"] = 0.03
            if not press and rng.random() < 0.12:
                p["texture"] = {"name": str(rng.choice(TEXTURES))}
            pieces.append(p)
    design = {"seed": int(seed), "size_mm": float(rng.choice([35, 45, 60, 75, 90])),
              "pieces": pieces}
    if rng.random() < texture_share:
        design["texture"] = {"name": str(rng.choice(TEXTURES)),
                             "depth": float(rng.uniform(0.012, 0.022)),
                             "scale": float(rng.uniform(14, 26))}
    if rng.random() < squish_share:
        design["squish"] = float(rng.uniform(0.15, 0.7))
    return design


def bench_seeds(count: int = 10000, base: int = 20261207) -> list[int]:
    """The fixed list of seeds the benchmark uses."""
    rng = np.random.default_rng(base)
    return [int(x) for x in rng.integers(1, 2 ** 53, size=count)]
