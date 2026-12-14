"""Render reconstructions from the supplied shadow contours."""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import numpy as np
from PIL import Image, ImageChops
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from core import pipeline  # noqa: E402
from core.real_contours import bottom_cap, load_reference, parse_contours, support_hull, visual_hull  # noqa: E402

DATA = ROOT / "reconstruct3D" / "real_data"
OUT = ROOT / "Отчет"
IMG = ROOT / "img"
MODELS = [
    ("Reflect_00001", "Reflect_00001", "Образец 1"),
    ("Reflect_10001", "Reflect_10001", "Образец 2"),
    ("Reflect_20001", "Reflect_20001", "Образец 3"),
]


def model_folder(name):
    """Find a model folder by its base name."""
    direct = DATA / name
    if direct.is_dir():
        return direct
    matches = sorted(DATA.glob(f"{name} (*)"))
    if matches:
        return matches[0]
    return direct
METHODS = [("none", "без сглаживания"), ("support", "опорная функция")]

STYLES = {
    "report": dict(bg="white", face="#D9D9D9", edge="#111111", lw=0.30, feature="#333333", feature_lw=0.0, feature_angle=6.0, label="#111111"),
    "report_edges": dict(bg="white", face="#D9D9D9", edge="#111111", lw=0.32, feature="#333333", feature_lw=0.0, feature_angle=6.0, label="#111111"),
    "deck": dict(bg="#101820", face="#2E5B7D", edge="none", lw=0.0, feature="#07121A", feature_lw=0.0, feature_angle=6.0, label="#C8D6E5"),
    "deck_edges": dict(bg="#101820", face="#2E5B7D", edge="none", lw=0.0, feature="#07121A", feature_lw=0.5, feature_angle=6.0, label="#C8D6E5"),
    "deck_grid_edges": dict(bg="#101820", face="#2E5B7D", edge="none", lw=0.0, feature="#07121A", feature_lw=0.5, feature_angle=6.0, label="#C8D6E5", zoom=0.9),
    "deck_axes": dict(bg="#101820", face="#1E3347", edge="#4FC3F7", lw=0.45, feature="#4FC3F7", feature_lw=0.0, feature_angle=6.0, label="#9AA5B1", grid="#2E3A48", zoom=0.95),
}



def _feature_segments(verts, faces, angle_deg=6.0):
    """Edges between triangles with a visible dihedral angle."""
    normals = []
    for face in faces:
        if len(face) < 3:
            normals.append(np.zeros(3))
            continue
        a, b, c = verts[face[0]], verts[face[1]], verts[face[2]]
        n = np.cross(b - a, c - a)
        length = np.linalg.norm(n)
        normals.append(n / length if length > 1e-12 else np.zeros(3))
    shared: dict[tuple[int, int], list[int]] = {}
    for fi, face in enumerate(faces):
        for k in range(len(face)):
            i, j = int(face[k]), int(face[(k + 1) % len(face)])
            key = (i, j) if i < j else (j, i)
            shared.setdefault(key, []).append(fi)
    limit = np.cos(np.radians(angle_deg))
    segments = []
    verts = np.asarray(verts, float)
    for (i, j), owners in shared.items():
        if len(owners) == 1:
            segments.append([verts[i], verts[j]])
        elif len(owners) >= 2:
            n1, n2 = normals[owners[0]], normals[owners[1]]
            if float(np.dot(n1, n2)) < limit:
                segments.append([verts[i], verts[j]])
    return segments


