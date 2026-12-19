"""Dark, large contour comparison panel for the presentation."""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from core.real_contours import (  # noqa: E402
    CONTOUR_BOTTOM_FRACTION,
    CONTOUR_HARMONICS,
    compare_contours,
    contour_2d,
    contour_deviation,
    load_reference,
    lower_contour_bottom,
    parse_contours,
    reference_silhouette,
    resample_contour,
    smooth_contour,
)

DATA = ROOT / "reconstruct3D" / "real_data"
OUT = ROOT / "img" / "deck_real_contours_overlay.png"
NAME = "Reflect_10001"
BG = "#101820"
FG = "#C8D6E5"
GRID = "#2B3A48"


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
    contours = parse_contours(DATA / NAME / "shadow" / "AllMergedContours")
    ref_v, _ = load_reference(DATA / f"{NAME}.obj")
    floor = float(ref_v[:, 2].min())
    worst = compare_contours(contours, ref_v)["worst"]
    angle, points = min(contours, key=lambda item: abs(item[0] - worst["angle"]))
    raw = contour_2d(points, angle)
    q = lower_contour_bottom(raw, floor, fraction=CONTOUR_BOTTOM_FRACTION)
    fft = smooth_contour(q, "fft", CONTOUR_HARMONICS, 5)
    ref = reference_silhouette(ref_v, angle)
    a = resample_contour(raw, 720)
    b = resample_contour(ref, 720)
    dist = []
    nearest = []
    for point in a:
        qn, d = nearest_on_polyline(point, b)
        dist.append(d)
        nearest.append(qn)
    i = int(np.argmax(dist))
    p, qn, dmax = a[i], nearest[i], float(dist[i])
    fft_dmax = float(contour_deviation(fft, ref)["dmax"])

    fig = plt.figure(figsize=(8.2, 6.0), facecolor=BG)
    ax = fig.add_axes([0.09, 0.11, 0.88, 0.79], facecolor=BG)
    ax.plot(closed(ref)[:, 0], closed(ref)[:, 1], color="#FF8A80", lw=1.7, zorder=3, label="эталонный OBJ")
    ax.plot(closed(fft)[:, 0], closed(fft)[:, 1], color="#4FE0A0", lw=1.8, zorder=4, label="мой контур (Фурье+МНК)")
    ax.plot(
        closed(raw)[:, 0], closed(raw)[:, 1], color="#FFD54F", lw=1.9,
        linestyle=(0, (2.0, 4.2)), marker="o", markersize=2.4, markevery=20,
        zorder=6, label="исходный шумный",
    )
    ax.plot([p[0], qn[0]], [p[1], qn[1]], color="#FF5252", lw=2.6, marker="o", ms=4, zorder=7, label="максимальное отклонение")
    ax.set_aspect("equal", adjustable="box")
    ax.grid(color=GRID, lw=0.6)
    ax.tick_params(colors=FG, labelsize=9)
    for spine in ax.spines.values():
        spine.set_color(FG)
    ax.set_xlabel(r"$u=x\sin\alpha+y\cos\alpha$", fontsize=10, color=FG)
    ax.set_ylabel(r"$z$", fontsize=10, color=FG)
    ax.set_title(
        f"α={np.degrees(angle):.2f}°, dmax: шум {dmax:.4f} / Фурье {fft_dmax:.4f}",
        fontsize=12, color=FG, loc="left", pad=10,
    )
    leg = ax.legend(loc="upper left", fontsize=8.5, frameon=False)
    for text in leg.get_texts():
        text.set_color(FG)

    inset = ax.inset_axes([0.62, 0.09, 0.36, 0.30])
    inset.set_facecolor(BG)
    inset.plot(closed(ref)[:, 0], closed(ref)[:, 1], color="#FF8A80", lw=1.5, zorder=3)
    inset.plot(closed(fft)[:, 0], closed(fft)[:, 1], color="#4FE0A0", lw=1.6, zorder=4)
    inset.plot(closed(raw)[:, 0], closed(raw)[:, 1], color="#FFD54F", lw=1.8,
               linestyle=(0, (2.0, 4.2)), marker="o", markersize=2.1, markevery=10, zorder=6)
    inset.plot([p[0], qn[0]], [p[1], qn[1]], color="#FF5252", lw=2.3, marker="o", ms=3, zorder=7)
    pad = max(0.10, 5.0 * dmax)
    inset.set_xlim(p[0] - pad, p[0] + pad)
    inset.set_ylim(p[1] - pad, p[1] + pad)
    inset.set_aspect("equal", adjustable="box")
    inset.grid(color=GRID, lw=0.5)
    inset.tick_params(colors=FG, labelsize=7)
    inset.set_title("увеличение", fontsize=9, color=FG, loc="left", pad=3)
    for spine in inset.spines.values():
        spine.set_color(FG)

    fig.savefig(OUT, dpi=210, facecolor=BG)
    plt.close(fig)
    im = Image.open(OUT).convert("RGB")
    bg = Image.new("RGB", im.size, (16, 24, 32))
    mask = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 3 else 0)
    box = mask.getbbox()
    if box:
        pad = 20
        im.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                 min(im.width, box[2] + pad), min(im.height, box[3] + pad))).save(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    main()
