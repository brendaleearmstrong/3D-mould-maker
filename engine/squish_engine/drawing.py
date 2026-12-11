"""Photo of a child's drawing -> a "drawing" piece the engine can puff up into a squishie.

Steps: find the paper, find the ink in uneven light, close small gaps in the lines,
fill the outline, thicken stick-thin parts, and keep the lines inside it (eyes, smile)
so they can be pressed into the toy's top. The photo itself is never stored: only the
outline and lines (as coordinates) go into the design.
"""
from __future__ import annotations

import cv2
import numpy as np
from shapely.geometry import Polygon
from shapely.validation import make_valid

WORK = 512           # longest side the photo is reduced to
MIN_AREA_SHARE = 0.02


class DrawingError(ValueError):
    pass


def _paper_mask(gray):
    """The brightest large region is the paper; everything outside it (table) is ignored."""
    _, bright = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(bright)
    if n <= 1:
        return np.ones_like(gray, bool)
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    paper = lab == k
    paper = cv2.erode(paper.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    return paper


def _ink(gray, paper):
    # Divide out the lighting so shadows and uneven light don't look like ink.
    bg = cv2.medianBlur(gray, 41)
    norm = cv2.divide(gray, bg, scale=255)
    ink = cv2.adaptiveThreshold(norm, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12)
    ink = (ink > 0) & paper
    ink = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    return ink


def convert(image_bytes: bytes, puff: float = 0.42) -> dict:
    arr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise DrawingError("That file isn't a picture we can read. Try a JPG or PNG photo.")
    h, w = img.shape[:2]
    s = WORK / max(h, w)
    img = cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    paper = _paper_mask(gray)
    ink = _ink(gray, paper)

    # Close gaps in the outline (a child's line rarely joins up perfectly). Try bigger and
    # bigger gaps until the outline encloses an area, not just its own pen stroke.
    ink_area = int(np.count_nonzero(ink))
    filled = None
    for frac in (0.03, 0.05, 0.08, 0.11, 0.15):
        gap = max(3, int(frac * WORK)) | 1
        closed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (gap, gap)))
        contours, hierarchy = cv2.findContours(closed, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        if not contours:
            continue
        outer = [i for i in range(len(contours)) if hierarchy[0][i][3] == -1]
        best = max(outer, key=lambda i: cv2.contourArea(contours[i]))
        trial = np.zeros_like(closed)
        cv2.drawContours(trial, contours, best, 1, thickness=cv2.FILLED)
        area = int(trial.sum())
        if area < MIN_AREA_SHARE * closed.size:
            continue
        filled = trial
        if area > 2.5 * ink_area:       # encloses real area: the outline is closed
            break
    if filled is None:
        raise DrawingError("We couldn't find a drawing. Use a dark pen on white paper and fill the photo with the page.")
    if filled.sum() <= 2.5 * ink_area:
        raise DrawingError("The outline has a big gap. Join up the line around your drawing and try again.")

    # Thicken stick-thin parts (arms drawn as single lines) so they can be moulded.
    dist = cv2.distanceTransform(filled, cv2.DIST_L2, 5)
    thick = max(2.0, 0.025 * WORK)
    if np.count_nonzero((dist > 0) & (dist < thick)) > 0:
        grow = int(thick)
        filled = np.maximum(filled, cv2.dilate(filled, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (grow, grow))))
    filled = cv2.morphologyEx(filled, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))

    # Lines inside the outline: everything inked that is not the outline stroke itself.
    edge = filled - cv2.erode(filled, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19)))
    inner = (ink > 0) & (filled > 0) & (edge == 0)
    inner = cv2.morphologyEx(inner.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

    ys, xs = np.nonzero(filled)
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    half = max(xs.max() - xs.min(), ys.max() - ys.min()) / 2

    def norm(pts):
        pts = np.asarray(pts, float).reshape(-1, 2)
        return [[round((x - cx) / half, 4), round(-(y - cy) / half, 4)] for x, y in pts]

    oc, _ = cv2.findContours(filled, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    main = max(oc, key=cv2.contourArea)
    poly = make_valid(Polygon(np.asarray(main).reshape(-1, 2)))
    if poly.geom_type != "Polygon":
        poly = max(getattr(poly, "geoms", [poly]), key=lambda g: g.area)
    poly = poly.simplify(1.0, preserve_topology=True)
    outline = norm(np.asarray(poly.exterior.coords)[:-1])

    lines = []
    lc, _ = cv2.findContours(inner, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    for c in lc:
        if cv2.contourArea(c) + cv2.arcLength(c, True) < 18:
            continue
        approx = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2)
        if len(approx) >= 2:
            lines.append(norm(np.vstack([approx, approx[:1]])))
    return {
        "shape": "drawing", "at": [0, 0, 0], "size": [1, 1, 1], "turn": [0, 0, 0], "soft": 0.1,
        "mode": "add", "mirror": None, "texture": None,
        "outline": outline, "lines": lines, "puff": puff,
        "line_depth": 0.06, "line_width": 0.035,
        "found": {"outline_points": len(outline), "lines": len(lines),
                  "filled_share": round(float(filled.sum()) / float((np.ptp(xs) + 1) * (np.ptp(ys) + 1)), 3)},
    }


# ---------------------------------------------------------------- shape side

GRID = 320
SPAN = 1.15


def prepare(piece: dict) -> dict:
    """Rasterise the outline and lines once; the shape is then sampled from these grids."""
    import scipy.ndimage as ndi

    def to_px(pts):
        p = (np.asarray(pts, float) + SPAN) / (2 * SPAN) * (GRID - 1)
        return np.round(p).astype(np.int32)

    outline = piece.get("outline")
    if not outline or len(outline) < 3:
        raise ValueError("a drawing piece needs an outline of 3+ points")
    mask = np.zeros((GRID, GRID), np.uint8)
    cv2.fillPoly(mask, [to_px(outline)], 1)
    if mask.sum() == 0:
        raise ValueError("the drawing outline is empty")
    px = 2 * SPAN / (GRID - 1)
    inside = ndi.distance_transform_edt(mask) * px
    outside = ndi.distance_transform_edt(1 - mask) * px
    sdf = (outside - inside).astype(np.float32)          # negative inside
    linemask = np.zeros_like(mask)
    for ln in piece.get("lines") or []:
        if len(ln) >= 2:
            cv2.polylines(linemask, [to_px(ln)], False, 1, thickness=1)
    ldist = (ndi.distance_transform_edt(1 - linemask) * px).astype(np.float32) if linemask.any() \
        else np.full_like(sdf, 9.0)
    return {"sdf": sdf, "ldist": ldist, "smax": float(inside.max()), "px": px}


def _sample(grid, x, y):
    import scipy.ndimage as ndi
    gx = (x + SPAN) / (2 * SPAN) * (GRID - 1)
    gy = (y + SPAN) / (2 * SPAN) * (GRID - 1)
    # grid is indexed [row=y, col=x]
    return ndi.map_coordinates(grid, [gy, gx], order=1, mode="nearest")


def distance(q, piece: dict):
    g = piece["_drawing"]
    x, y, z = q[:, 0], q[:, 1], q[:, 2]
    s = _sample(g["sdf"], x, y)
    # Outside the sampled square the outline is far away.
    far = np.maximum(np.abs(x), np.abs(y)) - SPAN
    s = np.where(far > 0, np.maximum(s, far), s)
    puff = float(piece.get("puff", 0.42))
    h0 = 0.1
    t = np.clip(-s / max(g["smax"], 1e-6), 0, 1)
    h = h0 + (puff - h0) * np.sqrt(t)
    groove = float(piece.get("line_depth", 0.06)) * np.exp(-(_sample(g["ldist"], x, y) / float(piece.get("line_width", 0.035))) ** 2)
    htop = np.where(z > 0, h - groove * (t > 0.05), h)
    dz = np.abs(z) - htop
    sp = s + h0
    dzp = dz + h0
    return np.sqrt(np.maximum(sp, 0) ** 2 + np.maximum(dzp, 0) ** 2) + np.minimum(np.maximum(sp, dzp), 0) - h0
