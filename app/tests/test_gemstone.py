import unittest
import numpy as np
from core.gemstone import classify_z, cluster_facets, detect_parts, label_faces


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
