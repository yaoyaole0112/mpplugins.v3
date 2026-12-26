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

    def test_candidate_turns_allow_waiting_site_to_run_between_candidates(self):
        plugin, first_task = self.make_plugin()
        second_task = BrushTaskConfig({"id": "task-2", "name": "second", "enabled": True})
        plugin._task_configs[second_task.id] = second_task
        plugin._task_locks[second_task.id] = threading.Lock()
        first_entered = threading.Event()
        release_first = threading.Event()
        trace = []
        trace_lock = threading.Lock()

        def run_brush(task, _report, *, torrents, **_kwargs):
            title = torrents[0].title
            with trace_lock:
                trace.append((task.id, title))
                is_first_turn = len(trace) == 1
            if is_first_turn:
                first_entered.set()
                self.assertTrue(release_first.wait(2))

        plugin._run_brush = run_brush
        first_context = {
            "site": SimpleNamespace(name="first"),
            "torrents": [SimpleNamespace(title=f"first-{index}", pubdate=str(index)) for index in (3, 2, 1)],
            "policy_synced": False,
        }
        second_context = {
            "site": SimpleNamespace(name="second"),
            "torrents": [SimpleNamespace(title=f"second-{index}", pubdate=str(index)) for index in (3, 2, 1)],
            "policy_synced": False,
        }
        first = threading.Thread(
            target=plugin._run_brush_fair,
            args=(first_task, plugin._new_run_report("brush"), first_context),
        )
        second = threading.Thread(
            target=plugin._run_brush_fair,
            args=(second_task, plugin._new_run_report("brush"), second_context),
        )
        first.start()
        self.assertTrue(first_entered.wait(2))
        second.start()
        with plugin._brush_turn_condition:
            deadline = time.monotonic() + 2
            while plugin._brush_next_turn < 2 and time.monotonic() < deadline:
                plugin._brush_turn_condition.wait(0.01)
        release_first.set()
        first.join(3)
        second.join(3)

        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(
            [title for _task_id, title in trace],
            ["first-3", "second-3", "first-2", "second-2", "first-1", "second-1"],
        )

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
