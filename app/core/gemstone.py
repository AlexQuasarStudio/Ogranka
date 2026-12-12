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
        for face, label in zip(faces, labels):
            if label < 0:
                continue
            zone = classify_z(float(np.asarray(verts, float)[list(face)][:, 2].mean()), parts)
            zones[zone] = zones.get(zone, 0) + 1
    return {
        "facets": int(count),
        "boundaries": int(boundaries),
        "zones": zones,
        "labels": labels,
    }
