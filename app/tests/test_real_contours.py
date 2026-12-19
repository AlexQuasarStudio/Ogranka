import io
import os
import tempfile
import unittest
import zipfile

import numpy as np

from core import real_contours
from sources import scan_folder


class ContourParsingTest(unittest.TestCase):
    def test_parse_contours_reads_angle_and_points(self):
        text = (
            "# shadow point cont 3D ind 0 size 2\n"
            "# norm 1 0 0\n"
            "# angle 0.5\n"
            "0 1 0\n"
            "0 -1 0\n"
            "# shadow point cont 3D ind 1 size 2\n"
            "# angle 1.0\n"
            "0 1 1\n"
            "0 -1 1\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write(text)
            path = fh.name
        try:
            contours = real_contours.parse_contours(path)
        finally:
            os.unlink(path)
        self.assertEqual([round(a, 3) for a, _ in contours], [0.5, 1.0])
        self.assertEqual(contours[0][1].shape, (2, 3))


class ContourSourceTest(unittest.TestCase):
    def test_scan_folder_finds_model_and_reference(self):
        with tempfile.TemporaryDirectory() as root:
            model = os.path.join(root, "Reflect_42")
            os.makedirs(os.path.join(model, "shadow"))
            with open(os.path.join(model, "shadow", "AllMergedContours"), "w", encoding="utf-8") as fh:
                fh.write("# angle 0\n0 1 0\n0 -1 0\n")
            with open(os.path.join(root, "Reflect_42.obj"), "w", encoding="utf-8") as fh:
                fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
            items = scan_folder(root)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["kind"], "contours")
        self.assertTrue(items[0]["ref"].endswith("Reflect_42.obj"))


class VisualHullTest(unittest.TestCase):
    def test_square_prism_is_reconstructed(self):
        contours = []
        for angle in np.linspace(0, np.pi, 90, endpoint=False):
            width = abs(np.sin(angle)) + abs(np.cos(angle))
            points = []
            for z in (0.0, 2.0):
                for u in (-width, width):
                    points.append([u * np.sin(angle), u * np.cos(angle), z])
            contours.append((float(angle), np.asarray(points, float)))
        verts, faces, used = real_contours.visual_hull(
            contours, layers=12, max_points=100
        )
        self.assertGreater(used, 8)
        self.assertGreater(len(faces), 8)
        self.assertAlmostEqual(float(verts[:, 2].min()), 0.0, places=2)
        self.assertAlmostEqual(float(verts[:, 2].max()), 2.0, places=2)


class SupportHullTest(unittest.TestCase):
    def test_square_prism_support_hull(self):
        contours = []
        for angle in np.linspace(0, np.pi, 90, endpoint=False):
            width = abs(np.sin(angle)) + abs(np.cos(angle))
            points = []
            for z in (0.0, 2.0):
                for u in (-width, width):
                    points.append([u * np.sin(angle), u * np.cos(angle), z])
            contours.append((float(angle), np.asarray(points, float)))
        verts, faces, used = real_contours.support_hull(contours, harmonics=16, layers=12)
        self.assertGreater(used, 8)
        self.assertGreater(len(faces), 8)
        self.assertAlmostEqual(float(verts[:, 2].min()), 0.0, places=2)
        self.assertAlmostEqual(float(verts[:, 2].max()), 2.0, places=2)


class ContourPairTest(unittest.TestCase):
    def test_reference_silhouette_and_identical_contour(self):
        cube = np.array(
            [[x, y, z] for z in (0.0, 2.0) for x in (-1.0, 1.0) for y in (-1.0, 1.0)],
            float,
        )
        ref = real_contours.reference_silhouette(cube, 0.0)
        self.assertEqual(ref.shape[1], 2)
        contour = np.array([[0.0, -1.0, 0.0], [0.0, 1.0, 0.0], [0.0, 1.0, 2.0], [0.0, -1.0, 2.0]])
        metrics = real_contours.contour_deviation(real_contours.contour_2d(contour, 0.0), ref)
        self.assertLess(metrics["dmax"], 1e-9)

    def test_compare_contours_selects_worst(self):
        cube = np.array(
            [[x, y, z] for z in (0.0, 2.0) for x in (-1.0, 1.0) for y in (-1.0, 1.0)],
            float,
        )
        exact = np.array([[0.0, -1.0, 0.0], [0.0, 1.0, 0.0], [0.0, 1.0, 2.0], [0.0, -1.0, 2.0]])
        shifted = exact.copy()
        shifted[:, 1] += 0.1
        result = real_contours.compare_contours([(0.0, exact), (0.0, shifted)], cube)
        self.assertEqual(len(result["rows"]), 2)
        self.assertGreater(result["worst"]["dmax"], 0.0)


