import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

from resourceflow import BrushTaskConfig, ResourceFlow


class BrushSchedulingTests(unittest.TestCase):
    def make_plugin(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        task = BrushTaskConfig({"id": "task-1", "name": "test", "enabled": True})
        plugin._enabled = True
        plugin._task_context = threading.local()
        plugin._task_configs = {task.id: task}
        plugin._task_locks = {task.id: threading.Lock()}
        plugin._brush_pending_lock = threading.Lock()
        plugin._brush_pending = set()
        plugin._brush_pending_counts = {}
        plugin._brush_lock = threading.Lock()
        plugin._brush_turn_condition = threading.Condition()
        plugin._brush_next_turn = 0
        plugin._brush_serving_turn = 0
        plugin._site_search_slots = threading.BoundedSemaphore(value=2)
        plugin._runtime_lock = threading.Lock()
        plugin._runtime = {task.id: {"state": "idle", "operation": None, "last_error": None}}
        plugin.run_reports = []
        plugin._append_run = lambda _task_id, report: plugin.run_reports.append(dict(report))
        plugin._refresh_scheduler = lambda: None
        plugin._prepare_brush_search = lambda _task, _report: {
            "site": SimpleNamespace(name="Example", domain="example.org"),
            "torrents": [],
            "policy_synced": False,
        }
        return plugin, task

    def test_busy_refresh_is_coalesced_and_run_after_current_refresh(self):
        plugin, task = self.make_plugin()
        started = threading.Event()
        continue_first = threading.Event()
        calls = []

        def run_brush(_task, report, **_kwargs):
            calls.append(report)
            if len(calls) == 1:
                started.set()
                self.assertTrue(continue_first.wait(2))
            report["result"] = "completed"

        plugin._run_brush = run_brush
        worker = threading.Thread(target=plugin.brush, args=(task.id,))
        worker.start()
        self.assertTrue(started.wait(2))

        plugin.brush(task.id)
        plugin.brush(task.id)
        self.assertEqual(plugin._brush_pending, {task.id})

        continue_first.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(calls), 2)
        self.assertEqual([row["rerun_index"] for row in plugin.run_reports], [0, 1])
        self.assertEqual(plugin.run_reports[1]["coalesced_refresh_requests"], 2)
        self.assertTrue(all("global_queue_seconds" in row for row in plugin.run_reports))
        self.assertTrue(all("duration_seconds" in row for row in plugin.run_reports))
        self.assertFalse(plugin._task_locks[task.id].locked())

    def test_site_candidates_are_processed_as_one_batch(self):
        plugin, task = self.make_plugin()
        torrents = [SimpleNamespace(title=f"candidate-{index}") for index in range(3)]
        plugin._prepare_brush_search = lambda _task, _report: {
            "site": SimpleNamespace(name="Example", domain="example.org"),
            "torrents": torrents,
            "policy_synced": False,
        }
        calls = []
        plugin._run_brush = lambda _task, _report, **kwargs: calls.append(kwargs["torrents"])

        plugin.brush(task.id)

        self.assertEqual(calls, [torrents])

    def test_old_candidates_are_advanced_after_one_fresh_candidate(self):
        plugin, _task = self.make_plugin()
        plugin.BRUSH_CANDIDATE_FAIRNESS_SECONDS = 180
        now = time.time()
        fresh = SimpleNamespace(title="fresh", pubdate="2026-12-29")
        old_a = SimpleNamespace(title="old-a", pubdate="2026-12-01")
        old_b = SimpleNamespace(title="old-b", pubdate="2026-12-02")
        discovery = {
            plugin._brush_candidate_store_key(fresh): now,
            plugin._brush_candidate_store_key(old_a): now - 400,
            plugin._brush_candidate_store_key(old_b): now - 300,
        }

        ordered = plugin._prioritize_brush_candidates([old_b, fresh, old_a], discovery)

        self.assertEqual([item.title for item in ordered], ["fresh", "old-a", "old-b"])

    def test_empty_rss_falls_back_to_browse_and_records_diagnostics(self):
        plugin, task = self.make_plugin()
        task.rss_support = True
        plugin._site_search_slots = threading.BoundedSemaphore(value=1)
        plugin._shared_download_gate = lambda _task: True
        plugin._validate_task_reference = lambda _task: True
        plugin.downloader = object()
        plugin._is_current_time_in_range = lambda _task: True
        plugin._shared_participates = lambda _task: False
        plugin._merge_brush_candidates = lambda first, second: list(first) + list(second)
        site = SimpleNamespace(name="Example", domain="example.org")
        browse_row = SimpleNamespace(title="browse")

        with patch("resourceflow.SiteOper") as site_oper, patch("resourceflow.TorrentsChain") as chain:
            site_oper.return_value.get.return_value = site
            chain.return_value.rss.return_value = []
            chain.return_value.browse.return_value = [browse_row]

            result = plugin._prepare_brush_search(task, {})

        self.assertEqual(result["torrents"], [browse_row])
        self.assertEqual(result["site"].name, "Example")
        chain.return_value.rss.assert_called_once_with(domain="example.org")
        chain.return_value.browse.assert_called_once_with(domain="example.org")

    def test_nonempty_rss_does_not_fetch_or_merge_browse_results(self):
        plugin, task = self.make_plugin()
        task.rss_support = True
        plugin._site_search_slots = threading.BoundedSemaphore(value=1)
        plugin._shared_download_gate = lambda _task: True
        plugin._validate_task_reference = lambda _task: True
        plugin.downloader = object()
        plugin._is_current_time_in_range = lambda _task: True
        plugin._shared_participates = lambda _task: False
        plugin._merge_brush_candidates = lambda *_args: self.fail("RSS-only results must not be merged")
        site = SimpleNamespace(name="Example", domain="example.org")
        rss_rows = [SimpleNamespace(title=f"rss-{index}") for index in range(80)]

        with patch("resourceflow.SiteOper") as site_oper, patch("resourceflow.TorrentsChain") as chain:
            site_oper.return_value.get.return_value = site
            chain.return_value.rss.return_value = rss_rows

            result = plugin._prepare_brush_search(task, {})

        self.assertEqual(result["torrents"], rss_rows)
        chain.return_value.rss.assert_called_once_with(domain="example.org")
        chain.return_value.browse.assert_not_called()

    def test_site_query_records_method_duration_and_result_count(self):
        plugin, task = self.make_plugin()
        plugin._task_context.task_id = task.id
        report = {}
        site = SimpleNamespace(name="Example", domain="example.org")
        with patch("resourceflow.TorrentsChain") as chain:
            chain.return_value.browse.return_value = []
            plugin._ResourceFlow__brush_site_torrents(
                site, {}, {}, set(), report, 0,
            )

        self.assertEqual(report["site_search_method"], "browse")
        self.assertTrue(report["site_search_success"])
        self.assertEqual(report["site_result_count"], 0)
        self.assertGreaterEqual(report["site_search_seconds"], 0)
        chain.return_value.browse.assert_called_once_with(domain="example.org")

    def test_refresh_requested_during_check_runs_after_check_releases_lock(self):
        plugin, task = self.make_plugin()
        check_started = threading.Event()
        continue_check = threading.Event()
        brush_calls = []

        def run_check(_task, report):
            check_started.set()
            self.assertTrue(continue_check.wait(2))
            report["result"] = "completed"

        def run_brush(_task, report, **_kwargs):
            brush_calls.append(report)
            report["result"] = "completed"

        plugin._run_check = run_check
        plugin._run_brush = run_brush
        plugin._global_dynamic_delete_enabled = lambda: False
        worker = threading.Thread(target=plugin.check, args=(task.id,))
        worker.start()
        self.assertTrue(check_started.wait(2))

        plugin.brush(task.id)
        continue_check.set()
        worker.join(3)

        self.assertFalse(worker.is_alive())
        self.assertEqual(len(brush_calls), 1)
        self.assertEqual(plugin._brush_pending_counts, {})
        self.assertFalse(plugin._task_locks[task.id].locked())

    def test_global_processing_turns_are_fifo_and_exclusive(self):
        plugin, _ = self.make_plugin()
        plugin._brush_lock.acquire()
        entered = []

        def take_turn(number):
            with plugin._brush_processing_scope():
                entered.append(number)
                threading.Event().wait(0.02)

        first = threading.Thread(target=take_turn, args=(1,))
        second = threading.Thread(target=take_turn, args=(2,))
        first.start()
        with plugin._brush_turn_condition:
            while plugin._brush_next_turn < 1:
                plugin._brush_turn_condition.wait(0.01)
        second.start()
        with plugin._brush_turn_condition:
            while plugin._brush_next_turn < 2:
                plugin._brush_turn_condition.wait(0.01)
        plugin._brush_lock.release()
        first.join(2)
        second.join(2)

        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(entered, [1, 2])
        self.assertFalse(plugin._brush_lock.locked())

    def test_site_searches_are_bounded_and_report_queue_time(self):
        plugin, task = self.make_plugin()
        del plugin._prepare_brush_search
        plugin._shared_download_gate = lambda _task: True
        plugin._validate_task_reference = lambda _task: True
        plugin._is_current_time_in_range = lambda _task: True
        plugin._shared_participates = lambda _task: False
        active = 0
        peak_active = 0
        state_lock = threading.Lock()

        def browse(**_kwargs):
            nonlocal active, peak_active
            with state_lock:
                active += 1
                peak_active = max(peak_active, active)
            time.sleep(0.04)
            with state_lock:
                active -= 1
            return []

        reports = [{} for _ in range(4)]
        results = []
        with (
            patch("resourceflow.SiteOper") as site_oper,
            patch("resourceflow.TorrentsChain") as chain,
            patch.object(ResourceFlow, "downloader", new_callable=PropertyMock, return_value=object()),
        ):
            site_oper.return_value.get.return_value = SimpleNamespace(
                name="Example", domain="example.org"
            )
            chain.return_value.browse.side_effect = browse

            def search(report):
                with plugin._task_scope(task.id):
                    results.append(plugin._prepare_brush_search(task, report))

            workers = [
                threading.Thread(target=search, args=(report,))
                for report in reports
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(2)
                self.assertFalse(worker.is_alive())

        self.assertLessEqual(peak_active, 2)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(row["site_search_success"] for row in reports))
        self.assertTrue(all("site_search_queue_seconds" in row for row in reports))
        self.assertTrue(any(row["site_search_queue_seconds"] > 0 for row in reports))


if __name__ == "__main__":
    unittest.main()
