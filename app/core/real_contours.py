"""Reconstruction from given shadow contours and comparison with a reference OBJ."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path

import numpy as np
from qhull_compat import ConvexHull

from .denoise import fourier_design, fourier_denoise_matrix
from .geometry import parse_obj

CONTOUR_HARMONICS = 128
CONTOUR_BOTTOM_FRACTION = 0.5


def parse_contours(path: str | Path) -> list[tuple[float, np.ndarray]]:
    text = Path(path).read_text(encoding="utf-8", errors="ignore").replace("\r", "\n")
    contours: list[tuple[float, np.ndarray]] = []
    points: list[list[float]] = []
    angle = None
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("# shadow point cont"):
            if points and angle is not None:
                contours.append((float(angle), np.asarray(points, float)))
            points = []
            angle = None
        elif s.startswith("# angle"):
            parts = s.split()
            if len(parts) >= 3:
                angle = float(parts[2])
        elif s.startswith("#"):
            continue
        else:
            parts = s.split()
            if len(parts) >= 3:
                try:
                    points.append([float(parts[0]), float(parts[1]), float(parts[2])])
                except ValueError:
                    continue
    if points and angle is not None:
        contours.append((float(angle), np.asarray(points, float)))
    if not contours:
        raise ValueError("в файле нет контуров")
    return contours


def contour_2d(points: np.ndarray, angle: float) -> np.ndarray:
    u = points[:, 0] * np.sin(angle) + points[:, 1] * np.cos(angle)
    return np.column_stack([u, points[:, 2]])


def lower_contour_bottom(points2d: np.ndarray, target_z: float, tol: float = 1e-4,
                         fraction: float = 1.0) -> np.ndarray:
    """Lower the flat bottom edge of a 2D contour toward ``target_z``.

    Scanner views end at the support plane and leave the bottom above the
    reference.  Only points already on the lowest horizontal edge are moved;
    the side edges are stretched, so the contour stays closed and convex.
    ``fraction`` sets the share of the measured gap to close.
    """
    q = np.asarray(points2d, float).copy()
    if len(q) < 3:
        return q
    zmin = float(q[:, 1].min())
    span = float(q[:, 1].max() - zmin)
    target = float(target_z)
    if span <= 0 or target >= zmin:
        return q
    fraction = min(1.0, max(0.0, float(fraction)))
    target = zmin - fraction * (zmin - target)
    if target >= zmin:
        return q
    mask = q[:, 1] <= zmin + max(1e-9, float(tol) * span)
    q[mask, 1] = target
    return q


def to_3d(points2d: np.ndarray, angle: float) -> np.ndarray:
    return np.column_stack([
        points2d[:, 0] * np.sin(angle),
        points2d[:, 0] * np.cos(angle),
        points2d[:, 1],
    ])


def smooth_contour(points2d: np.ndarray, method: str, harmonics: int = 32, window: int = 5) -> np.ndarray:
    """Smooth a closed silhouette in the (u, z) plane.

    ``fft`` fits the polar radius around the contour centre with a truncated
    Fourier series; ``uni`` applies a moving average over the point order.
    """
    if method in ("none", ""):
        return points2d
    if method == "uni":
        k = max(1, int(window))
        if k <= 1:
            return points2d.copy()
        kernel = np.ones(2 * k + 1) / (2 * k + 1)
        return np.column_stack([
            np.convolve(np.r_[points2d[-k:, i], points2d[:, i], points2d[:k, i]], kernel, "valid")
            for i in range(2)
        ])
    if method == "fft":
        h = max(1, int(harmonics))
        center = points2d.mean(axis=0)
        d = points2d - center
        angle = np.arctan2(d[:, 1], d[:, 0])
        radius = np.hypot(d[:, 0], d[:, 1])
        order = np.argsort(angle)
        angle = angle[order]
        radius = radius[order]
        cols = [np.ones(len(angle))]
        for k in range(1, h + 1):
            cols.extend([np.cos(k * angle), np.sin(k * angle)])
        design = np.column_stack(cols)
        coef, *_ = np.linalg.lstsq(design, radius, rcond=None)
        smooth_r = design @ coef
        return np.column_stack([
            center[0] + smooth_r * np.cos(angle),
            center[1] + smooth_r * np.sin(angle),
        ])
    return points2d


def _strips_at(points2d: np.ndarray, z: float):
    u = points2d[:, 0]
    zz = points2d[:, 1]
    values = []
    n = len(points2d)
    for i in range(n):
        z1, z2 = zz[i], zz[(i + 1) % n]
        if z1 == z2 or (z1 - z) * (z2 - z) > 0:
            continue
        t = (z - z1) / (z2 - z1)
        values.append(u[i] + t * (u[(i + 1) % n] - u[i]))
    if len(values) < 2:
        return None
    return min(values), max(values)


def _clip_halfplane(poly: np.ndarray, a: np.ndarray, b: float) -> np.ndarray:
    """Clip a convex polygon by ``a . x <= b`` (Sutherland--Hodgman)."""
    out = []
    n = len(poly)
    for i in range(n):
        cur = poly[i]
        prev = poly[(i - 1) % n]
        dc = float(a @ cur - b)
        dp = float(a @ prev - b)
        inside_cur = dc <= 1e-10
        inside_prev = dp <= 1e-10
        if inside_cur:
            if not inside_prev:
                t = dp / (dp - dc)
                out.append(prev + t * (cur - prev))
            out.append(cur)
        elif inside_prev:
            t = dp / (dp - dc)
            out.append(prev + t * (cur - prev))
    return np.asarray(out, float)


def _polygon(halfspaces: np.ndarray):
    """Intersect half-planes without a linear-programming dependency."""
    hs = np.asarray(halfspaces, float)
    if len(hs) < 3:
        return None
    radius = float(np.max(np.abs(hs[:, 2]))) + 10.0
    poly = np.array([[-radius, -radius], [radius, -radius],
                     [radius, radius], [-radius, radius]], float)
    for row in hs:
        a, b = row[:2], -float(row[2])
        norm = float(np.hypot(a[0], a[1]))
        if norm < 1e-12:
            continue
        poly = _clip_halfplane(poly, a / norm, b / norm)
        if len(poly) < 3:
            return None
    return poly


def visual_hull(contours, method: str = "none", harmonics: int = 32, window: int = 5, layers: int = 60, max_points: int = 800):
    prepared = []
    z_min = np.inf
    z_max = -np.inf
    for angle, points in contours:
        q = smooth_contour(contour_2d(points, angle), method, harmonics, window)
        if max_points and len(q) > max_points:
            q = q[:: max(1, int(np.ceil(len(q) / max_points)))]
        prepared.append((float(angle), q))
        z_min = min(z_min, float(q[:, 1].min()))
        z_max = max(z_max, float(q[:, 1].max()))
    if not np.isfinite(z_min) or z_max <= z_min:
        raise ValueError("контуры вырождены по высоте")
    zs = np.linspace(z_min + 1e-3, z_max - 1e-3, max(8, int(layers)))
    strips = [[] for _ in zs]
    for angle, q in prepared:
        direction = np.array([np.sin(angle), np.cos(angle)])
        for j, z in enumerate(zs):
            bounds = _strips_at(q, float(z))
            if bounds is None:
                continue
            lo, hi = bounds
            strips[j].append(np.r_[direction, -hi])
            strips[j].append(np.r_[-direction, lo])
    cloud = []
    used = 0
    for z, hs in zip(zs, strips):
        if len(hs) < 6:
            continue
        polygon = _polygon(np.asarray(hs, float))
        if polygon is None or len(polygon) < 3:
            continue
        used += 1
        cloud.extend((float(x), float(y), float(z)) for x, y in polygon)
    if len(cloud) < 4:
        raise ValueError("визуальный конус не построен")
    points = np.asarray(cloud, float)
    hull = ConvexHull(points)
    remap = np.full(len(points), -1, dtype=np.int64)
    remap[hull.vertices] = np.arange(len(hull.vertices))
    return points[hull.vertices], remap[hull.simplices].tolist(), used



def support_hull(contours, harmonics: int = 32, layers: int = 80):
    """Reconstruct a convex body from the support function r(alpha, z)."""
    from qhull_compat import ConvexHull

    prepared = []
    z_min, z_max = np.inf, -np.inf
    for angle, points in contours:
        q = contour_2d(points, float(angle))
        prepared.append((float(angle), q))
        z_min = min(z_min, float(q[:, 1].min()))
        z_max = max(z_max, float(q[:, 1].max()))
    if not np.isfinite(z_min) or z_max <= z_min:
        raise ValueError("контуры вырождены по высоте")
    zs = np.linspace(z_min + 1e-3, z_max - 1e-3, max(8, int(layers)))
    alphas = np.asarray([a for a, _ in prepared], float)
    hi = np.full((len(prepared), len(zs)), np.nan)
    lo = np.full_like(hi, np.nan)
    for i, (_angle, q) in enumerate(prepared):
        for j, z in enumerate(zs):
            bounds = _strips_at(q, float(z))
            if bounds is not None:
                lo[i, j], hi[i, j] = bounds
    for rows in (hi, lo):
        for i in range(len(prepared)):
            good = np.isfinite(rows[i])
            if good.sum() >= 2:
                rows[i, ~good] = np.interp(zs[~good], zs[good], rows[i, good])
    keep = np.all(np.isfinite(hi), axis=0) & np.all(np.isfinite(lo), axis=0)
    if not keep.any():
        raise ValueError("не удалось получить опорную функцию")
    if int(harmonics) > 0:
        design, pinv = fourier_design(alphas, int(harmonics))
        hi = fourier_denoise_matrix(hi[:, keep].T, design, pinv).T
        lo = fourier_denoise_matrix(lo[:, keep].T, design, pinv).T
    else:
        hi = hi[:, keep]
        lo = lo[:, keep]
    polygons = []
    for j, _z in enumerate(zs[keep]):
        hs = []
        for i, angle in enumerate(alphas):
            direction = np.array([np.sin(angle), np.cos(angle)])
            hs.append(np.r_[direction, -hi[i, j]])
            hs.append(np.r_[-direction, lo[i, j]])
        polygon = _polygon(np.asarray(hs, float))
        polygons.append(polygon if polygon is not None and len(polygon) >= 3 else None)
    valid = [j for j, polygon in enumerate(polygons) if polygon is not None]
    if not valid:
        raise ValueError("опорная функция не построена")
    kept_z = zs[keep]
    for j in [k for k, polygon in enumerate(polygons) if polygon is None]:
        near = sorted(valid, key=lambda k: abs(k - j))[:2]
        a, b = sorted(near)
        t = (kept_z[j] - kept_z[a]) / (kept_z[b] - kept_z[a])
        hi_col = hi[:, a] + (hi[:, b] - hi[:, a]) * t
        lo_col = lo[:, a] + (lo[:, b] - lo[:, a]) * t
        hs = []
        for i, angle in enumerate(alphas):
            direction = np.array([np.sin(angle), np.cos(angle)])
            hs.append(np.r_[direction, -hi_col[i]])
            hs.append(np.r_[-direction, lo_col[i]])
        polygon = _polygon(np.asarray(hs, float))
        if polygon is not None and len(polygon) >= 3:
            polygons[j] = polygon
    cloud = []
    used = 0
    for j, z in enumerate(kept_z):
        polygon = polygons[j]
        if polygon is None:
            nearest = min(valid, key=lambda k: abs(k - j))
            polygon = polygons[nearest]
        used += 1
        cloud.extend((float(x), float(y), float(z)) for x, y in polygon)
    if len(cloud) < 4:
        raise ValueError("опорная функция не построена")
    points = np.asarray(cloud, float)
    hull = ConvexHull(points)
    remap = np.full(len(points), -1, dtype=np.int64)
    remap[hull.vertices] = np.arange(len(hull.vertices))
    return points[hull.vertices], remap[hull.simplices].tolist(), used


def resample_contour(points2d, count: int = 720) -> np.ndarray:
    """Resample a closed polygon uniformly by arc length."""
    p = np.asarray(points2d, float)
    if len(p) < 2:
        return p
    closed = np.vstack([p, p[0]])
    lengths = np.linalg.norm(np.diff(closed, axis=0), axis=1)
    total = float(lengths.sum())
    if total <= 0:
        return p
    s = np.r_[0.0, np.cumsum(lengths)]
    t = np.linspace(0.0, total, max(8, int(count)), endpoint=False)
    return np.column_stack([
        np.interp(t, s, closed[:, 0]),
        np.interp(t, s, closed[:, 1]),
    ])


def reference_silhouette(ref_verts, angle: float) -> np.ndarray:
    """Outline of a convex reference body viewed along ``angle``."""
    v = np.asarray(ref_verts, float)
    u = v[:, 0] * np.sin(angle) + v[:, 1] * np.cos(angle)
    points = np.column_stack([u, v[:, 2]])
    hull = ConvexHull(points)
    return points[hull.vertices]


def _polyline_distances(points, polygon) -> np.ndarray:
    p = np.asarray(points, float)
    poly = np.asarray(polygon, float)
    if len(poly) < 2:
        return np.full(len(p), np.inf)
    closed = np.vstack([poly, poly[0]])
    a = closed[:-1]
    seg = closed[1:] - a
    den = np.einsum("ij,ij->i", seg, seg)
    diff = p[:, None, :] - a[None, :, :]
    t = np.clip(np.einsum("nmd,md->nm", diff, seg) / np.maximum(den, 1e-15), 0.0, 1.0)
    closest = a[None, :, :] + t[:, :, None] * seg[None, :, :]
    return np.min(np.linalg.norm(p[:, None, :] - closest, axis=2), axis=1)



def contour_deviation(points2d, ref_poly, samples: int = 720) -> dict:
    """Symmetric distance between an input contour and a reference silhouette."""
    a = resample_contour(points2d, samples)
    b = resample_contour(ref_poly, samples)
    d = np.r_[_polyline_distances(a, b), _polyline_distances(b, a)]
    return {
        "dmax": float(np.max(d)),
        "mean": float(np.mean(d)),
        "rmse": float(np.sqrt(np.mean(d ** 2))),
        "p95": float(np.quantile(d, 0.95)),
    }


def compare_contours(contours, ref_verts, samples: int = 720, max_contours: int = 0) -> dict:
    """Pair every input contour with the reference silhouette at its angle."""
    items = contours
    if max_contours and len(items) > max_contours:
        picks = np.linspace(0, len(items) - 1, int(max_contours)).astype(int)
        items = [items[i] for i in picks]
    rows = []
    for angle, points in items:
        ref = reference_silhouette(ref_verts, float(angle))
        metrics = contour_deviation(contour_2d(points, float(angle)), ref, samples)
        rows.append({
            "angle": float(angle),
            "angle_deg": float(np.degrees(angle)),
            "points": int(len(points)),
            **metrics,
        })
    if not rows:
        raise ValueError("нет контуров для сравнения")
    worst = max(rows, key=lambda row: (row["dmax"], row["rmse"]))
    return {
        "rows": rows,
        "worst": worst,
        "mean_dmax": float(np.mean([row["dmax"] for row in rows])),
    }



def _closed(poly):
    p = np.asarray(poly, float)
    return np.vstack([p, p[0]]) if len(p) else p


def _nearest_on_polyline(point, polygon):
    poly = np.asarray(polygon, float)
    closed = _closed(poly)
    seg = closed[1:] - closed[:-1]
    den = np.einsum("ij,ij->i", seg, seg)
    t = np.clip(np.einsum("ij,ij->i", seg, point - closed[:-1]) / np.maximum(den, 1e-15), 0.0, 1.0)
    q = closed[:-1] + t[:, None] * seg
    d = np.linalg.norm(q - point, axis=1)
    i = int(np.argmin(d))
    return q[i], float(d[i])


def _culet_side(v) -> str:
    """Pick the narrow end of a convex body: the culet, not the table."""
    zmin, zmax = float(v[:, 2].min()), float(v[:, 2].max())
    span = zmax - zmin
    if span <= 0:
        return "bottom"
    slab = span * 0.05
    centre = v[:, :2].mean(axis=0)

    def mean_radius(pts):
        if not len(pts):
            return 0.0
        return float(np.linalg.norm(pts[:, :2] - centre, axis=1).mean())

    r_bottom = mean_radius(v[v[:, 2] <= zmin + slab])
    r_top = mean_radius(v[v[:, 2] >= zmax - slab])
    return "top" if r_top < r_bottom * 0.5 else "bottom"


def bottom_cap(verts, faces, ratio: float = 0.020, taper: float = 0.90, rings: int = 3,
               side: str = "auto"):
    """Close the culet end with a smooth, convex cap.

    Real scans are usually upside down (culet at ``z_max``, table at ``z_min``),
    so ``side="auto"`` caps the narrower end; ``side="bottom"`` / ``"top"``
    force a direction.
    """
    v = np.asarray(verts, float)
    if len(v) < 4 or ratio <= 0:
        return v, faces
    span = float(v[:, 2].max() - v[:, 2].min())
    if span <= 0:
        return v, faces
    zmin, zmax = float(v[:, 2].min()), float(v[:, 2].max())
    if side not in ("bottom", "top"):
        side = _culet_side(v)
    z_edge = zmin if side == "bottom" else zmax
    direction = -1.0 if side == "bottom" else 1.0
    bottom = v[np.abs(v[:, 2] - z_edge) <= max(1e-7, span * 1e-7)]
    if len(bottom) < 3:
        return v, faces
    taper = min(1.0, max(0.05, float(taper)))
    rings = max(1, int(rings))
    centre = bottom[:, :2].mean(axis=0)
    extra = []
    for k in range(1, rings + 1):
        t = k / rings
        radius = np.sqrt(max(0.0, 1.0 - (1.0 - taper * taper) * t * t))
        z = z_edge + direction * span * float(ratio) * t
        extra.append(np.column_stack([
            centre[0] + (bottom[:, 0] - centre[0]) * radius,
            centre[1] + (bottom[:, 1] - centre[1]) * radius,
            np.full(len(bottom), z),
        ]))
    points = np.vstack([v] + extra)
    hull = ConvexHull(points)
    remap = np.full(len(points), -1, dtype=np.int64)
    remap[hull.vertices] = np.arange(len(hull.vertices))
    return points[hull.vertices], remap[hull.simplices].tolist()


SAMPLE_BOTTOM_CAP = {
    "Reflect_00001": (0.004, 0.98),
    "Reflect_10001": (0.005, 0.98),
    "Reflect_20001": (0.005, 0.98),
}


def sample_bottom_cap(verts, faces, sample):
    """Close the table-side bottom with the parameters tuned for a real sample."""
    params = SAMPLE_BOTTOM_CAP.get(sample)
    if not params:
        return verts, faces
    ratio, taper = params
    return bottom_cap(verts, faces, ratio=ratio, taper=taper, side="bottom")


def contour_report(contours, ref_verts=None, samples: int = 720, max_contours: int = 0, floor_z=None):
    """Worst contour; with a reference, compare both contours to its silhouette."""
    if ref_verts is None:
        items = contours
        if max_contours and len(items) > max_contours:
            picks = np.linspace(0, len(items) - 1, int(max_contours)).astype(int)
            items = [items[i] for i in picks]
        rows = []
        for angle, points in items:
            q = contour_2d(points, float(angle))
            model = (lower_contour_bottom(q, float(floor_z), fraction=CONTOUR_BOTTOM_FRACTION)
                     if floor_z is not None else q)
            fft = smooth_contour(model, "fft", CONTOUR_HARMONICS, 5)
            metrics = contour_deviation(fft, q, samples)
            rows.append({
                "angle": float(angle),
                "angle_deg": float(np.degrees(angle)),
                "points": int(len(points)),
                **metrics,
            })
        if not rows:
            raise ValueError("нет контуров для сравнения")
        worst = max(rows, key=lambda row: (row["dmax"], row["rmse"]))
        return {
            "rows": rows,
            "worst": worst,
            "mean_dmax": float(np.mean([row["dmax"] for row in rows])),
            "angle": float(worst["angle"]),
            "points": int(worst["points"]),
            "fft": worst,
            "reference": False,
        }
    result = compare_contours(contours, ref_verts, samples, max_contours)
    worst = result["worst"]
    angle, points = min(contours, key=lambda item: abs(item[0] - worst["angle"]))
    q = contour_2d(points, float(angle))
    model = (lower_contour_bottom(q, float(floor_z), fraction=CONTOUR_BOTTOM_FRACTION)
             if floor_z is not None else q)
    ref = reference_silhouette(ref_verts, float(angle))
    fft = smooth_contour(model, "fft", CONTOUR_HARMONICS, 5)
    fft_metrics = contour_deviation(fft, ref, samples)
    return {
        **result,
        "angle": float(angle),
        "points": int(len(points)),
        "fft": fft_metrics,
        "reference": True,
    }



def _svg_map(point, box, bounds):
    x, y, w, h = box
    x0, x1, y0, y1 = bounds
    px = x + (float(point[0]) - x0) / max(x1 - x0, 1e-12) * w
    py = y + (y1 - float(point[1])) / max(y1 - y0, 1e-12) * h
    return px, py


def _svg_path(poly, box, bounds, close=True):
    pts = np.asarray(poly, float)
    if len(pts) < 2:
        return ""
    mapped = [_svg_map(p, box, bounds) for p in pts]
    if close:
        mapped.append(mapped[0])
    return "M " + " L ".join(f"{x:.2f},{y:.2f}" for x, y in mapped)


def _svg_line(a, b, box, bounds, color, width, dash=""):
    ax, ay = _svg_map(a, box, bounds)
    bx, by = _svg_map(b, box, bounds)
    extra = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{ax:.2f}" y1="{ay:.2f}" x2="{bx:.2f}" y2="{by:.2f}" stroke="{color}" stroke-width="{width}"{extra}/>'


def _svg_grid(box, bounds):
    x, y, w, h = box
    parts = []
    for i in range(6):
        px = x + w * i / 5
        py = y + h * i / 5
        parts.append(f'<line x1="{px:.1f}" y1="{y}" x2="{px:.1f}" y2="{y + h}" stroke="var(--contour-grid, #E5E5E5)" stroke-width="1"/>')
        parts.append(f'<line x1="{x}" y1="{py:.1f}" x2="{x + w}" y2="{py:.1f}" stroke="var(--contour-grid, #E5E5E5)" stroke-width="1"/>')
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="var(--contour-frame, #777777)" stroke-width="1.2"/>')
    return "".join(parts)


def _layer(name: str, shapes: list[str]) -> str:
    return f'<g data-layer="{name}">' + "".join(shapes) + '</g>'


def contour_svg(contours, ref_verts=None, report=None, angle=None,
                width=1000, height=640, floor_z=None):
    """Self-contained SVG with a full overlay and an automatic zoom.

    Every available layer (raw, FFT, reference) is always emitted and wrapped
    in ``<g data-layer="…">`` so the viewer can hide/show layers without
    rebuilding the SVG.
    """
    report = report or contour_report(contours, ref_verts, floor_z=floor_z)
    if angle is None:
        angle = report["angle"]
    angle, points = min(contours, key=lambda item: abs(item[0] - float(angle)))
    q = contour_2d(points, float(angle))
    model = (lower_contour_bottom(q, float(floor_z), fraction=CONTOUR_BOTTOM_FRACTION)
             if floor_z is not None else q)
    fft = smooth_contour(model, "fft", CONTOUR_HARMONICS, 5)
    ref = reference_silhouette(ref_verts, float(angle)) if ref_verts is not None else None
    target = ref if ref is not None else fft
    a = resample_contour(q, 720)
    b = resample_contour(target, 720)
    dist = []
    nearest = []
    for point in a:
        qn, d = _nearest_on_polyline(point, b)
        dist.append(d)
        nearest.append(qn)
    i = int(np.argmax(dist))
    p, qn, dmax = a[i], nearest[i], float(dist[i])
    fft_dmax = float(report["fft"]["dmax"])
    all_points = [np.asarray(q), np.asarray(fft)]
    if ref is not None:
        all_points.append(np.asarray(ref))
    all_points = np.vstack(all_points)
    lo = all_points.min(axis=0)
    hi = all_points.max(axis=0)
    pad = 0.06 * np.maximum(hi - lo, 1e-9)
    bounds = (lo[0] - pad[0], hi[0] + pad[0], lo[1] - pad[1], hi[1] + pad[1])
    box = (62, 92, 620, 470)
    inset_box = (725, 120, 225, 225)
    zoom = max(0.10, 5.0 * dmax)
    inset_bounds = (p[0] - zoom, p[0] + zoom, p[1] - zoom, p[1] + zoom)
    if ref is not None:
        subtitle = f"dmax: исходный {dmax:.4f} · Фурье {fft_dmax:.4f}; красный отрезок — максимальное отклонение"
        title = f"Сравнение контуров: α={np.degrees(angle):.2f}°"
    else:
        subtitle = f"эталон не найден; красный отрезок — максимальное изменение после Фурье ({dmax:.4f})"
        title = f"Сравнение контуров без эталона: α={np.degrees(angle):.2f}°"
    pieces = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" preserveAspectRatio="xMidYMid meet" style="display:block;width:100%;height:auto;max-width:100%">',
        '<defs>',
        f'<clipPath id="contour-main"><rect x="{box[0]}" y="{box[1]}" width="{box[2]}" height="{box[3]}"/></clipPath>',
        f'<clipPath id="contour-inset"><rect x="{inset_box[0]}" y="{inset_box[1]}" width="{inset_box[2]}" height="{inset_box[3]}"/></clipPath>',
        '</defs>',
        '<rect width="100%" height="100%" fill="var(--contour-bg, #ffffff)"/>',
        f'<text x="24" y="28" font-family="Arial, sans-serif" font-size="20" font-weight="700" fill="var(--contour-title, #111111)">{title}</text>',
        f'<text x="24" y="52" font-family="Arial, sans-serif" font-size="12" fill="var(--contour-sub, #555555)">{subtitle}</text>',
    ]
    legend_x = 25
    legend_raw = [
        f'<line x1="{legend_x}" y1="68" x2="{legend_x + 23}" y2="68" stroke="var(--contour-raw, #6A1B9A)" stroke-width="2.8" stroke-dasharray="6 4"/>',
        f'<text x="{legend_x + 29}" y="72" font-family="Arial, sans-serif" font-size="11" fill="var(--contour-text, #333333)">исходный шумный</text>',
    ]
    pieces.append(_layer("raw", legend_raw))
    legend_x += 143
    legend_fft = [
        f'<line x1="{legend_x}" y1="68" x2="{legend_x + 23}" y2="68" stroke="var(--contour-fft, #2E8B57)" stroke-width="2.2"/>',
        f'<text x="{legend_x + 29}" y="72" font-family="Arial, sans-serif" font-size="11" fill="var(--contour-text, #333333)">Фурье + МНК</text>',
    ]
    pieces.append(_layer("fft", legend_fft))
    legend_x += 124
    if ref is not None:
        legend_ref = [
            f'<line x1="{legend_x}" y1="68" x2="{legend_x + 23}" y2="68" stroke="var(--contour-ref, #C0504D)" stroke-width="2.2"/>',
            f'<text x="{legend_x + 29}" y="72" font-family="Arial, sans-serif" font-size="11" fill="var(--contour-text, #333333)">эталонный OBJ</text>',
        ]
        pieces.append(_layer("ref", legend_ref))
    pieces.extend([
        _svg_grid(box, bounds),
        '<text x="62" y="588" font-family="Arial, sans-serif" font-size="11" fill="var(--contour-text, #333333)">u = x sin α + y cos α</text>',
        '<text x="18" y="330" font-family="Arial, sans-serif" font-size="11" fill="var(--contour-text, #333333)" transform="rotate(-90 18 330)">z</text>',
    ])

    raw_main = [f'<path d="{_svg_path(q, box, bounds)}" fill="none" stroke="var(--contour-raw, #6A1B9A)" stroke-width="2.8" stroke-dasharray="6 4"/>']
    for idx in range(0, len(a), 20):
        x, y = _svg_map(a[idx], box, bounds)
        raw_main.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.1" fill="var(--contour-raw, #6A1B9A)"/>')
    main_shapes = [_layer("raw", raw_main)]
    main_shapes.append(_layer("fft", [f'<path d="{_svg_path(fft, box, bounds)}" fill="none" stroke="var(--contour-fft, #2E8B57)" stroke-width="2.2"/>']))
    if ref is not None:
        main_shapes.append(_layer("ref", [f'<path d="{_svg_path(ref, box, bounds)}" fill="none" stroke="var(--contour-ref, #C0504D)" stroke-width="2.2"/>']))
    main_shapes.append(_svg_line(p, qn, box, bounds, "var(--contour-diff, #D62728)", 3))
    pieces.append('<g clip-path="url(#contour-main)">' + "".join(main_shapes) + '</g>')

    pieces.append(_svg_grid(inset_box, inset_bounds))
    inset_shapes = [
        _layer("raw", [f'<path d="{_svg_path(q, inset_box, inset_bounds)}" fill="none" stroke="var(--contour-raw, #6A1B9A)" stroke-width="2.4" stroke-dasharray="5 4"/>']),
        _layer("fft", [f'<path d="{_svg_path(fft, inset_box, inset_bounds)}" fill="none" stroke="var(--contour-fft, #2E8B57)" stroke-width="2"/>']),
    ]
    if ref is not None:
        inset_shapes.append(_layer("ref", [f'<path d="{_svg_path(ref, inset_box, inset_bounds)}" fill="none" stroke="var(--contour-ref, #C0504D)" stroke-width="2"/>']))
    inset_shapes.append(_svg_line(p, qn, inset_box, inset_bounds, "var(--contour-diff, #D62728)", 3))
    pieces.append('<g clip-path="url(#contour-inset)">' + "".join(inset_shapes) + '</g>')
    pieces.append('<text x="725" y="108" font-family="Arial, sans-serif" font-size="13" fill="var(--contour-title, #111111)">увеличение в точке dmax</text>')
    pieces.append('</svg>')
    return "".join(pieces)



def contours_archive(source: dict) -> tuple[bytes, str]:
    """ZIP with raw contours, FFT-smoothed contours, metrics and an SVG.

    The reference OBJ is optional: without it the archive contains the raw and
    smoothed contours, their mutual deviation and no ``reference/`` folder.
    """
    path = Path(str(source.get("path") or ""))
    if not path.is_file():
        raise ValueError("файл контуров не найден")
    name = re.sub(r"[^\w.\-]+", "_", str(source.get("name") or path.stem), flags=re.UNICODE).strip("_") or "contours"
    contours = parse_contours(path)
    ref_path = source.get("ref")
    ref_v = None
    if ref_path and Path(str(ref_path)).is_file():
        ref_v = load_reference(str(ref_path))[0]
    report = contour_report(contours, ref_v, samples=360)

    raw = path.read_bytes()
    smoothed = []
    rows = []
    for angle, points in contours:
        q = contour_2d(points, float(angle))
        fft = smooth_contour(q, "fft", CONTOUR_HARMONICS, 5)
        xyz = to_3d(fft, float(angle))
        smoothed.append((float(angle), xyz))
        if ref_v is not None:
            ref = reference_silhouette(ref_v, float(angle))
            raw_m = contour_deviation(q, ref, 360)
            fft_m = contour_deviation(fft, ref, 360)
            rows.append([np.degrees(angle), len(points), raw_m["dmax"], fft_m["dmax"],
                         raw_m["mean"], fft_m["mean"], raw_m["rmse"], fft_m["rmse"]])
        else:
            m = contour_deviation(fft, q, 360)
            rows.append([np.degrees(angle), len(points), m["dmax"], m["mean"], m["rmse"]])

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    if ref_v is not None:
        writer.writerow(["angle_deg", "points", "raw_dmax", "fft_dmax",
                         "raw_mean", "fft_mean", "raw_rmse", "fft_rmse"])
    else:
        writer.writerow(["angle_deg", "points", "fft_dmax", "fft_mean", "fft_rmse"])
    writer.writerows(rows)

    fft_buf = io.StringIO()
    for i, (angle, xyz) in enumerate(smoothed):
        fft_buf.write(f"# shadow point cont 3D ind {i} size {len(xyz)}\n")
        fft_buf.write(f"# angle {angle:.12g}\n")
        for x, y, z in xyz:
            fft_buf.write(f"{x:.8g} {y:.8g} {z:.8g}\n")

    if ref_v is not None:
        readme = """Архив контуров Огранки