class ContourFloorTest(unittest.TestCase):
    def test_bottom_is_lowered_without_moving_top(self):
        q = np.array([[-1.0, 0.0], [1.0, 0.0], [1.0, 2.0], [-1.0, 2.0]])
        out = real_contours.lower_contour_bottom(q, -0.5)
        self.assertAlmostEqual(float(out[:, 1].min()), -0.5)
        self.assertAlmostEqual(float(out[:, 1].max()), 2.0)
        self.assertEqual(int(np.sum(out[:, 1] < 0.0)), 2)
        # The target cannot raise a contour whose bottom is already lower.
        raised = real_contours.lower_contour_bottom(q, 0.5)
        self.assertAlmostEqual(float(raised[:, 1].min()), 0.0)

    def test_report_lowers_only_fourier_contour(self):
        cube = np.array(
            [[x, y, z] for z in (0.0, 2.0) for x in (-1.0, 1.0) for y in (-1.0, 1.0)],
            float,
        )
        contour = np.array(
            [[0.0, -1.0, 0.2], [0.0, 1.0, 0.2], [0.0, 1.0, 2.0], [0.0, -1.0, 2.0]]
        )
        plain = real_contours.contour_report([(0.0, contour)], cube)
        floored = real_contours.contour_report([(0.0, contour)], cube, floor_z=0.0)
        self.assertAlmostEqual(plain["worst"]["dmax"], floored["worst"]["dmax"], places=9)
        self.assertLess(floored["fft"]["dmax"], plain["fft"]["dmax"])
        self.assertGreater(floored["fft"]["dmax"], 0.0)

    def test_fraction_lowers_half_gap(self):
        q = np.array([[-1.0, 0.2], [1.0, 0.2], [1.0, 2.0], [-1.0, 2.0]])
        out = real_contours.lower_contour_bottom(q, 0.0, fraction=0.5)
        self.assertAlmostEqual(float(out[:, 1].min()), 0.1, places=9)
        self.assertAlmostEqual(float(out[:, 1].max()), 2.0, places=9)


class ContourExportTest(unittest.TestCase):
    def test_report_and_svg_are_built(self):
        cube = np.array(
            [[x, y, z] for z in (0.0, 2.0) for x in (-1.0, 1.0) for y in (-1.0, 1.0)],
            float,
        )
        contour = np.array([[0.0, -1.0, 0.0], [0.0, 1.0, 0.0], [0.0, 1.0, 2.0], [0.0, -1.0, 2.0]])
        report = real_contours.contour_report([(0.0, contour)], cube)
        self.assertLess(report["worst"]["dmax"], 1e-9)
        svg = real_contours.contour_svg([(0.0, contour)], cube)
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("увеличение", svg)
        self.assertIn('clip-path="url(#contour-main)"', svg)
        self.assertIn('clip-path="url(#contour-inset)"', svg)

    def test_archive_without_reference(self):
        with tempfile.TemporaryDirectory() as root:
            raw = os.path.join(root, "AllMergedContours")
            payload = (
                "# shadow point cont 3D ind 0 size 4\n# angle 0\n"
                "0 0 0\n1 0 0\n1 0 1\n0 0 1\n"
            )
            with open(raw, "w", encoding="utf-8") as fh:
                fh.write(payload)
            contours = real_contours.parse_contours(raw)
            report = real_contours.contour_report(contours)
            self.assertFalse(report["reference"])
            svg = real_contours.contour_svg(contours)
            self.assertIn("без эталона", svg)
            data, name = real_contours.contours_archive({
                "path": raw, "name": "model",
            })
        self.assertTrue(data.startswith(b"PK"))
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIn("raw/model.txt", zf.namelist())
            self.assertNotIn("reference/model.obj", zf.namelist())
            self.assertEqual(zf.read("raw/model.txt").decode(), payload)

    def test_archive_name_with_cyrillic_is_http_safe(self):
        from server import content_disposition
        with tempfile.TemporaryDirectory() as root:
            raw = os.path.join(root, "AllMergedContours")
            with open(raw, "w", encoding="utf-8") as fh:
                fh.write("# angle 0\n0 1 0\n0 -1 0\n")
            _data, name = real_contours.contours_archive({
                "path": raw, "name": "Бриллиант №1",
            })
        self.assertEqual(name, "Бриллиант_1-contours.zip")
        header = content_disposition(name)
        self.assertIn("filename*=UTF-8''", header)
        header.encode("latin-1")  # HTTP header must stay latin-1 encodable

    def test_archive_contains_raw_and_svg(self):
        with tempfile.TemporaryDirectory() as root:
            model = os.path.join(root, "model")
            os.makedirs(os.path.join(model, "shadow"))
            raw = os.path.join(model, "shadow", "AllMergedContours")
            with open(raw, "w", encoding="utf-8") as fh:
                fh.write("# angle 0\n0 1 0\n0 -1 0\n")
            ref = os.path.join(root, "model.obj")
            with open(ref, "w", encoding="utf-8") as fh:
                fh.write(
                    "v -1 -1 0\nv 1 -1 0\nv 1 1 0\nv -1 1 0\n"
                    "v -1 -1 2\nv 1 -1 2\nv 1 1 2\nv -1 1 2\n"
                    "f 1 2 3 4\nf 5 8 7 6\nf 1 5 6 2\nf 2 6 7 3\nf 3 7 8 4\nf 4 8 5 1\n"
                )
            data, name = real_contours.contours_archive({
                "path": raw, "ref": ref, "name": "model",
            })
        self.assertTrue(name.endswith(".zip"))
        self.assertTrue(data.startswith(b"PK"))
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
        self.assertIn("raw/model.txt", names)
        self.assertIn("comparison.svg", names)
        self.assertIn("comparison.csv", names)


