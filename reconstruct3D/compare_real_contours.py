"""Compare every input contour with the reference silhouette at the same angle."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from core.real_contours import compare_contours, contour_2d, contour_deviation, load_reference, lower_contour_bottom, parse_contours, reference_silhouette, smooth_contour  # noqa: E402

DATA = ROOT / "reconstruct3D" / "real_data"
OUT = ROOT / "Отчет"
DOCS = ROOT / "docs"
MODELS = ["Reflect_00001", "Reflect_10001", "Reflect_20001"]


def model_folder(name):
    direct = DATA / name
    if direct.is_dir():
        return direct
    matches = sorted(DATA.glob(f"{name} (*)"))
    return matches[0] if matches else direct


def main():
    rows = []
    for i, name in enumerate(MODELS, 1):
        contours = parse_contours(model_folder(name) / "shadow" / "AllMergedContours")
        ref_v, _ref_f = load_reference(DATA / f"{name}.obj")
        floor = float(ref_v[:, 2].min())
        result = compare_contours(contours, ref_v)
        worst = result["worst"]
        angle, points = min(contours, key=lambda item: abs(item[0] - worst["angle"]))
        q = lower_contour_bottom(contour_2d(points, angle), floor)
        ref = reference_silhouette(ref_v, angle)
        fft_metrics = contour_deviation(smooth_contour(q, "fft", 32, 5), ref)
        corner_metrics = contour_deviation(smooth_contour(q, "corner", 32, 5), ref)

        means = {"fft": [], "corner": []}
        for a, pts in contours:
            model = lower_contour_bottom(contour_2d(pts, a), floor)
            ref_a = reference_silhouette(ref_v, a)
            for method in means:
                means[method].append(
                    contour_deviation(smooth_contour(model, method, 32, 5), ref_a)["dmax"]
                )
        mean_fft = float(np.mean(means["fft"]))
        mean_corner = float(np.mean(means["corner"]))
        rows.append([
            i, round(worst["angle_deg"], 3), worst["points"],
            round(worst["dmax"], 6), round(fft_metrics["dmax"], 6), round(corner_metrics["dmax"], 6),
            round(worst["mean"], 6), round(fft_metrics["mean"], 6), round(corner_metrics["mean"], 6),
            round(worst["rmse"], 6), round(fft_metrics["rmse"], 6), round(corner_metrics["rmse"], 6),
            round(result["mean_dmax"], 6), round(mean_fft, 6), round(mean_corner, 6),
        ])
        print(
            f"{name}: {worst['angle_deg']:.2f} deg, dmax шум={worst['dmax']:.4f}, "
            f"Фурье={fft_metrics['dmax']:.4f}, изломы={corner_metrics['dmax']:.4f}; "
            f"средний dmax шум/Фурье/изломы={result['mean_dmax']:.4f}/"
            f"{mean_fft:.4f}/{mean_corner:.4f}"
        )

    OUT.mkdir(exist_ok=True)
    DOCS.mkdir(exist_ok=True)
    header = [
        "образец", "угол, °", "точек",
        "dmax шум", "dmax Фурье", "dmax изломы",
        "mean шум", "mean Фурье", "mean изломы",
        "RMSE шум", "RMSE Фурье", "RMSE изломы",
        "средний dmax шум", "средний dmax Фурье", "средний dmax изломы",
    ]
    with open(OUT / "contour-deviations.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)

    lines = [
        "# Отклонение контуров от эталонных силуэтов",
        "",
        "Для каждого угла входной контур сравнивается с силуэтом эталонного OBJ;",
        "низ контура Фурье опущен до `z_min` эталона, исходный контур не меняется.",
        "В таблице — контур с максимальным `dmax` исходного шума и средний `dmax` по всем углам.",
        "",
        "| " + " | ".join(header) + " |",
        "|" + "|".join(["---"] * 5 + ["---:"] * (len(header) - 5)) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(
            [str(row[0]), f"{row[1]:.2f}", str(row[2])] + [f"{x:.4f}" for x in row[3:]]
        ) + " |")
    (DOCS / "contour-deviations.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("saved", OUT / "contour-deviations.csv", DOCS / "contour-deviations.md")


if __name__ == "__main__":
    main()
