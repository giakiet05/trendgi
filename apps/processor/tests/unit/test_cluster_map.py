"""Display map invariants, including lineage after a many-to-one cluster merge."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
from scipy import sparse
from trend_processor.processing.cluster_map import (
    build_cluster_map,
    persist_cluster_map,
    project_coordinates,
    sample_indices,
)
from trend_processor.processing.graph_clustering import (
    RunFeatures,
    valley_carve_cluster,
)


class ClusterMapTests(unittest.TestCase):
    """Verify sampling, projection, stage capture and nonfatal persistence."""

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

    def test_map_lineage_and_coordinates(self):
        """Final merged labels retain multiple macro origins and finite bounded positions."""
        docs = [SimpleNamespace(id=str(i), text="sample" * 30, source="news") for i in range(4)]
        result = build_cluster_map("run", docs, np.eye(4), [0] * 4, [{"label": 0, "size": 4}],
                                   method="valley_carve", seed=42,
                                   stages={"coarse_labels": [0, 0, 1, 1], "carved": [True, True, False, False]})
        self.assertEqual(result["clusters"][0]["coarse_labels"], [0, 1])
        self.assertIsNone(result["clusters"][0]["coarse_label"])
        for point in result["points"]:
            self.assertLessEqual(abs(point["x"]), 1)
            self.assertLessEqual(abs(point["y"]), 1)
            self.assertEqual(len(point["preview"]), 120)
        empty = build_cluster_map("empty", [], np.zeros((0, 1)), [], [], method="hdbscan", seed=0)
        self.assertFalse(empty["lineage_available"])
        self.assertEqual(empty["points"], [])

    def test_stage_capture_preserves_partition(self):
        """Recording metadata never changes valley carving labels or RNG order."""
        rng = np.random.default_rng(43)
        vectors = rng.normal(size=(120, 16)).astype(np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        features = RunFeatures(emb_centered=vectors, tfidf=sparse.csr_matrix(np.abs(vectors)))
        adjacency = sparse.csr_matrix(np.maximum(vectors @ vectors.T, 0))
        stages = {}
        expected = valley_carve_cluster(adjacency, features, seed=43)
        actual = valley_carve_cluster(adjacency, features, seed=43, stages=stages)
        np.testing.assert_array_equal(expected, actual)
        self.assertEqual(len(stages["coarse_labels"]), 120)
        self.assertEqual(len(stages["carved"]), 120)

    def test_failure_is_nonfatal(self):
        """Database failures are logged and never escape into CLUSTER_DOCUMENTS."""
        db = MagicMock()
        db.__getitem__.return_value.replace_one.side_effect = RuntimeError("unavailable")
        with self.assertLogs("trend_processor.processing.cluster_map", level="WARNING"):
            self.assertFalse(persist_cluster_map(db, "r", [], np.zeros((0, 1)), [], [], method="hdbscan", seed=42))


class BackfillMapTests(unittest.TestCase):
    """Reject false lineage before any artifact write; allow exact label permutations."""

    def test_replay_partition_guard(self):
        """An outlier or membership mismatch must never persist fabricated historical stages."""
        from unittest.mock import patch

        from test_graph_clustering import _params
        from trend_processor.cluster_map_admin import backfill_cluster_map
        from trend_processor.processing.clustering_strategies import Partition

        params = _params(clustering_method="valley_carve")
        db = MagicMock()
        db.__getitem__.return_value.find_one.return_value = {"parameters": params.model_dump(), "steps": [{"name": "CLUSTER_DOCUMENTS", "status": "COMPLETED"}]}
        db.__getitem__.return_value.find.return_value = [{"document_id": "d", "cluster_label": 0}]
        db.__getitem__.return_value.find.return_value = MagicMock(
            __iter__=lambda self: iter([{"document_id": "d", "cluster_label": 0}]))
        db.__getitem__.return_value.find.return_value.sort.return_value = []
        document = SimpleNamespace(id="d", text="sample", keyword_tokens="sample", source="news")
        with patch('trend_processor.cluster_map_admin.selected_documents', return_value=[document]), \
             patch('trend_processor.cluster_map_admin.require_embedding'), \
             patch('trend_processor.cluster_map_admin.identity_of', return_value=SimpleNamespace(key="key")), \
             patch('trend_processor.cluster_map_admin.load_matrix', return_value=np.ones((1, 2))), \
             patch('trend_processor.processing.clustering_strategies.ValleyCarveStrategy.replay_stages',
                   return_value=Partition(np.asarray([-1]))):
            with self.assertRaisesRegex(ValueError, 'outliers differ'):
                backfill_cluster_map(db, SimpleNamespace(), 'run', replay_stages=True)
        db.__getitem__.return_value.replace_one.assert_not_called()


class DegenerateProjectionTests(unittest.TestCase):
    """Protect tiny or identical samples and explicit projection fallback."""

    def test_degenerate_and_umap_fallback(self):
        """Zero vectors produce finite coordinates; UMAP failures report the actual PCA projection."""
        from unittest.mock import patch
        for count in (0, 1, 4):
            docs = [SimpleNamespace(id=str(i), source="news", text="sample") for i in range(count)]
            result = build_cluster_map('run', docs, np.zeros((count, 2)), [-1] * count, [], method='hdbscan', seed=42)
            self.assertTrue(all(np.isfinite([p['x'], p['y']]).all() for p in result['points']))
        docs = [SimpleNamespace(id=str(i), source="news", text="sample") for i in range(4)]
        with patch('umap.UMAP', side_effect=RuntimeError('projection failed')):
            with self.assertLogs('trend_processor.processing.cluster_map', level='WARNING'):
                result = build_cluster_map('run', docs, np.eye(4), [0] * 4, [], method='valley_carve', seed=42, projection='umap_2d')
        self.assertEqual(result['projection'], 'pca_2d')
        self.assertEqual(result['projections'], ['pca_2d'])

    def test_both_layouts_share_documents_and_default_to_unsupervised_umap(self):
        """UMAP receives vectors only; both layouts retain all labels and macro membership."""
        from unittest.mock import patch
        vectors = np.eye(4)
        docs = [SimpleNamespace(id=str(i), source="news", text="sample") for i in range(4)]
        coords = np.array([[0., 0.], [2., 0.], [0., 2.], [2., 2.]])
        with patch('umap.UMAP') as constructor:
            constructor.return_value.fit_transform.return_value = coords
            result = build_cluster_map('run', docs, vectors, [0, 0, 1, -1], [{"label": 0, "size": 2}, {"label": 1, "size": 1}],
                                       method='valley_carve', seed=42,
                                       stages={'coarse_labels': [3, 3, 5, -1], 'carved': [False, False, True, False]})
            np.testing.assert_array_equal(constructor.return_value.fit_transform.call_args.args[0], vectors)
            self.assertEqual(len(constructor.return_value.fit_transform.call_args.args), 1)
            self.assertEqual(constructor.return_value.fit_transform.call_args.kwargs, {})
        self.assertEqual(result['projection'], 'umap_2d')
        self.assertEqual(set(result['projections']), {'pca_2d', 'umap_2d'})
        self.assertEqual([p['label'] for p in result['points']], [0, 0, 1, -1])
        self.assertEqual([p['coarse_label'] for p in result['points']], [3, 3, 5, -1])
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


class HistoricalIdentityTests(unittest.TestCase):
    """Backfill must use the recorded encoder and reject an unfinished clustering step."""

    def test_recorded_encoder_and_renumbered_replay(self):
        """A worker-default change cannot silently project historical labels with another encoder."""
        from unittest.mock import patch

        from test_graph_clustering import _params
        from trend_processor.cluster_map_admin import backfill_cluster_map
        from trend_processor.processing.clustering_strategies import Partition

        params = _params(clustering_method="valley_carve")
        run = {"parameters": params.model_dump(), "steps": [{"name": "CLUSTER_DOCUMENTS", "status": "COMPLETED"}]}
        collections = {name: MagicMock() for name in ('pipeline_runs', 'run_documents', 'run_clusters', 'run_cluster_maps')}
        db = MagicMock()
        db.__getitem__.side_effect = collections.__getitem__
        collections['pipeline_runs'].find_one.return_value = run
        collections['run_documents'].find.return_value = [{"document_id": 'd', 'cluster_label': 0}]
        collections['run_clusters'].find.return_value.sort.return_value = [{"label": 0, "size": 1, "identity_key": 'historical-key', "keywords": [], "sources": {'news': 1}}]
        docs = [SimpleNamespace(id='d', source='news', text='sample', keyword_tokens='sample')]
        replay = Partition(np.asarray([7]), stages={'coarse_labels': [2], 'carved': [True]})
        with patch('trend_processor.cluster_map_admin.selected_documents', return_value=docs), \
             patch('trend_processor.cluster_map_admin.load_matrix', return_value=np.ones((1, 2))) as load, \
             patch('trend_processor.cluster_map_admin.require_embedding') as default_encoder, \
             patch('trend_processor.processing.clustering_strategies.ValleyCarveStrategy.replay_stages', return_value=replay):
            result = backfill_cluster_map(db, SimpleNamespace(), 'run', replay_stages=True)
        default_encoder.assert_not_called()
        self.assertIn('historical-key', load.call_args.args[2])
        self.assertEqual(result['points'][0]['label'], 0)
        self.assertEqual(result['points'][0]['coarse_label'], 2)
        self.assertTrue(result['lineage_available'])
        collections['run_cluster_maps'].replace_one.assert_called_once()
        run['steps'][0]['status'] = 'RUNNING'
        with self.assertRaisesRegex(ValueError, 'has not completed'):
            backfill_cluster_map(db, SimpleNamespace(), 'run')


class ProjectionUpgradeTests(unittest.TestCase):
    """Protect historical memberships and lineage while caching identical sampled vector layouts."""

    def test_upgrade_preserves_original_coordinates_metadata_and_reuses_cache(self):
        """Adding UMAP never replaces PCA, previews, full-population counts or original macro labels."""
        import copy
        from unittest.mock import patch

        from test_graph_clustering import _params
        from trend_processor.cluster_map_admin import upgrade_cluster_map_projections
        original = {"_id": "run", "run_id": "run", "projection": "pca_2d", "total_documents": 80,
                    "lineage_available": True, "clusters": [{"label": 7, "size": 80, "keywords": ["stored"]}],
                    "macro_clusters": [{"label": 3, "size": 100}],
                    "points": [{"document_id": str(i), "x": i / 4, "y": -i / 4, "label": 7,
                                "coarse_label": 3, "carved": i == 0, "preview": "original"} for i in range(4)]}
        collections = {name: MagicMock() for name in ('pipeline_runs', 'run_clusters', 'run_cluster_maps')}
        db = MagicMock()
        db.__getitem__.side_effect = collections.__getitem__
        maps = collections['run_cluster_maps']
        maps.find_one.return_value = original
        maps.update_one.return_value.matched_count = 1
        collections['pipeline_runs'].find_one.return_value = {'parameters': _params().model_dump()}
        collections['run_clusters'].find.return_value = [{'identity_key': 'historical'}]
        layouts = {'pca_2d': np.ones((4, 2)), 'umap_2d': -np.ones((4, 2))}
        with patch('trend_processor.cluster_map_admin.load_matrix', return_value=np.eye(4)), \
             patch('trend_processor.cluster_map_admin.project_coordinates', return_value=layouts) as project, \
             patch('trend_processor.cluster_map_admin.require_embedding') as default_encoder:
            cache = {}
            upgraded = upgrade_cluster_map_projections(db, SimpleNamespace(), 'run', cache=cache)
            upgrade_cluster_map_projections(db, SimpleNamespace(), 'run', cache=cache)
            project.assert_called_once()
            default_encoder.assert_not_called()
            maps.find_one.return_value = upgraded
            upgrade_cluster_map_projections(db, SimpleNamespace(), 'run', cache=cache)
            self.assertEqual(maps.update_one.call_count, 2)
        self.assertEqual(upgraded['projection'], 'umap_2d')
        self.assertEqual(upgraded['clusters'], original['clusters'])
        self.assertEqual(upgraded['macro_clusters'], original['macro_clusters'])
        restored = copy.deepcopy(upgraded)
        restored.pop('projections')
        restored['projection'] = 'pca_2d'
        for point, old in zip(restored['points'], original['points'], strict=True):
            positions = point.pop('positions')
            self.assertEqual(positions['pca_2d'], {'x': old['x'], 'y': old['y']})
            point.update(positions['pca_2d'])
        self.assertEqual(restored, original)

    def test_upgrade_refuses_a_concurrent_map_change(self):
        """A lost compare-and-swap must not silently overwrite another map writer."""
        from unittest.mock import patch

        from test_graph_clustering import _params
        from trend_processor.cluster_map_admin import upgrade_cluster_map_projections
        db = MagicMock()
        db.__getitem__.return_value.find_one.side_effect = [
            {'projection': 'pca_2d', 'points': []}, {'parameters': _params().model_dump()}]
        db.__getitem__.return_value.find.return_value = [{'identity_key': 'stored'}]
        db.__getitem__.return_value.update_one.return_value.matched_count = 0
        with patch('trend_processor.cluster_map_admin.load_matrix', return_value=np.zeros((0, 1))):
            with self.assertRaisesRegex(RuntimeError, 'changed during projection upgrade'):
                upgrade_cluster_map_projections(db, SimpleNamespace(), 'run')

    def test_missing_stored_vectors_never_trigger_an_encoder_or_map_write(self):
        """A missing vector fails the upgrade without manufacturing embeddings or changing the map."""
        from unittest.mock import patch

        from test_graph_clustering import _params
        from trend_processor.cluster_map_admin import upgrade_cluster_map_projections
        db = MagicMock()
        db.__getitem__.return_value.find_one.side_effect = [
            {'projection': 'pca_2d', 'points': [{'document_id': 'd'}]}, {'parameters': _params().model_dump()}]
        db.__getitem__.return_value.find.return_value = [{'identity_key': 'stored'}]
        with patch('trend_processor.cluster_map_admin.load_matrix', side_effect=ValueError('stored vector missing')), \
             patch('trend_processor.cluster_map_admin.require_embedding') as default_encoder:
            with self.assertRaisesRegex(ValueError, 'stored vector missing'):
                upgrade_cluster_map_projections(db, SimpleNamespace(), 'run')
            default_encoder.assert_not_called()
        db.__getitem__.return_value.update_one.assert_not_called()
