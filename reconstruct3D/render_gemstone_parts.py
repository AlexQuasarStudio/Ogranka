"""Render reference gemstones coloured by anatomical part."""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from core.gemstone import cluster_facets, detect_parts, label_faces  # noqa: E402
from core.real_contours import load_reference  # noqa: E402

DATA = ROOT / "reconstruct3D" / "real_data"
OUT = ROOT / "Отчет"
IMG = ROOT / "img"
MODELS = ["Reflect_00001", "Reflect_10001", "Reflect_20001"]
COLORS = {
    "table": "#F2C94C",
    "crown": "#4F9BD9",
    "girdle": "#F2994A",
    "pavilion": "#5BA85A",
    "culet": "#E05A57",
    "body": "#9AA5B1",
}
LABELS = {
    "table": "площадка",
    "crown": "корона",
    "girdle": "рундист",
    "pavilion": "павильон",
    "culet": "коллет",
}


def draw(ax, verts, faces, parts, dark=False):
    labels = label_faces(verts, faces, parts)
    polys = [[verts[i] for i in face] for face in faces]
    colors = [COLORS.get(label, COLORS["body"]) for label in labels]
    ax.add_collection3d(Poly3DCollection(polys, facecolors=colors, edgecolors="none", alpha=0.98))
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    center = (lo + hi) / 2
    radius = float((hi - lo).max()) / 2 * 1.02
    ax.set_xlim(center[0] - radius, center[0] + radius)
    ax.set_ylim(center[1] - radius, center[1] + radius)
    ax.set_zlim(center[2] - radius, center[2] + radius)
    ax.set_box_aspect((1, 1, 1))
    ax.set_axis_on()
    ax.grid(True)
    ax.locator_params(nbins=3)
    fg = "#C8D6E5" if dark else "#333333"
    grid = "#3A4B5C" if dark else "#D0D0D0"
    ax.tick_params(colors=fg, labelsize=6, pad=0, length=2)
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis._axinfo["grid"].update({"color": grid, "linewidth": 0.35})
        axis.pane.set_facecolor((0.0, 0.0, 0.0, 0.0))
        axis.pane.set_edgecolor(grid)
    ax.set_xlabel("X", fontsize=7, color=fg, labelpad=-6)
    ax.set_ylabel("Y", fontsize=7, color=fg, labelpad=-6)
    ax.set_zlabel("Z", fontsize=7, color=fg, labelpad=-6)
    ax.view_init(elev=20, azim=35)


def figure(path, dark=False, size=(11.5, 4.0)):
    bg = "#101820" if dark else "white"
    fg = "#C8D6E5" if dark else "#111111"
    fig = plt.figure(figsize=size, facecolor=bg)
    for i, name in enumerate(MODELS, 1):
        verts, faces = load_reference(DATA / f"{name}.obj")
        parts = detect_parts(verts, faces)
        ax = fig.add_subplot(1, 3, i, projection="3d")
        ax.set_facecolor(bg)
        draw(ax, verts, faces, parts, dark)
        ax.set_title(f"Образец {i}", fontsize=10, color=fg, pad=0)
    handles = [Patch(facecolor=COLORS[k], label=LABELS[k])
               for k in ("culet", "pavilion", "girdle", "crown", "table")]
    leg = fig.legend(handles=handles, loc="lower center", ncol=5, frameon=False,
                     fontsize=9, bbox_to_anchor=(0.5, 0.01))
    for text in leg.get_texts():
        text.set_color(fg)
    fig.tight_layout(pad=0.3, rect=(0, 0.08, 1, 1))
    fig.savefig(path, facecolor=bg, bbox_inches="tight", pad_inches=0.04, dpi=190)
    plt.close(fig)
    print("saved", path)


def figure_facets(path, dark=False, angle_deg=12.0, size=(11.5, 4.0)):
    bg = "#101820" if dark else "white"
    fg = "#C8D6E5" if dark else "#111111"
    fig = plt.figure(figsize=size, facecolor=bg)
    cmap = plt.get_cmap("hsv")
    for i, name in enumerate(MODELS, 1):
        verts, faces = load_reference(DATA / f"{name}.obj")
        labels, count, boundaries = cluster_facets(verts, faces, angle_deg)
        polys = [[verts[j] for j in face] for face in faces]
        colors = [cmap((label % max(1, count)) / max(1, count)) if label >= 0 else (0.6, 0.6, 0.6, 1)
                  for label in labels]
        ax = fig.add_subplot(1, 3, i, projection="3d")
        ax.set_facecolor(bg)
        ax.add_collection3d(Poly3DCollection(polys, facecolors=colors, edgecolors="none", alpha=0.98))
        lo, hi = verts.min(axis=0), verts.max(axis=0)
        center = (lo + hi) / 2
        radius = float((hi - lo).max()) / 2 * 1.02
        ax.set_xlim(center[0] - radius, center[0] + radius)
        ax.set_ylim(center[1] - radius, center[1] + radius)
        ax.set_zlim(center[2] - radius, center[2] + radius)
        ax.set_box_aspect((1, 1, 1))
        ax.set_axis_on()
        ax.grid(True)
        ax.locator_params(nbins=3)
        ax.tick_params(colors=fg, labelsize=6, pad=0, length=2)
        grid = "#3A4B5C" if dark else "#D0D0D0"
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis._axinfo["grid"].update({"color": grid, "linewidth": 0.35})
            axis.pane.set_facecolor((0.0, 0.0, 0.0, 0.0))
            axis.pane.set_edgecolor(grid)
        ax.set_xlabel("X", fontsize=7, color=fg, labelpad=-6)
        ax.set_ylabel("Y", fontsize=7, color=fg, labelpad=-6)
        ax.set_zlabel("Z", fontsize=7, color=fg, labelpad=-6)
        ax.view_init(elev=20, azim=35)
        ax.set_title(f"Образец {i}: {count} граней", fontsize=10, color=fg, pad=0)
    fig.tight_layout(pad=0.3)
    fig.savefig(path, facecolor=bg, bbox_inches="tight", pad_inches=0.04, dpi=190)
    plt.close(fig)
    print("saved", path)


if __name__ == "__main__":
    figure(OUT / "fig_parts.png")
    figure(IMG / "deck_parts.png", dark=True)
    figure_facets(OUT / "fig_facets.png")
    figure_facets(IMG / "deck_facets.png", dark=True)
