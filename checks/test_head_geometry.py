"""Offline geometry checks. Use the portable native Python with NumPy."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np


tools = Path(__file__).resolve().parents[1] / "runtime/custom_nodes/koiforge_kkm/engine/tools"
spec = importlib.util.spec_from_file_location("kk_head_geometry", tools / "kk_head_geometry.py")
geometry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(geometry)


class HeadGeometryTests(unittest.TestCase):
    def test_mesh_binding(self):
        def obj(key, kind, data):
            return SimpleNamespace(path_id=key, type=SimpleNamespace(name=kind),
                                   read_typetree=lambda: data)
        mesh = obj(9, "Mesh", {})
        node = obj(4, "GameObject", {"m_Name": "cf_O_face"})
        renderer = obj(2, "SkinnedMeshRenderer",
                       {"m_GameObject": {"m_PathID": 4}, "m_Mesh": {"m_PathID": 9}})
        objects, parts = geometry.read_parts(SimpleNamespace(objects=[mesh, renderer, node]))
        self.assertEqual(set(objects), {2, 4, 9})
        self.assertEqual(parts, {"cf_O_face": (renderer, mesh)})

    def test_axis_order_and_nonuniform_scale(self):
        for axis in range(3):
            with self.subTest(axis=axis):
                q = [0., 0., 0., 2**-.5]
                q[axis] = q[3]
                transform = {"m_LocalPosition": dict(x=1, y=-2, z=3),
                             "m_LocalRotation": dict(zip("xyzw", q)),
                             "m_LocalScale": dict(x=2, y=3, z=4)}
                angle = [0., 0., 0.]
                angle[axis] = 90.
                np.testing.assert_allclose(geometry.local_trs(transform),
                                           [1, -2, 3, *angle, 2, 3, 4], atol=1e-6)
                m = geometry.local_matrix(transform)
                np.testing.assert_allclose(m[:3, 3], [1, -2, 3])
                np.testing.assert_allclose(m[:3, :3].T @ m[:3, :3],
                                           np.diag([4, 9, 16]), atol=1e-12)


if __name__ == "__main__":
    unittest.main()
