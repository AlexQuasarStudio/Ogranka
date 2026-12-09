"""Draw the strip-intersection idea on one real contour."""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from core.real_contours import (  # noqa: E402
    _polygon,
    _strips_at,
    contour_2d,
    parse_contours,
)

DATA = ROOT / "reconstruct3D" / "real_data" / "Reflect_00001" / "shadow" / "AllMergedContours"
OUT = ROOT / "Отчет"
Z0 = -3.0


def lines_for(angle, lo, hi):
    e = np.array([np.sin(angle), np.cos(angle)])
    d = np.array([np.cos(angle), -np.sin(angle)])
    s = np.linspace(-4.5, 4.5, 2)
    return (lo * e + s[:, None] * d, hi * e + s[:, None] * d)


def main():
    contours = parse_contours(DATA)
    angle0, points0 = contours[0]
    q0 = contour_2d(points0, angle0)
    bounds = _strips_at(q0, Z0)
    if bounds is None:
        raise SystemExit("нет сечения")
    lo, hi = bounds

    chosen = [contours[i] for i in range(0, len(contours), max(1, len(contours) // 8))]
    halfspaces = []
    for angle, points in chosen:
        b = _strips_at(contour_2d(points, angle), Z0)
        if b is None:
            continue
        lo_i, hi_i = b
        e = np.array([np.sin(angle), np.cos(angle)])
        halfspaces.append(np.r_[e, -hi_i])
        halfspaces.append(np.r_[-e, lo_i])
    polygon, _ = _polygon(np.asarray(halfspaces, float))
    if polygon is None:
        raise SystemExit("пересечение не построено")
    order = np.argsort(np.arctan2(polygon[:, 1], polygon[:, 0]))
    polygon = polygon[order]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 3.8), facecolor="white")
    ax1.plot(q0[:, 0], q0[:, 1], color="#1F4E79", lw=1.2)
    ax1.plot([q0[-1, 0], q0[0, 0]], [q0[-1, 1], q0[0, 1]], color="#1F4E79", lw=1.2)
    ax1.axhline(Z0, color="#C0504D", lw=1.0, ls="--")
    ax1.plot([lo, lo], [Z0 - 0.35, Z0 + 0.35], color="#C0504D", lw=2)
    ax1.plot([hi, hi], [Z0 - 0.35, Z0 + 0.35], color="#C0504D", lw=2)
    ax1.annotate(r"$u^-$", (lo, Z0), xytext=(-18, 8), textcoords="offset points", color="#C0504D")
    ax1.annotate(r"$u^+$", (hi, Z0), xytext=(8, 8), textcoords="offset points", color="#C0504D")
    ax1.set_xlabel(r"$u=x\sin\alpha+y\cos\alpha$")
    ax1.set_ylabel(r"$z$")
    ax1.set_title(r"а) контур $\alpha=0$ и сечение $z=-3$", fontsize=11)
    ax1.grid(color="#DDDDDD", lw=0.6)
    ax1.set_aspect("equal", adjustable="box")

    for angle, points in chosen:
        b = _strips_at(contour_2d(points, angle), Z0)
        if b is None:
            continue
        lo_i, hi_i = b
        for line in lines_for(angle, lo_i, hi_i):
            ax2.plot(line[:, 0], line[:, 1], color="#7F7F7F", lw=0.7, alpha=0.7)
    ax2.fill(polygon[:, 0], polygon[:, 1], color="#D9E2F3", edgecolor="#1F4E79", lw=1.4)
    ax2.plot(polygon[:, 0], polygon[:, 1], color="#1F4E79", lw=1.4)
    ax2.set_xlim(-4.0, 4.0)
    ax2.set_ylim(-4.0, 4.0)
    ax2.set_aspect("equal", adjustable="box")
    ax2.set_xlabel(r"$x$")
    ax2.set_ylabel(r"$y$")
    ax2.set_title("б) пересечение полос в слое", fontsize=11)
    ax2.grid(color="#EEEEEE", lw=0.6)

    fig.tight_layout(pad=0.6)
    path = OUT / "fig_real_scheme.png"
    fig.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", path)


if __name__ == "__main__":
    main()