raw/AllMergedContours — исходный шумный контур.
smoothed/fft-AllMergedContours — тот же контур после Фурье + МНК (128 гармоник).
reference/reference.obj — эталонный OBJ, если он был найден рядом с папкой.
comparison.csv — dmax, mean и RMSE для каждого угла: шум и Фурье.
comparison.svg — наложение исходного, Фурье и эталонного контуров для худшего сечения.
worst.csv — краткая сводка по худшему сечению.
"""
    else:
        readme = """Архив контуров Огранки (без эталонного OBJ)

raw/AllMergedContours — исходный шумный контур.
smoothed/fft-AllMergedContours — тот же контур после Фурье + МНК (128 гармоник).
comparison.csv — отличие Фурье-контура от исходного для каждого угла.
comparison.svg — наложение исходного и Фурье-контуров для сечения с максимальным изменением.
worst.csv — краткая сводка по этому сечению.
"""
    worst = report["worst"]
    if ref_v is not None:
        worst_csv = (
            "angle_deg,points,raw_dmax,fft_dmax,raw_rmse,fft_rmse\n"
            f"{np.degrees(worst['angle']):.8g},{worst['points']},{worst['dmax']:.8g},"
            f"{report['fft']['dmax']:.8g},{worst['rmse']:.8g},{report['fft']['rmse']:.8g}\n"
        )
    else:
        worst_csv = (
            "angle_deg,points,fft_dmax,fft_rmse\n"
            f"{np.degrees(worst['angle']):.8g},{worst['points']},{worst['dmax']:.8g},{worst['rmse']:.8g}\n"
        )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"raw/{name}.txt", raw)
        zf.writestr(f"smoothed/{name}-fft.txt", fft_buf.getvalue())
        zf.writestr("comparison.csv", csv_buf.getvalue())
        zf.writestr("comparison.svg", contour_svg(contours, ref_v))
        zf.writestr("worst.csv", worst_csv)
        zf.writestr("README.txt", readme)
        if ref_path and Path(str(ref_path)).is_file():
            zf.writestr(f"reference/{name}.obj", Path(str(ref_path)).read_bytes())
    return out.getvalue(), f"{name}-contours.zip"



def load_reference(path: str | Path):
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    return parse_obj(text)


def _triangles(faces):
    out = []
    for face in faces:
        for i in range(1, len(face) - 1):
            out.append((face[0], face[i], face[i + 1]))
    return np.asarray(out, dtype=np.int64)


def _sample(verts, faces, count=12000, seed=0):
    tris = _triangles(faces)
    if not len(tris):
        return np.zeros((0, 3))
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    total = float(area.sum())
    if total <= 0:
        return verts[np.unique(tris)]
    rng = np.random.default_rng(seed)
    pick = rng.choice(len(tris), size=count, p=area / total)
    r1 = np.sqrt(rng.random(count))
    r2 = rng.random(count)
    return ((1 - r1)[:, None] * a[pick] + (r1 * (1 - r2))[:, None] * b[pick]
            + (r1 * r2)[:, None] * c[pick])


def _closest_on_triangle(points, a, b, c):
    """Distance from points to one triangle (vectorised Ericson test)."""
    ab = b - a
    ac = c - a
    ap = points - a
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    bp = points - b
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    cp = points - c
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)
    out = np.empty(len(points), dtype=float)
    done = np.zeros(len(points), dtype=bool)

    def put(mask, value):
        take = mask & ~done
        if np.isscalar(value):
            out[take] = value
        else:
            out[take] = value[take]
        done[take] = True

    # Vertex regions and edge regions, in the order of the standard test.
    put((d1 <= 0) & (d2 <= 0), np.linalg.norm(points - a, axis=1))
    put((d3 >= 0) & (d4 <= d3), np.linalg.norm(points - b, axis=1))
    vc = d1 * d4 - d3 * d2
    put((vc <= 0) & (d1 >= 0) & (d3 <= 0), np.linalg.norm(points - (a + (d1 / (d1 - d3))[:, None] * ab), axis=1))
    put((d6 >= 0) & (d5 <= d6), np.linalg.norm(points - c, axis=1))
    vb = d5 * d2 - d1 * d6
    put((vb <= 0) & (d2 >= 0) & (d6 <= 0), np.linalg.norm(points - (a + (d2 / (d2 - d6))[:, None] * ac), axis=1))
    va = d3 * d6 - d5 * d4
    put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0),
        np.linalg.norm(points - (b + ((d4 - d3) / ((d4 - d3) + (d5 - d6)))[:, None] * (c - b)), axis=1))
    denom = va + vb + vc
    safe = np.where(np.abs(denom) < 1e-30, 1.0, denom)
    v = vb / safe
    w = vc / safe
    closest = a + v[:, None] * ab + w[:, None] * ac
    put(np.ones(len(points), dtype=bool), np.linalg.norm(points - closest, axis=1))
    return out


class _TriangleBVH:
    """AABB tree for exact point-to-triangle queries."""

    def __init__(self, verts, faces):
        verts = np.asarray(verts, float)
        tris = _triangles(faces)
        if not len(tris):
            raise ValueError("пустая поверхность")
        self.verts = verts
        self.tris = tris
        self.a = verts[tris[:, 0]]
        self.b = verts[tris[:, 1]]
        self.c = verts[tris[:, 2]]
        self.centroids = (self.a + self.b + self.c) / 3.0
        self.order = np.arange(len(tris), dtype=np.int64)
        self.nodes: list[tuple] = []
        self._build(0, len(tris))

    def _build(self, start, end, depth=0):
        idx = self.order[start:end]
        lo = np.minimum(np.minimum(self.a[idx], self.b[idx]), self.c[idx]).min(axis=0)
        hi = np.maximum(np.maximum(self.a[idx], self.b[idx]), self.c[idx]).max(axis=0)
        node_index = len(self.nodes)
        self.nodes.append(None)
        count = end - start
        if count <= 8 or depth >= 32:
            self.nodes[node_index] = (lo, hi, -1, -1, start, end)
            return node_index
        extent = hi - lo
        axis = int(np.argmax(extent))
        mid = start + count // 2
        order = self.order[start:end].copy()
        part = np.argpartition(self.centroids[order, axis], mid - start)[: mid - start]
        rest = np.ones(count, dtype=bool)
        rest[part] = False
        self.order[start:mid] = order[part]
        self.order[mid:end] = order[rest]
        left = self._build(start, mid, depth + 1)
        right = self._build(mid, end, depth + 1)
        self.nodes[node_index] = (lo, hi, left, right, start, end)
        return node_index

    @staticmethod
    def _box_distance(point, lo, hi):
        d = np.maximum(np.maximum(lo - point, 0.0), np.maximum(point - hi, 0.0))
        return float(np.linalg.norm(d))

    def nearest(self, point):
        point = np.asarray(point, float)
        best = np.inf
        stack = [(0, self._box_distance(point, *self.nodes[0][:2]))]
        while stack:
            node_index, lower = stack.pop()
            if lower >= best:
                continue
            lo, hi, left, right, start, end = self.nodes[node_index]
            if left < 0:
                idx = self.order[start:end]
                p = np.repeat(point[None, :], len(idx), axis=0)
                d = _closest_on_triangle(p, self.a[idx], self.b[idx], self.c[idx])
                value = float(np.min(d))
                if value < best:
                    best = value
                continue
            children = []
            for child in (left, right):
                clo, chi = self.nodes[child][:2]
                children.append((child, self._box_distance(point, clo, chi)))
            children.sort(key=lambda item: item[1], reverse=True)
            stack.extend(children)
        return best

    def distances(self, points):
        return np.asarray([self.nearest(p) for p in np.asarray(points, float)], float)


def _distance_to_mesh(points, verts, faces):
    return _TriangleBVH(verts, faces).distances(points)


def surface_metrics(verts, faces, ref_verts, ref_faces, samples: int = 1200) -> dict:
    rec = _sample(np.asarray(verts, float), faces, samples, 1)
    ref = _sample(np.asarray(ref_verts, float), ref_faces, samples, 2)
    if not len(rec) or not len(ref):
        raise ValueError("пустая поверхность")
    d1 = _distance_to_mesh(rec, ref_verts, ref_faces)
    d2 = _distance_to_mesh(ref, verts, faces)
    distances = np.r_[d1, d2]
    mse = float(np.mean(distances ** 2))
    volume = float(ConvexHull(np.asarray(verts, float)).volume)
    volume_ref = float(ConvexHull(np.asarray(ref_verts, float)).volume)
    return {
        "mse": mse,
        "rmse": float(np.sqrt(mse)),
        "dmax": float(np.max(distances)),
        "mean": float(np.mean(distances)),
        "p95": float(np.quantile(distances, 0.95)),
        "volume": volume,
        "volume_ref": volume_ref,
        "volume_error": abs(volume - volume_ref) / volume_ref if volume_ref else None,
    }
