import unittest
import numpy as np
from core.gemstone import classify_face, classify_z, cluster_facets, detect_parts, label_faces


class GemstonePartsTest(unittest.TestCase):
    def test_bipyramid_parts(self):
        ring = [[2 * np.cos(a), 2 * np.sin(a), 0.0] for a in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
        verts = np.array([[0, 0, -1]] + ring + [[0, 0, 2]], float)
        faces = []
        for i in range(1, 9):
            faces.append([0, i, 1 + (i % 8)])
            faces.append([9, 1 + (i % 8), i])
        parts = detect_parts(verts, faces)
        self.assertAlmostEqual(parts["culet"], -1.0, places=6)
        self.assertAlmostEqual(parts["table"], 2.0, places=6)
        self.assertAlmostEqual(parts["girdle"], 0.0, delta=0.1)
        self.assertEqual(classify_z(-1.0, parts), "culet")
        self.assertEqual(classify_z(2.0, parts), "table")
        labels = label_faces(verts, faces, parts)
        self.assertEqual(len(labels), len(faces))
        self.assertIn("crown", labels)
        self.assertIn("pavilion", labels)

    def test_flipped_parts_heights_are_positive(self):
        from sources import demo_body
        from core import pipeline
        v = pipeline.normalize_mesh(demo_body("diamond"), flip=False).copy()
        v[:, 2] *= -1
        v, f = pipeline.hull(v)
        parts = detect_parts(v, f)
        self.assertTrue(parts["flipped"])
        self.assertGreater(parts["culet"], parts["table"])
        self.assertAlmostEqual(parts["pavilion_height"], 2.0, delta=0.01)
        self.assertAlmostEqual(parts["crown_height"], 1.0, delta=0.01)
        self.assertEqual(classify_z(parts["culet"], parts), "culet")
        self.assertEqual(classify_z(parts["table"], parts), "table")
        labels = label_faces(v, f, parts)
        self.assertIn("crown", labels)
        self.assertIn("pavilion", labels)


class FacetClusteringTest(unittest.TestCase):
    def test_cube_has_six_facets(self):
        verts = np.array(
            [[x, y, z] for z in (0.0, 1.0) for x in (-1.0, 1.0) for y in (-1.0, 1.0)],
            float,
        )
        faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 2, 6, 4],
                 [1, 5, 7, 3], [0, 4, 5, 1], [2, 3, 7, 6]]
        labels, count, boundaries = cluster_facets(verts, faces, 5.0)
        self.assertEqual(count, 6)
        self.assertEqual(len(labels), len(faces))
        self.assertGreater(boundaries, 0)


class GirdleBandTest(unittest.TestCase):
    def fake_parts(self):
        return {
            "culet": 0.0, "table": 3.0, "height": 3.0,
            "girdle": 2.0, "girdle_low": 1.95, "girdle_high": 2.05,
        }

    def test_face_interval_labeling(self):
        p = self.fake_parts()
        self.assertEqual(classify_face(1.96, 2.04, p), "girdle")
        self.assertEqual(classify_face(1.95, 2.05, p), "girdle")
        self.assertEqual(classify_face(0.0, 0.0, p), "culet")
        self.assertEqual(classify_face(3.0, 3.0, p), "table")
        self.assertEqual(classify_face(2.30, 3.0, p), "crown")
        self.assertEqual(classify_face(0.0, 1.5, p), "pavilion")
        # A single triangle of a band split from a quad keeps the same label.
        self.assertEqual(classify_face(2.04, 2.05, p), "girdle")

    def test_demo_diamond_girdle_is_band_centre(self):
        from sources import demo_body
        from core import pipeline
        v = pipeline.normalize_mesh(demo_body("diamond"), flip=False)
        v, f = pipeline.hull(v)
        p = detect_parts(v, f)
        self.assertAlmostEqual(p["girdle"], 2.0, delta=0.01)
        self.assertLess(p["girdle_low"], 2.0)
        self.assertGreater(p["girdle_high"], 2.0)
        labels = label_faces(v, f, p)
        self.assertEqual(labels.count("girdle"), 20)
        _, _, boundaries = cluster_facets(v, f)
        self.assertGreater(boundaries, 0)
