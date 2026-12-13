import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from resourcedownload import BrushTaskConfig, ResourceDownload


class BrushSchedulingTests(unittest.TestCase):
    def make_plugin(self):
        plugin = ResourceDownload.__new__(ResourceDownload)
        task = BrushTaskConfig({"id": "task-1", "name": "test", "enabled": True})
        plugin._enabled = True
        plugin._task_context = threading.local()
        plugin._task_configs = {task.id: task}
        plugin._task_locks = {task.id: threading.Lock()}
        plugin._brush_pending_lock = threading.Lock()
        plugin._brush_pending = set()
        plugin._brush_pending_counts = {}
        plugin._brush_lock = threading.Lock()
        plugin._runtime_lock = threading.Lock()
        plugin._runtime = {task.id: {"state": "idle", "operation": None, "last_error": None}}
        plugin.run_reports = []
        plugin._append_run = lambda _task_id, report: plugin.run_reports.append(dict(report))
        plugin._refresh_scheduler = lambda: None
        return plugin, task

    def test_busy_refresh_is_coalesced_and_run_after_current_refresh(self):
        plugin, task = self.make_plugin()
        started = threading.Event()
        continue_first = threading.Event()
        calls = []

        def run_brush(_task, report):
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

    def test_site_query_records_method_duration_and_result_count(self):
        plugin, task = self.make_plugin()
        plugin._task_context.task_id = task.id
        report = {}
        site = SimpleNamespace(name="Example", domain="example.org")
        with patch("resourcedownload.TorrentsChain") as chain:
            chain.return_value.browse.return_value = []
            plugin._ResourceDownload__brush_site_torrents(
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

        def run_brush(_task, report):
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


if __name__ == "__main__":
    unittest.main()
