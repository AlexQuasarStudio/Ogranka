import os
import tempfile
import unittest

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