class BottomCapTest(unittest.TestCase):
    def test_cap_extends_below_bottom(self):
        cube = np.array(
            [[x, y, z] for z in (0.0, 2.0) for x in (-1.0, 1.0) for y in (-1.0, 1.0)],
            float,
        )
        faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 2, 6, 4],
                 [1, 5, 7, 3], [0, 4, 5, 1], [2, 3, 7, 6]]
        v, f = real_contours.bottom_cap(cube, faces, ratio=0.05)
        self.assertLess(float(v[:, 2].min()), -0.05)
        self.assertGreater(len(f), 0)

    def test_auto_cap_goes_to_narrow_culet_end(self):
        # Upside-down brilliant: wide table at z=0, narrow culet at z=2.
        verts = np.array(
            [[x, y, z] for z, half in ((0.0, 2.0), (2.0, 0.2))
             for x in (-half, half) for y in (-half, half)],
            float,
        )
        v, f = real_contours.bottom_cap(verts, [], ratio=0.05)
        self.assertGreater(float(v[:, 2].max()), 2.05)
        self.assertLess(float(v[:, 2].min()), 0.05)
        self.assertGreater(len(f), 0)
        # Explicit side still overrides the heuristic.
        forced, _ = real_contours.bottom_cap(verts, [], ratio=0.05, side="bottom")
        self.assertLess(float(forced[:, 2].min()), -0.05)
        self.assertLess(float(forced[:, 2].max()), 2.05)


class SurfaceMetricsTest(unittest.TestCase):
    def setUp(self):
        self.verts = np.array(
            [[x, y, z] for z in (0.0, 1.0) for x in (0.0, 1.0) for y in (0.0, 1.0)],
            float,
        )
        self.faces = [
            [0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5],
            [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3],
            [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
        ]

    def test_identical_mesh_has_zero_error(self):
        metrics = real_contours.surface_metrics(
            self.verts, self.faces, self.verts, self.faces, samples=200
        )
        self.assertLess(metrics["rmse"], 1e-9)
        self.assertLess(metrics["dmax"], 1e-9)

    def test_shifted_mesh_has_expected_max_distance(self):
        shifted = self.verts + np.array([0.1, 0.0, 0.0])
        metrics = real_contours.surface_metrics(
            shifted, self.faces, self.verts, self.faces, samples=200
        )
        self.assertAlmostEqual(metrics["dmax"], 0.1, places=6)
        self.assertGreater(metrics["rmse"], 0.0)
