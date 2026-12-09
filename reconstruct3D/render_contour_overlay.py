"""Overlay the worst input contour with the reference silhouette."""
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
    compare_contours,
    contour_2d,
    contour_deviation,
    load_reference,
    parse_contours,
    reference_silhouette,
    resample_contour,
    smooth_contour,
)

DATA = ROOT / "reconstruct3D" / "real_data"
OUT = ROOT / "Отчет"
MODELS = ["Reflect_00001", "Reflect_10001", "Reflect_20001"]


def nearest_on_polyline(point, polygon):
    poly = np.asarray(polygon, float)
    closed = np.vstack([poly, poly[0]])
    seg = closed[1:] - closed[:-1]
    den = np.einsum("ij,ij->i", seg, seg)
    t = np.clip(np.einsum("ij,ij->i", seg, point - closed[:-1]) / np.maximum(den, 1e-15), 0.0, 1.0)
    q = closed[:-1] + t[:, None] * seg
    d = np.linalg.norm(q - point, axis=1)
    i = int(np.argmin(d))
    return q[i], float(d[i])


def closed(poly):
    p = np.asarray(poly, float)
    return np.vstack([p, p[0]])


def main():
    fig, axes = plt.subplots(3, 2, figsize=(11.5, 9.4), facecolor="white")
    for row, name in enumerate(MODELS):
        contours = parse_contours(DATA / name / "shadow" / "AllMergedContours")
        ref_v, _ref_f = load_reference(DATA / f"{name}.obj")
        result = compare_contours(contours, ref_v)
        worst = result["worst"]
        angle, points = min(contours, key=lambda item: abs(item[0] - worst["angle"]))
        q = contour_2d(points, angle)
        fft = smooth_contour(q, "fft", 32, 5)
        ref = reference_silhouette(ref_v, angle)
        a = resample_contour(q, 720)
        b = resample_contour(ref, 720)
        # distance from input samples to the reference polyline
        dist = []
        nearest = []
        for p in a:
            qn, d = nearest_on_polyline(p, b)
            dist.append(d)
            nearest.append(qn)
        i = int(np.argmax(dist))
        p = a[i]
        qn = nearest[i]
        dmax = float(dist[i])
        fft_metrics = contour_deviation(fft, ref)
        fft_dmax = float(fft_metrics["dmax"])

        for col, ax in enumerate(axes[row]):
            ax.set_facecolor("white")
            ax.plot(closed(q)[:, 0], closed(q)[:, 1], color="#1F4E79", lw=1.35, label="исходный шумный")
            ax.plot(closed(fft)[:, 0], closed(fft)[:, 1], color="#2E8B57", lw=1.55, label="мой контур (Фурье)")
            ax.plot(closed(ref)[:, 0], closed(ref)[:, 1], color="#C0504D", lw=1.35, label="эталонный OBJ")
            ax.plot([p[0], qn[0]], [p[1], qn[1]], color="#D62728", lw=2.0, marker="o", ms=3.5, label="максимальное отклонение")
            ax.set_aspect("equal", adjustable="box")
            ax.grid(color="#DDDDDD", lw=0.55)
            if col == 0:
                ax.set_title(
                    f"Образец {row + 1}: α={np.degrees(angle):.2f}°, dmax: шум {dmax:.4f} / Фурье {fft_dmax:.4f}",
                    fontsize=10.5, loc="left",
                )
                ax.set_xlabel(r"$u=x\sin\alpha+y\cos\alpha$", fontsize=9)
                ax.set_ylabel(r"$z$", fontsize=9)
                ax.legend(loc="upper left", fontsize=7.6, frameon=False)
            else:
                pad = max(0.10, 5.0 * dmax)
                ax.set_xlim(p[0] - pad, p[0] + pad)
                ax.set_ylim(p[1] - pad, p[1] + pad)
                ax.set_title("увеличение в точке максимального отклонения", fontsize=10, loc="left")
                ax.tick_params(labelsize=8)
    fig.tight_layout(pad=0.55)
    path = OUT / "fig_real_contours_overlay.png"
    fig.savefig(path, dpi=190, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", path)


if __name__ == "__main__":
    main()
