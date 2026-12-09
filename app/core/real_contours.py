"""Reconstruction from given shadow contours and comparison with a reference OBJ."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.optimize import linprog
from scipy.spatial import ConvexHull, HalfspaceIntersection

from .geometry import parse_obj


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


def _polygon(halfspaces: np.ndarray, hint: np.ndarray | None = None):
    if len(halfspaces) < 6:
        return None, hint
    point = hint
    if point is not None and np.all(halfspaces[:, :2] @ point + halfspaces[:, 2] < -1e-6):
        center = point
    else:
        design = np.column_stack([halfspaces[:, :2], np.ones(len(halfspaces))])
        res = linprog(
            [0.0, 0.0, -1.0], A_ub=design, b_ub=-halfspaces[:, 2],
            bounds=[(None, None), (None, None), (None, None)], method="highs",
        )
        if not res.success or res.x[2] <= 1e-7:
            return None, None
        center = res.x[:2]
    try:
        hull = HalfspaceIntersection(halfspaces, center)
    except Exception:
        return None, center
    return hull.intersections, center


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
    center = None
    used = 0
    for z, hs in zip(zs, strips):
        if len(hs) < 6:
            continue
        polygon, center = _polygon(np.asarray(hs, float), center)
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
    seg = closed[1:] - closed[:-1]
    den = np.einsum("ij,ij->i", seg, seg)
    out = np.empty(len(p))
    for i, point in enumerate(p):
        t = np.clip(np.einsum("ij,ij->i", seg, point - closed[:-1]) / np.maximum(den, 1e-15), 0.0, 1.0)
        closest = closed[:-1] + t[:, None] * seg
        out[i] = float(np.min(np.linalg.norm(closest - point, axis=1)))
    return out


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


def compare_contours(contours, ref_verts, samples: int = 720) -> dict:
    """Pair every input contour with the reference silhouette at its angle."""
    rows = []
    for angle, points in contours:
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
