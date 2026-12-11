"""Makes a few example squishies and their moulds in moulds/examples (npm run toys)."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

from squish_engine.drawing import convert  # noqa: E402
from squish_engine.mould import make_mould, verify_stl, write_stl  # noqa: E402

OUT = os.path.join(ROOT, "moulds", "examples")

TOYS = {
    "bear": {"size_mm": 60, "pieces": [
        {"shape": "ball", "size": [0.8, 0.75, 0.75], "soft": 0.2},
        {"shape": "ball", "at": [0.5, 0, 0.55], "size": 0.28, "soft": 0.12, "mirror": "x"},
        {"shape": "ball", "at": [0.5, -0.1, 0.55], "size": 0.13, "mode": "press", "soft": 0.04, "mirror": "x"},
        {"shape": "ball", "at": [0.25, -0.68, 0.18], "size": 0.08, "mode": "press", "soft": 0.03, "mirror": "x"},
        {"shape": "egg", "at": [0, -0.62, -0.08], "size": [0.28, 0.2, 0.2], "soft": 0.1}]},
    "knitted-bun": {"size_mm": 55, "squish": 0.45, "texture": {"name": "knit"}, "pieces": [
        {"shape": "ball", "size": 0.8, "soft": 0.2}]},
    "star-with-sprinkles": {"size_mm": 70, "texture": {"name": "sprinkles"}, "pieces": [
        {"shape": "star", "turn": [90, 0, 0], "size": 0.9, "soft": 0.1}]},
    "octopus": {"size_mm": 75, "pieces": [
        {"shape": "dome", "size": [0.7, 0.7, 0.8], "at": [0, 0, 0.2], "soft": 0.2}] + [
        {"shape": "limb", "at": [0, 0, -0.1], "soft": 0.12,
         "points": [[0, 0, 0], [0.45 * c, 0.45 * s, -0.25], [0.8 * c, 0.8 * s, -0.2]], "radii": [0.16, 0.12, 0.08]}
        for c, s in [(1, 0), (0, 1), (-1, 0), (0, -1), (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7)]]},
}


def main():
    os.makedirs(OUT, exist_ok=True)
    toys = dict(TOYS)
    toys["cat-drawing"] = {"size_mm": 80, "pieces": [convert(open(os.path.join(ROOT, "examples", "example-cat.jpg"), "rb").read())]}
    for name, design in toys.items():
        m = make_mould(design)
        files = {}
        for part, verts, faces, vol in [(h.name, h.verts, h.faces, h.manifold.volume()) for h in m.halves] + \
                [("toy", m.toy.verts, m.toy.faces, m.toy_manifold.volume())]:
            path = os.path.join(OUT, f"{name}-{part}.stl")
            write_stl(path, verts, faces)
            files[part] = verify_stl(path, vol)["ok"]
        print(f"{name:20s} {m.facts['timing_ms']['total']:5d} ms  {m.facts['fill_ml']:6.1f} ml  "
              f"checks {'all passed' if all(c['ok'] for c in m.checks.values()) else 'FAILED'}  "
              f"files read back: {all(files.values())}  {('; '.join(m.warnings)) or ''}")
    with open(os.path.join(OUT, "designs.json"), "w") as fh:
        json.dump(TOYS, fh, indent=1)
    print("written to", OUT)


if __name__ == "__main__":
    main()
