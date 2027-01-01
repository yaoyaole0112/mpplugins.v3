import errno
import importlib.util
import json
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


class Ed2kTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        modules = {name: types.ModuleType(name) for name in ("app", "app.log", "app.plugins")}
        modules["app"].__path__ = []
        modules["app.log"].logger = Mock()
        modules["app.plugins"]._PluginBase = type("PluginBase", (), {})
        modules["app.sdk"] = types.ModuleType("app.sdk")
        modules["app.sdk.events"] = types.ModuleType("app.sdk.events")
        modules["app.sdk.events"].eventmanager = types.SimpleNamespace(register=lambda event: lambda handler: handler)
        modules["app.schemas"] = types.ModuleType("app.schemas")
        modules["app.schemas.types"] = types.ModuleType("app.schemas.types")
        modules["app.schemas.types"].EventType = types.SimpleNamespace(TransferComplete="transfer.complete")
        plugin_path = Path(__file__).resolve().parents[1] / "__init__.py"
        spec = importlib.util.spec_from_file_location("ed2k_test_plugin", plugin_path)
        cls.module = importlib.util.module_from_spec(spec)
        modules["ed2k_test_plugin"] = cls.module
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(cls.module)
            cls.cloud_module = sys.modules["ed2k_test_plugin.cloud_storage"]
            cls.upload_module = sys.modules["ed2k_test_plugin.local_upload"]
            cls.adapter_module = sys.modules["ed2k_test_plugin.upload_adapter"]
            cls.module.cloud_storage = cls.cloud_module

    def setUp(self):
        module_patch = patch.dict(sys.modules, {"ed2k_test_plugin": self.module, "ed2k_test_plugin.cloud_storage": self.cloud_module,
                                              "ed2k_test_plugin.local_upload": self.upload_module,
                                              "ed2k_test_plugin.upload_adapter": self.adapter_module})
        module_patch.start()
        self.addCleanup(module_patch.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.folder = self.root / "media"
        self.folder.mkdir()
        self.plugin = self.module.Ed2kFolderWatcher()
        self.plugin.get_data_path = lambda: self.root / "data"
        self.plugin.update_config = Mock()
        self.plugin.init_plugin({"folder": str(self.folder), "min_age": 0})
        self.addCleanup(self.plugin.stop_service)

    def create(self, name="test.bin", data=b"hello"):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def test_telegram_aggregate_key_groups_same_show_and_season_only(self):
        key = self.module.telegram_aggregate_key
        self.assertEqual(key("美国谍梦(2013)(tmdbid=46533).S06E07.mkv"), key("美国谍梦(2013)(tmdbid=46533).S06E08.mkv"))
        self.assertNotEqual(key("美国谍梦(2013)(tmdbid=46533).S06E07.mkv"), key("美国谍梦(2013)(tmdbid=46533).S05E07.mkv"))
        self.assertNotEqual(key("美国谍梦.S06E07.mkv"), key("继承之战.S06E07.mkv"))
        self.assertIsNone(key("电影.mkv"))

    def test_telegram_delay_applies_to_regular_and_ordinary_upload_delivery(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = False
        self.plugin._telegram_forward_delay = 45
        self.assertTrue(self.plugin._needs_deferred_forward({"upload_kind": "instant"}))
        self.plugin._orphan_telegram_forward_delay = 0
        self.plugin._ordinary_upload_telegram_enabled = False
        self.assertTrue(self.plugin._needs_deferred_forward({"upload_kind": "ordinary"}))
        self.plugin._ordinary_upload_telegram_enabled = True
        self.plugin._orphan_telegram_forward_delay = 20
        self.assertTrue(self.plugin._needs_deferred_forward({"upload_kind": "ordinary"}))
        self.assertEqual(self.plugin._batch_delivery_delay(("__single__", "item")), 45)
        self.plugin._telegram_enabled = False
        self.assertEqual(self.plugin._batch_delivery_delay(("__single__", "item")), 0)
        self.assertEqual(
            self.plugin._batch_delivery_delay(("__single__", "item"), ordinary_delivery=True),
            20,
        )
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 120
        self.assertEqual(self.plugin._batch_delivery_delay(("show", 1)), 120)

    def test_link_and_orphan_forward_delays_are_recorded_independently(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = False
        self.plugin._telegram_forward_delay = 30
        self.plugin._ordinary_upload_telegram_enabled = True
        self.plugin._orphan_telegram_forward_delay = 90
        record = {"upload_kind": "ordinary"}
        self.assertEqual(self.plugin._remember_forward_delay(record), 30)
        self.assertEqual(record["telegram_forward_delay_seconds"], 30)
        self.assertEqual(record["ordinary_upload_telegram_forward_delay_seconds"], 90)

    def test_zero_link_delay_is_not_blocked_by_orphan_delay(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = False
        self.plugin._telegram_forward_delay = 0
        self.plugin._orphan_telegram_forward_delay = 1200
        self.assertEqual(
            self.plugin._batch_delivery_delay(("__single__", "item"), ordinary_delivery=True),
            0,
        )
        self.plugin._telegram_forward_delay = 30
        self.assertEqual(
            self.plugin._batch_delivery_delay(("__single__", "item"), ordinary_delivery=True),
            30,
        )
        self.plugin._telegram_enabled = False
        self.assertEqual(
            self.plugin._batch_delivery_delay(("__single__", "item"), ordinary_delivery=True),
            1200,
        )

    def test_instant_orphan_forward_uses_enable_time_watermark(self):
        self.plugin._instant_upload_telegram_enabled = True
        self.plugin._instant_upload_forward_since = 200
        self.assertFalse(self.plugin._orphan_delivery_enabled({
            "upload_kind": "instant", "generated_at": 199,
        }))
        self.assertTrue(self.plugin._orphan_delivery_enabled({
            "upload_kind": "instant", "generated_at": 200,
        }))
        self.assertFalse(self.plugin._orphan_delivery_enabled({
            "upload_kind": "instant",
        }))

    def test_media_kind_is_conservative_and_episode_markers_win(self):
        classify = self.module.media_kind
        for name in ("剧.S01E02.mkv", "综艺.EP05.mkv", "综艺.20261109.mkv", "动画 - 12.mkv", "剧.第十二集.mkv"):
            self.assertEqual(classify(name, f"/Movies/{name}"), "series", name)
        self.assertEqual(classify("电影(2026).mkv", "/影视/电影/电影(2026).mkv"), "movie")
        self.assertEqual(classify("未命名.mkv", "/影视/动漫/未命名.mkv"), "series")
        self.assertEqual(classify("未知.mkv", "/media/未知.mkv"), "unknown")

    def test_parallel_setting_defaults_and_persists_through_config_save(self):
        self.assertTrue(self.plugin._movie_series_parallel)

    def test_completed_local_file_is_not_requeued_on_repeated_scans(self):
        path = self.create(data=b"a completed file")
        self.plugin._process_file(path)
        for _ in range(2):
            self.plugin.scan()
        self.assertEqual(self.plugin._pending, {})

    def test_transfer_complete_is_dispatched_to_each_running_plugin_instance(self):
        clone = self.module.Ed2kFolderWatcher()
        self.plugin.on_local_upload_transfer = Mock()
        clone.on_local_upload_transfer = Mock()
        event = object()

        with patch.object(self.module, "_running_ed2k_instances", return_value=(self.plugin, clone)):
            self.module._dispatch_transfer_complete(event)

        self.plugin.on_local_upload_transfer.assert_called_once_with(event)
        clone.on_local_upload_transfer.assert_called_once_with(event)

    def test_on_local_upload_transfer_propagates_acceptance(self):
        event = object()
        self.plugin._on_local_upload_transfer = Mock(return_value=True)
        self.assertTrue(self.plugin.on_local_upload_transfer(event))
        self.plugin._on_local_upload_transfer.assert_called_once_with(event)

    def test_relevant_transfer_event_without_running_plugin_raises_for_outbox_retry(self):
        event = types.SimpleNamespace(event_data={
            "fileitem": {"storage": "local", "path": str(self.create())},
            "transferinfo": {
                "success": True,
                "target_item": {"storage": "115网盘Plus", "type": "file"},
            },
        })
        with patch.object(self.module, "_running_ed2k_instances", return_value=()):
            with self.assertRaisesRegex(RuntimeError, "尚未被.*持久接收"):
                self.module._dispatch_transfer_complete(event)

    def test_irrelevant_transfer_event_without_running_plugin_is_ignored(self):
        event = types.SimpleNamespace(event_data={
            "fileitem": {"storage": "local", "path": str(self.create())},
            "transferinfo": {
                "success": True,
                "target_item": {"storage": "CloudDrive储存", "type": "file"},
            },
        })
        with patch.object(self.module, "_running_ed2k_instances", return_value=()):
            self.module._dispatch_transfer_complete(event)

    def test_model_payload_transfer_event_without_running_plugin_raises_for_outbox_retry(self):
        class Payload:
            def __init__(self, **values):
                self.values = values

            def model_dump(self, mode=None):
                return self.values

        event = types.SimpleNamespace(event_data={
            "fileitem": Payload(storage="local", path=str(self.create())),
            "transferinfo": Payload(
                success=True,
                target_item=Payload(storage="115网盘Plus", type="file"),
            ),
        })
        with patch.object(self.module, "_running_ed2k_instances", return_value=()):
            with self.assertRaisesRegex(RuntimeError, "尚未被.*持久接收"):
                self.module._dispatch_transfer_complete(event)

    def test_running_instances_include_same_named_class_from_clone_module(self):
        clone_class = type("Ed2kFolderWatcher", (), {})
        clone = clone_class()
        other = object()
        manager = types.SimpleNamespace(running_plugins={
            "main": self.plugin,
            "clone": clone,
            "other": other,
        })

        with patch.dict(
            sys.modules,
            {"app.runtime": types.ModuleType("app.runtime"),
             "app.runtime.extensions": types.ModuleType("app.runtime.extensions"),
             "app.runtime.extensions.plugin": types.ModuleType("app.runtime.extensions.plugin"),
             "app.runtime.extensions.plugin.manager": types.SimpleNamespace(
                 PluginManager=types.SimpleNamespace(get_existing_instance=lambda: manager)
             )},
        ):
            instances = self.module._running_ed2k_instances()

        self.assertEqual(instances, (self.plugin, clone))

    def test_atomic_write_retries_stale_file_handle(self):
        target = self.root / "data" / "records.json"
        original_replace = self.module.os.replace
        attempts = 0

        def replace_with_transient_stale_handle(source, destination):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError(errno.ESTALE, "stale file handle")
            return original_replace(source, destination)

        with patch.object(self.module.os, "replace", side_effect=replace_with_transient_stale_handle), \
                patch.object(self.module.time, "sleep"):
            self.module.Ed2kFolderWatcher._atomic_write(target, '{"ok": true}')
        self.assertEqual(target.read_text(), '{"ok": true}')
        self.assertEqual(attempts, 2)

    def test_delivery_dedup_normalizes_ed2k_hash_case_without_merging_renames(self):
        module_path = Path(__file__).resolve().parents[1] / "telegram_delivery.py"
        spec = importlib.util.spec_from_file_location("telegram_delivery_digest_test", module_path)
        delivery_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(delivery_module)
        original = {"link": "ed2k://|file|old-name.mkv|123|abcdef0123456789abcdef0123456789|/"}
        case_variant = {"link": "ed2k://|file|old-name.mkv|123|ABCDEF0123456789ABCDEF0123456789|/"}
        renamed = {"link": "ed2k://|file|new-name.mkv|123|abcdef0123456789abcdef0123456789|/"}
        self.assertEqual(
            delivery_module.TelegramDeliveryStore.digest(original),
            delivery_module.TelegramDeliveryStore.digest(case_variant),
        )
        self.assertNotEqual(
            delivery_module.TelegramDeliveryStore.legacy_digest(original),
            delivery_module.TelegramDeliveryStore.legacy_digest(case_variant),
        )
        self.assertNotEqual(
            delivery_module.TelegramDeliveryStore.digest(original),
            delivery_module.TelegramDeliveryStore.digest(renamed),
        )

    def test_completed_local_file_remains_eligible_for_new_delivery_or_delete(self):
        path = self.create(data=b"a completed file")
        self.plugin._process_file(path)
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@new-target"
        self.plugin._queue_event(path)
        self.assertIn(str(path), self.plugin._pending)
        self.plugin._pending.clear()
        self.plugin._telegram_enabled = False
        self.plugin._local_delete_source = True
        self.plugin._queue_event(path)
        self.assertIn(str(path), self.plugin._pending)
        for enabled in (False, True):
            self.plugin.init_plugin({"folder": str(self.folder), "movie_series_parallel": enabled})
            self.assertIs(self.plugin._movie_series_parallel, enabled)
            self.plugin._save_config()
            self.assertIs(self.plugin.update_config.call_args.args[0]["movie_series_parallel"], enabled)
            form, defaults = self.plugin.get_form()
            self.assertIs(defaults["movie_series_parallel"], enabled)
            models = [entry.get("props", {}).get("model") for entry in form[0]["content"]]
            for name in ("enabled", "output_enabled", "include_subdirectories", "movie_series_parallel"):
                self.assertLess(models.index(name), models.index("local_delete_source"))
        self.plugin.init_plugin({"folder": str(self.folder)})
        self.assertTrue(self.plugin._movie_series_parallel)

    def test_legacy_unified_delete_switch_does_not_enable_independent_deletion(self):
        self.plugin.init_plugin({"folder": str(self.folder), "delete_source": True})
        self.assertFalse(self.plugin._local_delete_source)
        self.assertFalse(self.plugin._local_upload_delete_source)
        self.assertFalse(self.plugin._local_upload_delete_cloud_copy)
        self.assertFalse(self.plugin._cloud_delete_source)

    def test_legacy_standalone_cloud_authorization_does_not_enable_deletion(self):
        self.plugin.init_plugin({"cloud_delete_enabled": True, "cloud_delete_source": False})
        self.assertFalse(self.plugin._cloud_delete_enabled)

    def test_parallel_disabled_serializes_all_local_and_cloud_combinations(self):
        for index, (movie_cloud, episode_cloud) in enumerate(((False, False), (True, True), (True, False), (False, True))):
            with self.subTest(movie_cloud=movie_cloud, episode_cloud=episode_cloud):
                movie, episode, storage = self.start_cloud_worker(movie_series_parallel=False)
                self.plugin._local_delete_source = False
                self.plugin._telegram_enabled = False
                movie_name = f"电影(2026)(tmdbid={1000 + index}).mkv"
                episode_name = f"show{index}.S01E01.mkv"
                movie = {**movie, "fileid": f"movie-{index}", "name": movie_name, "path": f"/cloud-test/{movie_name}"}
                episode = {**episode, "fileid": f"episode-{index}", "name": episode_name, "path": f"/cloud-test/{episode_name}"}
                local_movie = self.create(movie_name)
                local_episode = self.create(episode_name)
                movie_started = threading.Event()
                episode_started = threading.Event()
                release_movie = threading.Event()
                hash_threads = []
                def calculate(is_movie):
                    hash_threads.append(threading.get_ident())
                    if is_movie:
                        movie_started.set()
                        if not release_movie.wait(timeout=10):
                            raise TimeoutError("serial test did not release")
                    else:
                        episode_started.set()
                    return "a" * 32
                def local_hash(path, *args, **kwargs):
                    return calculate(path == local_movie)
                def cloud_hash(reader, item, *args, **kwargs):
                    return calculate(item["fileid"] == movie["fileid"])
                movie_key = self.cloud_module.record_key(movie) if movie_cloud else str(local_movie)
                episode_key = self.cloud_module.record_key(episode) if episode_cloud else str(local_episode)
                with patch.object(self.module, "ed2k_hash", side_effect=local_hash), \
                        patch.object(self.cloud_module, "hash_remote", side_effect=cloud_hash):
                    try:
                        if movie_cloud:
                            self.plugin._queue_cloud_file(movie)
                        else:
                            self.plugin._queue_event(local_movie, delay=0)
                        self.assertTrue(movie_started.wait(timeout=5))
                        if episode_cloud:
                            self.plugin._queue_cloud_file(episode)
                        else:
                            self.plugin._queue_event(local_episode, delay=0)
                        self.assertFalse(episode_started.wait(timeout=0.2))
                        self.assertIsNone(self.plugin._movie_hash_job)
                        self.assertIsNone(self.plugin._movie_hash_thread)
                        release_movie.set()
                        self.wait_for(lambda: (self.root / "data" / "records.json").exists()
                                      and {movie_key, episode_key}.issubset(self.records()))
                        self.assertTrue(episode_started.is_set())
                        self.assertEqual(hash_threads, [self.plugin._worker.ident] * 2)
                    finally:
                        release_movie.set()
                        self.plugin.stop_service()

    def test_local_movie_hash_allows_episode_and_preserves_both_records(self):
        movies = self.folder / "Movies"
        movies.mkdir()
        movie = movies / "电影.mkv"
        movie.write_bytes(b"movie")
        episode = self.create("剧.S01E01.mkv", b"episode")
        movie_started = threading.Event()
        episode_done = threading.Event()
        release_movie = threading.Event()
        original_hash = self.module.ed2k_hash
        def calculate(path, *args, **kwargs):
            if path == movie:
                movie_started.set()
                if not release_movie.wait(timeout=10):
                    raise TimeoutError("movie test did not release")
            result = original_hash(path, *args, **kwargs)
            if path == episode:
                episode_done.set()
            return result
        self.plugin.init_plugin({"enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0})
        with patch.object(self.module, "ed2k_hash", side_effect=calculate):
            try:
                self.plugin._queue_event(movie, delay=0)
                self.assertTrue(movie_started.wait(timeout=5))
                self.plugin._queue_event(episode, delay=0)
                self.assertTrue(episode_done.wait(timeout=5), "episode was blocked by the movie")
                self.wait_for(lambda: (self.root / "data" / "records.json").exists() and str(episode) in self.records())
                self.assertNotIn(str(movie), self.records())
                release_movie.set()
                self.wait_for(lambda: str(movie) in self.records())
                self.assertEqual(len(self.records()), 2)
            finally:
                release_movie.set()
                self.plugin.stop_service()

    def test_cancel_local_task_persists_across_scan_and_restart(self):
        path = self.create("cancel.S01E01.mkv")
        self.plugin._queue_event(path, delay=0)
        task = self.plugin._progress_snapshot()["items"][0]
        self.assertTrue(task["can_cancel"])
        self.assertTrue(self.plugin.cancel_task(task["id"])["ok"])
        self.assertNotIn(str(path), self.plugin._pending)
        self.plugin.scan(retry_failed=True)
        self.assertNotIn(str(path), self.plugin._pending)
        self.plugin.init_plugin({"folder": str(self.folder), "min_age": 0})
        self.plugin._queue_event(path, delay=0)
        with patch.object(self.module, "ed2k_hash") as hashing:
            self.plugin._process_file(path)
        hashing.assert_not_called()
        self.assertNotIn(str(path), self.plugin._pending)
        self.assertTrue(path.exists())
        path.write_bytes(b"changed identity")
        self.plugin._queue_event(path, delay=0)
        self.assertIn(str(path), self.plugin._pending)

    def test_cancel_cloud_task_ignores_pickcode_changes_but_accepts_new_content(self):
        item, storage = self.cloud_fixture()
        key = self.cloud_module.record_key(item)
        self.plugin._queue_cloud_file(item)
        task = self.plugin._progress_snapshot()["items"][0]
        self.assertTrue(self.plugin.cancel_task(task["id"])["ok"])
        self.assertFalse(self.plugin._queue_cloud_file({**item, "pickcode": "new-token"}))
        with patch.object(self.cloud_module, "hash_remote") as hashing:
            self.plugin._process_cloud_file(item)
        hashing.assert_not_called()
        self.assertEqual(self.plugin._cloud_item_skip_reason(item), "用户已取消任务")
        self.assertNotIn(key, self.plugin._pending)
        self.assertTrue(self.plugin._queue_cloud_file({**item, "size": 10}))

    def test_cancel_failure_or_stale_id_keeps_queue_intact(self):
        path = self.create("cancel.S01E01.mkv")
        self.plugin._queue_event(path, delay=0)
        old_id = self.plugin._progress_snapshot()["items"][0]["id"]
        path.write_bytes(b"changed")
        self.plugin._queue_event(path, delay=0)
        self.assertFalse(self.plugin.cancel_task(old_id)["ok"])
        new_id = self.plugin._progress_snapshot()["items"][0]["id"]
        with patch.object(self.plugin, "_atomic_write", side_effect=OSError("disk full")):
            self.assertFalse(self.plugin.cancel_task(new_id)["ok"])
        self.assertIn(str(path), self.plugin._pending)
        self.assertNotIn(str(path), self.plugin._cancelled_tasks)
        self.plugin._active_work_key = str(path)
        self.assertFalse(self.plugin.cancel_task(new_id)["ok"])
        self.plugin._active_work_key = None

    def test_cancelled_member_unblocks_its_aggregate_group_without_delivery(self):
        path = self.create("show.S01E02.mkv")
        self.plugin._telegram_aggregate = True
        batch_id = self.plugin._new_batch("cancel-group")
        self.plugin._queue_event(path, delay=0, batch_id=batch_id)
        task = self.plugin._progress_snapshot()["items"][0]
        batch = self.plugin._batches[batch_id]
        batch["contexts"][str(path)] = {"kind": "local"}
        with patch.object(self.plugin, "_send_telegram") as send, patch.object(self.plugin, "_unlink_source") as unlink:
            self.assertTrue(self.plugin.cancel_task(task["id"])["ok"])
        self.assertIn(str(path), batch["results"])
        self.assertNotIn(str(path), batch["contexts"])
        self.assertTrue(all(expected.issubset(batch["group_results"][group])
                            for group, expected in batch["group_expected"].items()))
        send.assert_not_called()
        unlink.assert_not_called()

    def test_cancel_state_corruption_stops_instead_of_forgetting_cancellations(self):
        data_path = self.root / "data"
        data_path.mkdir(exist_ok=True)
        (data_path / "cancelled_tasks.json").write_text("broken JSON")
        with self.assertRaises(ValueError):
            self.plugin.init_plugin({"folder": str(self.folder), "min_age": 0})
        self.assertIsNone(self.plugin._worker)

    def test_standard_tmdb_movie_names_are_recognized_in_mixed_directories(self):
        classify = self.module.media_kind
        self.assertEqual(classify("电影(2026)(tmdbid=123).2160p.mkv", "/mixed/电影(2026)(tmdbid=123).2160p.mkv"), "movie")
        self.assertEqual(classify("剧(2026)(tmdbid=123).S01E01.mkv", "/mixed/剧(2026)(tmdbid=123).S01E01.mkv"), "series")
        self.assertEqual(classify("综艺(2026)(tmdbid=123).mkv", "/综艺/综艺(2026)(tmdbid=123).mkv"), "series")

    def start_cloud_worker(self, **settings):
        self.plugin.init_plugin({
            "enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0,
            "telegram_enabled": True, "telegram_chat_id": "@receiver",
            "telegram_aggregate": True, "telegram_aggregate_window": 0,
            **settings,
        })
        item, storage = self.cloud_delete_fixture()
        storage.fresh.side_effect = lambda current: dict(current)
        storage.prepare_delete.side_effect = lambda current, *args: dict(current)
        movie_name = "电影(2026)(tmdbid=123).2160p.mkv"
        movie = {**item, "name": movie_name, "path": f"/cloud-test/{movie_name}"}
        episode = {**item, "fileid": "124", "name": "show.S01E01.mkv", "path": "/cloud-test/show.S01E01.mkv"}
        return movie, episode, storage

    def test_remote_movie_and_series_overlap_cancel_queue_and_finish_outputs_serially(self):
        movie, episode, storage = self.start_cloud_worker()
        cancelled = {**episode, "fileid": "125", "name": "show.S01E02.mkv", "path": "/cloud-test/show.S01E02.mkv"}
        movie_started = threading.Event()
        episode_started = threading.Event()
        release_movie = threading.Event()
        release_episode = threading.Event()
        output_threads = []
        calls = []
        original_write = self.plugin._write_results
        def calculate(reader, item, stopping, digest, part_size, progress, **kwargs):
            calls.append(item["fileid"])
            progress(1, item["size"])
            started, release = (movie_started, release_movie) if item["fileid"] == movie["fileid"] else (episode_started, release_episode)
            started.set()
            if not release.wait(timeout=12):
                raise TimeoutError("cloud test did not release")
            return "a" * 32
        def write_results(*args):
            output_threads.append(threading.get_ident())
            return original_write(*args)
        def send_link(*args, **kwargs):
            output_threads.append(threading.get_ident())
            return True
        def delete_file(*args):
            output_threads.append(threading.get_ident())
            return True
        storage.delete_prepared.side_effect = delete_file
        movie_key = self.cloud_module.record_key(movie)
        episode_key = self.cloud_module.record_key(episode)
        with patch.object(self.cloud_module, "hash_remote", side_effect=calculate), \
                patch.object(self.plugin, "_write_results", side_effect=write_results), \
                patch.object(self.plugin, "_send_telegram", side_effect=send_link) as send:
            try:
                self.plugin._queue_cloud_file(movie)
                self.assertTrue(movie_started.wait(timeout=5))
                batch_id = self.plugin._new_batch("cloud-series")
                self.plugin._queue_cloud_file(episode, batch_id=batch_id)
                self.plugin._queue_cloud_file(cancelled, batch_id=batch_id)
                self.assertTrue(episode_started.wait(timeout=5), "remote episode was blocked by the remote movie")
                snapshot = self.plugin._progress_snapshot()["items"]
                self.assertEqual(len([task for task in snapshot if task["status"] == "active"]), 2)
                task = next(task for task in snapshot if task["name"] == cancelled["name"])
                self.assertTrue(self.plugin.cancel_task(task["id"])["ok"])
                self.assertFalse(self.plugin._queue_cloud_file(cancelled))
                self.plugin._queue_cloud_file({**movie, "pickcode": "refreshed"})
                self.assertNotIn(movie_key, self.plugin._pending)
                release_episode.set()
                self.wait_for(lambda: (self.root / "data" / "records.json").exists()
                              and self.records().get(episode_key, {}).get("source_deleted"))
                self.assertNotIn(movie_key, self.records())
                release_movie.set()
                self.wait_for(lambda: self.records().get(movie_key, {}).get("source_deleted"))
                records = self.records()
                self.assertEqual(len(records), 2)
                self.assertTrue(all(record["telegram_sent"] and record["source_deleted"] for record in records.values()))
                self.assertEqual(calls, ["123", "124"])
                self.assertEqual(storage.file_sha1.call_count, 2)
                self.assertEqual(send.call_count, 2)
                self.assertEqual(storage.delete_prepared.call_count, 2)
                self.assertEqual(set(output_threads), {self.plugin._worker.ident})
            finally:
                release_movie.set()
                release_episode.set()
                self.plugin.stop_service()

    def test_remote_movie_slot_blocks_second_movie_and_unknown_file(self):
        movie, episode, storage = self.start_cloud_worker()
        second = {**movie, "fileid": "126", "name": "电影(2025)(tmdbid=456).mkv", "path": "/cloud-test/电影(2025)(tmdbid=456).mkv"}
        started = threading.Event()
        second_started = threading.Event()
        release = threading.Event()
        def calculate(reader, item, *args, **kwargs):
            if item["fileid"] == movie["fileid"]:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("cloud movie test did not release")
            else:
                second_started.set()
            return "a" * 32
        with patch.object(self.cloud_module, "hash_remote", side_effect=calculate), \
                patch.object(self.plugin, "_send_telegram", return_value=True):
            try:
                self.plugin._queue_cloud_file(movie)
                self.assertTrue(started.wait(timeout=5))
                self.plugin._queue_cloud_file(second)
                self.assertFalse(second_started.wait(timeout=0.2))
                unknown = {**movie, "fileid": "127", "name": "unknown.mkv", "path": "/cloud-test/unknown.mkv"}
                self.assertFalse(self.plugin._can_process_pending(self.cloud_module.record_key(unknown), unknown))
                release.set()
                self.wait_for(lambda: second_started.is_set())
            finally:
                release.set()
                self.plugin.stop_service()

    def test_stopping_cancels_remote_movie_without_saving_or_deleting(self):
        movie, episode, storage = self.start_cloud_worker()
        started = threading.Event()
        def calculate(reader, item, stopping, *args, **kwargs):
            started.set()
            if not stopping.wait(timeout=10):
                raise TimeoutError("remote stop test timed out")
            raise InterruptedError()
        with patch.object(self.cloud_module, "hash_remote", side_effect=calculate):
            self.plugin._queue_cloud_file(movie)
            self.assertTrue(started.wait(timeout=5))
            self.plugin.stop_service()
        self.assertIsNone(self.plugin._movie_hash_thread)
        self.assertFalse((self.root / "data" / "records.json").exists())
        storage.delete_prepared.assert_not_called()

    def test_remote_movie_hash_error_uses_normal_retry_limit(self):
        movie, episode, storage = self.start_cloud_worker()
        self.plugin._retry_limit = 0
        key = self.cloud_module.record_key(movie)
        with patch.object(self.cloud_module, "hash_remote", side_effect=self.cloud_module.CloudError("stream failure")):
            self.plugin._queue_cloud_file(movie)
            self.wait_for(lambda: key in self.plugin._retry_failures)
            self.plugin.stop_service()
        self.assertEqual(self.plugin._retry_failures[key]["attempts"], 1)
        self.assertNotIn(key, self.plugin._pending)
        storage.delete_prepared.assert_not_called()

    def test_remote_movie_failure_requeues_instead_of_deduplicating_its_retry(self):
        movie, episode, storage = self.start_cloud_worker()
        key = self.cloud_module.record_key(movie)
        with patch.object(self.cloud_module, "hash_remote", side_effect=self.cloud_module.CloudError("stream failure")):
            self.plugin._queue_cloud_file(movie)
            self.wait_for(lambda: key in self.plugin._retry_failures and key in self.plugin._pending)
            self.plugin.stop_service()
        self.assertEqual(self.plugin._retry_failures[key]["attempts"], 1)
        self.assertIn(key, self.plugin._pending)
        storage.delete_prepared.assert_not_called()

    def test_remote_movie_telegram_failure_keeps_retry_and_source(self):
        movie, episode, storage = self.start_cloud_worker()
        self.plugin._telegram_aggregate = False
        key = self.cloud_module.record_key(movie)
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32) as hashing, \
                patch.object(self.plugin, "_send_telegram", return_value=False):
            self.plugin._queue_cloud_file(movie)
            self.wait_for(lambda: key in self.plugin._retry_failures and key in self.plugin._pending)
            self.plugin.stop_service()
        self.assertFalse(self.records()[key]["telegram_sent"])
        self.assertFalse(self.records()[key]["source_deleted"])
        self.assertEqual(hashing.call_count, 1)
        storage.delete_prepared.assert_not_called()

    def test_remote_series_only_stays_on_one_hash_thread(self):
        movie, second, storage = self.start_cloud_worker()
        first = {**movie, "name": "show.S02E01.mkv", "path": "/cloud-test/show.S02E01.mkv"}
        started = threading.Event()
        second_started = threading.Event()
        release = threading.Event()
        def calculate(reader, item, *args, **kwargs):
            if item["fileid"] == first["fileid"]:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("remote series test did not release")
            else:
                second_started.set()
            return "a" * 32
        with patch.object(self.cloud_module, "hash_remote", side_effect=calculate), \
                patch.object(self.plugin, "_send_telegram", return_value=True):
            try:
                self.plugin._queue_cloud_file(first)
                self.assertTrue(started.wait(timeout=5))
                self.plugin._queue_cloud_file(second)
                self.assertFalse(second_started.wait(timeout=0.2))
                self.assertIsNone(self.plugin._movie_hash_job)
                release.set()
                self.wait_for(lambda: second_started.is_set())
            finally:
                release.set()
                self.plugin.stop_service()

    def test_remote_movie_result_revalidates_identity_before_saving(self):
        movie, episode, storage = self.start_cloud_worker()
        current = dict(movie)
        storage.fresh.side_effect = lambda item: dict(current)
        started = threading.Event()
        release = threading.Event()
        calls = []
        key = self.cloud_module.record_key(movie)
        def calculate(reader, item, *args, **kwargs):
            calls.append(item["size"])
            if len(calls) == 1:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("remote change test did not release")
            return ("a" if len(calls) == 1 else "b") * 32
        with patch.object(self.cloud_module, "hash_remote", side_effect=calculate), \
                patch.object(self.plugin, "_send_telegram", return_value=True) as send:
            try:
                self.plugin._queue_cloud_file(movie)
                self.assertTrue(started.wait(timeout=5))
                current.update(size=10, modify_time=2)
                release.set()
                self.wait_for(lambda: key in self.plugin._pending and self.plugin._movie_hash_job is None)
                self.assertFalse((self.root / "data" / "records.json").exists())
                with self.plugin._condition:
                    self.plugin._pending[key] = (time.monotonic(), dict(current))
                    self.plugin._condition.notify_all()
                self.wait_for(lambda: (self.root / "data" / "records.json").exists()
                              and self.records().get(key, {}).get("source_deleted"))
                self.assertEqual(calls, [5, 10])
                self.assertEqual(self.records()[key]["size"], 10)
                self.assertIn("|" + "b" * 32 + "|/", self.records()[key]["link"])
                self.assertEqual(send.call_count, 1)
            finally:
                release.set()
                self.plugin.stop_service()

    def test_remote_movie_does_not_gain_delete_authorization_when_resuming(self):
        movie, episode, storage = self.start_cloud_worker()
        self.plugin._cloud_delete_enabled = False
        started = threading.Event()
        release = threading.Event()
        key = self.cloud_module.record_key(movie)
        def calculate(*args, **kwargs):
            started.set()
            if not release.wait(timeout=10):
                raise TimeoutError("authorization test did not release")
            return "a" * 32
        with patch.object(self.cloud_module, "hash_remote", side_effect=calculate), \
                patch.object(self.plugin, "_send_telegram", return_value=True):
            try:
                self.plugin._queue_cloud_file(movie)
                self.assertTrue(started.wait(timeout=5))
                self.plugin._cloud_delete_enabled = True
                release.set()
                self.wait_for(lambda: (self.root / "data" / "records.json").exists()
                              and self.records().get(key, {}).get("telegram_sent"))
                self.plugin.stop_service()
                self.assertNotIn("cloud_delete_scope", self.records()[key])
                self.assertFalse(self.records()[key]["source_deleted"])
                storage.delete_prepared.assert_not_called()
                storage.file_sha1.assert_not_called()
            finally:
                release.set()
                self.plugin.stop_service()

    def test_cloud_hash_reader_serializes_metadata_requests_not_data_streams(self):
        storage = Mock()
        started = threading.Event()
        second_started = threading.Event()
        release = threading.Event()
        def fresh(item):
            started.set()
            if not release.wait(timeout=5):
                raise TimeoutError("metadata test did not release")
            return item
        def download(item):
            second_started.set()
            return ("url", {})
        storage.fresh.side_effect = fresh
        storage.download_request.side_effect = download
        reader = self.module.CloudHashReader(storage, threading.RLock())
        first = threading.Thread(target=reader.fresh, args=({"fileid": "1"},))
        second = threading.Thread(target=reader.download_request, args=({"fileid": "2"},))
        try:
            first.start()
            self.assertTrue(started.wait(timeout=2))
            second.start()
            self.assertFalse(second_started.wait(timeout=0.2))
            release.set()
            self.assertTrue(second_started.wait(timeout=2))
        finally:
            release.set()
            first.join(timeout=5)
            if second.ident is not None:
                second.join(timeout=5)
        storage.fresh.assert_called_once()
        storage.download_request.assert_called_once()

    def test_movie_slot_blocks_other_movies_and_unknown_but_allows_series(self):
        self.plugin._movie_hash_job = {"key": "/Movies/a.mkv", "done": False}
        self.assertFalse(self.plugin._can_process_pending("/Movies/a.mkv", None))
        self.assertFalse(self.plugin._can_process_pending("/Movies/b.mkv", None))
        self.assertFalse(self.plugin._can_process_pending("/media/unknown.mkv", None))
        self.assertTrue(self.plugin._can_process_pending("/media/show.S01E02.mkv", None))
        self.assertTrue(self.plugin._can_process_pending("cloud:series", {"name": "综艺.第3期.mkv"}))
        self.assertFalse(self.plugin._can_process_pending("cloud:movie", {"name": "电影.mkv", "path": "/Movies/电影.mkv"}))
        self.plugin._movie_hash_job["done"] = True
        self.assertTrue(self.plugin._can_process_pending("/Movies/a.mkv", None))
        self.plugin._movie_hash_job = None

    def test_unchanged_movie_events_do_not_duplicate_or_move_its_batch(self):
        movie = self.create("movie.mkv")
        stat = movie.stat()
        signature = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
        batch = self.plugin._new_batch("original")
        self.plugin._movie_hash_job = {
            "key": str(movie), "done": False, "signature": signature, "batch_id": batch,
        }
        self.plugin._queue_event(movie, delay=0)
        self.assertNotIn(str(movie), self.plugin._pending)
        movie.write_bytes(b"changed movie")
        self.plugin._queue_event(movie, delay=0)
        self.assertEqual(self.plugin._pending_batches[str(movie)], batch)
        self.plugin._movie_hash_job = None

    def test_series_only_stays_on_one_hash_thread(self):
        first = self.create("剧.S01E01.mkv")
        second = self.create("剧.S01E02.mkv")
        started = threading.Event()
        second_started = threading.Event()
        release = threading.Event()
        original_hash = self.module.ed2k_hash
        def calculate(path, *args, **kwargs):
            if path == first:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("series test did not release")
            else:
                second_started.set()
            return original_hash(path, *args, **kwargs)
        self.plugin.init_plugin({"enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0})
        with patch.object(self.module, "ed2k_hash", side_effect=calculate):
            try:
                self.plugin._queue_event(first, delay=0)
                self.assertTrue(started.wait(timeout=5))
                self.plugin._queue_event(second, delay=0)
                self.assertFalse(second_started.wait(timeout=0.2))
                self.assertIsNone(self.plugin._movie_hash_thread)
                release.set()
                self.wait_for(lambda: (self.root / "data" / "records.json").exists() and len(self.records()) == 2)
            finally:
                release.set()
                self.plugin.stop_service()

    def test_movies_only_never_run_two_hashes_together(self):
        movies = self.folder / "Movies"
        movies.mkdir()
        first = movies / "a.mkv"
        second = movies / "b.mkv"
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        started = threading.Event()
        second_started = threading.Event()
        release = threading.Event()
        original_hash = self.module.ed2k_hash
        def calculate(path, *args, **kwargs):
            if path == first:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("movie-only test did not release")
            else:
                second_started.set()
            return original_hash(path, *args, **kwargs)
        self.plugin.init_plugin({"enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0})
        with patch.object(self.module, "ed2k_hash", side_effect=calculate):
            try:
                self.plugin._queue_event(first, delay=0)
                self.assertTrue(started.wait(timeout=5))
                self.plugin._queue_event(second, delay=0)
                self.assertFalse(second_started.wait(timeout=0.2))
                release.set()
                self.wait_for(lambda: (self.root / "data" / "records.json").exists() and len(self.records()) == 2)
            finally:
                release.set()
                self.plugin.stop_service()

    def test_parallel_movie_keeps_aggregate_sending_and_deletion_serial(self):
        movies = self.folder / "Movies"
        movies.mkdir()
        movie = movies / "movie.mkv"
        movie.write_bytes(b"movie")
        episode = self.create("show.S01E01.mkv")
        started = threading.Event()
        release = threading.Event()
        hash_calls = []
        output_threads = []
        original_hash = self.module.ed2k_hash
        original_write = self.plugin._write_results
        original_unlink = self.plugin._unlink_source
        def write_results(*args, **kwargs):
            output_threads.append(threading.get_ident())
            return original_write(*args, **kwargs)
        def unlink_source(*args, **kwargs):
            output_threads.append(threading.get_ident())
            return original_unlink(*args, **kwargs)
        def send_link(*args, **kwargs):
            output_threads.append(threading.get_ident())
            return True
        def calculate(path, *args, **kwargs):
            hash_calls.append(path)
            if path == movie:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("output test did not release")
            return original_hash(path, *args, **kwargs)
        self.plugin.init_plugin({
            "enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0,
            "telegram_enabled": True, "telegram_chat_id": "@receiver",
            "telegram_aggregate": True, "telegram_aggregate_window": 0, "local_delete_source": True,
        })
        with patch.object(self.module, "ed2k_hash", side_effect=calculate), \
                patch.object(self.plugin, "_write_results", side_effect=write_results), \
                patch.object(self.plugin, "_unlink_source", side_effect=unlink_source), \
                patch.object(self.plugin, "_send_telegram", side_effect=send_link) as send:
            try:
                self.plugin._queue_event(movie, delay=0)
                self.assertTrue(started.wait(timeout=5))
                self.plugin._queue_event(episode, delay=0)
                self.wait_for(lambda: not episode.exists())
                self.assertTrue(movie.exists())
                release.set()
                self.wait_for(lambda: not movie.exists())
                self.wait_for(lambda: all(record["telegram_sent"] and record["source_deleted"]
                                          for record in self.records().values()))
                records = self.records()
                self.assertEqual(len(records), 2)
                self.assertTrue(all(record["telegram_sent"] and record["source_deleted"] for record in records.values()))
                self.assertEqual(send.call_count, 2)
                self.assertEqual(hash_calls.count(movie), 1)
                self.assertEqual(set(output_threads), {self.plugin._worker.ident})
            finally:
                release.set()
                self.plugin.stop_service()

    def test_stopping_cancels_movie_hash_without_saving_or_requeueing(self):
        movies = self.folder / "Movies"
        movies.mkdir()
        movie = movies / "cancel.mkv"
        movie.write_bytes(b"movie")
        started = threading.Event()
        def calculate(path, stopping, **kwargs):
            started.set()
            if not stopping.wait(timeout=10):
                raise TimeoutError("stop test timed out")
            raise InterruptedError()
        self.plugin.init_plugin({"enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0})
        with patch.object(self.module, "ed2k_hash", side_effect=calculate):
            self.plugin._queue_event(movie, delay=0)
            self.assertTrue(started.wait(timeout=5))
            self.plugin.stop_service()
        self.assertIsNone(self.plugin._movie_hash_thread)
        self.assertIsNone(self.plugin._movie_hash_job)
        self.assertNotIn(str(movie), self.plugin._pending)
        self.assertTrue(movie.exists())
        self.assertFalse((self.root / "data" / "records.json").exists())

    def test_movie_result_revalidates_file_identity_and_rehashes_changes(self):
        movies = self.folder / "Movies"
        movies.mkdir()
        movie = movies / "changed.mkv"
        movie.write_bytes(b"old")
        started = threading.Event()
        release = threading.Event()
        calls = []
        original_hash = self.module.ed2k_hash
        def calculate(path, *args, **kwargs):
            result = original_hash(path, *args, **kwargs)
            calls.append(result)
            if len(calls) == 1:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("change test did not release")
            return result
        self.plugin.init_plugin({"enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0})
        with patch.object(self.module, "ed2k_hash", side_effect=calculate):
            try:
                self.plugin._queue_event(movie, delay=0)
                self.assertTrue(started.wait(timeout=5))
                movie.write_bytes(b"replacement movie")
                release.set()
                self.wait_for(lambda: (self.root / "data" / "records.json").exists() and str(movie) in self.records())
                self.assertEqual(len(calls), 2)
                self.assertEqual(self.records()[str(movie)]["size"], len(b"replacement movie"))
                self.assertIn(calls[-1], self.records()[str(movie)]["link"])
            finally:
                release.set()
                self.plugin.stop_service()

    def test_movie_hash_failure_replays_through_normal_retry(self):
        movies = self.folder / "Movies"
        movies.mkdir()
        movie = movies / "failure.mkv"
        movie.write_bytes(b"movie")
        self.plugin.init_plugin({"enabled": True, "monitor_enabled": False, "folder": str(self.folder),
                                 "min_age": 0, "retry_limit": 0})
        with patch.object(self.module, "ed2k_hash", side_effect=OSError("hash failure")):
            self.plugin._queue_event(movie, delay=0)
            self.wait_for(lambda: str(movie) in self.plugin._retry_failures)
            self.plugin.stop_service()
        self.assertEqual(self.plugin._retry_failures[str(movie)]["attempts"], 1)
        self.assertIn("hash failure", self.plugin._retry_failures[str(movie)]["error"])
        self.assertFalse((self.root / "data" / "records.json").exists())

    def test_local_movie_progress_is_separate_from_foreground_series(self):
        self.plugin._movie_hash_job = {
            "key": "/Movies/movie.mkv", "done": False,
            "progress": {"name": "movie.mkv", "status": "active", "source": "本地",
                         "stage": "电影后台计算 ED2K 哈希", "size": 100, "bytes_read": 50},
        }
        self.plugin._local_active = {"name": "show.S01E01.mkv", "status": "active", "size": 30, "bytes_read": 10}
        snapshot = self.plugin._progress_snapshot()
        self.assertEqual([(task["name"], task["bytes_read"]) for task in snapshot["items"]],
                         [("movie.mkv", 50), ("show.S01E01.mkv", 10)])
        self.plugin._movie_hash_job = None

    def test_ed2k_link_preserves_slashes_inside_cloud_filename(self):
        filename = "决胜巅峰(2014).1080p(PGS 简体中文/PGS 繁体中文).mkv"
        link = self.module.ed2k_link(filename, "a" * 32, 25204859577)
        self.assertIn("决胜巅峰(2014).1080p(PGS 简体中文%2FPGS 繁体中文).mkv", link)
        self.assertTrue(link.endswith("|25204859577|" + "a" * 32 + "|/"))

    def test_ed2k_hash_reports_completed_part_progress(self):
        path = self.create(data=b"hash progress")
        progress = []
        self.module.ed2k_hash(path, progress=lambda done, size: progress.append((done, size)))
        self.assertEqual(progress, [(len(b"hash progress"), len(b"hash progress"))])

    def test_retry_limit_stops_after_configured_retries_and_persists_failure(self):
        self.plugin._retry_limit = 2
        identity = [12, 34, 56]
        key = str(self.folder / "retry.mkv")
        self.assertEqual(self.plugin._retry_failure(key, "local", identity, "retry.mkv", "disk error"), (1, False))
        self.assertEqual(self.plugin._retry_failure(key, "local", identity, "retry.mkv", "disk error"), (2, False))
        self.assertEqual(self.plugin._retry_failure(key, "local", identity, "retry.mkv", "disk error"), (3, True))
        self.assertEqual(self.plugin._load_retry_failures()[key]["attempts"], 3)

    def test_changed_file_identity_resets_retry_count(self):
        key = str(self.folder / "retry.mkv")
        self.plugin._retry_failure(key, "local", [12, 34, 56], "retry.mkv", "disk error")
        self.assertEqual(self.plugin._retry_failure(key, "local", [13, 35, 57], "retry.mkv", "disk error"), (1, False))

    def test_progress_snapshot_includes_exhausted_failure_reason(self):
        key = str(self.folder / "retry.mkv")
        self.plugin._retry_limit = 0
        self.plugin._retry_failure(key, "local", [12, 34, 56], "retry.mkv", "permission denied")
        snapshot = self.plugin._progress_snapshot()
        self.assertFalse(any(item["name"] == "retry.mkv" for item in snapshot["items"]))
        failed = next(item for item in snapshot["failed_tasks"] if item["name"] == "retry.mkv")
        self.assertEqual(failed["status"], "failed")
        self.assertIn("permission denied", failed["error"])

    def test_progress_snapshot_orders_ready_and_delayed_queue_like_worker(self):
        self.plugin._pending = {
            "/z-last.mkv": (90, (3, 0, 1)),
            "cloud:delayed": (150, {"path": "/a-delayed.mkv", "name": "a-delayed.mkv", "size": 5}),
            "cloud:ready": (80, {"path": "/b-ready.mkv", "name": "b-ready.mkv", "size": 4}),
            "/a-first.mkv": (70, (2, 0, 1)),
        }
        with patch.object(self.module.time, "monotonic", return_value=100), patch.object(self.module.time, "time", return_value=1000):
            progress = self.plugin._progress_snapshot()["items"]
        queued = [item for item in progress if item["status"] == "queued"]
        self.assertEqual(
            [(item["name"], item["queue_position"]) for item in queued],
            [("z-last.mkv", 1), ("b-ready.mkv", 2), ("a-first.mkv", 3), ("a-delayed.mkv", 4)],
        )
        self.assertEqual([item["size"] for item in queued], [3, 4, 2, 5])
        self.assertEqual(queued[-1]["due_at"], 1050)
        with patch.object(self.module.time, "monotonic", return_value=100):
            for expected in ("/z-last.mkv", "cloud:ready", "/a-first.mkv", "cloud:delayed"):
                self.assertEqual(self.plugin._next_pending_key(), expected)
                self.plugin._pending.pop(expected)
        self.plugin._pending.clear()

    def test_repeated_pending_events_keep_fifo_position_across_sources(self):
        path = self.create("玫瑰战争.S01E02.mkv")
        item, storage = self.cloud_fixture()
        item = {**item, "name": "嫁金钗.S01E01.mkv", "path": "/cloud-test/嫁金钗.S01E01.mkv"}
        self.plugin._queue_event(path, delay=0)
        self.assertTrue(self.plugin._queue_cloud_file(item))
        self.plugin._queue_event(path, delay=0)
        self.assertFalse(self.plugin._queue_cloud_file(item))
        queued = [entry for entry in self.plugin._progress_snapshot()["items"] if entry["status"] == "queued"]
        self.assertEqual([(entry["name"], entry["queue_position"]) for entry in queued],
                         [(path.name, 1), (item["name"], 2)])
        self.assertEqual(self.plugin._next_pending_key(), str(path))
        self.plugin._pending.pop(str(path))
        self.plugin._queue_event(path, delay=0)
        self.assertEqual(self.plugin._next_pending_key(), self.cloud_module.record_key(item))

    def test_fifo_preserves_parallel_eligibility_and_result_scan_priority(self):
        self.plugin._pending = {
            "/Movies/earlier.mkv": (1, (5, 0, 1)),
            "/show.S01E02.mkv": (1, (5, 0, 1)),
        }
        self.plugin._movie_hash_job = {
            "key": "/Movies/active.mkv", "done": False,
            "progress": {"name": "active.mkv", "status": "active", "source": "本地"},
        }
        with patch.object(self.module.time, "monotonic", return_value=100):
            self.assertEqual(self.plugin._next_pending_key(), "/show.S01E02.mkv")
            queued = [entry for entry in self.plugin._progress_snapshot()["items"] if entry["status"] == "queued"]
            self.assertEqual([entry["name"] for entry in queued], ["show.S01E02.mkv", "earlier.mkv"])
            self.plugin._movie_hash_job["done"] = True
            self.plugin._pending["__cloud_scan__"] = (1, None)
            self.plugin._pending["/Movies/active.mkv"] = (1, (5, 0, 1))
            self.assertEqual(self.plugin._next_pending_key(), "/Movies/active.mkv")
            self.plugin._pending.pop("/Movies/active.mkv")
            self.plugin._movie_hash_job = None
            self.assertEqual(self.plugin._next_pending_key(), "__cloud_scan__")
            self.plugin._pending.pop("__cloud_scan__")
            self.assertEqual(self.plugin._next_pending_key(), "/Movies/earlier.mkv")

    def test_later_cloud_show_does_not_overtake_waiting_episodes(self):
        movie, template, storage = self.start_cloud_worker(movie_series_parallel=False)
        self.plugin._local_delete_source = False
        self.plugin._telegram_enabled = False
        names = [f"玫瑰战争.S01E{episode:02}.mkv" for episode in range(1, 6)]
        names.extend(f"嫁金钗.S01E{episode:02}.mkv" for episode in range(1, 3))
        episodes = [{**template, "fileid": f"fifo-{index}", "name": name, "path": f"/cloud-test/{name}"}
                    for index, name in enumerate(names)]
        started = threading.Event()
        release = threading.Event()
        calculated = []
        def calculate(reader, item, *args, **kwargs):
            calculated.append(item["name"])
            if len(calculated) == 1:
                started.set()
                if not release.wait(timeout=20):
                    raise TimeoutError("FIFO test did not release first episode")
            return "a" * 32
        with patch.object(self.cloud_module, "hash_remote", side_effect=calculate):
            try:
                self.assertTrue(self.plugin._queue_cloud_file(episodes[0]))
                self.assertTrue(started.wait(timeout=5))
                for episode in episodes[1:5]:
                    self.assertTrue(self.plugin._queue_cloud_file(episode))
                before = [entry["name"] for entry in self.plugin._progress_snapshot()["items"] if entry["status"] == "queued"]
                self.assertEqual(before, names[1:5])
                for episode in episodes[5:]:
                    self.assertTrue(self.plugin._queue_cloud_file(episode))
                after = [entry for entry in self.plugin._progress_snapshot()["items"] if entry["status"] == "queued"]
                self.assertEqual([entry["name"] for entry in after], names[1:])
                self.assertEqual([entry["queue_position"] for entry in after], list(range(1, 7)))
                release.set()
                expected = {self.cloud_module.record_key(item) for item in episodes}
                self.wait_for(lambda: (self.root / "data" / "records.json").exists()
                              and expected.issubset(self.records()))
                self.assertEqual(calculated, names)
            finally:
                release.set()
                self.plugin.stop_service()

    def test_telegram_message_chunks_keep_complete_links(self):
        records = [{"link": "ed2k://|file|" + "a" * 100 + "|1|" + "b" * 32 + "|/"} for _ in range(50)]
        chunks = self.module.telegram_message_chunks(records)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(sum(len(chunk) for chunk in chunks), len(records))
        self.assertTrue(all(len("\n".join(item["link"] for item in chunk)) <= self.module.TELEGRAM_MESSAGE_LIMIT for chunk in chunks))

    def test_telegram_aggregate_candidates_use_recent_unsent_same_season_records(self):
        cache = self.root / "records.json"
        now = time.time()
        first = {"name": "尚公主(2026).S01E01.mkv", "link": "ed2k://|file|a|1|" + "a" * 32 + "|/", "generated_at": now - 2, "telegram_sent": False}
        second = {"name": "尚公主(2026).S01E02.mkv", "link": "ed2k://|file|b|1|" + "b" * 32 + "|/", "generated_at": now, "telegram_sent": False}
        old = {"name": "尚公主(2026).S01E03.mkv", "link": "ed2k://|file|c|1|" + "c" * 32 + "|/", "generated_at": now - 1200, "telegram_sent": False}
        cache.write_text(json.dumps({"first": first, "old": old}), encoding="utf-8")
        self.plugin._telegram_aggregate = True
        self.assertEqual([item["name"] for item in self.plugin._aggregate_candidates(second, cache)], [first["name"], second["name"]])

    def test_telegram_aggregate_waits_for_partner_then_groups_shared_records(self):
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 600
        first = {"name": "剧名.S01E01.mkv", "size": 1, "link": "ed2k://|file|a|1|" + "a" * 32 + "|/", "generated_at": time.time(), "telegram_sent": False}
        second = {"name": "剧名.S01E02.mkv", "size": 1, "link": "ed2k://|file|b|1|" + "b" * 32 + "|/", "generated_at": time.time(), "telegram_sent": False}
        records = {"first": first}
        cache = self.root / "records.json"
        self.assertEqual(self.plugin._aggregate_candidates(first, cache, records), [])
        records["second"] = second
        grouped = self.plugin._aggregate_candidates(second, cache, records)
        self.assertEqual([item["name"] for item in grouped], [first["name"], second["name"]])
        self.assertIs(grouped[0], first)

    def test_batch_without_completed_contexts_does_not_flush_partial_results(self):
        first_key = "local-a"
        second_key = "local-b"
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 0
        batch_id = self.plugin._new_batch("local-scan")
        self.plugin._register_batch_item(batch_id, first_key, "剧名.S01E01.mkv")
        self.plugin._register_batch_item(batch_id, second_key, "剧名.S01E02.mkv")
        batch = self.plugin._batches[batch_id]
        batch["sealed"] = True
        group_key = self.module.telegram_aggregate_key("剧名.S01E01.mkv")
        batch["group_flush_at"][group_key] = time.monotonic()
        batch["results"].add(first_key)
        batch["group_results"][group_key].add(first_key)
        with patch.object(self.plugin, "_flush_batch") as flush:
            self.plugin._maybe_flush_batch(batch_id)
            flush.assert_not_called()
            batch["results"].add(second_key)
            batch["group_results"][group_key].add(second_key)
            self.plugin._maybe_flush_batch(batch_id)
            flush.assert_called_once_with(batch_id)

    def prepare_partial_aggregate(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@receiver"
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 90
        batch_id = self.plugin._new_batch("local-scan")
        paths = [self.create(f"剧名.S01E{episode:02d}.mkv") for episode in (1, 2, 3)]
        for path in paths:
            self.plugin._queue_event(path, delay=0, batch_id=batch_id)
        self.plugin._active_batch_id = batch_id
        self.plugin._process_file(paths[0])
        batch = self.plugin._batches[batch_id]
        self.plugin._mark_batch_item_result(batch, str(paths[0]))
        return batch_id, batch, paths, batch["groups"][str(paths[0])]

    def test_expired_partial_group_sends_ready_links_then_later_results_without_duplicates(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        batch["sealed"] = True
        with patch.object(self.plugin, "_send_telegram", return_value=True) as send:
            self.plugin._maybe_flush_batch(batch_id)
            send.assert_not_called()
            batch["group_flush_at"][group_key] = time.monotonic() - 1
            self.plugin._maybe_flush_batch(batch_id)
            send.assert_called_once()
            self.assertTrue(self.records()[str(paths[0])]["telegram_sent"])
            self.assertIn(batch_id, self.plugin._batches)
            self.assertNotIn(group_key, batch["group_flushed"])
            self.assertNotIn(str(paths[0]), batch["contexts"])
            self.plugin._maybe_flush_batch(batch_id)
            self.assertEqual(send.call_count, 1)
            for path in paths[1:]:
                self.plugin._process_file(path)
                self.plugin._mark_batch_item_result(batch, str(path))
            batch["group_flush_at"][group_key] = time.monotonic() - 1
            self.plugin._maybe_flush_batch(batch_id)
            self.assertEqual(send.call_count, 2)
            self.assertNotIn(paths[0].name, send.call_args.args[1])
            self.assertIn(paths[1].name, send.call_args.args[1])
            self.assertIn(paths[2].name, send.call_args.args[1])
            self.assertNotIn(batch_id, self.plugin._batches)
            self.assertTrue(all(record["telegram_sent"] for record in self.records().values()))

    def test_pending_or_exhausted_sibling_does_not_block_ready_link_or_delete(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        self.plugin._local_delete_source = True
        self.plugin._retry_limit = 0
        stat = paths[1].stat()
        self.plugin._retry_failure(str(paths[1]), "local", [stat.st_size, stat.st_mtime_ns, stat.st_ino],
                                   paths[1].name, "读取失败")
        self.plugin._mark_batch_item_result(batch, str(paths[1]))
        batch["group_flush_at"][group_key] = time.monotonic() - 1
        with patch.object(self.plugin, "_send_telegram", return_value=True) as send:
            self.plugin._maybe_flush_batch(batch_id)
        send.assert_called_once()
        self.assertFalse(paths[0].exists())
        self.assertTrue(paths[1].exists())
        self.assertTrue(paths[2].exists())
        self.assertTrue(self.records()[str(paths[0])]["source_deleted"])
        self.assertIn(batch_id, self.plugin._batches)

    def test_upload_delete_switch_does_not_delete_monitored_source_after_aggregation(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        self.plugin._local_delete_source = False
        self.plugin._local_upload_delete_source = True
        batch["group_flush_at"][group_key] = time.monotonic() - 1
        with patch.object(self.plugin, "_send_telegram", return_value=True) as send:
            self.plugin._maybe_flush_batch(batch_id)
        send.assert_called_once()
        self.assertTrue(paths[0].exists())
        self.assertFalse(self.records()[str(paths[0])].get("source_deleted"))

    def test_duplicate_group_registration_does_not_extend_deadline(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        deadline = batch["group_flush_at"][group_key]
        with patch.object(self.module.time, "monotonic", return_value=deadline + 5):
            self.plugin._register_batch_item(batch_id, str(paths[1]), paths[1].name)
        self.assertEqual(batch["group_flush_at"][group_key], deadline)
        later = self.plugin._new_batch("cloud-life")
        with patch.object(self.module.time, "monotonic", return_value=deadline + 10):
            registered = self.plugin._register_batch_item(later, "new", "剧名.S01E04.mkv")
        self.assertEqual(registered, batch_id)
        self.assertEqual(batch["group_flush_at"][group_key], deadline + 100)

    def test_new_sibling_arriving_during_partial_send_remains_pending(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        batch["group_flush_at"][group_key] = time.monotonic() - 1
        def send_link(*args, **kwargs):
            self.plugin._register_batch_item(batch_id, "late", "剧名.S01E04.mkv")
            return True
        with patch.object(self.plugin, "_send_telegram", side_effect=send_link):
            self.plugin._maybe_flush_batch(batch_id)
        self.assertIn("late", batch["expected"])
        self.assertNotIn(group_key, batch["group_flushed"])
        self.assertGreater(batch["group_flush_at"][group_key], time.monotonic())
        self.assertTrue(self.records()[str(paths[0])]["telegram_sent"])

    def test_requeued_completed_member_is_pending_until_revalidated(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        batch["sealed"] = True
        batch["group_flush_at"][group_key] = time.monotonic() - 1
        deadline = batch["group_flush_at"][group_key]
        self.plugin._register_batch_item(batch_id, str(paths[0]), paths[0].name)
        self.assertNotIn(str(paths[0]), batch["results"])
        self.assertNotIn(str(paths[0]), batch["group_results"][group_key])
        self.assertNotIn(str(paths[0]), batch["contexts"])
        self.assertEqual(batch["group_flush_at"][group_key], deadline)
        with patch.object(self.plugin, "_send_telegram", return_value=True) as send, \
                patch.object(self.module, "ed2k_hash", side_effect=AssertionError("should reuse cached hash")):
            self.plugin._maybe_flush_batch(batch_id)
            send.assert_not_called()
            self.assertIn(batch_id, self.plugin._batches)
            self.plugin._process_file(paths[0])
            self.plugin._mark_batch_item_result(batch, str(paths[0]))
            self.plugin._maybe_flush_batch(batch_id)
            send.assert_called_once()

    def test_hash_progress_flushes_expired_group_and_preserves_saved_delivery(self):
        for source in ("local", "cloud"):
            with self.subTest(source=source):
                self.plugin.init_plugin({"folder": str(self.folder), "min_age": 0})
                batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
                other_batch = self.plugin._new_batch("other-show")
                other = self.create("另一部.S01E01.mkv")
                item, storage = self.cloud_fixture()
                item = {**item, "name": other.name, "path": f"/cloud-test/{other.name}"}
                storage.fresh.return_value = item
                key = str(other) if source == "local" else self.cloud_module.record_key(item)
                self.plugin._register_batch_item(other_batch, key, other.name)
                self.plugin._active_batch_id = other_batch
                self.plugin._active_work_key = key
                def calculate(*args, **kwargs):
                    progress = kwargs["progress"] if source == "local" else args[5]
                    batch["group_flush_at"][group_key] = time.monotonic() - 1
                    self.plugin._batch_check_at = 0
                    progress(1, 5)
                    self.assertTrue(self.records()[str(paths[0])]["telegram_sent"])
                    self.assertNotIn(key, self.records())
                    return "a" * 32
                module, function = (self.module, "ed2k_hash") if source == "local" else (self.cloud_module, "hash_remote")
                with patch.object(module, function, side_effect=calculate), \
                        patch.object(self.plugin, "_send_telegram", return_value=True) as send:
                    self.plugin._work_item(key, (other.stat().st_size, other.stat().st_mtime_ns, other.stat().st_ino)
                                           if source == "local" else item)
                    send.assert_called_once()
                saved = self.records()
                self.assertTrue(saved[str(paths[0])]["telegram_sent"])
                self.assertIn(key, saved)
                self.assertEqual(self.plugin._retry_failures, {})
                self.assertFalse(saved[key]["telegram_sent"])
                (self.root / "data" / "records.json").unlink()
                (self.root / "data" / "telegram_deliveries.json").unlink()

    def test_partial_telegram_failure_remains_bounded_and_never_deletes_source(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        self.plugin._local_delete_source = True
        self.plugin._retry_limit = 0
        batch["group_flush_at"][group_key] = time.monotonic() - 1
        with patch.object(self.plugin, "_send_telegram", return_value=False) as send:
            self.plugin._maybe_flush_batch(batch_id)
            self.plugin._maybe_flush_batch(batch_id)
        send.assert_called_once()
        self.assertFalse(self.records()[str(paths[0])]["telegram_sent"])
        self.assertTrue(paths[0].exists())
        self.assertTrue(self.plugin._retry_failures[str(paths[0])]["exhausted"])
        self.assertNotIn(str(paths[0]), batch["contexts"])

    def test_movie_batch_does_not_wait_for_series_aggregation_window(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 600
        batch_id = self.plugin._new_batch("cloud-life")
        movie_key = "cloud:movie"
        with patch.object(self.module.time, "monotonic", return_value=100):
            self.plugin._register_batch_item(batch_id, movie_key, "护肝人(2026).mkv")
            self.plugin._seal_batch(batch_id)
        self.assertEqual(self.plugin._batches[batch_id]["group_flush_at"][None], 100)

    def test_movie_group_result_is_recorded_and_can_flush(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 0
        batch_id = self.plugin._new_batch("cloud-scan")
        key = "cloud:movie"
        self.plugin._register_batch_item(batch_id, key, "雷霆营救(2025).2160p.mkv")
        self.plugin._seal_batch(batch_id)
        batch = self.plugin._batches[batch_id]
        self.assertIn(None, batch["group_expected"])
        with patch.object(self.plugin, "_flush_batch") as flush:
            with self.plugin._condition:
                self.plugin._mark_batch_item_result(batch, key)
            self.plugin._maybe_flush_batch(batch_id)
        flush.assert_called_once_with(batch_id)

    def test_batch_timeout_moves_unfinished_items_to_retry_batch(self):
        first_key = "cloud:item-1"
        batch_id = self.plugin._new_batch("cloud-scan")
        self.plugin._register_batch_item(batch_id, first_key)
        self.plugin._pending[first_key] = (time.monotonic() + 60, {"name": "尚公主.S01E02.mkv"})
        self.plugin._pending_batches[first_key] = batch_id
        with patch.object(self.plugin, "_maybe_flush_batch") as flush:
            self.plugin._expire_batch(batch_id)
        retry_id = self.plugin._pending_batches[first_key]
        self.assertNotEqual(retry_id, batch_id)
        self.assertIn(first_key, self.plugin._batches[retry_id]["expected"])
        self.assertIn(first_key, self.plugin._batches[batch_id]["results"])
        flush.assert_any_call(batch_id)

    def test_expiring_aggregate_batch_does_not_merge_retry_back_into_expired_group(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        batch["group_flush_at"][group_key] = time.monotonic() - 1
        with patch.object(self.plugin, "_maybe_flush_batch"):
            self.plugin._expire_batch(batch_id)
        for path in paths[1:]:
            retry_id = self.plugin._pending_batches[str(path)]
            self.assertNotEqual(retry_id, batch_id)
            self.assertIn(str(path), self.plugin._batches[retry_id]["expected"])
            self.assertNotIn(str(path), self.plugin._batches[retry_id]["results"])
            self.assertIn(str(path), batch["results"])

    def test_worker_flushes_ready_episode_without_waiting_for_pending_same_season(self):
        unused_movie, episode, storage = self.start_cloud_worker(telegram_aggregate_window=0)
        later = {**episode, "fileid": "later", "name": "show.S01E02.mkv", "path": "/cloud-test/show.S01E02.mkv"}
        key = self.cloud_module.record_key(episode)
        later_key = self.cloud_module.record_key(later)
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32) as hashing, \
                patch.object(self.plugin, "_send_telegram", return_value=True) as send:
            try:
                with self.plugin._condition:
                    batch_id = self.plugin._new_batch("cloud-scan")
                    self.plugin._queue_cloud_file(episode, batch_id=batch_id)
                    self.plugin._queue_cloud_file(later, delay=60, batch_id=batch_id)
                self.wait_for(lambda: (self.root / "data" / "records.json").exists()
                              and self.records().get(key, {}).get("telegram_sent"))
                self.wait_for(lambda: self.records().get(key, {}).get("source_deleted"))
                hashing.assert_called_once()
                send.assert_called_once()
                self.assertIn(later_key, self.plugin._pending)
                self.assertIn(batch_id, self.plugin._batches)
                self.assertNotIn(later_key, self.records())
                storage.delete_prepared.assert_called_once()
            finally:
                self.plugin.stop_service()

    def test_batch_registration_captures_show_season_before_processing(self):
        batch_id = self.plugin._new_batch("local-scan")
        first = "美国谍梦(2013)(tmdbid=46533).S06E07.mkv"
        second = "美国谍梦(2013)(tmdbid=46533).S06E08.mkv"
        self.plugin._telegram_aggregate = True
        self.plugin._register_batch_item(batch_id, "one", first)
        self.plugin._register_batch_item(batch_id, "two", second)
        groups = self.plugin._batches[batch_id]["groups"]
        self.assertEqual(groups["one"], groups["two"])
        self.assertEqual(groups["one"], self.module.telegram_aggregate_key(first))

    def test_new_cloud_batch_is_registered_before_sealing(self):
        item, _ = self.cloud_fixture()
        self.assertTrue(self.plugin._queue_cloud_file(item))
        batch_id = self.plugin._pending_batches[self.cloud_module.record_key(item)]
        self.assertIn(self.cloud_module.record_key(item), self.plugin._batches[batch_id]["expected"])
        self.assertTrue(self.plugin._batches[batch_id]["sealed"])

    def test_batch_flush_sends_registered_show_season_as_single_group(self):
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate_window = 0
        batch_id = self.plugin._new_batch("local-scan")
        cache = self.root / "records.json"
        first_name = "剧名.S01E01.mkv"
        second_name = "剧名.S01E02.mkv"
        first_key, second_key = "one", "two"
        records = {
            first_key: {"name": first_name, "link": "ed2k://one", "telegram_sent": False},
            second_key: {"name": second_name, "link": "ed2k://two", "telegram_sent": False},
        }
        cache.write_text(json.dumps(records), encoding="utf-8")
        for key, name in ((first_key, first_name), (second_key, second_name)):
            self.plugin._register_batch_item(batch_id, key, name)
            self.plugin._batches[batch_id]["contexts"][key] = {
                "kind": "local", "path": self.folder / name, "signature": (0, 0, 0, 0),
                "output": None, "cache_path": cache,
            }
            self.plugin._batches[batch_id]["results"].add(key)
            group_key = self.plugin._batches[batch_id]["groups"][key]
            self.plugin._batches[batch_id]["group_results"][group_key].add(key)
        with patch.object(self.plugin, "_notify_records") as notify:
            self.plugin._seal_batch(batch_id)
        notify.assert_called_once()
        self.assertEqual([record["name"] for record in notify.call_args.args[0]], [first_name, second_name])

    def test_aggregate_batch_waits_before_flush(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 600
        batch_id = self.plugin._new_batch("cloud-scan")
        self.plugin._register_batch_item(batch_id, "one", "胆大党(2024).S01E01.mkv")
        self.plugin._batches[batch_id]["results"].add("one")
        group_key = self.module.telegram_aggregate_key("胆大党(2024).S01E01.mkv")
        self.plugin._batches[batch_id]["group_results"][group_key].add("one")
        with patch.object(self.plugin, "_flush_batch") as flush:
            self.plugin._seal_batch(batch_id)
            flush.assert_not_called()
            self.plugin._batches[batch_id]["group_flush_at"][group_key] = time.monotonic() - 1
            self.plugin._maybe_flush_batch(batch_id)
            flush.assert_called_once_with(batch_id)

    def test_open_scan_batch_flushes_ready_group_without_waiting_for_scan_seal(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        batch_id = self.plugin._new_batch("cloud-scan")
        first_key = "cloud:first-show"
        second_key = "cloud:other-show"
        self.plugin._register_batch_item(batch_id, first_key, "第一部.S01E01.mkv")
        self.plugin._register_batch_item(batch_id, second_key, "第二部.S01E01.mkv")
        batch = self.plugin._batches[batch_id]
        first_group = batch["groups"][first_key]
        second_group = batch["groups"][second_key]
        batch["group_results"][first_group].add(first_key)
        batch["group_results"][second_group].add(second_key)
        batch["group_flush_at"][first_group] = time.monotonic() - 1
        batch["group_flush_at"][second_group] = time.monotonic() + 600
        with patch.object(self.plugin, "_flush_group") as flush_group:
            self.plugin._maybe_flush_batch(batch_id)
        flush_group.assert_called_once_with(batch_id, first_group)
        self.assertFalse(batch["sealed"])
        self.assertIn(batch_id, self.plugin._batches)

    def test_new_same_group_item_resets_wait_window(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 600
        batch_id = self.plugin._new_batch("cloud-scan")
        first_key = "cloud:first"
        second_key = "cloud:second"
        self.plugin._register_batch_item(batch_id, first_key, "剧名.S01E01.mkv")
        batch = self.plugin._batches[batch_id]
        group_key = batch["groups"][first_key]
        first_deadline = batch["group_flush_at"][group_key]
        self.plugin._register_batch_item(batch_id, second_key, "剧名.S01E02.mkv")
        self.assertGreater(batch["group_flush_at"][group_key], first_deadline)
        self.assertEqual(batch["group_expected"][group_key], {first_key, second_key})

    def test_different_show_season_groups_have_independent_flush_times(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        batch_id = self.plugin._new_batch("local-scan")
        first_name = "第一部.S01E01.mkv"
        second_name = "第二部.S01E01.mkv"
        first_key, second_key = "first", "second"
        self.plugin._register_batch_item(batch_id, first_key, first_name)
        self.plugin._register_batch_item(batch_id, second_key, second_name)
        batch = self.plugin._batches[batch_id]
        first_group = batch["groups"][first_key]
        second_group = batch["groups"][second_key]
        batch["group_results"][first_group].add(first_key)
        batch["group_results"][second_group].add(second_key)
        batch["group_flush_at"][first_group] = time.monotonic() - 1
        batch["group_flush_at"][second_group] = time.monotonic() + 600
        with patch.object(self.plugin, "_flush_group") as flush_group:
            self.plugin._maybe_flush_batch(batch_id)
        flush_group.assert_called_once_with(batch_id, first_group)
        self.assertIn(second_group, batch["group_expected"])
        self.assertNotIn(second_group, batch["group_flushing"])

    def test_late_same_season_item_joins_sealed_batch_during_wait(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_aggregate = True
        self.plugin._telegram_aggregate_window = 600
        original = self.plugin._new_batch("cloud-scan")
        self.plugin._register_batch_item(original, "one", "胆大党(2024).S01E01.mkv")
        self.plugin._batches[original]["results"].add("one")
        self.plugin._seal_batch(original)
        later = self.plugin._new_batch("cloud-life")
        registered = self.plugin._register_batch_item(later, "two", "胆大党(2024).S01E12.mkv")
        self.assertEqual(registered, original)
        self.assertIn("two", self.plugin._batches[original]["expected"])
        self.assertNotIn("two", self.plugin._batches[later]["expected"])

    def test_multiple_local_roots_scan_missing_overlap_and_combined_output(self):
        second = self.root / "second"
        second.mkdir()
        first_file = self.create()
        second_file = second / "second.bin"
        second_file.write_bytes(b"world")
        self.plugin._folder = f"{self.folder}\n{self.folder / 'sub'}\n{second}\n{self.root / 'missing'}"
        self.plugin.scan()
        self.assertEqual(set(self.plugin._pending), {str(first_file), str(second_file)})
        self.assertEqual(self.plugin._paths()[1], self.folder / "ed2k.txt")
        for path in (first_file, second_file):
            self.plugin._process_file(path)
            self.plugin._process_file(path)
        self.assertEqual(len(self.records()), 2)
        self.assertEqual(len((self.folder / "ed2k.txt").read_text().splitlines()), 2)

    def test_multiple_local_roots_nonrecursive_and_symlink_alias_dedup(self):
        child = self.folder / "child"
        child.mkdir()
        path = child / "file.bin"
        path.write_bytes(b"hello")
        alias = self.root / "alias"
        alias.symlink_to(self.folder, target_is_directory=True)
        self.plugin._recursive = False
        self.plugin._folder = f"{self.folder}\n{alias}"
        self.assertEqual(len(self.plugin._local_roots()), 1)
        self.assertFalse(self.plugin._eligible(path))
        self.plugin._folder += f"\n{child}"
        self.assertTrue(self.plugin._eligible(path))
        self.plugin._recursive = True
        self.assertEqual(self.plugin._local_roots(), [self.folder])

    def test_multiple_local_root_delete_rejects_outside_and_symlink(self):
        second = self.root / "second"
        second.mkdir()
        path = second / "file.bin"
        path.write_bytes(b"world")
        self.plugin._folder = f"{self.folder}\n{second}"
        self.plugin._local_delete_source = True
        self.plugin._process_file(path)
        self.assertFalse(path.exists())
        outside = self.root / "outside.bin"
        outside.write_bytes(b"hello")
        with self.assertRaises(ValueError):
            self.plugin._unlink_source(outside, outside.stat())
        link = second / "link.bin"
        link.symlink_to(outside)
        self.assertFalse(self.plugin._eligible(link))
        self.assertTrue(outside.exists())

    def test_multiple_local_watch_schedules_one_observer(self):
        second = self.root / "second"
        second.mkdir()
        self.plugin._folder = f"{self.folder}\n{second}\n{self.folder / 'child'}\n{self.root / 'missing'}"
        observer = Mock()
        with patch.object(self.module, "Observer", return_value=observer):
            self.plugin._start_monitor()
        self.assertEqual(observer.schedule.call_count, 2)
        self.assertEqual([call.args[1] for call in observer.schedule.call_args_list], [str(self.folder), str(second)])
        observer.start.assert_called_once()
        handler = observer.schedule.call_args_list[1].args[0]
        path = second / "event.bin"
        path.write_bytes(b"hello")
        handler.on_created(types.SimpleNamespace(is_directory=False, src_path=str(path)))
        self.assertIn(str(path), self.plugin._pending)

    def test_multiple_cloud_roots_scan_serially_and_filter_events(self):
        item, storage = self.cloud_fixture()
        self.plugin._cloud_folder = "/cloud-test/sub\n/cloud-test\n/second"
        second = {**item, "fileid": "456", "path": "/second/云端.mkv"}
        storage.walk.side_effect = lambda root, recursive, stopping: iter([item if root == "/cloud-test" else second, None])
        with patch.object(self.cloud_module, "CloudStorage", return_value=storage):
            for unused in range(3):
                self.plugin._cloud_scan_step()
        self.assertEqual([call.args[0] for call in storage.walk.call_args_list], ["/cloud-test", "/second"])
        self.assertEqual(sum(key.startswith("cloud:") for key in self.plugin._pending), 2)
        self.assertTrue(self.plugin._cloud_item_is_eligible(second))
        self.assertFalse(self.plugin._cloud_item_is_eligible({**item, "path": "/outside/a.mkv"}))
        nested = {**second, "path": "/second/child/a.mkv"}
        self.plugin._cloud_recursive = False
        self.assertFalse(self.plugin._cloud_item_is_eligible(nested))
        self.plugin._cloud_folder += "\n/second/child"
        self.assertTrue(self.plugin._cloud_item_is_eligible(nested))

    def test_multiple_cloud_roots_continue_after_directory_error(self):
        item, storage = self.cloud_fixture()
        self.plugin._cloud_folder = "/missing\n/cloud-test"
        storage.walk.side_effect = [self.cloud_module.CloudError("目录读取失败"), iter([item, None])]
        with patch.object(self.cloud_module, "CloudStorage", return_value=storage):
            for unused in range(3):
                self.plugin._cloud_scan_step()
        self.assertEqual(storage.walk.call_count, 2)
        self.assertIn("/missing", self.plugin._cloud_status["error"])
        self.assertEqual(sum(key.startswith("cloud:") for key in self.plugin._pending), 1)

    def test_multiple_cloud_roots_keep_existing_file_identity_and_incremental_hash(self):
        item, storage = self.cloud_fixture()
        self.plugin._cloud_folder = "/other\n/cloud-test"
        with patch.object(self.cloud_module, "hash_remote", return_value=self.module._md4(b"hello").hex()) as hashing:
            self.plugin._process_cloud_file(item)
            self.plugin._cloud_folder = "/cloud-test\n/other"
            self.plugin._process_cloud_file(item)
        hashing.assert_called_once()
        self.assertEqual(len(self.records()), 1)

    def test_cloud_generation_is_incremental_and_never_deletes(self):
        self.plugin._cloud_enabled = True
        self.plugin._cloud_storage = "115网盘Plus"
        self.plugin._cloud_folder = "/cloud-test"
        self.plugin._cloud_delete_source = True
        self.plugin._output_enabled = False
        item = {"storage": "115网盘Plus", "fileid": "123", "type": "file", "name": "云端.mkv", "path": "/cloud-test/云端.mkv", "size": 5, "modify_time": 1, "pickcode": "pick"}
        from ed2k_test_plugin import cloud_storage
        storage = Mock()
        storage.fresh.return_value = item
        self.plugin._cloud_adapter = storage
        with patch.object(cloud_storage, "hash_remote", return_value=self.module._md4(b"hello").hex()) as hashing, patch.object(self.plugin, "_unlink_source") as unlink:
            self.plugin._process_cloud_file(item)
            self.plugin._process_cloud_file(item)
        hashing.assert_called_once()
        unlink.assert_not_called()
        records = self.records()
        self.assertEqual(len(records), 1)
        record = next(iter(records.values()))
        self.assertEqual(record["source_type"], "cloud")
        self.assertFalse(record["source_deleted"])
        visible = self.plugin.recent_records()["items"][0]
        self.assertFalse(visible["can_delete"])
        self.assertEqual(visible["storage"], "115网盘Plus")
        self.assertFalse(self.plugin.delete_source(visible["id"])["ok"])
        self.plugin._output_enabled = True
        with patch.object(cloud_storage, "hash_remote", side_effect=AssertionError("unnecessary download")):
            self.plugin._process_cloud_file(item)
        self.assertIn(record["link"], (self.folder / "ed2k.txt").read_text())

    def cloud_fixture(self):
        self.plugin._cloud_enabled = True
        self.plugin._cloud_storage = "115网盘Plus"
        self.plugin._cloud_folder = "/cloud-test"
        self.plugin._output_enabled = False
        item = {"storage": "115网盘Plus", "fileid": "123", "type": "file", "name": "云端.mkv", "path": "/cloud-test/云端.mkv", "size": 5, "modify_time": 1, "pickcode": "old"}
        storage = Mock()
        storage.fresh.return_value = item
        self.plugin._cloud_adapter = storage
        return item, storage

    def test_minimum_size_skips_local_hash_send_and_delete_including_existing_record(self):
        path = self.create("small.mkv", b"hello")
        self.plugin._process_file(path)
        before = self.records()
        self.plugin._min_file_size = "6B"
        self.plugin._telegram_enabled = True
        self.plugin._local_delete_source = True
        with patch.object(self.module, "ed2k_hash") as hashing, patch.object(self.plugin, "_notify_record") as notify, patch.object(self.plugin, "_unlink_source") as unlink:
            self.plugin._process_file(path)
        hashing.assert_not_called()
        notify.assert_not_called()
        unlink.assert_not_called()
        self.assertEqual(self.records(), before)
        self.assertTrue(path.exists())

    def test_minimum_size_boundary_and_growing_local_file(self):
        path = self.create("growing.mkv", b"hello")
        self.plugin._min_file_size = "6B"
        self.plugin._process_file(path)
        self.assertFalse((self.root / "data" / "records.json").exists())
        path.write_bytes(b"hello!")
        self.plugin._process_file(path)
        self.assertEqual(self.records()[str(path.resolve())]["size"], 6)

    def cloud_delete_fixture(self):
        item, storage = self.cloud_fixture()
        self.plugin._output_enabled = True
        self.plugin._cloud_delete_source = True
        self.plugin._cloud_delete_enabled = True
        self.plugin._cloud_delete_scope = "authorized-scope"
        storage.delete_scope.return_value = "authorized-scope"
        storage.file_sha1.return_value = "a" * 40
        storage.prepare_delete.return_value = item
        storage.delete_prepared.return_value = True
        return item, storage

    def test_cloud_delete_success_keeps_link_and_does_not_repeat(self):
        item, storage = self.cloud_delete_fixture()
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32) as hashing:
            self.plugin._process_cloud_file(item)
            self.plugin._process_cloud_file(item)
        self.assertEqual(hashing.call_count, 1)
        storage.delete_prepared.assert_called_once()
        record = self.records()[self.cloud_module.record_key(item)]
        self.assertTrue(record["source_deleted"])
        self.assertEqual(record["cloud_delete_state"], "deleted")
        self.assertIn(record["link"], (self.folder / "ed2k.txt").read_text())
        self.assertFalse(self.plugin.recent_records()["items"][0]["can_delete"])

    def test_cloud_delete_needs_outputs_and_dedicated_opt_in(self):
        for flag in ("_cloud_delete_enabled", "_cloud_delete_source", "_output_enabled"):
            with self.subTest(flag=flag):
                item, storage = self.cloud_delete_fixture()
                self.plugin._min_age = 0
                setattr(self.plugin, flag, False)
                item = {**item, "fileid": flag, "name": flag + ".mkv", "path": "/cloud-test/" + flag + ".mkv"}
                storage.fresh.return_value = item
                with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
                    self.plugin._process_cloud_file(item)
                storage.delete_prepared.assert_not_called()

    def test_cloud_delete_does_not_retroactively_delete_old_links(self):
        item, storage = self.cloud_fixture()
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
            self.plugin._process_cloud_file(item)
        self.plugin._cloud_delete_source = True
        self.plugin._cloud_delete_enabled = True
        self.plugin._cloud_delete_scope = "authorized-scope"
        self.plugin._output_enabled = True
        with patch.object(self.cloud_module, "hash_remote") as hashing:
            self.plugin._process_cloud_file(item)
        hashing.assert_not_called()
        storage.delete_prepared.assert_not_called()

    def test_cloud_delete_waits_for_all_telegram_outputs(self):
        item, storage = self.cloud_delete_fixture()
        self.plugin._telegram_enabled = True
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32), patch.object(self.plugin, "_notify_record"), patch.object(self.plugin, "_telegram_target_key", return_value="targets"):
            self.plugin._process_cloud_file(item)
        storage.delete_prepared.assert_not_called()
        def complete(path, record, **kwargs):
            record.update(telegram_sent=True, telegram_target="targets")
        with patch.object(self.cloud_module, "hash_remote") as hashing, patch.object(self.plugin, "_notify_record", side_effect=complete), patch.object(self.plugin, "_telegram_target_key", return_value="targets"):
            self.plugin._process_cloud_file(item)
        hashing.assert_not_called()
        storage.delete_prepared.assert_called_once()

    def test_cloud_delete_timeout_is_uncertain_and_never_blindly_retried(self):
        item, storage = self.cloud_delete_fixture()
        storage.delete_prepared.side_effect = TimeoutError("private URL")
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32) as hashing:
            self.plugin._process_cloud_file(item)
            self.plugin._process_cloud_file(item)
        self.assertEqual(hashing.call_count, 1)
        storage.delete_prepared.assert_called_once()
        self.assertEqual(self.plugin.recent_records()["items"][0]["source_status"], "delete_uncertain")

    def test_cloud_delete_explicit_failure_retries_only_delete_at_most_three_times(self):
        item, storage = self.cloud_delete_fixture()
        storage.delete_prepared.return_value = False
        key = self.cloud_module.record_key(item)
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32) as hashing, patch.object(self.plugin, "_notify_record") as notify:
            for attempt in range(5):
                if attempt:
                    records = self.records()
                    records[key]["cloud_delete_retry_at"] = 0
                    (self.root / "data" / "records.json").write_text(json.dumps(records))
                self.plugin._process_cloud_file(item)
        self.assertEqual(hashing.call_count, 1)
        self.assertEqual(notify.call_count, 1)
        self.assertEqual(storage.delete_prepared.call_count, 3)
        self.assertFalse(self.records()[key]["source_deleted"])

    def test_cloud_delete_prepare_failure_preserves_source(self):
        item, storage = self.cloud_delete_fixture()
        storage.prepare_delete.side_effect = self.cloud_module.CloudError("changed")
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
            self.plugin._process_cloud_file(item)
        storage.delete_prepared.assert_not_called()
        self.assertEqual(self.records()[self.cloud_module.record_key(item)]["cloud_delete_state"], "blocked")

    def test_cloud_delete_checkpoint_failure_never_sends_request(self):
        item, storage = self.cloud_delete_fixture()
        original = self.plugin._write_results
        def checkpoint(output, cache, records):
            if any(record.get("cloud_delete_state") == "inflight" for record in records.values()):
                raise OSError("disk full")
            original(output, cache, records)
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32), patch.object(self.plugin, "_write_results", side_effect=checkpoint), self.assertRaises(OSError):
            self.plugin._process_cloud_file(item)
        storage.delete_prepared.assert_not_called()

    def test_cloud_delete_read_timeout_retries_checks_without_rehash_or_resend(self):
        item, storage = self.cloud_delete_fixture()
        from urllib3_future.exceptions import ReadTimeoutError
        storage.prepare_delete.side_effect = [ReadTimeoutError(None, "private", "timeout"), item]
        key = self.cloud_module.record_key(item)
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32) as hashing, patch.object(self.plugin, "_notify_record") as notify:
            self.plugin._process_cloud_file(item)
            record = self.records()[key]
            self.assertEqual(record["cloud_delete_state"], "check_retry")
            self.assertNotIn("private", record["cloud_delete_note"])
            storage.delete_prepared.assert_not_called()
            self.plugin._process_cloud_file(item)
            self.assertEqual(storage.prepare_delete.call_count, 1)
            record["cloud_delete_retry_at"] = 0
            (self.root / "data" / "records.json").write_text(json.dumps({key: record}))
            self.plugin._process_cloud_file(item)
        hashing.assert_called_once()
        notify.assert_called_once()
        storage.delete_prepared.assert_called_once()
        self.assertTrue(self.records()[key]["source_deleted"])

    def test_cloud_delete_read_timeouts_stop_after_three_checks(self):
        item, storage = self.cloud_delete_fixture()
        storage.prepare_delete.side_effect = TimeoutError("private")
        key = self.cloud_module.record_key(item)
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32) as hashing:
            for attempt in range(5):
                if attempt:
                    records = self.records()
                    records[key]["cloud_delete_retry_at"] = 0
                    (self.root / "data" / "records.json").write_text(json.dumps(records))
                self.plugin._process_cloud_file(item)
        self.assertEqual(storage.prepare_delete.call_count, 3)
        hashing.assert_called_once()
        storage.delete_prepared.assert_not_called()
        self.assertFalse(self.records()[key]["source_deleted"])

    def test_cloud_delete_check_retry_restores_after_restart_but_blocked_does_not(self):
        item, storage = self.cloud_delete_fixture()
        storage.prepare_delete.side_effect = TimeoutError()
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
            self.plugin._process_cloud_file(item)
        key = self.cloud_module.record_key(item)
        self.plugin._pending.clear()
        self.plugin._restore_cloud_delete_checks()
        self.assertIn(key, self.plugin._pending)
        self.plugin._pending.clear()
        records = self.records()
        records[key]["cloud_delete_state"] = "blocked"
        (self.root / "data" / "records.json").write_text(json.dumps(records))
        self.plugin._restore_cloud_delete_checks()
        self.assertNotIn(key, self.plugin._pending)

    def test_cloud_delete_identity_failure_is_permanent_with_reason(self):
        item, storage = self.cloud_delete_fixture()
        storage.prepare_delete.side_effect = self.cloud_module.CloudError("网盘文件SHA1变化或缺失，拒绝删除")
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
            self.plugin._process_cloud_file(item)
            self.plugin._process_cloud_file(item)
        storage.prepare_delete.assert_called_once()
        storage.delete_prepared.assert_not_called()
        record = self.records()[self.cloud_module.record_key(item)]
        self.assertEqual(record["cloud_delete_state"], "blocked")
        self.assertIn("SHA1", record["cloud_delete_note"])

    def test_cloud_delete_post_request_checkpoint_failure_stays_inflight_on_disk(self):
        item, storage = self.cloud_delete_fixture()
        original = self.plugin._write_results
        def checkpoint(output, cache, records):
            if any(record.get("cloud_delete_state") == "deleted" for record in records.values()):
                raise OSError("disk full after request")
            original(output, cache, records)
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32), patch.object(self.plugin, "_write_results", side_effect=checkpoint), self.assertRaises(OSError):
            self.plugin._process_cloud_file(item)
        self.assertEqual(self.records()[self.cloud_module.record_key(item)]["cloud_delete_state"], "inflight")
        with patch.object(self.cloud_module, "hash_remote") as hashing:
            self.plugin._process_cloud_file(item)
        hashing.assert_not_called()
        storage.delete_prepared.assert_called_once()

    def test_cloud_delete_scope_and_sha1_evidence_are_required(self):
        for failed in ("delete_scope", "file_sha1"):
            item, storage = self.cloud_delete_fixture()
            getattr(storage, failed).side_effect = self.cloud_module.CloudError("no evidence")
            item = {**item, "fileid": failed, "name": failed + ".mkv", "path": "/cloud-test/" + failed + ".mkv"}
            storage.fresh.return_value = item
            with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
                self.plugin._process_cloud_file(item)
            storage.delete_prepared.assert_not_called()

    def test_shared_recursive_controls_local_and_cloud_ranges(self):
        child = self.folder / "child"
        child.mkdir()
        path = child / "nested.mkv"
        path.write_bytes(b"hello")
        for value in (False, True):
            self.plugin.init_plugin({"folder": str(self.folder), "include_subdirectories": value})
            item, storage = self.cloud_fixture()
            self.assertIs(self.plugin._eligible(path), value)
            self.assertIs(self.plugin._cloud_item_is_eligible({**item, "path": "/cloud-test/child/nested.mkv"}), value)
            self.plugin._save_config()
            saved = self.plugin.update_config.call_args.args[0]
            self.assertIs(saved["recursive"], value)
            self.assertIs(saved["cloud_recursive"], value)
            self.assertIs(self.plugin.get_form()[1]["include_subdirectories"], value)

    def test_legacy_recursive_mismatch_survives_upgrade(self):
        self.plugin.init_plugin({"folder": str(self.folder), "recursive": False, "cloud_recursive": True})
        self.assertFalse(self.plugin._recursive)
        self.assertTrue(self.plugin._cloud_recursive)
        self.assertIsNone(self.plugin.get_form()[1]["include_subdirectories"])
        self.plugin._save_config()
        saved = self.plugin.update_config.call_args.args[0]
        self.assertFalse(saved["recursive"])
        self.assertTrue(saved["cloud_recursive"])
        self.plugin.init_plugin({**saved, "enabled": True, "include_subdirectories": None})
        self.assertFalse(self.plugin._enabled)
        self.assertFalse(self.plugin._recursive)
        self.assertTrue(self.plugin._cloud_recursive)

    def test_natural_local_scan_and_fifo_ready_queue_order(self):
        self.assertTrue(self.module.filename_order("①"))
        for name in ("S01E10.mkv", "S01E2.mkv", "S01E1.mkv"):
            self.create(name)
        self.assertEqual([path.name for path in self.plugin._iter_files(self.folder)], ["S01E1.mkv", "S01E2.mkv", "S01E10.mkv"])
        self.plugin._pending = {"/S01E10.mkv": (1, None), "/S01E2.mkv": (2, None), "/S01E1.mkv": (200, None)}
        with patch.object(self.module.time, "monotonic", return_value=100):
            self.assertEqual(self.plugin._next_pending_key(), "/S01E10.mkv")
        with patch.object(self.module.time, "monotonic", return_value=0):
            self.assertEqual(self.plugin._next_pending_key(), "/S01E10.mkv")
        self.plugin._pending = {"cloud:10": (1, {"path": "/S01E10.mkv"}), "cloud:2": (2, {"path": "/S01E2.mkv"})}
        with patch.object(self.module.time, "monotonic", return_value=100):
            self.assertEqual(self.plugin._next_pending_key(), "cloud:10")
        self.plugin._pending.clear()

    def test_cloud_fresh_normalizes_id_type_but_rejects_moved_file(self):
        item, storage = self.cloud_fixture()
        adapter = object.__new__(self.cloud_module.CloudStorage)
        adapter.list = Mock(return_value=[{**item, "fileid": 123}])
        self.assertEqual(adapter.fresh(item)["fileid"], 123)
        adapter.list.return_value = [{**item, "fileid": 123, "path": "/other/file.mkv"}]
        with self.assertRaises(self.cloud_module.CloudError):
            adapter.fresh(item)

    def test_cloud_fresh_uses_strict_path_lookup(self):
        item, storage = self.cloud_fixture()
        adapter = object.__new__(self.cloud_module.CloudStorage)
        adapter.storage = item["storage"]
        adapter.oper = Mock()
        adapter.oper.get_item_strict.return_value = {**item, "fileid": 123}
        adapter.list = Mock(side_effect=AssertionError("should use direct identity lookup"))
        self.assertEqual(adapter.fresh(item)["fileid"], 123)
        adapter.oper.get_item_strict.assert_called_once_with(Path(item["path"]))
        adapter.list.assert_not_called()

    def test_natural_cloud_walk_order(self):
        item, storage = self.cloud_fixture()
        adapter = object.__new__(self.cloud_module.CloudStorage)
        adapter.storage = "115网盘Plus"
        adapter.list = Mock(return_value=[{**item, "name": name, "path": "/cloud-test/" + name} for name in ("E10.mkv", "E2.mkv", "E1.mkv")])
        self.assertEqual([entry["name"] for entry in adapter.walk("/cloud-test", False, self.plugin._stopping) if entry], ["E1.mkv", "E2.mkv", "E10.mkv"])

    def test_legacy_integer_cloud_identity_migrates_without_hash_or_resend(self):
        item, storage = self.cloud_fixture()
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
            self.plugin._process_cloud_file(item)
        records = self.records()
        key = self.cloud_module.record_key(item)
        old_key = self.cloud_module.legacy_record_key(item)
        record = records.pop(key)
        record["cloud_fingerprint"][1] = int(item["fileid"])
        records[old_key] = record
        cache = self.root / "data" / "records.json"
        cache.write_text(json.dumps(records))
        self.plugin._output_enabled = False
        with patch.object(self.cloud_module, "hash_remote") as hashing, patch.object(self.plugin, "_notify_record") as notify:
            self.plugin._process_cloud_file(item)
        hashing.assert_not_called()
        notify.assert_not_called()
        self.assertIn(key, self.records())
        self.assertNotIn(old_key, self.records())
        self.assertEqual(self.cloud_module.record_key(item), self.cloud_module.record_key({**item, "fileid": 123}))

    def test_life_batch_queued_in_natural_name_order(self):
        item, storage, event = self.life_fixture()
        names = ("E10.mkv", "E2.mkv", "E1.mkv")
        storage.life_events.return_value = [{**event, "id": index, "file_id": str(index)} for index in range(1, 4)]
        storage.item_from_life_event.side_effect = [{**item, "fileid": str(index), "name": name, "path": "/cloud-test/" + name} for index, name in enumerate(names, 1)]
        self.plugin.poll_cloud_events()
        self.assertEqual([value[1]["name"] for value in self.plugin._pending.values()], ["E1.mkv", "E2.mkv", "E10.mkv"])

    def test_cloud_skip_reasons_distinguish_filters_from_not_ready(self):
        item, storage = self.cloud_fixture()
        self.assertEqual(self.plugin._cloud_item_skip_reason(item), "")
        self.assertIn("监控目录", self.plugin._cloud_item_skip_reason({**item, "path": "/other/a.mkv"}))
        self.assertIn("0", self.plugin._cloud_item_skip_reason({**item, "size": 0}))
        self.plugin._min_file_size = "6B"
        self.assertIn("最小文件大小", self.plugin._cloud_item_skip_reason(item))

    def test_gb_threshold_initialization_and_canonical_save(self):
        self.plugin.init_plugin({"folder": str(self.folder), "min_file_size_gb": "0.5"})
        self.plugin._save_config()
        saved = self.plugin.update_config.call_args.args[0]
        self.assertEqual(self.module.minimum_file_bytes(saved["min_file_size"]), 512 * 1024 ** 2)
        self.assertNotIn("min_file_size_gb", saved)
        self.assertEqual(self.plugin.get_form()[1]["min_file_size_gb"], "0.50")

    def test_small_file_delete_without_hash_notification_or_output(self):
        path = self.create("small.mkv", b"hello")
        self.plugin._min_file_size = "6B"
        self.plugin._delete_small_files = True
        self.plugin._output_enabled = False
        self.plugin._telegram_enabled = True
        with patch.object(self.module, "ed2k_hash") as hashing, patch.object(self.plugin, "_notify_record") as notify:
            self.plugin._process_file(path)
        self.assertFalse(path.exists())
        hashing.assert_not_called()
        notify.assert_not_called()
        self.assertFalse((self.root / "data" / "records.json").exists())

    def test_small_file_delete_waits_for_stability_and_preserves_empty(self):
        path = self.create("small.mkv", b"hello")
        empty = self.create("empty.mkv", b"")
        self.plugin._min_file_size = "6B"
        self.plugin._delete_small_files = True
        self.plugin._min_age = 60
        with patch.object(self.plugin, "_queue_event") as queue:
            self.plugin._process_file(path)
            self.plugin._process_file(empty)
        self.assertTrue(path.exists())
        self.assertTrue(empty.exists())
        self.assertEqual(queue.call_count, 2)
        self.plugin._min_age = 0
        self.plugin._process_file(path)
        self.assertFalse(path.exists())

    def test_small_file_delete_respects_boundary_and_disabled_threshold(self):
        self.plugin._delete_small_files = True
        for threshold in ("", "0", "5B"):
            with self.subTest(threshold=threshold):
                self.plugin._min_file_size = threshold
                path = self.create("boundary.mkv", b"hello")
                self.plugin._process_file(path)
                self.assertTrue(path.exists())
                self.assertEqual(self.records()[str(path.resolve())]["size"], 5)

    def test_small_file_delete_rejects_changed_file_and_symlink(self):
        path = self.create("small.mkv", b"hello")
        expected = path.stat()
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.plugin._unlink_source(path, expected)
        self.plugin._min_file_size = "100B"
        self.plugin._delete_small_files = True
        outside = self.root / "outside.mkv"
        outside.write_bytes(b"hello")
        symlink = self.folder / "link.mkv"
        symlink.symlink_to(outside)
        self.plugin._process_file(symlink)
        self.plugin._process_file(outside)
        self.assertTrue(outside.exists())

    def test_small_file_delete_configuration_round_trip(self):
        self.assertFalse(self.plugin._delete_small_files)
        self.plugin.init_plugin({"folder": str(self.folder), "delete_small_files": True, "min_file_size": "100M"})
        self.plugin._save_config()
        self.assertTrue(self.plugin.update_config.call_args.args[0]["delete_small_files"])
        self.assertFalse(self.plugin.get_form()[1]["delete_small_files"])

    def test_minimum_size_configuration_round_trip(self):
        self.plugin.init_plugin({"folder": str(self.folder), "min_file_size": "100M"})
        self.plugin._save_config()
        self.assertEqual(self.plugin.update_config.call_args.args[0]["min_file_size"], "100M")
        self.assertEqual(self.module.minimum_file_bytes(self.plugin._min_file_size), 100 * 1024 ** 2)
        self.assertEqual(self.plugin.get_form()[1]["min_file_size"], "")

    def test_minimum_size_skips_cloud_hash_lookup_notify_and_existing_link_resend(self):
        item, storage = self.cloud_fixture()
        with patch.object(self.cloud_module, "hash_remote", return_value="a" * 32):
            self.plugin._process_cloud_file(item)
        before = self.records()
        storage.reset_mock()
        self.plugin._min_file_size = "6B"
        self.plugin._telegram_enabled = True
        self.assertFalse(self.plugin._cloud_item_is_eligible(item))
        self.plugin._delete_small_files = True
        with patch.object(self.cloud_module, "hash_remote") as hashing, patch.object(self.plugin, "_notify_record") as notify:
            self.plugin._process_cloud_file(item)
        storage.fresh.assert_not_called()
        hashing.assert_not_called()
        notify.assert_not_called()
        self.assertEqual(self.records(), before)
        self.plugin._min_file_size = "5B"
        self.assertTrue(self.plugin._cloud_item_is_eligible(item))

    def test_life_events_only_queue_the_new_event_file(self):
        item, storage = self.cloud_fixture()
        self.plugin._enabled = True
        self.plugin._worker = threading.current_thread()
        self.plugin._cloud_monitor_enabled = True
        self.plugin._cloud_life_started = 10.5
        storage.life_events.return_value = [
            {"id": 3, "type": 1, "update_time": 11, "file_id": "123", "file_category": 1},
            {"id": 2, "type": 1, "update_time": 10, "file_id": "old", "file_category": 1},
            {"id": 1, "type": 3, "update_time": 11, "file_id": "ignored", "file_category": 1},
        ]
        storage.item_from_life_event.return_value = item
        with patch.object(self.plugin, "queue_cloud_scan", side_effect=AssertionError("life events must not scan the directory")):
            self.plugin.poll_cloud_events()
            self.plugin.poll_cloud_events()
        self.assertEqual(list(self.plugin._pending), [self.cloud_module.record_key(item)])
        self.assertEqual(self.plugin._cloud_status["life_events"], 1)
        self.assertEqual(self.plugin._cloud_life_cursor, 3)
        storage.item_from_life_event.assert_called_once_with(storage.life_events.return_value[0])
        self.assertEqual(self.plugin.get_service()[-1]["id"], "Ed2kFolderWatcherLife")

    def test_recursive_cloud_monitor_accepts_subdirectory_events(self):
        item, storage, event = self.life_fixture()
        self.plugin._cloud_folder = "/cloud-test"
        self.plugin._cloud_recursive = True
        nested = {**item, "path": "/cloud-test/电视剧/a.mkv"}
        storage.item_from_life_event.return_value = nested
        self.plugin.poll_cloud_events()
        self.assertIn(self.cloud_module.record_key(nested), self.plugin._pending)

    def test_shared_events_report_upstream_timestamp_and_use_cursor(self):
        item, storage, event = self.life_fixture()
        storage.life_source_latest = time.time() - 3600
        self.plugin.poll_cloud_events()
        storage.life_events.assert_called_once_with(self.plugin._cloud_life_source, after_id=0, since_time=self.plugin._cloud_life_started)
        self.assertEqual(self.plugin._cloud_status["life_source_latest"], storage.life_source_latest)
        self.assertIn("15分钟", self.plugin._cloud_status["life_source_notice"])
        storage.life_source_latest = time.time()
        self.plugin.poll_cloud_events()
        self.assertEqual(self.plugin._cloud_status["life_source_notice"], "")

    def test_shared_backlog_does_not_advance_cursor_when_candidates_are_full(self):
        item, storage, event = self.life_fixture()
        now = time.monotonic()
        self.plugin._cloud_life_candidates = {str(index): {"event": event, "expires": now+900, "attempts": 0, "due": now+60} for index in range(449)}
        self.plugin.poll_cloud_events()
        storage.life_events.assert_not_called()
        self.assertEqual(self.plugin._cloud_life_cursor, 0)
        self.assertTrue(self.plugin._cloud_status["life_truncated"])

    def test_life_events_skip_directories_outside_files_and_filters(self):
        item, storage = self.cloud_fixture()
        self.plugin._enabled = True
        self.plugin._cloud_monitor_enabled = True
        self.plugin._cloud_life_started = 10
        events = [
            {"id": 6, "type": 2, "update_time": 11, "file_id": "126", "file_category": 0},
            {"id": 5, "type": 5, "update_time": 11, "file_id": "125", "file_category": 1},
            {"id": 4, "type": 1, "update_time": 11, "file_id": "124", "file_category": 1},
            {"id": 3, "type": 1, "update_time": 11, "file_id": "123", "file_category": 1},
        ]
        storage.life_events.return_value = events
        storage.item_from_life_event.side_effect = [
            {**item, "name": "upload.part", "path": "/cloud-test/upload.part"},
            {**item, "fileid": "124", "size": 0},
            {**item, "fileid": "125", "path": "/other/outside.mkv"},
        ]
        with patch.object(self.plugin, "queue_cloud_scan", side_effect=AssertionError("life events must not scan the directory")):
            self.plugin.poll_cloud_events()
        self.assertFalse(self.plugin._pending)
        self.assertEqual(self.plugin._cloud_status["life_events"], 0)

    def test_life_move_into_folder_queues_once_and_move_out_skips(self):
        item, storage = self.cloud_fixture()
        self.plugin._enabled = True
        self.plugin._cloud_monitor_enabled = True
        self.plugin._cloud_life_started = 10
        storage.life_events.return_value = [
            {"id": 4, "type": 6, "update_time": 11, "file_id": "123", "file_category": 1},
            {"id": 3, "type": 6, "update_time": 11, "file_id": "123", "file_category": 1},
            {"id": 2, "type": 6, "update_time": 11, "file_id": "124", "file_category": 1},
        ]
        storage.item_from_life_event.side_effect = [{**item, "fileid": "124", "path": "/other/云端.mkv"}, item]
        self.plugin.poll_cloud_events()
        self.assertEqual(list(self.plugin._pending), [self.cloud_module.record_key(item)])
        self.assertEqual(self.plugin._cloud_status["life_events"], 1)

    def life_fixture(self):
        item, storage = self.cloud_fixture()
        self.plugin._enabled = True
        self.plugin._cloud_monitor_enabled = True
        self.plugin._cloud_life_started = 10
        event = {"id": 1, "type": 14, "update_time": 11, "file_id": "123", "file_category": 1}
        storage.life_events.return_value = [event]
        return item, storage, event

    def test_life_file_outside_then_renamed_inside_is_not_lost(self):
        item, storage, event = self.life_fixture()
        storage.item_from_life_event.side_effect = [{**item, "path": "/资源池/a.mkv"}, item]
        self.module.logger.reset_mock()
        with patch.object(self.plugin, "queue_cloud_scan", side_effect=AssertionError("must not scan")), patch.object(self.module.time, "monotonic", return_value=100):
            self.plugin.poll_cloud_events()
            self.assertFalse(self.plugin._pending)
            self.assertIn("123", self.plugin._cloud_life_candidates)
            self.assertFalse(any("不在所选网盘存储或监控目录" in str(call) for call in self.module.logger.info.call_args_list))
            storage.life_events.return_value = [{**event, "id": 2, "type": 24}]
            self.plugin.poll_cloud_events()
        self.assertIn(self.cloud_module.record_key(item), self.plugin._pending)
        self.assertFalse(self.plugin._cloud_life_candidates)

    def test_life_delayed_recheck_without_another_event(self):
        item, storage, event = self.life_fixture()
        storage.item_from_life_event.side_effect = [None, item]
        with patch.object(self.module.time, "monotonic", return_value=100):
            self.plugin.poll_cloud_events()
            self.plugin.poll_cloud_events()
        self.assertEqual(storage.item_from_life_event.call_count, 1)
        with patch.object(self.module.time, "monotonic", return_value=160):
            self.plugin.poll_cloud_events()
        self.assertIn(self.cloud_module.record_key(item), self.plugin._pending)

    def test_life_rename_only_never_processes_old_file(self):
        item, storage, event = self.life_fixture()
        storage.life_events.return_value = [{**event, "type": 24}]
        self.plugin.poll_cloud_events()
        storage.item_from_life_event.assert_not_called()
        self.assertFalse(self.plugin._pending)

    def test_life_late_old_event_is_not_replayed_after_cursor_advances(self):
        item, storage, event = self.life_fixture()
        storage.item_from_life_event.return_value = item
        self.plugin.poll_cloud_events()
        self.plugin._pending.clear()
        storage.life_events.return_value = [{**event, "id": 2, "update_time": 9}]
        self.plugin.poll_cloud_events()
        self.assertFalse(self.plugin._pending)
        storage.item_from_life_event.assert_called_once()

    def test_life_rechecks_expire_and_have_attempt_limit(self):
        item, storage, event = self.life_fixture()
        storage.item_from_life_event.return_value = None
        for attempt in range(11):
            with patch.object(self.module.time, "monotonic", return_value=100 + 60 * attempt):
                self.plugin.poll_cloud_events()
        self.assertEqual(storage.item_from_life_event.call_count, 10)
        self.assertFalse(self.plugin._cloud_life_candidates)
        self.plugin._cloud_life_cursor = 0
        with patch.object(self.module.time, "monotonic", return_value=1000):
            self.plugin.poll_cloud_events()
        with patch.object(self.module.time, "monotonic", return_value=1901):
            self.plugin.poll_cloud_events()
        self.assertFalse(self.plugin._cloud_life_candidates)
        self.assertEqual(storage.item_from_life_event.call_count, 11)

    def test_life_deleted_candidate_is_cancelled(self):
        item, storage, event = self.life_fixture()
        storage.item_from_life_event.return_value = None
        self.plugin.poll_cloud_events()
        storage.life_events.return_value = [{**event, "id": 2, "type": 22}]
        self.plugin.poll_cloud_events()
        self.assertFalse(self.plugin._cloud_life_candidates)
        self.assertEqual(storage.item_from_life_event.call_count, 1)

    def test_life_lookup_failure_backs_off_per_candidate_and_continues(self):
        item, storage, event = self.life_fixture()
        second_event = {**event, "id": 2, "file_id": "124"}
        second_item = {**item, "fileid": "124", "path": "/cloud-test/second.mkv", "name": "second.mkv"}
        storage.life_events.return_value = [event, second_event]
        storage.item_from_life_event.side_effect = [
            self.cloud_module.CloudError("生活事件文件路径查询失败（ProtocolError），保留候选等待退避复查"),
            second_item,
        ]
        with patch.object(self.module.time, "monotonic", return_value=100):
            self.plugin.poll_cloud_events()
        self.assertEqual(storage.item_from_life_event.call_count, 2)
        self.assertIn("123", self.plugin._cloud_life_candidates)
        self.assertEqual(self.plugin._cloud_life_candidates["123"]["due"], 160)
        self.assertEqual(self.plugin._cloud_life_candidates["123"]["attempts"], 1)
        self.assertNotIn("124", self.plugin._cloud_life_candidates)
        self.assertEqual(self.plugin._cloud_life_retry_after, 0)
        self.assertEqual(self.plugin._cloud_status["life_events"], 1)
        self.assertIn("其他候选继续处理", self.plugin._cloud_status["life_error"])

    def test_life_lookup_budget_and_candidate_capacity_are_bounded(self):
        item, storage, event = self.life_fixture()
        storage.life_events.return_value = [{**event, "id": index, "file_id": str(index)} for index in range(1, 600)]
        storage.item_from_life_event.return_value = None
        with patch.object(self.module.time, "monotonic", return_value=100):
            self.plugin.poll_cloud_events()
        self.assertEqual(len(self.plugin._cloud_life_candidates), 512)
        self.assertEqual(storage.item_from_life_event.call_count, 8)

    def test_life_disabled_or_failure_does_not_start_downloads(self):
        item, storage = self.cloud_fixture()
        self.plugin._enabled = True
        self.plugin.poll_cloud_events()
        storage.life_events.assert_not_called()
        self.plugin._cloud_monitor_enabled = True
        storage.life_events.side_effect = RuntimeError("secret url")
        self.plugin.poll_cloud_events()
        self.assertIn("RuntimeError", self.plugin._cloud_status["life_error"])
        self.assertNotIn("secret", self.plugin._cloud_status["life_error"])
        self.assertFalse(self.plugin._pending)
        self.plugin.poll_cloud_events()
        storage.life_events.assert_called_once()
        self.assertIsNotNone(self.plugin._cloud_status["life_retry_at"])

    def test_cloud_failures_back_off_and_success_clears_stale_error(self):
        item, storage = self.cloud_fixture()
        self.plugin._retry_limit = 10
        key = self.cloud_module.record_key(item)
        for delay in (300, 600, 1200, 2400, 2400):
            self.plugin._stopping.clear()
            self.plugin._pending = {key: (0, item)}
            with patch.object(self.plugin, "_process_cloud_file", side_effect=self.cloud_module.CloudError("ReadTimeout")), patch.object(self.plugin, "_queue_cloud_file", side_effect=lambda *args, **kwargs: self.plugin._stopping.set()) as retry, patch.object(self.plugin._condition, "wait", side_effect=AssertionError("retry did not stop worker")):
                self.plugin._work()
            retry.assert_called_once_with(item, delay=delay)
            self.assertIsNotNone(self.plugin._cloud_status["retry_at"])
        self.plugin._cloud_succeeded(key)
        self.assertEqual(self.plugin._cloud_status["error"], "")
        self.assertIsNone(self.plugin._cloud_status["retry_at"])
        self.assertNotIn(key, self.plugin._cloud_failures)

    def test_cloud_legacy_record_survives_repeated_pickcode_changes_without_hash_or_send(self):
        item, storage = self.cloud_fixture()
        cloud_storage = self.cloud_module
        with patch.object(cloud_storage, "hash_remote", return_value=self.module._md4(b"hello").hex()):
            self.plugin._process_cloud_file(item)
        records = self.records()
        key = cloud_storage.record_key(item)
        record = records[key]
        record["cloud_fingerprint"] = cloud_storage.fingerprint(item) + ["legacy-pickcode"]
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@receiver"
        record["telegram_sent"] = True
        record["telegram_target"] = self.plugin._telegram_target_key()
        record["telegram_sent_at"] = 123
        expected = {**record, "cloud_fingerprint": cloud_storage.fingerprint(item)}
        _, _, cache_path = self.plugin._paths()
        self.plugin._write_results(None, cache_path, records)
        with patch.object(cloud_storage, "hash_remote", side_effect=AssertionError("unnecessary download")) as hashing, patch.object(self.plugin, "_notify_record") as notify:
            for pickcode in ("new", "newer", "latest"):
                current = {**item, "pickcode": pickcode}
                storage.fresh.return_value = current
                self.plugin._process_cloud_file(current)
        hashing.assert_not_called()
        notify.assert_not_called()
        self.assertEqual(storage.fresh.call_count, 1)
        self.assertEqual(self.records()[key], expected)
        self.assertFalse(self.plugin._pending)

    def test_cloud_first_hash_uses_latest_pickcode_from_fresh_listing(self):
        item, storage = self.cloud_fixture()
        latest = {**item, "pickcode": "latest"}
        storage.fresh.return_value = latest
        with patch.object(self.cloud_module, "hash_remote", return_value=self.module._md4(b"hello").hex()) as hashing:
            self.plugin._process_cloud_file(item)
        hashing.assert_called_once()
        self.assertEqual(hashing.call_args.args[1]["pickcode"], "latest")
        self.assertEqual(len(self.records()), 1)
        self.assertFalse(self.plugin._pending)

    def test_cloud_changed_size_or_modify_time_still_rehashes(self):
        item, storage = self.cloud_fixture()
        with patch.object(self.cloud_module, "hash_remote", return_value=self.module._md4(b"hello").hex()):
            self.plugin._process_cloud_file(item)
        for field, value in (("size", 6), ("modify_time", 2)):
            with self.subTest(field=field):
                item = {**item, field: value, "pickcode": "new"}
                storage.fresh.return_value = item
                with patch.object(self.cloud_module, "hash_remote", return_value=self.module._md4(b"hello!").hex()) as hashing:
                    self.plugin._process_cloud_file(item)
                hashing.assert_called_once()
                record = self.records()[self.cloud_module.record_key(item)]
                self.assertEqual(record["cloud_fingerprint"], self.cloud_module.fingerprint(item))

    def test_cloud_failure_does_not_save_or_send_link(self):
        self.plugin._cloud_enabled = True
        self.plugin._cloud_storage = "115网盘Plus"
        self.plugin._cloud_folder = "/cloud-test"
        item = {"storage": "115网盘Plus", "fileid": "123", "type": "file", "name": "云端.mkv", "path": "/cloud-test/云端.mkv", "size": 5, "modify_time": 1, "pickcode": "pick"}
        from ed2k_test_plugin import cloud_storage
        storage = Mock()
        storage.fresh.return_value = item
        self.plugin._cloud_adapter = storage
        with patch.object(cloud_storage, "hash_remote", side_effect=cloud_storage.CloudError("short read")), patch.object(self.plugin, "_notify_record") as notify:
            with self.assertRaises(cloud_storage.CloudError):
                self.plugin._process_cloud_file(item)
        notify.assert_not_called()
        self.assertFalse((self.root / "data/records.json").exists())

    def test_cloud_scan_requires_enabled_and_has_own_schedule(self):
        self.assertFalse(self.plugin.queue_cloud_scan()["ok"])
        self.plugin._enabled = True
        self.plugin._cloud_enabled = True
        self.plugin._cloud_folder = "/cloud-test"
        self.plugin._worker = threading.current_thread()
        self.assertTrue(self.plugin.queue_cloud_scan()["ok"])
        self.assertTrue(self.plugin.queue_cloud_scan()["ok"])
        self.assertEqual(list(self.plugin._pending), ["__cloud_scan__"])
        self.assertEqual(self.plugin.get_service(), [])
        self.plugin._cloud_scan_enabled = True
        self.assertEqual(self.plugin.get_service()[0]["id"], "Ed2kFolderWatcherCloud")

    def test_cloud_schedule_switch_does_not_disable_manual_or_life_events(self):
        item, storage = self.cloud_fixture()
        self.plugin._enabled = True
        self.plugin._worker = threading.current_thread()
        self.plugin._cloud_scan_enabled = False
        self.plugin._cloud_monitor_enabled = True
        self.assertEqual([service["id"] for service in self.plugin.get_service()], ["Ed2kFolderWatcherLife"])
        self.assertTrue(self.plugin.queue_cloud_scan()["ok"])
        self.plugin._pending.clear()
        storage.life_events.return_value = [{"id": 99, "type": 1, "update_time": self.plugin._cloud_life_started + 1, "file_id": "123", "file_category": 1}]
        storage.item_from_life_event.return_value = item
        self.plugin.poll_cloud_events()
        self.assertIn(self.cloud_module.record_key(item), self.plugin._pending)
        self.assertNotIn("__cloud_scan__", self.plugin._pending)
        self.plugin._cloud_enabled = False
        self.assertEqual(self.plugin.get_service(), [])

    def test_cloud_schedule_defaults_and_legacy_upgrade(self):
        self.assertFalse(self.plugin._cloud_scan_enabled)
        with patch.object(self.plugin, "_refresh_link_names"):
            self.plugin.init_plugin({"cloud_enabled": True, "cloud_folder": "/cloud-test"})
        self.assertTrue(self.plugin._cloud_scan_enabled)
        self.plugin.init_plugin({"cloud_enabled": True, "cloud_folder": "/cloud-test", "cloud_scan_enabled": False})
        self.assertFalse(self.plugin._cloud_scan_enabled)
        self.plugin._save_config()
        self.assertIs(self.plugin.update_config.call_args.args[0]["cloud_scan_enabled"], False)

    def test_form_uses_updated_headings_and_cloud_schedule_switch(self):
        form, defaults = self.plugin.get_form()
        fields = form[0]["content"]
        self.assertEqual([field["text"] for field in fields if field["component"] == "VCardTitle"], ["通用设置", "本地计算，上传115", "本地监控", "网盘监控", "ED2K链接自动转发", "FUCK孤本"])
        models = {field.get("props", {}).get("model"): field for field in fields}
        self.assertEqual(models["cloud_scan_enabled"]["props"]["label"], "网盘定时增量补扫")
        self.assertEqual(models["cloud_folder"]["props"]["label"], "网盘监控目录")
        self.assertEqual(models["cloud_cron"]["props"]["label"], "网盘补扫计划")
        self.assertIn("不扫描已有文件", models["cloud_monitor_enabled"]["props"]["hint"])
        self.assertFalse(defaults["cloud_scan_enabled"])

    def test_empty_file_never_hashes_sends_or_deletes(self):
        path = self.create(data=b"")
        self.plugin._local_delete_source = True
        self.plugin._telegram_enabled = True
        with patch.object(self.module, "ed2k_hash", side_effect=AssertionError("hashed")), patch.object(self.plugin, "_send_telegram", side_effect=AssertionError("sent")):
            self.plugin._process_file(path)
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "data/records.json").exists())
        self.assertIn(str(path), self.plugin._pending)

    def test_empty_file_wait_is_logged_once_and_retried_without_warning(self):
        path = self.create(data=b"")
        self.module.logger.reset_mock()
        with patch.object(self.plugin, "_queue_event") as queue:
            self.plugin._process_file(path)
            self.plugin._process_file(path)
        self.assertEqual(queue.call_count, 2)
        queue.assert_called_with(path, delay=60)
        self.module.logger.info.assert_called_once()
        self.module.logger.warning.assert_not_called()
        self.assertIn(str(path), self.plugin._empty_files_waiting)

    def test_empty_file_later_filled_is_processed(self):
        path = self.create(data=b"")
        self.plugin._process_file(path)
        path.write_bytes(b"complete file")
        self.plugin._process_file(path)
        self.assertGreater(self.records()[str(path)]["size"], 0)
        self.assertNotIn(str(path), self.plugin._empty_files_waiting)

    def test_invalid_empty_hash_not_published_or_deleted(self):
        path = self.create()
        self.plugin._local_delete_source = True
        with patch.object(self.module, "ed2k_hash", return_value=self.module.EMPTY_MD4), patch.object(self.plugin, "_send_telegram", side_effect=AssertionError("sent")):
            self.plugin._process_file(path)
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "data/records.json").exists())

    def test_hash_rejects_short_read(self):
        path = self.create()
        handle = Mock()
        with path.open("rb") as original:
            handle.fileno.return_value = original.fileno()
            handle.read.return_value = b""
            manager = Mock()
            manager.__enter__ = Mock(return_value=handle)
            manager.__exit__ = Mock(return_value=False)
            with patch.object(Path, "open", return_value=manager), self.assertRaises(OSError):
                self.module.ed2k_hash(path)

    def test_invalid_history_excluded_from_txt_and_marked(self):
        path = self.create()
        self.plugin._process_file(path)
        records = self.records()
        invalid = dict(records[str(path)])
        invalid.update(size=0, link=f"ed2k://|file|empty.mkv|0|{self.module.EMPTY_MD4}|/", source_deleted=True)
        records[str(self.folder / "empty.mkv")] = invalid
        self.plugin._write_results(self.folder / "ed2k.txt", self.root / "data/records.json", records)
        self.assertNotIn("|0|", (self.folder / "ed2k.txt").read_text())
        item = next(item for item in self.plugin.recent_records()["items"] if not item["link_valid"])
        self.assertIn("0", item["link_error"])
        self.assertFalse(item["can_delete"])
        self.assertIn(str(self.folder / "empty.mkv"), self.records())

    def test_invalid_history_regenerates_with_delivery_reset(self):
        path = self.create()
        self.plugin._process_file(path)
        records = self.records()
        records[str(path)].update(link=f"ed2k://|file|test.bin|0|{self.module.EMPTY_MD4}|/", telegram_sent=True)
        self.plugin._write_results(None, self.root / "data/records.json", records)
        self.plugin._process_file(path)
        self.assertFalse(self.module.record_problem(self.records()[str(path)]))
        self.assertFalse(self.records()[str(path)]["telegram_sent"])

    def test_manual_delete_preserves_link_record(self):
        path = self.create()
        self.plugin._process_file(path)
        item = self.plugin.recent_records()["items"][0]
        self.assertTrue(item["can_delete"])
        result = self.plugin.delete_source(item["id"])
        self.assertTrue(result["ok"])
        self.assertFalse(path.exists())
        record = self.records()[str(path)]
        self.assertEqual(record["link"], item["link"])
        self.assertEqual(record["delete_method"], "manual")
        self.assertFalse(self.plugin.delete_source(item["id"])["ok"])

    def test_manual_delete_modified_source_rejected(self):
        path = self.create()
        self.plugin._process_file(path)
        item = self.plugin.recent_records()["items"][0]
        path.write_bytes(b"new content")
        self.assertFalse(self.plugin.delete_source(item["id"])["ok"])
        self.assertTrue(path.exists())

    def test_manual_delete_legacy_same_metadata_wrong_content_rejected(self):
        import os
        path = self.create()
        self.plugin._process_file(path)
        records = self.records()
        record = records[str(path)]
        for name in ("inode", "device", "ctime_ns"):
            record.pop(name)
        self.plugin._write_results(None, self.root / "data/records.json", records)
        path.write_bytes(b"other")
        os.utime(path, ns=(record["mtime_ns"], record["mtime_ns"]))
        item = self.plugin.recent_records()["items"][0]
        self.assertFalse(self.plugin.delete_source(item["id"])["ok"])
        self.assertTrue(path.exists())

    def test_manual_delete_outside_monitor_or_symlink_rejected(self):
        path = self.create()
        self.plugin._process_file(path)
        item = self.plugin.recent_records()["items"][0]
        outside = self.root / "outside.bin"
        path.rename(outside)
        path.symlink_to(outside)
        self.assertFalse(self.plugin.delete_source(item["id"])["ok"])
        self.assertTrue(outside.exists())
        self.plugin._folder = str(self.root / "different")
        self.assertFalse(self.plugin.delete_source(item["id"])["ok"])

    def test_manual_delete_rechecks_after_hash(self):
        path = self.create()
        self.plugin._process_file(path)
        item = self.plugin.recent_records()["items"][0]
        digest = item["link"].split("|")[4]
        def change(*args):
            path.write_bytes(b"changed")
            return digest
        with patch.object(self.module, "ed2k_hash", side_effect=change):
            self.assertFalse(self.plugin.delete_source(item["id"])["ok"])
        self.assertTrue(path.exists())

    def test_manual_delete_storage_failure_does_not_delete(self):
        path = self.create()
        self.plugin._process_file(path)
        item = self.plugin.recent_records()["items"][0]
        with patch.object(self.plugin, "_write_results", side_effect=OSError("disk full")):
            self.assertFalse(self.plugin.delete_source(item["id"])["ok"])
        self.assertTrue(path.exists())

    def test_manual_delete_invalid_history_rejected(self):
        path = self.create(data=b"")
        record = {"name": path.name, "size": 0, "mtime_ns": path.stat().st_mtime_ns,
                  "link": f"ed2k://|file|test.bin|0|{self.module.EMPTY_MD4}|/", "source_deleted": False}
        self.plugin._write_results(None, self.root / "data/records.json", {str(path): record})
        item = self.plugin.recent_records()["items"][0]
        self.assertFalse(item["link_valid"])
        self.assertFalse(item["can_delete"])
        self.assertFalse(self.plugin.delete_source(item["id"])["ok"])
        self.assertTrue(path.exists())

    def test_manual_delete_directory_symlink_swap_rejected(self):
        folder = self.folder / "subdir"
        folder.mkdir()
        path = folder / "test.bin"
        path.write_bytes(b"hello")
        self.plugin._process_file(path)
        item = self.plugin.recent_records()["items"][0]
        outside = self.root / "outside"
        digest = item["link"].split("|")[4]
        def replace_parent(*args):
            folder.rename(outside)
            folder.symlink_to(outside, target_is_directory=True)
            return digest
        with patch.object(self.module, "ed2k_hash", side_effect=replace_parent):
            self.assertFalse(self.plugin.delete_source(item["id"])["ok"])
        self.assertTrue((outside / "test.bin").exists())

    def test_configured_monitor_symlink_still_deletes_correct_file(self):
        alias = self.root / "alias"
        alias.symlink_to(self.folder, target_is_directory=True)
        self.plugin._folder = str(alias)
        self.plugin._local_delete_source = True
        path = self.create()
        self.plugin._process_file(alias / path.name)
        self.assertFalse(path.exists())

    def test_multiple_targets_normalize_and_deduplicate(self):
        self.plugin._telegram_chat_id = "@Receiver\nhttps://t.me/receiver, -100123；@group|123;@other|"
        self.plugin._telegram_thread_id = "456"
        self.assertEqual(self.plugin._telegram_targets(), [("@Receiver", 456), ("-100123", 456), ("@group", 123), ("@other", None)])

    def test_multiple_targets_invalid_or_empty_rejected(self):
        for value in ("", "@valid\ninvalid target", "@group|0", "@group|12|34", ";\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.plugin._telegram_chat_id = value
                self.plugin._telegram_targets()

    def test_multiple_targets_limit(self):
        self.plugin._telegram_chat_id = "\n".join(f"@target{number}" for number in range(51))
        with self.assertRaises(ValueError):
            self.plugin._telegram_targets()

    def test_multi_target_partial_delivery_retry_and_checkpoint(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first\n@second\n@third"
        record = {"link": "pure-link", "telegram_sent": False}
        checkpoint = Mock()
        with patch.object(self.plugin, "_send_telegram", side_effect=[True, False, True]) as sender:
            self.plugin._notify_record(Path("test.bin"), record, checkpoint)
        self.assertEqual(sender.call_count, 3)
        self.assertEqual(checkpoint.call_count, 2)
        self.assertFalse(record["telegram_sent"])
        record = json.loads(json.dumps(record))
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), record)
        sender.assert_called_once_with(Path("test.bin"), "pure-link", target=("@second", None))
        self.assertTrue(record["telegram_sent"])

    def test_multi_target_reorder_and_add_only_new(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first\n@second"
        record = {"link": "pure-link"}
        with patch.object(self.plugin, "_send_telegram", return_value=True):
            self.plugin._notify_record(Path("test.bin"), record)
        key = self.plugin._telegram_target_key()
        self.plugin._telegram_chat_id = "https://t.me/SECOND;first"
        self.assertEqual(key, self.plugin._telegram_target_key())
        self.plugin._telegram_chat_id += ";@third"
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), record)
        sender.assert_called_once_with(Path("test.bin"), "pure-link", target=("@third", None))

    def test_stale_record_does_not_resend_after_settings_reload(self):
        config = {
            "folder": str(self.folder), "min_age": 0, "telegram_enabled": True,
            "telegram_chat_id": "@first,@second",
        }
        self.plugin.init_plugin(config)
        path = self.create()
        with patch.object(self.plugin, "_send_telegram", return_value=False):
            self.plugin._process_file(path)
        stale = self.records()
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(path, stale[str(path)])
        self.assertEqual(sender.call_count, 2)
        self.plugin._write_results(None, self.plugin._paths()[2], stale)
        overwritten = json.loads(json.dumps(stale))
        overwritten[str(path)].update(telegram_sent=False, telegram_target="", telegram_deliveries={})
        self.plugin._write_results(None, self.plugin._paths()[2], overwritten)
        self.plugin.init_plugin({**config, "telegram_aggregate_window": 30})
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_records(list(overwritten.values()))
        sender.assert_not_called()
        self.assertTrue(overwritten[str(path)]["telegram_sent"])

    def test_aggregate_honors_existing_completed_target_without_delivery_map(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        record = {
            "name": "show.S01E01.mkv", "link": "existing-link", "telegram_sent": True,
            "telegram_target": self.plugin._telegram_target_key(),
        }
        with patch.object(self.plugin, "_send_telegram_text", return_value=True) as sender:
            self.plugin._notify_records([record])
        sender.assert_not_called()
        self.assertTrue(record["telegram_sent"])

    def test_aggregate_batch_sends_only_new_target_after_target_change(self):
        batch_id, batch, paths, group_key = self.prepare_partial_aggregate()
        records = self.records()
        record = records[str(paths[0])]
        with patch.object(self.plugin, "_send_telegram", return_value=True):
            self.plugin._notify_record(paths[0], record)
        self.plugin._write_results(None, self.plugin._paths()[2], records)
        self.plugin._telegram_chat_id = "@receiver,@new"
        batch["sealed"] = True
        batch["group_flush_at"][group_key] = time.monotonic() - 1
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._maybe_flush_batch(batch_id)
        sender.assert_called_once_with(Path("聚合链接"), record["link"], target=("@new", None))

    def test_delivery_receipt_survives_record_checkpoint_failure(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        record = {"link": "completed-link"}
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            with self.assertRaises(OSError):
                self.plugin._notify_record(
                    Path("test.bin"), record, Mock(side_effect=OSError("record write failed")),
                )
        sender.assert_called_once()
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), {"link": "completed-link"})
        sender.assert_not_called()

    def test_duplicate_links_in_one_batch_are_sent_only_once(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        for aggregate in (False, True):
            with self.subTest(aggregate=aggregate):
                self.plugin._telegram_aggregate = aggregate
                records = [
                    {"name": "show.S01E01.mkv", "link": f"duplicate-link-{aggregate}"}
                    for _ in range(2)
                ]
                with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
                    self.plugin._notify_records(records)
                sender.assert_called_once_with(
                    Path("聚合链接"), f"duplicate-link-{aggregate}", target=("@first", None),
                )
                self.assertTrue(all(record["telegram_sent"] for record in records))

    def test_delivery_receipts_do_not_suppress_changed_links_or_new_targets(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        with patch.object(self.plugin, "_send_telegram", return_value=True):
            self.plugin._notify_record(Path("test.bin"), {"link": "first-link"})
        self.plugin._telegram_chat_id = "@first,@second"
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), {"link": "first-link"})
        sender.assert_called_once_with(Path("test.bin"), "first-link", target=("@second", None))
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), {"link": "changed-link"})
        self.assertEqual(sender.call_count, 2)

    def test_partial_delivery_survives_reload_and_target_reordering(self):
        config = {
            "folder": str(self.folder), "telegram_enabled": True,
            "telegram_chat_id": "@first,@second",
        }
        self.plugin.init_plugin(config)
        with patch.object(self.plugin, "_send_telegram", side_effect=[True, False]):
            self.plugin._notify_record(Path("test.bin"), {"link": "partially-sent-link"})
        self.plugin.init_plugin({**config, "telegram_chat_id": "https://t.me/SECOND,first"})
        record = {"link": "partially-sent-link"}
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_records([record])
        sender.assert_called_once_with(Path("聚合链接"), "partially-sent-link", target=("@SECOND", None))
        self.assertTrue(record["telegram_sent"])

    def test_historical_delivery_receipts_are_imported_before_queue_restore(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        record = {
            "link": "historically-sent-link", "telegram_sent": True,
            "telegram_target": self.plugin._telegram_target_key(),
        }
        self.plugin._write_results(None, self.plugin._paths()[2], {"old": record})
        self.plugin.init_plugin({
            "folder": str(self.folder), "telegram_enabled": True, "telegram_chat_id": "@first",
        })
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_records([{"link": "historically-sent-link"}])
        sender.assert_not_called()

    def test_normal_and_ordinary_deliveries_remain_independent(self):
        config = {
            "folder": str(self.folder), "telegram_enabled": True, "telegram_chat_id": "@first",
            "ordinary_upload_telegram_enabled": True, "ordinary_upload_telegram_targets": "@first",
        }
        self.plugin.init_plugin(config)
        with patch.object(self.plugin, "_send_telegram", return_value=True) as normal, \
                patch.object(self.plugin, "_send_telegram_user", return_value=True) as ordinary:
            self.plugin._notify_record(Path("test.bin"), {"link": "shared-link"})
            self.plugin._notify_ordinary_upload_record({"link": "shared-link"})
        normal.assert_called_once()
        ordinary.assert_called_once()
        self.plugin.init_plugin(config)
        with patch.object(self.plugin, "_send_telegram", return_value=True) as normal, \
                patch.object(self.plugin, "_send_telegram_user", return_value=True) as ordinary:
            self.plugin._notify_records([{"link": "shared-link"}])
            self.plugin._notify_ordinary_upload_record({"link": "shared-link"})
        normal.assert_not_called()
        ordinary.assert_not_called()

    def test_delivery_receipts_are_bound_to_account_and_topic(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        with patch("ed2k_test_plugin.user_account.TelegramUserAccount.identity", return_value="account-one"), \
                patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), {"link": "account-bound-link"})
        sender.assert_called_once()
        with patch("ed2k_test_plugin.user_account.TelegramUserAccount.identity", return_value="account-two"), \
                patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), {"link": "account-bound-link"})
            self.plugin._telegram_thread_id = "123"
            self.plugin._notify_record(Path("test.bin"), {"link": "account-bound-link"})
        self.assertEqual(sender.call_count, 2)

    def test_simultaneous_single_and_aggregate_delivery_send_only_once(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        started = threading.Event()
        release = threading.Event()
        failures = []

        def send(*args, **kwargs):
            started.set()
            if not release.wait(timeout=5):
                raise TimeoutError("delivery not released")
            return True

        def notify(aggregate):
            try:
                record = {"link": "concurrent-link"}
                if aggregate:
                    self.plugin._notify_records([record])
                else:
                    self.plugin._notify_record(Path("test.bin"), record)
            except Exception as failure:
                failures.append(failure)

        with patch.object(self.plugin, "_send_telegram", side_effect=send) as sender:
            first = threading.Thread(target=notify, args=(False,))
            second = threading.Thread(target=notify, args=(True,))
            try:
                first.start()
                self.assertTrue(started.wait(timeout=5))
                second.start()
            finally:
                release.set()
                first.join(timeout=5)
                if second.ident is not None:
                    second.join(timeout=5)
            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
            self.assertEqual(failures, [])
            sender.assert_called_once()

    def test_delivery_store_write_failure_blocks_further_sends_until_persisted(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first"
        store = self.plugin._telegram_delivery_store
        with patch.object(store, "atomic_write", side_effect=OSError("disk full")), \
                patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            with self.assertRaises(OSError):
                self.plugin._notify_record(Path("test.bin"), {"link": "persist-failure-link"})
            with self.assertRaises(OSError):
                self.plugin._notify_record(Path("test.bin"), {"link": "persist-failure-link"})
            sender.assert_called_once()
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), {"link": "persist-failure-link"})
        sender.assert_not_called()

    def test_corrupt_delivery_store_stops_plugin_without_sending_or_deleting(self):
        path = self.create()
        journal = self.root / "data" / "telegram_deliveries.json"
        journal.write_text("invalid json")
        with patch.object(self.module.threading, "Thread") as worker:
            self.plugin.init_plugin({
                "folder": str(self.folder), "enabled": True, "telegram_enabled": True,
                "telegram_chat_id": "@first", "local_delete_source": True,
            })
        self.assertFalse(self.plugin._enabled)
        worker.assert_not_called()
        with patch.object(self.plugin, "_send_telegram") as sender:
            with self.assertRaises(ValueError):
                self.plugin._notify_record(path, {"link": "blocked-link"})
        sender.assert_not_called()
        self.assertTrue(path.exists())
        self.assertEqual(journal.read_text(), "invalid json")

    def test_multi_target_legacy_delivery_migrates(self):
        import hashlib
        from ed2k_test_plugin.user_account import TelegramUserAccount
        self.plugin._telegram_enabled = True
        identity = TelegramUserAccount(Path(self.plugin.get_data_path())).identity()
        legacy = hashlib.sha256(f"user|{identity}|@first|".encode()).hexdigest()
        record = {"link": "pure-link", "telegram_sent": True, "telegram_target": legacy}
        self.plugin._telegram_chat_id = "@first\n@second"
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._notify_record(Path("test.bin"), record)
        sender.assert_called_once_with(Path("test.bin"), "pure-link", target=("@second", None))

    def test_multi_target_checkpoint_failure_stops_delivery(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first\n@second"
        with patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            with self.assertRaises(OSError):
                self.plugin._notify_record(Path("test.bin"), {"link": "pure-link"}, Mock(side_effect=OSError("disk full")))
        self.assertEqual(sender.call_count, 1)

    def test_multi_target_delete_requires_all_and_persists_partial(self):
        path = self.create()
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first\n@second"
        self.plugin._local_delete_source = True
        with patch.object(self.plugin, "_send_telegram", side_effect=[True, False]):
            self.plugin._process_file(path)
        self.assertTrue(path.exists())
        record = self.records()[str(path.resolve())]
        self.assertEqual(len(record["telegram_deliveries"]), 1)
        self.assertFalse(record["telegram_sent"])
        with patch.object(self.module, "ed2k_hash", side_effect=AssertionError("rehashed")), patch.object(self.plugin, "_send_telegram", return_value=True) as sender:
            self.plugin._process_file(path)
        self.assertEqual(sender.call_count, 1)
        self.assertFalse(path.exists())

    def test_multi_target_failure_cooldown_does_not_block_others(self):
        from ed2k_test_plugin.user_account import UserAccountError
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@first\n@second"
        self.plugin._stopping = Mock()
        self.plugin._stopping.wait.return_value = False
        account = Mock()
        account.identity.return_value = "test-user"
        account.send.side_effect = [UserAccountError("目标无权发送"), None]
        runtime = types.ModuleType("app.runtime.settings")
        runtime.get_runtime_setting = Mock(return_value=None)
        with patch.dict(sys.modules, {"app.runtime.settings": runtime}), patch("ed2k_test_plugin.user_account.TelegramUserAccount", return_value=account):
            self.assertFalse(self.plugin._send_telegram_user(Path("test.bin"), "link", target=("@first", None)))
            self.assertTrue(self.plugin._send_telegram_user(Path("test.bin"), "link", target=("@second", None)))
            self.assertFalse(self.plugin._send_telegram_user(Path("test.bin"), "link", target=("@first", None)))
        self.assertEqual(account.send.call_count, 2)

    def test_multi_target_account_flood_wait_blocks_remaining(self):
        from ed2k_test_plugin.user_account import UserAccountError
        self.plugin._telegram_enabled = True
        account = Mock()
        account.send.side_effect = UserAccountError("限速", 123, account_wide=True)
        runtime = types.ModuleType("app.runtime.settings")
        runtime.get_runtime_setting = Mock(return_value=None)
        with patch.dict(sys.modules, {"app.runtime.settings": runtime}), patch("ed2k_test_plugin.user_account.TelegramUserAccount", return_value=account):
            self.assertFalse(self.plugin._send_telegram_user(Path("test.bin"), "link", target=("@first", None)))
            self.assertFalse(self.plugin._send_telegram_user(Path("test.bin"), "link", target=("@second", None)))
        self.assertEqual(account.send.call_count, 1)

    def records(self):
        return json.loads((self.root / "data" / "records.json").read_text())

    def wait_for(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.05)
        self.fail("worker timeout")

    def test_md4_vectors_and_fallback(self):
        for data, expected in [(b"", "31d6cfe0d16ae931b73c59d7e0c089c0"), (b"abc", "a448017aaf21d8525fc10ae87aa6729d")]:
            self.assertEqual(self.module._md4(data).hex(), expected)
            path = self.create(data=data)
            with patch.object(self.module, "_CryptoMD4", None):
                self.assertEqual(self.module.ed2k_hash(path), expected)

    def test_telegram_destination_formats(self):
        for value, expected in [(" 12345 ", "12345"), ("-10012345", "-10012345"), ("receiver_bot", "@receiver_bot"), ("@receiver_bot", "@receiver_bot"), ("https://t.me/receiver_bot", "@receiver_bot"), ("t.me/my_channel/", "@my_channel")]:
            with self.subTest(value=value):
                self.assertEqual(self.module.telegram_destination(value), expected)
        for value in ("https://t.me/+invite", "https://t.me/channel/123", "https://example.com/receiver", "", "two names"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.module.telegram_destination(value)

    def test_telegram_error_hints(self):
        error = RuntimeError("Bad Request: chat not found")
        hint = self.module.telegram_error_hint(error)
        self.assertIn("/start", hint)
        self.assertIn("@用户名", hint)
        self.assertIn("Bot-to-Bot", hint)
        error.error_code = 403
        error.description = "Forbidden"
        self.assertIn("频道发消息权限", self.module.telegram_error_hint(error))
        error.error_code = 401
        self.assertIn("Token 无效", self.module.telegram_error_hint(error))

    def test_legacy_bot_config_forces_user_mode(self):
        self.plugin.init_plugin({"folder": str(self.folder), "telegram_mode": "bot", "telegram_token": "private-token"})
        self.assertEqual(self.plugin._telegram_mode, "user")
        with patch.object(self.plugin, "_send_telegram_user", return_value=False) as sender, patch.object(self.module, "TelegramBotApi") as bot:
            self.plugin._telegram_enabled = True
            self.assertFalse(self.plugin._send_telegram(Path("test.mkv"), "link"))
            sender.assert_called_once()
            bot.assert_not_called()

    def test_disabled_telegram_does_not_send(self):
        with patch.object(self.plugin, "_send_telegram_user") as sender:
            self.assertTrue(self.plugin._send_telegram(Path("test.mkv"), "link"))
            sender.assert_not_called()
        form, defaults = self.plugin.get_form()
        self.assertEqual(defaults["telegram_mode"], "user")
        self.assertNotIn('"model": "telegram_token"', json.dumps(form))
        self.assertNotIn('"model": "telegram_mode"', json.dumps(form))

    def test_user_mode_no_bot_token_or_bot_fallback(self):
        self.plugin._telegram_enabled = True
        self.plugin._telegram_mode = "user"
        self.plugin._telegram_token = ""
        self.plugin._telegram_chat_id = "@receiver_bot"
        account = Mock()
        user_module = types.ModuleType("ed2k_test_plugin.user_account")
        user_module.TelegramUserAccount = Mock(return_value=account)
        user_module.UserAccountError = type("UserAccountError", (Exception,), {})
        settings = types.ModuleType("app.runtime.settings")
        settings.get_runtime_setting = Mock(return_value=None)
        with patch.dict(sys.modules, {"ed2k_test_plugin.user_account": user_module, "app.runtime.settings": settings}), patch.object(self.module, "TelegramBotApi", side_effect=AssertionError("bot fallback")):
            self.assertTrue(self.plugin._send_telegram(Path("中文.mkv"), "pure-link"))
            account.send.assert_called_once_with("@receiver_bot", "pure-link", thread_id=None)
            account.send.side_effect = user_module.UserAccountError("请先登录")
            self.assertFalse(self.plugin._send_telegram(Path("中文.mkv"), "pure-link"))
            self.assertFalse(self.plugin._send_telegram(Path("中文.mkv"), "pure-link"))
            self.assertEqual(account.send.call_count, 2)

    def test_user_mode_saved_without_auth_secrets(self):
        self.plugin._telegram_mode = "user"
        self.plugin._save_config()
        saved = self.plugin.update_config.call_args.args[0]
        self.assertEqual(saved["telegram_mode"], "user")
        self.assertNotIn("telegram_user_api_hash", saved)
        self.assertNotIn("telegram_user_session", saved)

    def test_user_target_dedup_ignores_bot_token_and_separates_accounts(self):
        self.plugin._telegram_token = "bot-token"
        self.plugin._telegram_chat_id = "@receiver_bot"
        account = Mock()
        account.identity.return_value = "first-user"
        user_module = types.ModuleType("ed2k_test_plugin.user_account")
        user_module.TelegramUserAccount = Mock(return_value=account)
        self.plugin._telegram_mode = "user"
        with patch.dict(sys.modules, {"ed2k_test_plugin.user_account": user_module}):
            first_key = self.plugin._telegram_target_key()
            self.plugin._telegram_mode = "bot"
            self.assertEqual(first_key, self.plugin._telegram_target_key())
            self.plugin._telegram_token = "unrelated-token"
            self.assertEqual(first_key, self.plugin._telegram_target_key())
            account.identity.return_value = "second-user"
            self.assertNotEqual(first_key, self.plugin._telegram_target_key())

    def test_link_preserves_chinese_and_escapes_delimiters(self):
        path = self.create("大哥小助理.母带.100% |测试.mkv")
        link = self.module.ed2k_link(path, "a" * 32)
        self.assertEqual(link, f"ed2k://|file|大哥小助理.母带.100%25 %7C测试.mkv|5|{'a' * 32}|/")
        self.assertEqual(len(link.split("|")), 6)
        self.assertEqual(self.module.ed2k_filename("中文\n\u2028.mkv"), "中文%0A%E2%80%A8.mkv")

    def test_filename_preserves_spaces_and_punctuation(self):
        name = "花开锦绣 - S01E10 - 第 10 集 （国语）(2026) [2160p]【母带】，。！.mkv"
        self.assertEqual(self.module.ed2k_filename(name), name)
        self.assertEqual(self.module.ed2k_filename("分隔|百分%?#/\\\t.mkv"), "分隔%7C百分%25%3F%23%2F%5C%09.mkv")

    def test_upgrade_rewrites_escaped_spaces_and_parentheses(self):
        path = self.create("花开锦绣 - 第 10 集 (2026)（国语）.mkv")
        self.plugin._process_file(path)
        records = self.records()
        record = records[str(path)]
        record["link"] = f"ed2k://|file|{self.module.quote(path.name, safe='')}|5|{'a' * 32}|/"
        record["telegram_sent"] = True
        record["telegram_target"] = "previous-target"
        self.plugin._write_results(self.folder / "ed2k.txt", self.root / "data" / "records.json", records)
        with patch.object(self.module, "ed2k_hash", side_effect=AssertionError("rehashed")), patch.object(self.plugin, "_notify_record", side_effect=AssertionError("resent")):
            self.plugin._refresh_link_names()
        updated = self.records()[str(path)]
        self.assertEqual(updated["link"], f"ed2k://|file|{path.name}|5|{'a' * 32}|/")
        self.assertTrue(updated["telegram_sent"])
        self.assertEqual(updated["telegram_target"], "previous-target")
        self.assertEqual(updated["link"], (self.folder / "ed2k.txt").read_text().strip())

    def test_upgrade_rewrites_old_links_without_hashing_or_sending(self):
        path = self.create("大哥小助理.%E4%B8%AD.mkv")
        self.plugin._process_file(path)
        path.unlink()
        records = self.records()
        record = records[str(path)]
        record["link"] = f"ed2k://|file|{self.module.quote(path.name, safe='')}|5|{'a' * 32}|/"
        record["telegram_sent"] = True
        record["telegram_target"] = "previous-target"
        self.plugin._write_results(self.folder / "ed2k.txt", self.root / "data" / "records.json", records)
        with patch.object(self.module, "ed2k_hash", side_effect=AssertionError("rehashed")), patch.object(self.plugin, "_send_telegram", side_effect=AssertionError("resent")):
            self.plugin._refresh_link_names()
        updated = self.records()[str(path)]
        self.assertIn("大哥小助理.%25E4%25B8%25AD.mkv", updated["link"])
        self.assertTrue(updated["telegram_sent"])
        self.assertEqual(updated["telegram_target"], "previous-target")
        self.assertEqual(updated["link"], (self.folder / "ed2k.txt").read_text().strip())

    def test_upgrade_respects_txt_disabled(self):
        path = self.create("中文.mkv")
        self.plugin._process_file(path)
        records = self.records()
        records[str(path)]["link"] = f"ed2k://|file|%E4%B8%AD%E6%96%87.mkv|5|{'a' * 32}|/"
        output = self.folder / "ed2k.txt"
        cache = self.root / "data" / "records.json"
        self.plugin._write_results(output, cache, records)
        previous = output.read_text()
        self.plugin._output_enabled = False
        self.plugin._refresh_link_names()
        self.assertIn("中文.mkv", self.records()[str(path)]["link"])
        self.assertEqual(output.read_text(), previous)

    def test_boundary_hashes(self):
        from Crypto.Hash import MD4
        part_size = self.module.ED2K_PART_SIZE
        rhash_vectors = {
            0: "31d6cfe0d16ae931b73c59d7e0c089c0",
            1: "bde52cb31de33e46245e05fbdbd6fb24",
            9727999: "5461275e76837a313a0b2f67811c1023",
            9728000: "ee15063dd1e9c5bd5c0e4205c0b8e698",
            9728001: "748c0171a2d42d28afb644ef3e17f4e7",
            19456000: "fcca57f6ae31dcfa2ce0e41119738eb1",
        }
        for size in (0, 1, part_size - 1, part_size, part_size + 1, 2 * part_size):
            with self.subTest(size=size):
                data = b"a" * size
                if size < part_size:
                    expected = MD4.new(data).hexdigest()
                else:
                    digests = [MD4.new(data[offset:offset + part_size]).digest() for offset in range(0, size, part_size)]
                    if size % part_size == 0:
                        digests.append(MD4.new().digest())
                    expected = MD4.new(b"".join(digests)).hexdigest()
                self.assertEqual(self.module.ed2k_hash(self.create(data=data)), expected)
                self.assertEqual(expected, rhash_vectors[size])

    def test_incremental_and_history_after_removal(self):
        first = self.create()
        self.plugin._process_file(first)
        first.unlink()
        second = self.create("second.bin", b"new")
        self.plugin._process_file(second)
        with patch.object(self.module, "ed2k_hash", side_effect=AssertionError("rehashed")):
            self.plugin._process_file(second)
        self.assertEqual(len(self.records()), 2)
        self.assertEqual(len((self.folder / "ed2k.txt").read_text().splitlines()), 2)

    def test_txt_disabled_and_legacy_migration(self):
        self.plugin._output_enabled = False
        path = self.create()
        legacy = self.folder / ".ed2k.txt.cache.json"
        legacy.write_text(json.dumps({"old": {"link": "old-link"}}))
        self.plugin._process_file(path)
        self.assertFalse((self.folder / "ed2k.txt").exists())
        self.assertIn("old", self.records())
        self.plugin._output = str(self.root / "different" / "links.txt")
        self.assertEqual(len(self.records()), 2)

    def test_self_outputs_and_symlinks_excluded(self):
        path = self.create()
        self.plugin._process_file(path)
        self.assertFalse(self.plugin._eligible(self.folder / "ed2k.txt"))
        self.assertFalse(self.plugin._eligible(self.create(".ed2k-write-test")))
        self.assertFalse(self.plugin._eligible(self.create("download.part")))
        symbolic = self.folder / "symbolic.bin"
        symbolic.symlink_to(path)
        self.assertFalse(self.plugin._eligible(symbolic))

    def test_safety_no_destination_no_delete(self):
        self.plugin._output_enabled = False
        self.plugin._local_delete_source = True
        path = self.create()
        self.plugin._process_file(path)
        self.assertTrue(path.exists())

    def test_delete_only_after_success(self):
        self.plugin._local_delete_source = True
        path = self.create()
        self.plugin._process_file(path)
        self.assertFalse(path.exists())
        self.assertEqual(len(self.records()), 1)
        self.assertIn("ed2k://", (self.folder / "ed2k.txt").read_text())
        record = self.records()[str(path)]
        self.assertTrue(record["source_deleted"])
        self.assertGreaterEqual(record["deleted_at"], record["generated_at"])
        self.assertEqual(self.plugin.recent_records()["items"][0]["source_status"], "deleted")

    def test_recent_page_and_empty_records(self):
        self.assertTrue(self.plugin.get_page())
        self.assertEqual(self.plugin.get_render_mode(), ("vue", "dist/assets"))
        native_page = self.plugin.get_native_page()
        json.dumps(native_page, ensure_ascii=False)
        self.assertIn("最近生成记录", str(native_page))
        native_form = self.plugin.get_native_form()
        json.dumps(native_form, ensure_ascii=False)
        self.assertIn("通用设置", str(native_form["form"]))
        self.assertEqual(self.plugin.recent_records()["items"], [])
        self.assertEqual(self.plugin.recent_records()["total"], 0)

    def test_recent_records_retained_and_timestamp(self):
        path = self.create()
        self.plugin._process_file(path)
        self.assertTrue(path.exists())
        record = self.plugin.recent_records()["items"][0]
        self.assertEqual(record["source_status"], "retained")
        self.assertEqual(record["name"], path.name)
        self.assertEqual(record["size"], path.stat().st_size)
        self.assertGreater(record["generated_at"], 0)
        self.assertNotIn("path", record)

    def test_recent_records_include_active_and_queued_progress(self):
        active_path = self.create("active.mkv")
        queued_path = self.create("queued.mkv")
        stat = active_path.stat()
        self.plugin._worker = Mock()
        self.plugin._worker.is_alive.return_value = True
        self.plugin._local_active = {
            "name": active_path.name, "size": stat.st_size, "bytes_read": 3,
            "stage": "正在计算 ED2K 哈希", "started_at": time.time(),
        }
        self.plugin._queue_event(queued_path, delay=60)
        result = self.plugin.recent_records()
        self.assertTrue(result["worker_alive"])
        active = next(item for item in result["progress"] if item["name"] == active_path.name)
        queued = next(item for item in result["progress"] if item["name"] == queued_path.name)
        self.assertEqual((active["status"], active["bytes_read"]), ("active", 3))
        self.assertEqual((queued["status"], queued["stage"]), ("queued", "等待处理"))
        self.assertGreater(queued["due_at"], time.time())

    def test_recent_records_legacy_missing_file_not_inferred_deleted(self):
        path = self.create()
        self.plugin._process_file(path)
        records = self.records()
        records[str(path)].pop("source_deleted")
        records[str(path)].pop("generated_at")
        path.unlink()
        self.plugin._write_results(None, self.root / "data" / "records.json", records)
        record = self.plugin.recent_records()["items"][0]
        self.assertEqual(record["source_status"], "unknown")
        self.assertIsNone(record["generated_at"])

    def test_recent_records_sorted_limited_and_read_only(self):
        records = {str(self.folder / f"{index}.mkv"): {"name": f"{index}.mkv", "generated_at": index,
                   "link": f"link-{index}", "source_deleted": False} for index in range(105)}
        cache = self.root / "data" / "records.json"
        self.plugin._write_results(None, cache, records)
        before = cache.read_bytes()
        with patch.object(self.plugin, "scan", side_effect=AssertionError("scanned")):
            result = self.plugin.recent_records()
        self.assertEqual(result["total"], 105)
        self.assertEqual(len(result["items"]), 100)
        self.assertEqual(result["items"][0]["name"], "104.mkv")
        self.assertEqual(result["items"][-1]["name"], "5.mkv")
        self.assertEqual(cache.read_bytes(), before)

    def test_recent_records_bad_cache_does_not_overwrite(self):
        cache = self.root / "data" / "records.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("invalid json")
        self.assertFalse(self.plugin.recent_records()["ok"])
        self.assertEqual(cache.read_text(), "invalid json")

    def test_delete_failure_recorded_and_retry_success(self):
        self.plugin._local_delete_source = True
        path = self.create()
        with patch.object(self.plugin, "_unlink_source", side_effect=PermissionError("denied")):
            with self.assertRaises(PermissionError):
                self.plugin._process_file(path)
        self.assertTrue(path.exists())
        self.assertEqual(self.plugin.recent_records()["items"][0]["source_status"], "delete_failed")
        self.plugin._process_file(path)
        self.assertFalse(path.exists())
        self.assertEqual(self.plugin.recent_records()["items"][0]["source_status"], "deleted")

    def test_generation_time_preserved_on_unchanged_retry(self):
        path = self.create()
        self.plugin._process_file(path)
        generated = self.records()[str(path)]["generated_at"]
        self.plugin._local_delete_source = True
        self.plugin._process_file(path)
        self.assertEqual(self.records()[str(path)]["generated_at"], generated)

    def test_write_failure_preserves_source_and_cache(self):
        path = self.create()
        self.plugin._local_delete_source = True
        original = self.plugin._atomic_write

        def fail_txt(target, text):
            if target.suffix == ".txt":
                raise OSError("disk full")
            return original(target, text)

        with patch.object(self.plugin, "_atomic_write", side_effect=fail_txt):
            with self.assertRaises(OSError):
                self.plugin._process_file(path)
        self.assertTrue(path.exists())
        self.assertEqual(len(self.records()), 1)

    def test_telegram_failure_retries_without_rehash(self):
        path = self.create()
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@receiver"
        self.plugin._local_delete_source = True
        with patch.object(self.plugin, "_send_telegram", return_value=False):
            self.plugin._process_file(path)
        self.assertTrue(path.exists())
        self.assertIn(str(path), self.plugin._pending)
        with patch.object(self.module, "ed2k_hash", side_effect=AssertionError("rehashed")), patch.object(self.plugin, "_send_telegram", return_value=True):
            self.plugin._process_file(path)
        self.assertFalse(path.exists())

    def test_change_during_notification_prevents_delete(self):
        path = self.create()
        self.plugin._telegram_enabled = True
        self.plugin._telegram_chat_id = "@receiver"
        self.plugin._local_delete_source = True

        def change(*args):
            path.write_bytes(b"replacement content")
            return True

        with patch.object(self.plugin, "_send_telegram", side_effect=change):
            self.plugin._process_file(path)
        self.assertTrue(path.exists())

    def test_change_during_hash_requeues(self):
        path = self.create()

        def change(*args, **kwargs):
            path.write_bytes(b"different")
            return "0" * 32

        with patch.object(self.module, "ed2k_hash", side_effect=change):
            self.plugin._process_file(path)
        self.assertIn(str(path), self.plugin._pending)
        self.assertFalse((self.folder / "ed2k.txt").exists())

    def test_local_processing_error_retries_as_local_and_never_kills_worker(self):
        path = self.create()
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
        with patch.object(self.plugin, "_process_file", side_effect=OSError("temporary read failure")), \
                patch.object(self.plugin, "_queue_event") as queue_event, \
                patch.object(self.plugin, "_queue_cloud_file") as queue_cloud_file:
            self.plugin._work_item(str(path), signature)
        queue_event.assert_called_once_with(path, delay=60)
        queue_cloud_file.assert_not_called()
        self.assertEqual(self.plugin._local_failures[str(path)], 1)

    def test_corrupt_cache_not_silently_overwritten(self):
        path = self.create()
        data = self.root / "data"
        data.mkdir(exist_ok=True)
        (data / "records.json").write_text("broken")
        with self.assertRaises(ValueError):
            self.plugin._process_file(path)
        self.assertEqual((data / "records.json").read_text(), "broken")

    def test_realtime_create_and_move_directory(self):
        if self.module.Observer is None:
            self.skipTest("watchdog not installed")
        self.plugin.init_plugin({"enabled": True, "folder": str(self.folder), "min_age": 0})
        self.assertEqual(self.plugin.get_service(), [])
        path = self.create()
        self.wait_for(lambda: (self.root / "data" / "records.json").exists())
        self.assertIn(str(path), self.records())
        staged = self.root / "staged"
        staged.mkdir()
        (staged / "moved.bin").write_bytes(b"moved")
        staged.rename(self.folder / "arrived")
        self.wait_for(lambda: len(self.records()) == 2)

    def test_stop_cancels_pending_tasks(self):
        self.plugin.init_plugin({"enabled": True, "folder": str(self.folder), "min_age": 60})
        self.create()
        self.plugin.stop_service()
        self.assertFalse(self.plugin._worker)
        self.assertFalse((self.folder / "ed2k.txt").exists())

    def test_growing_file_event_is_delayed(self):
        self.plugin.init_plugin({"enabled": True, "monitor_enabled": False, "folder": str(self.folder), "min_age": 0})
        path = self.create()
        self.plugin._queue_event(path)
        time.sleep(0.5)
        path.write_bytes(b"still downloading")
        time.sleep(0.7)
        self.assertFalse((self.folder / "ed2k.txt").exists())
        self.wait_for(lambda: (self.folder / "ed2k.txt").exists())
        self.assertEqual(self.records()[str(path)]["size"], len(b"still downloading"))

    def test_atomic_replace_failure_preserves_old_txt(self):
        output = self.folder / "ed2k.txt"
        output.write_text("previous result")
        with patch.object(self.module.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                self.plugin._atomic_write(output, "new result")
        self.assertEqual(output.read_text(), "previous result")
        self.assertFalse(list(self.folder.glob(".ed2k-write-*")))

    def test_txt_disabled_does_not_modify_existing_file(self):
        output = self.folder / "ed2k.txt"
        output.write_text("keep unchanged")
        self.plugin._output_enabled = False
        self.plugin._process_file(self.create())
        self.assertEqual(output.read_text(), "keep unchanged")

    def test_invalid_extension_and_nonrecursive(self):
        path = self.create()
        self.plugin._extensions = "mkv,mp4"
        self.assertFalse(self.plugin._eligible(path))
        child = self.folder / "child"
        child.mkdir()
        nested = child / "test.mkv"
        nested.write_bytes(b"data")
        self.plugin._recursive = False
        self.assertFalse(self.plugin._eligible(nested))


if __name__ == "__main__":
    unittest.main()
