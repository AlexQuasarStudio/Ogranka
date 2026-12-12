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


def detect_parts(verts, faces, bins: int = 80):
    """Return culet/girdle/table planes and crown/pavilion ranges."""
    prof = profile(verts, faces, bins)
    if prof is None:
        return None
    z = prof[:, 0]
    area = prof[:, 1]
    width = np.maximum(prof[:, 2], prof[:, 3])
    i = int(np.argmax(area))
    girdle = float(z[i])
    vv = np.asarray(verts, float)
    z0, z1 = float(vv[:, 2].min()), float(vv[:, 2].max())
    return {
        "culet": z0,
        "girdle": girdle,
        "table": z1,
        "height": z1 - z0,
        "girdle_width": float(width[i]),
        "girdle_area": float(area[i]),
        "pavilion_height": girdle - z0,
        "crown_height": z1 - girdle,
        "profile": prof,
    }


def classify_z(value, parts):
    if parts is None:
        return "body"
    z = float(value)
    span = max(parts["height"], 1e-12)
    near = span * 0.012
    if z <= parts["culet"] + near:
        return "culet"
    if z >= parts["table"] - near:
        return "table"
    if abs(z - parts["girdle"]) <= near:
        return "girdle"
    return "pavilion" if z < parts["girdle"] else "crown"


def label_faces(verts, faces, parts):
    """One anatomical label per face, by its centroid height."""
    v = np.asarray(verts, float)
    labels = []
    for face in faces:
        pts = v[list(face)]
        labels.append(classify_z(float(pts[:, 2].mean()), parts))
    return labels
