"""Минимальный многогранник и кэш упрощения."""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

import numpy as np

from .gemstone import detect_parts, label_faces
from .geometry import hull_compact, merge_coplanar, snap_to_planes
from .simplify import HAS_FAST, _fast_auto_pct, _fast_simplify

__all__ = ["minimal_polyhedron", "SIMPLIFY_LEVELS", "clear_cache"]

SIMPLIFY_LEVELS = [100, 70, 50, 35, 25, 15]
_CACHE_SIZE = 12
_CACHE: OrderedDict = OrderedDict()
_LOCK = threading.Lock()


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def _cache_key(points, loss_target, angle_tol_deg, pct, snap):
    digest = hashlib.blake2b(
        np.ascontiguousarray(points, dtype=np.float64).tobytes(), digest_size=16
    ).hexdigest()
    return (digest, round(float(loss_target), 6), round(float(angle_tol_deg), 3), pct, bool(snap))


def _feature_guard(hv, hf):
    """Return a predicate that keeps the girdle and culet of a simplified hull.

    Decimation is driven by surface area.  A narrow girdle band or a small
    culet contributes little area and can disappear entirely; the resulting
    "minimal" body looks smooth exactly where the original has sharp parts.
    The predicate accepts a candidate only if those features survive.
    """
    parts = detect_parts(hv, hf)
    if parts is None:
        return None
    labels = label_faces(hv, hf, parts)
    has_girdle = labels.count("girdle") > 0
    has_culet = labels.count("culet") > 0
    if not has_girdle and not has_culet:
        return None
    width = max(float(parts["girdle_width"]), 1e-12)
    area = max(float(parts["girdle_area"]), 1e-12)

    def accept(v, f):
        p = detect_parts(v, f)
        if p is None:
            return False
        if has_girdle:
            if float(p["girdle_width"]) < 0.95 * width:
                return False
            if float(p["girdle_area"]) < 0.95 * area:
                return False
            if label_faces(v, f, p).count("girdle") < 1:
                return False
        if has_culet and label_faces(v, f, p).count("culet") < 1:
            return False
        return True

    return accept


def _smallest_preserving_pct(hv, hf, low, accept):
    """Bisect the kept share in ``[low, 100]`` for the smallest accepted one."""
    best, lo, hi = 100.0, float(low), 100.0
    for _ in range(int(np.log2(max(4, len(hf)))) + 2):
        mid = 0.5 * (lo + hi)
        try:
            v, f = _fast_simplify(hv, hf, mid)
            v, f = hull_compact(v)
            if len(f) >= 4 and accept(v, f):
                best, hi = mid, mid
            else:
                lo = mid
        except Exception:
            lo = mid
    return best


def minimal_polyhedron(points, angle_tol_deg=1.0, loss_target=0.001, hull=None, pct=None, snap=True):
    """Simplified convex polyhedron of ``points`` with merged planar faces.

    ``pct`` fixes the share of kept hull triangles; otherwise it is chosen by
    bisection so that the hull loses at most ``loss_target`` of its area.
    With ``snap`` the vertices return onto nearby facet planes of the hull,
    which removes steps on flat faces.  Results are cached (LRU).
    """
    points = np.asarray(points, float)
    key = _cache_key(points, loss_target, angle_tol_deg, pct, snap)
    with _LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            _CACHE.move_to_end(key)
            return dict(cached)
    if not HAS_FAST:
        raise RuntimeError("fast_simplification не установлен")
    hv, hf = hull if hull is not None else hull_compact(points)
    auto = pct is None
    pct = float(pct) if pct is not None else _fast_auto_pct(hv, hf, loss_target)
    best_v, best_f = _fast_simplify(hv, hf, pct)
    best_v, best_f = hull_compact(best_v)
    if auto:
        guard = _feature_guard(hv, hf)
        if guard is not None and not guard(best_v, best_f):
            pct = _smallest_preserving_pct(hv, hf, pct, guard)
            best_v, best_f = _fast_simplify(hv, hf, pct)
            best_v, best_f = hull_compact(best_v)

    if snap:
        diag = float(np.linalg.norm(np.max(hv, axis=0) - np.min(hv, axis=0))) or 1.0
        try:
            snapped = snap_to_planes(best_v, hv, hf, 0.02 * diag)
            sv, sf = hull_compact(snapped)
            if len(sf) >= 4:
                best_v, best_f = sv, sf
        except Exception:
            pass

    polys = merge_coplanar(best_v, best_f, angle_tol_deg)
    res = {
        "vertices": int(len(best_v)),
        "faces": int(len(polys)),
        "triangles": int(len(best_f)),
        "polygons": polys,
        "points": best_v,
        "engine": "fast",
        "pct": float(pct),
        "hull_faces": int(len(hf)),
    }
    with _LOCK:
        _CACHE[key] = res
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return dict(res)