def render(ax, verts, faces, style):
    st = STYLES[style]
    polys = [[verts[i] for i in face] for face in faces]
    base = np.asarray(mcolors.to_rgb(st["face"]))
    facecolors = None
    if len(polys) and all(len(face) == 3 for face in polys):
        tri = np.asarray(polys, float)
        normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        lengths = np.linalg.norm(normals, axis=1)
        light = np.array([0.35, 0.45, 0.82])
        light = light / np.linalg.norm(light)
        shade = 0.62 + 0.38 * np.abs(normals @ light) / np.maximum(lengths, 1e-15)
        facecolors = np.clip(base[None, :] * shade[:, None], 0.0, 1.0)
    coll = Poly3DCollection(polys, facecolors=facecolors, facecolor=st["face"],
                            edgecolor=st["edge"], linewidths=st["lw"], alpha=1.0)
    ax.add_collection3d(coll)
    if st.get("feature_lw", 0.0) > 0:
        segments = _feature_segments(verts, faces, st.get("feature_angle", 6.0))
        if segments:
            ax.add_collection3d(Line3DCollection(
                segments, colors=st["feature"], linewidths=st["feature_lw"], alpha=0.95,
            ))
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    center = (lo + hi) / 2
    radius = float((hi - lo).max()) / 2 * float(st.get("zoom", 1.08))
    ax.set_xlim(center[0] - radius, center[0] + radius)
    ax.set_ylim(center[1] - radius, center[1] + radius)
    ax.set_zlim(center[2] - radius, center[2] + radius)
    ax.set_box_aspect((1, 1, 1))
    ax.set_facecolor(st["bg"])
    if str(style).startswith("report"):
        ax.set_axis_on()
        ax.grid(True, color="#D0D0D0", linewidth=0.45)
        ax.tick_params(labelsize=6, pad=-2, length=2)
        ax.set_xlabel("X", fontsize=7, labelpad=-8)
        ax.set_ylabel("Y", fontsize=7, labelpad=-8)
        ax.set_zlabel("Z", fontsize=7, labelpad=-8)
    elif str(style).startswith("deck_axes"):
        ax.set_axis_on()
        ax.grid(True)
        ax.locator_params(nbins=4)
        ax.tick_params(colors=st["label"], labelsize=6, pad=0, length=2)
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis._axinfo["grid"].update({"color": st["grid"], "linewidth": 0.4})
            axis.pane.set_facecolor((0.0, 0.0, 0.0, 0.0))
            axis.pane.set_edgecolor(st["grid"])
        ax.set_xlabel("X", fontsize=7, color=st["label"], labelpad=-6)
        ax.set_ylabel("Y", fontsize=7, color=st["label"], labelpad=-6)
        ax.set_zlabel("Z", fontsize=7, color=st["label"], labelpad=-6)
    elif str(style).startswith("deck_grid"):
        ax.set_axis_on()
        ax.grid(True)
        ax.locator_params(nbins=3)
        ax.tick_params(colors=st["label"], labelsize=6, pad=0, length=2)
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis._axinfo["grid"].update({"color": "#5C7488", "linewidth": 0.4})
            axis.pane.set_facecolor((0.0, 0.0, 0.0, 0.0))
            axis.pane.set_edgecolor("#2B3A48")
        ax.set_xlabel("X", fontsize=7, color=st["label"], labelpad=-6)
        ax.set_ylabel("Y", fontsize=7, color=st["label"], labelpad=-6)
        ax.set_zlabel("Z", fontsize=7, color=st["label"], labelpad=-6)
    else:
        ax.set_axis_off()
    ax.view_init(elev=20, azim=35)



def render_single(verts, faces, path, style="deck"):
    """Render one body and crop the empty background around it."""
    st = STYLES[style]
    fig = plt.figure(figsize=(2.8, 2.8), facecolor=st["bg"])
    ax = fig.add_axes([0.02, 0.02, 0.96, 0.96], projection="3d")
    render(ax, verts, faces, style)
    fig.savefig(path, facecolor=st["bg"], bbox_inches="tight", pad_inches=0.02, dpi=220)
    plt.close(fig)
    im = Image.open(path).convert("RGB")
    bg = Image.new("RGB", im.size, tuple(int(st["bg"][i:i + 2], 16) for i in (1, 3, 5)))
    mask = ImageChops.difference(im, bg).convert("L").point(lambda p: 255 if p > 4 else 0)
    box = mask.getbbox()
    if box:
        pad = 24
        im.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                 min(im.width, box[2] + pad), min(im.height, box[3] + pad))).save(path)
    print("saved", path)


