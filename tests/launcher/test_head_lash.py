"""K0.3 depth constraints. Run with the Head worker for NumPy."""
import unittest

try:
    import numpy as np
except ImportError:
    np = None
else:
    from apps.head.backend.lash_region import (
        ALPHA, CLEARANCE, TOL, endpoints, offsets, predict_edges, triangle_grid,
        visible_samples, within_limits,
    )


@unittest.skipIf(np is None, "requires the independent Head worker")
class LashBoundary(unittest.TestCase):
    def test_grid_edges_include_all_three_directions_once(self):
        for n in (1, 2, 37, 55):
            grid, (a, b) = triangle_grid(n)
            self.assertEqual(len(grid), (n + 1) * (n + 2) // 2)
            np.testing.assert_allclose(grid.sum(axis=1), 1.)
            expected = 3 * n * (n + 1) // 2
            self.assertEqual(len(a), expected)
            self.assertEqual(len({tuple(sorted(pair)) for pair in zip(a, b)}), expected)
            np.testing.assert_allclose(np.linalg.norm(grid[a] - grid[b], axis=1), np.sqrt(2) / n)
        with self.assertRaises(ValueError):
            triangle_grid(0)

    def test_only_visible_substeps_of_crossing_edges_are_sampled(self):
        uv = np.array([[0., 0.], [1., 0.], [0., 1.]])
        alpha = np.ones((16, 16))
        self.assertEqual(len(visible_samples(1, uv, alpha, boundary=True)), 0)
        alpha[0, -1] = alpha[-1, 0] = ALPHA
        np.testing.assert_array_equal(visible_samples(1, uv, alpha), [[1, 0, 0]])
        samples = visible_samples(1, uv, alpha, boundary=True)
        self.assertEqual(len(samples), 6)
        self.assertEqual({tuple(row) for row in samples @ uv},
                         {(x, 0.) for x in (.25, .5, .75)} | {(0., y) for y in (.25, .5, .75)})
        alpha[0, 8] = 0.
        self.assertEqual(len(visible_samples(1, uv, alpha, boundary=True)), 5)
        alpha.fill(0.)
        self.assertEqual(len(visible_samples(1, uv, alpha, boundary=True)), 0)

    def test_prediction_uses_provisional_motion_and_adjusts_only_contacting_endpoints(self):
        opened = np.full(5, .0002)
        closed = np.full(5, .0008)

        def probe(t, density, forward):
            self.assertEqual(density, 55 if t == 1. else 37)
            np.testing.assert_allclose(forward, .0002 + t * .0006)
            ids = np.array([[0, 1, 2], [1, 2, 3]])
            return ids, np.array([-.0001, -.0002] if t == 1. else [-TOL, 0.]), 0

        (a, b), report = predict_edges([1., .5, 0.], opened, closed, probe)
        np.testing.assert_array_equal(opened, .0002)
        np.testing.assert_array_equal(closed, .0008)
        self.assertFalse(a.any())
        np.testing.assert_allclose(b, [CLEARANCE + .0001] + [CLEARANCE + .0002] * 3 + [0.])
        self.assertEqual(report['predicted_occlusions'], 2)
        self.assertEqual(report['changed_vertices'], dict(open=0, closed=4))
        self.assertFalse(within_limits(opened + a, .0075 + b))

    def test_no_boundary_is_distinct_from_unmeasurable_samples(self):
        endpoints_in = np.zeros(3)

        def predict(gaps, missed):
            return predict_edges([.5], endpoints_in, endpoints_in,
                                 lambda *_: (np.empty((0, 3), int), np.array(gaps), missed))

        (a, b), report = predict([], 0)
        self.assertFalse(a.any() or b.any())
        self.assertEqual(report['samples'], 0)
        self.assertEqual(predict([.01], 1)[1]['poses']['0.5']['no_hit'], 1)
        for gaps, missed in (([], 1), ([np.nan], 0), ([np.inf], 0)):
            with self.assertRaises(ValueError):
                predict(gaps, missed)


@unittest.skipIf(np is None, "requires the independent Head worker")
class LashDepth(unittest.TestCase):
    def test_replay_residual_only_touches_the_closed_triangle(self):
        ids = np.array([[62, 63, 64], [64, 65, 66], [67, 68, 69]])
        gaps = np.array([-3.573290528135348e-05, -TOL, .00002])
        opened, closed = endpoints({1.: offsets(364, ids, gaps, residual=True)})
        self.assertFalse(opened.any())
        np.testing.assert_array_equal(np.flatnonzero(closed), ids[0])
        np.testing.assert_allclose(closed[ids[0]] + gaps[0], CLEARANCE)

    def test_shared_vertex_takes_maximum_and_all_poses_are_feasible(self):
        ids = np.array([[0, 1, 2], [2, 3, 4]])
        gaps = np.array([-.00005, -.00019])
        delta = offsets(5, ids, gaps)
        self.assertAlmostEqual(delta[2], CLEARANCE - gaps[1])
        bounds = {.95: delta, 0.: delta * .6, 1.: delta * .1, .4: delta[::-1] * 2}
        opened, closed = endpoints(bounds)
        for t, lower in bounds.items():
            self.assertTrue(np.all((1-t)*opened + t*closed >= lower-1e-12))
        self.assertTrue(within_limits(opened, closed))

    def test_cumulative_budget_and_bad_samples(self):
        a, b = np.array([.005]), np.array([.0075])
        self.assertTrue(within_limits(a, b))
        self.assertFalse(within_limits(a + 1e-9, b))
        self.assertFalse(within_limits(a, b + 1e-9))
        for gaps in ([], [np.nan], [np.inf]):
            with self.assertRaises(ValueError):
                offsets(3, np.array([[0, 1, 2]]), np.asarray(gaps))
        with self.assertRaises(ValueError):
            endpoints({1.1: a})
