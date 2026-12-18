"""Gemstone anatomy from a convex body: culet, pavilion, girdle, crown, table."""
from __future__ import annotations

import numpy as np
from qhull_compat import ConvexHull


def _slice(verts, faces, z):
    """Intersections of mesh edges with the horizontal plane ``z``."""
    out = []
    v = np.asarray(verts, float)
    for face in faces:
        face = list(face)
        for i, j in zip(face, face[1:] + face[:1]):
            a, b = v[i], v[j]
            if a[2] == b[2]:
                continue
            if (a[2] - z) * (b[2] - z) > 0:
                continue
            t = (z - a[2]) / (b[2] - a[2])
            out.append(a[:2] + t * (b[:2] - a[:2]))
    if len(out) < 3:
        return np.empty((0, 2))
    return np.asarray(out, float)


def profile(verts, faces, bins: int = 80):
    """Cross-section area and width as functions of height."""
    v = np.asarray(verts, float)
    if len(v) < 3:
        return None
    z0, z1 = float(v[:, 2].min()), float(v[:, 2].max())
    if z1 <= z0:
        return None
    rows = []
    for z in np.linspace(z0, z1, max(8, int(bins))):
        p = _slice(v, faces, z)
        if len(p) < 3:
            continue
        try:
            hull = ConvexHull(p)
            area = float(hull.volume)
        except Exception:
            continue
        if area <= 1e-12:
            continue
        rows.append((float(z), area, float(np.ptp(p[:, 0])), float(np.ptp(p[:, 1]))))
    if not rows:
        return None
    return np.asarray(rows, float)


def detect_parts(verts, faces, bins: int = 160):
    """Return culet/girdle/table planes and crown/pavilion ranges."""
    prof = profile(verts, faces, bins)
    if prof is None:
        return None
    z = prof[:, 0]
    area = prof[:, 1]
    width = np.maximum(prof[:, 2], prof[:, 3])
    i = int(np.argmax(area))
    # The girdle is a band, not one sample: take the whole plateau of the
    # maximal cross-section and use its centre.  This keeps the plane stable
    # when the height grid or the mesh triangulation changes.
    threshold = float(area[i]) * 0.99
    lo = hi = i
    while lo > 0 and area[lo - 1] >= threshold:
        lo -= 1
    while hi + 1 < len(area) and area[hi + 1] >= threshold:
        hi += 1
    girdle = float((z[lo] + z[hi]) * 0.5)
    vv = np.asarray(verts, float)
    z0, z1 = float(vv[:, 2].min()), float(vv[:, 2].max())
    slab = max(1e-9, (z1 - z0) * 0.05)
    centre = vv[:, :2].mean(axis=0)
    def mean_radius(points):
        if not len(points):
            return 0.0
        return float(np.linalg.norm(points[:, :2] - centre, axis=1).mean())
    r_low = mean_radius(vv[vv[:, 2] <= z0 + slab])
    r_high = mean_radius(vv[vv[:, 2] >= z1 - slab])
    flipped = r_high < r_low * 0.5
    culet, table = (z1, z0) if flipped else (z0, z1)
    return {
        "culet": culet,
        "girdle": girdle,
        "girdle_low": float(z[lo]),
        "girdle_high": float(z[hi]),
        "table": table,
        "height": z1 - z0,
        "girdle_width": float(width[i]),
        "girdle_area": float(area[i]),
        "pavilion_height": abs(girdle - culet),
        "crown_height": abs(table - girdle),
        "flipped": bool(flipped),
        "profile": prof,
    }


def classify_face(zmin, zmax, parts):
    """Label a face from its full height interval.

    Using the interval instead of the centroid makes the result independent of
    how a polygon was split into triangles: every triangle of a girdle band
    has the same interval and is labelled ``girdle``.
    """
    if parts is None:
        return "body"
    lo_z, hi_z = sorted((float(zmin), float(zmax)))
    span = max(parts["height"], 1e-12)
    near = span * 0.012
    culet = float(parts["culet"])
    table = float(parts["table"])
    flipped = culet > table
    if flipped:
        if lo_z >= culet - near:
            return "culet"
        if hi_z <= table + near:
            return "table"
    else:
        if hi_z <= culet + near:
            return "culet"
        if lo_z >= table - near:
            return "table"
    g_lo = float(parts.get("girdle_low", parts["girdle"]))
    g_hi = float(parts.get("girdle_high", parts["girdle"]))
    pad = max(near * 0.25, span * 0.002)
    if lo_z >= g_lo - pad and hi_z <= g_hi + pad:
        return "girdle"
    mid = (lo_z + hi_z) * 0.5
    if g_lo - pad <= mid <= g_hi + pad:
        return "girdle"
    if flipped:
        return "pavilion" if mid > parts["girdle"] else "crown"
    return "pavilion" if mid < parts["girdle"] else "crown"


def classify_z(value, parts):
    return classify_face(value, value, parts)


def label_faces(verts, faces, parts):
    """One anatomical label per face, from the face's height interval."""
    v = np.asarray(verts, float)
    labels = []
    for face in faces:
        pts = v[list(face)]
        z = pts[:, 2]
        labels.append(classify_face(float(z.min()), float(z.max()), parts))
    return labels


def face_normals(verts, faces):
    v = np.asarray(verts, float)
    out = []
    for face in faces:
        pts = v[list(face)]
        if len(pts) < 3:
            out.append(None)
            continue
        n = np.cross(pts[1] - pts[0], pts[2] - pts[0])
        length = float(np.linalg.norm(n))
        out.append(n / length if length > 1e-12 else None)
    return out


def cluster_facets(verts, faces, angle_deg: float = 12.0):
    """Greedy normal clustering; returns per-face facet ids and edge count."""
    normals = face_normals(verts, faces)
    limit = np.cos(np.radians(float(angle_deg)))
    reps = []
    labels = []
    for normal in normals:
        if normal is None:
            labels.append(-1)
            continue
        best, score = -1, -2.0
        for i, rep in enumerate(reps):
            dot = float(np.dot(normal, rep))
            if dot > score:
                best, score = i, dot
        if best >= 0 and score >= limit:
            labels.append(best)
        else:
            reps.append(normal)
            labels.append(len(reps) - 1)
    edges = set()
    for face, label in zip(faces, labels):
        for i, j in zip(face, list(face)[1:] + list(face)[:1]):
            a, b = (i, j) if i < j else (j, i)
            edges.add((a, b, label))
    boundaries = set()
    by_edge = {}
    for i, j, label in edges:
        by_edge.setdefault((i, j), []).append(label)
    for pair, owners in by_edge.items():
        if len(set(owners)) > 1:
            boundaries.add(pair)
    return labels, len(reps), len(boundaries)


def facet_summary(verts, faces, parts=None, angle_deg: float = 12.0):
    labels, count, boundaries = cluster_facets(verts, faces, angle_deg)
    zones = {}
    if parts is not None:
        v = np.asarray(verts, float)
        for face, label in zip(faces, labels):
            if label < 0:
                continue
            z = v[list(face)][:, 2]
            zone = classify_face(float(z.min()), float(z.max()), parts)
            zones[zone] = zones.get(zone, 0) + 1
    return {
        "facets": int(count),
        "boundaries": int(boundaries),
        "zones": zones,
        "labels": labels,
    }
