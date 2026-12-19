"""Overlay the worst input contour with the reference silhouette."""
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
    parse_contours,
    reference_silhouette,
    resample_contour,
    lower_contour_bottom,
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
    deck = "--deck" in sys.argv
    bg = "#101820" if deck else "white"
    fg = "#C8D6E5" if deck else "#111111"
    grid = "#2B3A48" if deck else "#DDDDDD"
    raw_color = "#FFD54F" if deck else "#6A1B9A"
    fft_color = "#4FE0A0" if deck else "#2E8B57"
    ref_color = "#FF8A80" if deck else "#C0504D"
    diff_color = "#FF5252"
    fig, axes = plt.subplots(3, 2, figsize=(11.5, 10.4), facecolor=bg)
    for row, name in enumerate(MODELS):
        contours = parse_contours(DATA / name / "shadow" / "AllMergedContours")
        ref_v, _ref_f = load_reference(DATA / f"{name}.obj")
        floor = float(ref_v[:, 2].min())
        result = compare_contours(contours, ref_v)
        worst = result["worst"]
        angle, points = min(contours, key=lambda item: abs(item[0] - worst["angle"]))
        raw = contour_2d(points, angle)
        model = lower_contour_bottom(raw, floor, fraction=CONTOUR_BOTTOM_FRACTION)
        fft = smooth_contour(model, "fft", CONTOUR_HARMONICS, 5)
        ref = reference_silhouette(ref_v, angle)
        a = resample_contour(raw, 720)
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
            ax.set_facecolor(bg)
            h_ref, = ax.plot(closed(ref)[:, 0], closed(ref)[:, 1], color=ref_color, lw=1.4, zorder=3, label="эталонный OBJ")
            h_fft, = ax.plot(closed(fft)[:, 0], closed(fft)[:, 1], color=fft_color, lw=1.7, zorder=4, label="мой контур (Фурье+МНК)")
            h_raw, = ax.plot(
                closed(raw)[:, 0], closed(raw)[:, 1], color=raw_color, lw=1.8,
                linestyle=(0, (2.0, 4.2)), marker="o", markersize=2.2,
                markevery=20, alpha=0.9, zorder=6, label="исходный шумный",
            )
            h_diff, = ax.plot([p[0], qn[0]], [p[1], qn[1]], color=diff_color, lw=2.2, marker="o", ms=3.5, zorder=7, label="максимальное отклонение")
            ax.set_aspect("equal", adjustable="box")
            ax.grid(color=grid, lw=0.55)
            ax.tick_params(colors=fg, labelsize=8)
            for spine in ax.spines.values():
                spine.set_color(fg)
            if col == 0:
                ax.set_title(
                    f"Образец {row + 1}: α={np.degrees(angle):.2f}°, dmax: шум {dmax:.4f} / Фурье {fft_dmax:.4f}",
                    fontsize=10.5, loc="left",
                )
                ax.set_xlabel(r"$u=x\sin\alpha+y\cos\alpha$", fontsize=9, color=fg)
                ax.set_ylabel(r"$z$", fontsize=9, color=fg)
                leg = ax.legend(handles=[h_raw, h_fft, h_ref, h_diff], loc="upper left", fontsize=7.6, frameon=False)
                for text in leg.get_texts():
                    text.set_color(fg)
            else:
                pad = max(0.10, 5.0 * dmax)
                ax.set_xlim(p[0] - pad, p[0] + pad)
                ax.set_ylim(p[1] - pad, p[1] + pad)
                ax.set_title("увеличение в точке максимального отклонения", fontsize=10, loc="left", color=fg)
    fig.tight_layout(pad=0.55, rect=(0, 0, 1, 0.92), h_pad=1.6)
    path = ROOT / "img" / "deck_real_contours_overlay.png" if deck else OUT / "fig_real_contours_overlay.png"
    fig.savefig(path, dpi=190, facecolor=bg)
    plt.close(fig)
    im = Image.open(path).convert("RGB")
    bg_rgb = tuple(int(bg[i:i + 2], 16) for i in (1, 3, 5)) if bg.startswith("#") else (255, 255, 255)
    bg_img = Image.new("RGB", im.size, bg_rgb)
    mask = ImageChops.difference(im, bg_img).convert("L").point(lambda v: 255 if v > 3 else 0)
    box = mask.getbbox()
    if box:
        pad = 18
        im.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                 min(im.width, box[2] + pad), min(im.height, box[3] + pad))).save(path)
    print("saved", path)


if __name__ == "__main__":
    main()