def figure(items, path, style="report", cols=3, size=(10.5, 8.2), titles=None):
    st = STYLES[style]
    rows = int(np.ceil(len(items) / cols))
    fig = plt.figure(figsize=size, facecolor=st["bg"])
    for i, (v, f) in enumerate(items):
        ax = fig.add_subplot(rows, cols, i + 1, projection="3d")
        render(ax, v, f, style)
        if titles and i < len(titles) and titles[i]:
            ax.set_title(titles[i], fontsize=10, color=st["label"], pad=0)
    fig.tight_layout(pad=0.25)
    fig.savefig(path, facecolor=st["bg"], bbox_inches="tight", pad_inches=0.04, dpi=170)
    plt.close(fig)
    print("saved", path)


def main():
    refs = []
    recon = {m: [] for m, _ in METHODS}
    recon_min = {m: [] for m, _ in METHODS}
    recon_cap = []
    mins = []
    for name, folder, title in MODELS:
        rv, rf = load_reference(DATA / f"{name}.obj")
        refs.append((rv, rf))
        contours = parse_contours(model_folder(folder) / "shadow" / "AllMergedContours")
        for method, _ in METHODS:
            if method == "support":
                v, f, _used = support_hull(contours, 32, 80)
            else:
                v, f, _used = visual_hull(contours, method, 32, 5, 80, max_points=800)
            capped = bottom_cap(v, f)
            recon[method].append(capped)
            if method == "support":
                recon_cap.append(capped)
            cv, cf = capped
            mp = pipeline.minimal_polyhedron(cv, angle_tol_deg=1.0, loss_target=0.001, hull=(cv, cf))
            min_mesh = pipeline.polygons_to_mesh(mp["polygons"])
            recon_min[method].append(min_mesh)
            if method == "support":
                mins.append(min_mesh)
    figure(refs, OUT / "fig_real_data.png", "report", titles=[m[2] for m in MODELS])
    figure(recon_cap, OUT / "fig_real_cap.png", "report_edges", cols=3, size=(11.0, 4.4),
           titles=[f"{m[2]}: опорная функция, коллет-фасет" for m in MODELS])
    figure(recon_cap, IMG / "deck_real_cap.png", "deck_edges", cols=3, size=(10.5, 3.9))
    figure(refs, IMG / "deck_real_refs.png", "deck", cols=3, size=(10.5, 3.9))
    for method, label in METHODS:
        figure(recon[method], OUT / f"fig_real_{method}.png", "report",
               titles=[m[2] for m in MODELS])
    rows = []
    titles = []
    for method, label in METHODS:
        rows.extend(recon[method])
        titles.extend([f"{m[2]}: {label}" for m in MODELS])
    figure(rows, OUT / "fig_real_compare.png", "report", cols=3, size=(12.0, 10.5), titles=titles)
    min_rows = []
    min_titles = []
    for method, label in METHODS:
        min_rows.extend(recon_min[method])
        min_titles.extend([f"{m[2]}: {label} (мин.)" for m in MODELS])
    figure(refs + mins, OUT / "fig_real_all.png", "report_edges", cols=3, size=(12.0, 7.6),
           titles=["Образец 1: эталон", "Образец 2: эталон", "Образец 3: эталон",
                   "Образец 1: опорная функция (мин.)", "Образец 2: опорная функция (мин.)",
                   "Образец 3: опорная функция (мин.)"])
    figure(mins, OUT / "fig_real_min.png", "report_edges", cols=3, size=(11.5, 4.2),
           titles=[f"{m[2]}: мин. многогранник" for m in MODELS])
    figure(mins, IMG / "deck_real_min.png", "deck_edges", cols=3, size=(10.5, 3.9))
    for i, item in enumerate(mins, 1):
        render_single(*item, IMG / f"deck_min_{i}.png", style="deck_axes")
    figure(rows, IMG / "deck_real_contours_compare.png", "deck", cols=3, size=(12.0, 10.5), titles=titles)
    for i, item in enumerate(refs, 1):
        render_single(*item, IMG / f"deck_ref_{i}.png", style="deck_axes")
    for method, _label in METHODS:
        for i, item in enumerate(recon[method], 1):
            render_single(*item, IMG / f"deck_{method}_{i}.png", style="deck_axes")


if __name__ == "__main__":
    main()
