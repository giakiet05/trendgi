"""Display map invariants."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
from trend_processor.processing.cluster_map import (
    build_cluster_map,
    persist_cluster_map,
    project_coordinates,
    sample_indices,
)


class ClusterMapTests(unittest.TestCase):
    """Verify sampling, projection and nonfatal persistence."""

    def test_sampling(self):
        """Small clusters survive intact when possible; budgets and seeds are exact."""
        labels = [0] * 44 + [1] * 1000 + [-1] * 500
        indices = sample_indices(labels, 42, 200)
        self.assertTrue(set(range(44)).issubset(indices))
        self.assertEqual(len(indices), 200)
        np.testing.assert_array_equal(indices, sample_indices(labels, 42, 200))
        self.assertEqual(len(sample_indices(list(range(3000)), 42)), 2500)
        self.assertEqual(len(sample_indices([], 42)), 0)
        self.assertEqual(len(sample_indices(labels, 42, 0)), 0)
        with self.assertRaises(ValueError):
            sample_indices(labels, 42, -1)

    def test_labels_counts_and_coordinates(self):
        """Every point keeps its final label; outliers form their own entry and coordinates stay bounded."""
        docs = [SimpleNamespace(id=str(i), text="sample" * 30, source="news") for i in range(4)]
        result = build_cluster_map("run", docs, np.eye(4), [0, 0, 0, -1], [{"label": 0, "size": 3}], seed=42)
        self.assertEqual([(c["label"], c["size"], c["sampled_size"]) for c in result["clusters"]], [(0, 3, 3), (-1, 1, 1)])
        for point in result["points"]:
            self.assertLessEqual(abs(point["x"]), 1)
            self.assertLessEqual(abs(point["y"]), 1)
            self.assertEqual(len(point["preview"]), 120)
        empty = build_cluster_map("empty", [], np.zeros((0, 1)), [], [], seed=0)
        self.assertEqual(empty["points"], [])

    def test_failure_is_nonfatal(self):
        """Database failures are logged and never escape into CLUSTER_DOCUMENTS."""
        db = MagicMock()
        db.__getitem__.return_value.replace_one.side_effect = RuntimeError("unavailable")
        with self.assertLogs("trend_processor.processing.cluster_map", level="WARNING"):
            self.assertFalse(persist_cluster_map(db, "r", [], np.zeros((0, 1)), [], [], seed=42))


class DegenerateProjectionTests(unittest.TestCase):
    """Protect tiny or identical samples and explicit projection fallback."""

    def test_degenerate_and_umap_fallback(self):
        """Zero vectors produce finite coordinates; UMAP failures report the actual PCA projection."""
        from unittest.mock import patch
        for count in (0, 1, 4):
            docs = [SimpleNamespace(id=str(i), source="news", text="sample") for i in range(count)]
            result = build_cluster_map('run', docs, np.zeros((count, 2)), [-1] * count, [], seed=42)
            self.assertTrue(all(np.isfinite([p['x'], p['y']]).all() for p in result['points']))
        docs = [SimpleNamespace(id=str(i), source="news", text="sample") for i in range(4)]
        with patch('umap.UMAP', side_effect=RuntimeError('projection failed')):
            with self.assertLogs('trend_processor.processing.cluster_map', level='WARNING'):
                result = build_cluster_map('run', docs, np.eye(4), [0] * 4, [], seed=42, projection='umap_2d')
        self.assertEqual(result['projection'], 'pca_2d')
        self.assertEqual(result['projections'], ['pca_2d'])

    def test_both_layouts_share_documents_and_default_to_unsupervised_umap(self):
        """UMAP receives vectors only; both layouts retain all labels."""
        from unittest.mock import patch
        vectors = np.eye(4)
        docs = [SimpleNamespace(id=str(i), source="news", text="sample") for i in range(4)]
        coords = np.array([[0., 0.], [2., 0.], [0., 2.], [2., 2.]])
        with patch('umap.UMAP') as constructor:
            constructor.return_value.fit_transform.return_value = coords
            result = build_cluster_map('run', docs, vectors, [0, 0, 1, -1], [{"label": 0, "size": 2}, {"label": 1, "size": 1}], seed=42)
            np.testing.assert_array_equal(constructor.return_value.fit_transform.call_args.args[0], vectors)
            self.assertEqual(len(constructor.return_value.fit_transform.call_args.args), 1)
            self.assertEqual(constructor.return_value.fit_transform.call_args.kwargs, {})
        self.assertEqual(result['projection'], 'umap_2d')
        self.assertEqual(set(result['projections']), {'pca_2d', 'umap_2d'})
        self.assertEqual([p['label'] for p in result['points']], [0, 0, 1, -1])
        for point in result['points']:
            self.assertEqual({'x': point['x'], 'y': point['y']}, point['positions']['umap_2d'])
            self.assertTrue(all(np.isfinite(list(xy.values())).all() for xy in point['positions'].values()))

    def test_coordinate_validation_and_tiny_maps(self):
        """Reject invalid matrices and keep tiny/constant maps finite without invoking UMAP."""
        from unittest.mock import patch
        for vectors in [np.ones(3), np.array([[np.nan, 0.]])]:
            with self.assertRaises(ValueError):
                project_coordinates(vectors, 42)
        with patch('umap.UMAP') as constructor:
            for count in (0, 1, 4):
                layouts = project_coordinates(np.zeros((count, 3)), 42)
                self.assertEqual(set(layouts), {'pca_2d', 'umap_2d'})
                self.assertTrue(all(xy.shape == (count, 2) for xy in layouts.values()))
            constructor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
