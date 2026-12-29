import tempfile
import time
import unittest
import importlib.util
from pathlib import Path
from types import SimpleNamespace

STORE_PATH = Path(__file__).resolve().parents[1] / "brush_candidate_store.py"
STORE_SPEC = importlib.util.spec_from_file_location("brush_candidate_store", STORE_PATH)
STORE_MODULE = importlib.util.module_from_spec(STORE_SPEC)
STORE_SPEC.loader.exec_module(STORE_MODULE)
BrushCandidateStore = STORE_MODULE.BrushCandidateStore
normalize_candidate = STORE_MODULE.normalize_candidate


class BrushCandidateStoreTests(unittest.TestCase):
    def test_normalize_candidate_accepts_dict_and_model_like_values(self):
        class Torrent:
            def __init__(self, title, size=0):
                self.title = title
                self.size = size

        class AlternateModel:
            def __init__(self):
                self.title = "from-attributes"
                self.size = 42

        self.assertEqual(normalize_candidate({"title": "from-dict", "size": 10}, Torrent).title, "from-dict")
        self.assertEqual(normalize_candidate(AlternateModel(), Torrent).title, "from-attributes")
        self.assertIsNone(normalize_candidate(object(), Torrent))

    def test_pending_candidates_survive_reopen_and_keep_first_discovery_time(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidates.sqlite3"
            store = BrushCandidateStore(path)
            first_seen = time.time() - 120
            store.upsert("task", [("old", {"title": "old"}, first_seen)])
            store.upsert("task", [("old", {"title": "updated"}, time.time())])

            restored = BrushCandidateStore(path).load("task")

            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0][0], "old")
            self.assertEqual(restored[0][1], {"title": "updated"})
            self.assertEqual(restored[0][2], first_seen)

    def test_retain_removes_processed_candidates_and_preserves_deferred_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            store = BrushCandidateStore(Path(directory) / "candidates.sqlite3")
            old_time = time.time() - 300
            store.upsert("task", [
                ("done", {"title": "done"}, old_time),
                ("deferred", {"title": "deferred"}, old_time + 1),
            ])

            store.retain("task", [("deferred", {"title": "deferred"}, old_time + 1)])

            self.assertEqual(
                store.load("task"),
                [("deferred", {"title": "deferred"}, old_time + 1)],
            )

    def test_task_cleanup_is_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            store = BrushCandidateStore(Path(directory) / "candidates.sqlite3")
            store.upsert("one", [("candidate", {"title": "one"}, time.time())])
            store.upsert("two", [("candidate", {"title": "two"}, time.time())])

            store.clear_task("one")

            self.assertEqual(store.load("one"), [])
            self.assertEqual(store.load("two")[0][1], {"title": "two"})

    def test_rss_watermark_survives_store_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidates.sqlite3"
            store = BrushCandidateStore(path)
            state = {
                "newest_key": "page:https://example.org/torrent/2",
                "newest_pubdate": "2026-12-29T12:00:00+00:00",
                "last_browse_at": time.time(),
            }
            store.save_rss_state("42:example.org", state)

            restored = BrushCandidateStore(path).load_rss_state("42:example.org")

            self.assertEqual(restored, state)

    def test_overflow_keeps_oldest_and_newest_candidates_and_reports_count(self):
        with tempfile.TemporaryDirectory() as directory:
            store = BrushCandidateStore(Path(directory) / "candidates.sqlite3")
            start = time.time() - 10
            dropped = store.upsert(
                "task",
                [(str(index), {"title": str(index)}, start + index) for index in range(7)],
                max_rows=4,
            )

            rows = store.load("task")

            self.assertEqual(dropped, 3)
            self.assertEqual([row[0] for row in rows], ["0", "1", "5", "6"])


if __name__ == "__main__":
    unittest.main()
