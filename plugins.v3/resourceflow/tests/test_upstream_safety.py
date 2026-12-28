import base64
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

from resourceflow import BrushTaskConfig, ResourceFlow
from resourceflow.models import BrushTaskPayload


class UpstreamSafetyTests(unittest.TestCase):
    def test_indirect_download_error_json_is_rejected(self):
        request_data = {"method": "get"}
        encoded = base64.b64encode(json.dumps(request_data).encode()).decode()
        request = Mock()
        request.get_res.return_value = SimpleNamespace(
            ok=True, text='{"success":false,"message":"not authorized"}',
        )
        with patch("resourceflow.RequestUtils", return_value=request):
            result = ResourceFlow._ResourceFlow__get_redict_url(
                f"[{encoded}]https://site.invalid/download"
            )
        self.assertIsNone(result)

    def test_indirect_download_result_must_be_a_nonempty_string(self):
        request_data = {"method": "get", "result": "data.url", "success": "success"}
        encoded = base64.b64encode(json.dumps(request_data).encode()).decode()
        request = Mock()
        request.get_res.return_value = SimpleNamespace(
            ok=True, json=lambda: {"success": True, "data": {"url": 123}},
        )
        with patch("resourceflow.RequestUtils", return_value=request):
            result = ResourceFlow._ResourceFlow__get_redict_url(
                f"[{encoded}]https://site.invalid/download"
            )
        self.assertIsNone(result)

    def test_indirect_download_rejects_non_torrent_final_response(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        task = BrushTaskConfig({"name": "task", "site_skip_tips": False})
        plugin._get_task_config = Mock(return_value=task)
        plugin._shared_download_gate = Mock(return_value=True)
        plugin._mp_transfer_exclude_patterns = Mock(return_value=())
        plugin._match_mp_transfer_exclude = Mock(return_value=None)
        plugin._ResourceFlow__get_redict_url = Mock(return_value="https://site.invalid/file.torrent")
        plugin._record_indirect_download_failure = Mock()
        torrent = SimpleNamespace(
            title="Show S01E01", enclosure="[opaque]https://site.invalid/download",
            site_proxy=False, site_cookie=None, site_ua="test", site=1,
        )
        request = Mock()
        request.get_res.return_value = SimpleNamespace(ok=True, content=b'{"error":"expired"}')

        with (
            patch("resourceflow.RequestUtils", return_value=request),
            patch.object(ResourceFlow, "downloader", new_callable=PropertyMock, return_value=Mock()),
            patch.object(ResourceFlow, "service_info", new_callable=PropertyMock, return_value=Mock()),
        ):
            result = plugin._ResourceFlow__download(torrent)

        self.assertIsNone(result)
        plugin._record_indirect_download_failure.assert_called_once_with(torrent)

    def test_indirect_download_failure_backoff_persists_and_expires(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        plugin._download_backoff = {}
        plugin.save_data = Mock()
        torrent = SimpleNamespace(site=4, site_name="Site", page_url="/details/1", title="Show S01E01")

        plugin._record_indirect_download_failure(torrent)

        self.assertTrue(plugin._download_backoff_active(torrent))
        plugin.save_data.assert_called_once()
        plugin._download_backoff[plugin._download_backoff_key(torrent)]["expires_at"] = 0
        self.assertFalse(plugin._download_backoff_active(torrent))

    def test_legacy_explicit_non_hr_remains_eligible_for_ordinary_cleanup(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        task = SimpleNamespace(
            hr_seed_time=None, seed_ratio=None, del_no_free=True, seed_time=1,
            seed_size=None, download_time=None, seed_avgspeed=None, seed_inactivetime=None,
            timezone_offset=0, id="task",
        )
        plugin._get_task_config = Mock(return_value=task)
        plugin._promotion_missing_logged = set()
        old_row = {"title": "Show", "hit_and_run": False}

        self.assertEqual(plugin._task_record_hr_status(old_row), "not_hr")
        self.assertEqual(
            plugin._ResourceFlow__evaluate_conditions_for_delete(
                {"seeding_time": 999999, "progress": 1}, old_row,
            ),
            (True, "做种时间达到 1 小时"),
        )

    def test_missing_hr_evidence_is_protected(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        task = SimpleNamespace(
            hr_seed_time=None, seed_ratio=None, del_no_free=False, seed_time=1,
            seed_size=None, download_time=None, seed_avgspeed=None, seed_inactivetime=None,
            timezone_offset=0, id="task",
        )
        plugin._get_task_config = Mock(return_value=task)

        self.assertEqual(plugin._task_record_hr_status({"title": "Show"}), "unknown")
        self.assertEqual(
            plugin._ResourceFlow__evaluate_conditions_for_delete(
                {"seeding_time": 999999, "progress": 1}, {"title": "Show"},
            ),
            (False, "H&R 状态未知，按保护记录保留"),
        )

    def test_site_wide_hr_is_not_deleted_by_ordinary_seed_time_rule(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        task = SimpleNamespace(
            hr_seed_time=1, seed_ratio=1, del_no_free=False, seed_time=1,
            seed_size=None, download_time=None, seed_avgspeed=None, seed_inactivetime=None,
            timezone_offset=0, id="task", site_hr_active=True,
        )
        plugin._get_task_config = Mock(return_value=task)

        self.assertEqual(
            plugin._ResourceFlow__evaluate_conditions_for_delete(
                {"seeding_time": 999999, "progress": 1},
                {"title": "Show", "hr_status": "hr", "site_hr_active": True},
            ),
            (False, "全站 H&R 受保护，不参与自动清理"),
        )

    def test_explicit_non_hr_can_use_ordinary_delete_conditions(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        task = SimpleNamespace(
            hr_seed_time=None, seed_ratio=None, del_no_free=False, seed_time=1,
            seed_size=None, download_time=None, seed_avgspeed=None, seed_inactivetime=None,
            timezone_offset=0, id="task",
        )
        plugin._get_task_config = Mock(return_value=task)
        row = {"title": "Show", "hr_status": "not_hr"}

        self.assertEqual(
            plugin._ResourceFlow__evaluate_conditions_for_delete(
                {"seeding_time": 3600, "progress": 1}, row,
            ),
            (True, "做种时间达到 1 小时"),
        )

    def test_missing_promotion_deadline_logs_once_without_deleting(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        task = SimpleNamespace(del_no_free=True, timezone_offset=0, id="task")
        plugin._get_task_config = Mock(return_value=task)
        plugin._promotion_missing_logged = set()
        row = {"title": "Show", "task_id": "task", "hr_status": "not_hr"}

        with patch("resourceflow.logger") as log:
            self.assertEqual(plugin._ResourceFlow__promotion_expired({"progress": 0.2}, row), (False, ""))
            self.assertEqual(plugin._ResourceFlow__promotion_expired({"progress": 0.2}, row), (False, ""))

        self.assertEqual(log.info.call_count, 1)
        self.assertIn("未提供促销截止时间", log.info.call_args.args[0])

    def test_cross_task_deleted_record_only_retires_with_exclusive_new_tag(self):
        owner = SimpleNamespace(id="task-old", brush_tag="resourceflow-old")
        current = SimpleNamespace(id="task-new", brush_tag="resourceflow-new")
        ordinary = {"deleted": True, "hr_status": "not_hr"}
        protected = {"deleted": True, "hr_status": "hr"}

        self.assertTrue(
            ResourceFlow._retired_ordinary_record(
                owner, ordinary, current, {"resourceflow-new"},
            )
        )
        self.assertFalse(
            ResourceFlow._retired_ordinary_record(
                owner, protected, current, {"resourceflow-new"},
            )
        )
        self.assertFalse(
            ResourceFlow._retired_ordinary_record(
                owner, ordinary, current, {"resourceflow-new", "resourceflow"},
            )
        )

    def test_global_delete_snapshot_rejects_missing_or_duplicate_hashes(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        plugin._ResourceFlow__get_hash = Mock(side_effect=lambda row: row.get("hash", ""))

        with self.assertRaisesRegex(RuntimeError, "格式无效"):
            plugin._checked_downloader_snapshot(None)
        with self.assertRaisesRegex(RuntimeError, "重复 Hash"):
            plugin._checked_downloader_snapshot([{"hash": "same"}, {"hash": "same"}])
        with self.assertRaisesRegex(RuntimeError, "无 Hash"):
            plugin._checked_downloader_snapshot([{"hash": ""}])

    def test_download_backoff_ignores_corrupt_expiration_values(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        plugin.get_data = Mock(return_value={
            "valid": {"expires_at": 9999999999},
            "invalid": {"expires_at": "tomorrow"},
            "shape": None,
        })

        self.assertEqual(set(plugin._load_download_backoff()), {"valid"})

    def test_strict_subscription_failure_is_retried(self):
        plugin = ResourceFlow.__new__(ResourceFlow)
        plugin._subscribe_infos = {"1_Show": ["Show"]}
        plugin._subscribe_recognition_errors = {"1_Show"}
        plugin.chain = SimpleNamespace(recognize_media=Mock(side_effect=RuntimeError("TMDB down")))
        subscribe = SimpleNamespace(
            id=1, name="Show", year=None, season=None, type="电视剧",
            media_source=None, media_id=None,
        )
        with (
            patch("resourceflow.SubscribeOper") as subscribe_oper,
            patch("resourceflow.MediaType", return_value="tv"),
        ):
            subscribe_oper.return_value.list.return_value = [subscribe]
            ResourceFlow._ResourceFlow__get_subscribe_titles(
                plugin,
                BrushTaskConfig({"name": "task", "except_subscribe": True, "strict_subscribe_identification": True})
            )
        plugin.chain.recognize_media.assert_called_once()

    def test_strict_subscription_alias_identification_is_opt_in(self):
        self.assertFalse(BrushTaskConfig({}).strict_subscribe_identification)
        task = BrushTaskConfig({"strict_subscribe_identification": True})
        self.assertTrue(task.strict_subscribe_identification)
        payload = BrushTaskPayload(
            name="task", site_id=1, downloader="qb", strict_subscribe_identification=True,
        )
        self.assertTrue(payload.strict_subscribe_identification)


if __name__ == "__main__":
    unittest.main()
