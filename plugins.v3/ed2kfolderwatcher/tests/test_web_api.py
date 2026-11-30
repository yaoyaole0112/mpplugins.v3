import importlib.util
import inspect
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "ed2k_api_test_package"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT)]
sys.modules[PACKAGE] = package
web_api = None


class WebApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global web_api
        def unauthenticated():
            raise HTTPException(status_code=401, detail="Not authenticated")
        modules = {name: types.ModuleType(name) for name in (
            "app", "app.api", "app.api.dependencies", "app.api.dependencies.auth", "app.log",
        )}
        modules["app.api.dependencies.auth"].get_current_active_superuser = unauthenticated
        modules["app.log"].logger = Mock()
        spec = importlib.util.spec_from_file_location(f"{PACKAGE}.web_api", ROOT / "web_api.py")
        web_api = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(web_api)

    def setUp(self):
        self.plugin = Mock()
        for name in web_api.CONFIG_FIELDS:
            setattr(self.plugin, f"_{name}", False if name in web_api.BOOLEAN_FIELDS else "")
        self.plugin._telegram_mode = "user"
        self.plugin._min_age = 60
        self.plugin._cloud_read_timeout = 300
        self.plugin._cloud_life_source = "shared"
        self.plugin._cron = "*/10 * * * *"
        self.plugin._telegram_token = "secret-bot-token"
        self.plugin.plugin_version = "1.22.22"
        self.plugin.get_native_page = Mock(return_value=[{"component": "VCard", "text": "原生页面"}])
        self.plugin.get_native_form = Mock(return_value={"form": [], "defaults": {}})
        self.plugin.telegram_account_action = AsyncMock(return_value={"ok": True, "logged_in": True})
        self.plugin.telegram_account_status = AsyncMock(return_value={"ok": True, "logged_in": False})
        self.app = FastAPI()
        self.routes = web_api.build_routes(self.plugin)
        for route in self.routes:
            self.app.add_api_route(route["path"], route["endpoint"], methods=route["methods"])
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def authorize(self):
        self.app.dependency_overrides[web_api.get_current_active_superuser] = lambda: types.SimpleNamespace(is_superuser=True)

    def test_cancel_task_requires_admin_and_valid_opaque_id(self):
        def unauthenticated():
            raise HTTPException(status_code=401, detail="Not authenticated")
        self.app.dependency_overrides[web_api.get_current_active_superuser] = unauthenticated
        self.assertNotEqual(self.client.post("/tasks/cancel", json={"id": "a" * 64}).status_code, 200)
        self.plugin.cancel_task.assert_not_called()
        self.authorize()
        for payload in ({}, {"id": "../file"}, {"id": 123}, {"id": "a" * 64, "path": "/media/file"}):
            self.assertEqual(self.client.post("/tasks/cancel", json=payload).status_code, 400)
        self.plugin.cancel_task.return_value = {"ok": True}
        result = self.client.post("/tasks/cancel", json={"id": "a" * 64})
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()["ok"])
        self.plugin.cancel_task.assert_called_once_with("a" * 64)

    def test_multiple_monitor_directories_validate_and_round_trip(self):
        result = web_api.validate_settings(self.plugin, {"folder": " /media/a , /media/b\n/media/a\n", "cloud_folder": "/电影/,/电视剧\n/电影"})
        self.assertEqual(result["folder"], "/media/a,/media/b")
        self.assertEqual(result["cloud_folder"], "/电影,/电视剧")
        self.plugin._folder = result["folder"]
        self.plugin._cloud_folder = result["cloud_folder"]
        self.assertEqual(web_api.settings_snapshot(self.plugin)["cloud_folder"], result["cloud_folder"])
        for values in ({"folder": "/media/a\nrelative"}, {"cloud_folder": "/电影\n/"}, {"folder": "\n".join(f"/r{number}" for number in range(33))}):
            with self.subTest(values=values), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, values)

    def test_multiple_long_unicode_directories_fit_settings_request_limit(self):
        import asyncio
        import json
        roots = "\n".join(f"/影视/{'目录' * 180}/{number}" for number in range(32))
        payload = {"folder": roots, "cloud_folder": roots}
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.assertGreater(len(body), 16384)
        request = Mock(body=AsyncMock(return_value=body))
        self.assertEqual(asyncio.run(web_api.read_body(request, limit=262144)), payload)
        with self.assertRaises(HTTPException):
            asyncio.run(web_api.read_body(request))

    def test_shared_recursive_validation_and_legacy_snapshot(self):
        for value in (True, False):
            result = web_api.validate_settings(self.plugin, {"include_subdirectories": value})
            self.assertIs(result["recursive"], value)
            self.assertIs(result["cloud_recursive"], value)
            self.assertNotIn("include_subdirectories", result)
        for value in (None, "true", 1):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"include_subdirectories": value})
        for legacy in ("recursive", "cloud_recursive"):
            with self.subTest(legacy=legacy), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"include_subdirectories": True, legacy: False})
        self.plugin._recursive = True
        self.plugin._cloud_recursive = False
        self.assertIsNone(web_api.settings_snapshot(self.plugin)["include_subdirectories"])
        result = web_api.validate_settings(self.plugin, {"min_age": 90})
        self.assertTrue(result["recursive"])
        self.assertFalse(result["cloud_recursive"])
        self.plugin._cloud_recursive = True
        self.assertTrue(web_api.settings_snapshot(self.plugin)["include_subdirectories"])

    def test_multi_target_settings_validation(self):
        result = web_api.validate_settings(self.plugin, {"telegram_enabled": True, "telegram_chat_id": "@first\n@second|123"})
        self.assertEqual(result["telegram_chat_id"], "@first\n@second|123")
        for value in ("", "@valid\ninvalid target", "@group|0"):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"telegram_enabled": True, "telegram_chat_id": value})

    def test_ordinary_upload_telegram_targets_are_independent_and_validated(self):
        result = web_api.validate_settings(self.plugin, {
            "ordinary_upload_telegram_enabled": True,
            "ordinary_upload_telegram_targets": "@private\n@another|456",
        })
        self.assertEqual(result["ordinary_upload_telegram_targets"], "@private\n@another|456")
        for values in (
            {"ordinary_upload_telegram_enabled": True},
            {"ordinary_upload_telegram_targets": "bad target"},
            {"ordinary_upload_telegram_thread_id": "-2"},
        ):
            with self.subTest(values=values), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, values)

    def test_instant_upload_forwarding_uses_shared_orphan_target_with_own_switch(self):
        result = web_api.validate_settings(self.plugin, {
            "instant_upload_telegram_enabled": True,
            "ordinary_upload_telegram_targets": "@instant_receiver",
        })
        self.assertTrue(result["instant_upload_telegram_enabled"])
        self.assertGreater(result["instant_upload_forward_since"], 0)
        self.assertEqual(result["ordinary_upload_telegram_targets"], "@instant_receiver")
        self.plugin._instant_upload_telegram_enabled = True
        self.assertTrue(web_api.settings_snapshot(self.plugin)["instant_upload_telegram_enabled"])
        with self.assertRaisesRegex(web_api.UserAccountError, "请填写至少一个 Telegram 接收目标"):
            web_api.validate_settings(self.plugin, {"instant_upload_telegram_enabled": True})

    def test_aggregate_window_validation_and_snapshot(self):
        result = web_api.validate_settings(self.plugin, {"telegram_aggregate_window": "900"})
        self.assertEqual(result["telegram_aggregate_window"], 900)
        self.plugin._telegram_aggregate_window = 900
        self.assertEqual(web_api.settings_snapshot(self.plugin)["telegram_aggregate_window"], 900)
        for value in (-1, 3601, "bad", True):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"telegram_aggregate_window": value})

    def test_telegram_forward_delay_validation_and_snapshot(self):
        result = web_api.validate_settings(self.plugin, {"telegram_forward_delay": "86400"})
        self.assertEqual(result["telegram_forward_delay"], 86400)
        self.plugin._telegram_forward_delay = 86400
        self.assertEqual(web_api.settings_snapshot(self.plugin)["telegram_forward_delay"], 86400)
        for value in (-1, 86401, "bad", True):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"telegram_forward_delay": value})

    def test_telegram_forward_delay_validation_error_names_setting(self):
        with self.assertRaisesRegex(web_api.UserAccountError, "ED2K链接延迟转发时间"):
            web_api.validate_settings(self.plugin, {"telegram_forward_delay": 86401})

    def test_orphan_telegram_forward_delay_validation_and_snapshot(self):
        result = web_api.validate_settings(self.plugin, {"orphan_telegram_forward_delay": "86400"})
        self.assertEqual(result["orphan_telegram_forward_delay"], 86400)
        self.plugin._orphan_telegram_forward_delay = 86400
        self.assertEqual(web_api.settings_snapshot(self.plugin)["orphan_telegram_forward_delay"], 86400)
        for value in (-1, 86401, "bad", True):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"orphan_telegram_forward_delay": value})

    def test_orphan_delay_validation_error_names_setting(self):
        with self.assertRaisesRegex(web_api.UserAccountError, "FUCK孤本延迟转发时间"):
            web_api.validate_settings(self.plugin, {"orphan_telegram_forward_delay": 86401})

    def test_retry_limit_validation_and_snapshot(self):
        result = web_api.validate_settings(self.plugin, {"retry_limit": 4})
        self.assertEqual(result["retry_limit"], 4)
        self.plugin._retry_limit = 4
        self.assertEqual(web_api.settings_snapshot(self.plugin)["retry_limit"], 4)
        for value in (-1, 11, "bad", True):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"retry_limit": value})

    def test_small_file_delete_boolean_validation_and_snapshot(self):
        self.assertFalse(web_api.settings_snapshot(self.plugin)["delete_small_files"])
        for value in (True, False):
            result = web_api.validate_settings(self.plugin, {"delete_small_files": value})
            self.assertIs(result["delete_small_files"], value)
        for value in ("true", 1, None):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"delete_small_files": value})

    def test_parallel_switch_validates_saves_and_returns_boolean(self):
        self.authorize()
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                result = self.client.post("/settings", json={"movie_series_parallel": enabled})
                self.assertTrue(result.json()["ok"])
                self.assertIs(result.json()["settings"]["movie_series_parallel"], enabled)
                self.assertIs(self.plugin.update_config.call_args.args[0]["movie_series_parallel"], enabled)
                self.assertIs(self.plugin.schedule_reload.call_args.args[0]["movie_series_parallel"], enabled)
                self.plugin._movie_series_parallel = enabled
                self.assertIs(self.client.get("/settings").json()["settings"]["movie_series_parallel"], enabled)
        for value in ("true", "false", 0, 1, None):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"movie_series_parallel": value})

    def test_gb_minimum_input_and_legacy_snapshot(self):
        self.plugin._min_file_size = "500M"
        self.assertEqual(web_api.settings_snapshot(self.plugin)["min_file_size_gb"], "0.49")
        for value in ("0.5", 0.5, "", "0"):
            result = web_api.validate_settings(self.plugin, {"min_file_size_gb": value})
            self.assertEqual(web_api.minimum_file_bytes(result["min_file_size"]), 512 * 1024 ** 2 if str(value) == "0.5" else 0)
        for values in ({"min_file_size_gb": "500M"}, {"min_file_size_gb": True}, {"min_file_size_gb": "0.5", "min_file_size": "100M"}):
            with self.subTest(values=values), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, values)

    def test_rounded_display_save_does_not_change_exact_byte_threshold(self):
        for original in ("500M", "100M", "1B", "322122548B", ""):
            self.plugin._min_file_size = original
            displayed = web_api.settings_snapshot(self.plugin)["min_file_size_gb"]
            self.assertRegex(displayed, r"^\d+\.\d{2}$")
            result = web_api.validate_settings(self.plugin, {"min_file_size_gb": displayed})
            self.assertEqual(result["min_file_size"], original)
        self.plugin._min_file_size = "500M"
        changed = web_api.validate_settings(self.plugin, {"min_file_size_gb": "0.50"})
        self.assertEqual(web_api.minimum_file_bytes(changed["min_file_size"]), 512 * 1024 ** 2)

    def test_minimum_file_size_validation_and_snapshot(self):
        for value in ("", "0", "100M", "1.5G", " 20 mb ", "1024"):
            result = web_api.validate_settings(self.plugin, {"min_file_size": value})
            self.assertEqual(result["min_file_size"], value.strip())
        for value in (True, 100, None, "-1M", "NaN", "1e6", "100Q", "1025T", "1BB"):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"min_file_size": value})
        self.plugin._min_file_size = "100M"
        self.assertEqual(web_api.settings_snapshot(self.plugin)["min_file_size"], "100M")

    def test_cloud_timeout_and_life_source_validation(self):
        for enabled in (True, False):
            result = web_api.validate_settings(self.plugin, {"cloud_scan_enabled": enabled})
            self.assertIs(result["cloud_scan_enabled"], enabled)
        for value in ("true", 1, None):
            with self.subTest(scan_enabled=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"cloud_scan_enabled": value})
        for value in (30, 300, 1800, "600"):
            result = web_api.validate_settings(self.plugin, {"cloud_read_timeout": value})
            self.assertEqual(result["cloud_read_timeout"], int(value))
        for value in (0, 29, 1801, True, "1.5", None):
            with self.subTest(value=value), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"cloud_read_timeout": value})
        with self.assertRaises(web_api.UserAccountError):
            web_api.validate_settings(self.plugin, {"cloud_life_source": "unknown"})
        with self.assertRaises(web_api.UserAccountError):
            web_api.validate_settings(self.plugin, {"cloud_monitor_enabled": True, "cloud_storage": "CloudDrive储存"})

    def test_manual_delete_requires_confirmation_and_record_id(self):
        self.authorize()
        for payload in ({"id": "a" * 64}, {"id": "a" * 64, "confirm": False}, {"id": "../file", "confirm": True}, {"id": "a" * 64, "confirm": True, "path": "/etc/passwd"}):
            self.assertEqual(self.client.post("/records/delete-source", json=payload).status_code, 400)
        self.plugin.delete_source.assert_not_called()
        self.plugin.delete_source.return_value = {"ok": True, "message": "deleted"}
        result = self.client.post("/records/delete-source", json={"id": "a" * 64, "confirm": True})
        self.assertTrue(result.json()["ok"])
        self.plugin.delete_source.assert_called_once_with("a" * 64)

    def test_manual_delete_requires_authentication(self):
        def unauthenticated():
            raise HTTPException(status_code=401, detail="Not authenticated")
        self.app.dependency_overrides[web_api.get_current_active_superuser] = unauthenticated
        result = self.client.post("/records/delete-source", json={"id": "a" * 64, "confirm": True})
        self.assertIn(result.status_code, (401, 403))
        self.plugin.delete_source.assert_not_called()

    def test_every_route_declares_bearer_admin_auth(self):
        self.assertNotIn("/run", [route["path"] for route in self.routes])
        for route in self.routes:
            self.assertEqual(route["auth"], "bear")
            dependency = inspect.signature(route["endpoint"]).parameters["principal"].default
            self.assertIs(dependency.dependency, web_api.get_current_active_superuser)

    def test_non_admin_forbidden(self):
        def forbidden():
            raise HTTPException(status_code=403, detail="Not enough permissions")
        self.app.dependency_overrides[web_api.get_current_active_superuser] = forbidden
        for route in self.routes:
            response = self.client.request(route["methods"][0], route["path"])
            self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(self.plugin.mock_calls, [])

    def test_settings_hide_token_and_no_cache(self):
        self.authorize()
        response = self.client.get("/settings")
        self.assertNotIn("telegram_token_configured", response.json()["settings"])
        self.assertNotIn("telegram_token", response.json()["settings"])
        self.assertEqual(response.json()["settings"]["telegram_mode"], "user")
        self.assertNotIn("secret-bot-token", response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_recent_records_read_only_admin_endpoint(self):
        self.authorize()
        self.plugin.recent_records.return_value = {"ok": True, "items": [], "total": 0}
        response = self.client.get("/records")
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.plugin.recent_records.assert_called_once_with()
        self.plugin.scan.assert_not_called()
        self.plugin.init_plugin.assert_not_called()
        self.plugin.update_config.assert_not_called()

    def test_native_capabilities_page_and_form_are_admin_only(self):
        routes_by_path = {route["path"]: route for route in self.routes}
        self.assertTrue({
            "/native/capabilities", "/native/page", "/native/form",
        }.issubset(routes_by_path))
        self.authorize()

        capabilities = self.client.get("/native/capabilities")
        self.assertEqual(capabilities.status_code, 200)
        self.assertEqual(capabilities.json()["render_mode"], "vuetify")
        self.assertEqual(capabilities.json()["schema_version"], 1)
        self.assertEqual(capabilities.json()["version"], "1.22.22")
        self.assertEqual(capabilities.headers["cache-control"], "no-store")

        page = self.client.get("/native/page")
        self.assertEqual(page.json()["page"][0]["text"], "原生页面")
        self.plugin.get_native_page.assert_called_once_with()
        form = self.client.get("/native/form")
        self.assertEqual(form.json()["form"], [])
        self.plugin.get_native_form.assert_called_once_with()

        self.app.dependency_overrides[web_api.get_current_active_superuser] = lambda: (
            (_ for _ in ()).throw(HTTPException(status_code=403, detail="Not enough permissions"))
        )
        for endpoint in ("/native/capabilities", "/native/page", "/native/form"):
            self.assertEqual(self.client.get(endpoint).status_code, 403)

    def test_settings_save_returns_without_waiting_for_plugin_reload(self):
        self.authorize()
        self.plugin.schedule_reload = Mock(return_value=True)
        response = self.client.post("/settings", json={
            "folder": "/media/new",
            "monitor_enabled": True,
            "include_subdirectories": True,
        })
        self.assertTrue(response.json()["ok"])
        self.assertTrue(response.json()["applying"])
        self.assertIn("正在应用", response.json()["message"])
        self.plugin.update_config.assert_called_once()
        self.plugin.schedule_reload.assert_called_once()
        self.plugin.init_plugin.assert_not_called()

    def test_strict_payload_validation(self):
        self.authorize()
        for payload in ([1], {"operation": "sign_in", "values": {"session": "secret"}},
                        {"operation": "save", "values": {"api_id": True}},
                        {"operation": "send_code", "values": {"phone": "x" * 513}}):
            self.assertEqual(self.client.post("/telegram/action", json=payload).status_code, 400)
        self.assertEqual(self.client.post("/telegram/action", content="x" * 16385).status_code, 400)
        self.plugin.telegram_account_action.assert_not_awaited()

    def test_success_resets_retry(self):
        self.authorize()
        self.plugin._telegram_retry_after = 999
        response = self.client.post("/telegram/action", json={"operation": "sign_in", "values": {"code": "12345"}})
        self.assertTrue(response.json()["logged_in"])
        self.assertEqual(self.plugin._telegram_retry_after, 0)

    def test_validation_preserves_blank_bot_token(self):
        result = web_api.validate_settings(self.plugin, {"telegram_token": "ignored", "telegram_mode": "bot", "min_age": "12"})
        self.assertEqual(result["telegram_token"], "secret-bot-token")
        self.assertEqual(result["telegram_mode"], "user")
        self.assertEqual(result["min_age"], 12)
        for values in ({"enabled": "false"}, {"min_age": -1}, {"telegram_thread_id": "-3"}, {"api_hash": "secret"}):
            with self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, values)

    def test_disabled_scan_rejected(self):
        self.authorize()
        self.assertFalse(self.client.post("/local/run").json()["ok"])
        self.plugin.scan.assert_not_called()

    def test_local_scan_endpoint_only_calls_local_scanner(self):
        self.authorize()
        self.plugin._enabled = True
        self.plugin._folder = "/media"
        self.plugin._worker = Mock()
        self.plugin._worker.is_alive.return_value = True
        self.plugin.scan = Mock()
        self.plugin.queue_cloud_scan = Mock(side_effect=AssertionError("local endpoint must not queue cloud scan"))
        result = self.client.post("/local/run").json()
        self.assertTrue(result["ok"])
        self.assertIn("本地增量扫描", result["message"])
        self.plugin.scan.assert_called_once()
        self.plugin.queue_cloud_scan.assert_not_called()

    def test_local_scan_rejected_when_worker_is_not_running(self):
        self.authorize()
        self.plugin._enabled = True
        self.plugin._folder = "/media"
        self.plugin._worker = None
        self.assertFalse(self.client.post("/local/run").json()["ok"])
        self.plugin.scan.assert_not_called()

    def test_local_upload_settings_validate_and_round_trip(self):
        from ed2k_api_test_package import cloud_storage
        with patch.object(cloud_storage, "CloudStorage") as adapter:
            for mode in ("mp", "direct"):
                values = {
                    "local_upload_enabled": True, "local_upload_mode": mode,
                    "local_upload_folder": "/downloads/a,/downloads/b,/downloads/a",
                    "local_upload_target": "/影视资源/本地上传/",
                }
                result = web_api.validate_settings(self.plugin, values)
                self.assertEqual(result["local_upload_folder"], "/downloads/a,/downloads/b")
                self.assertEqual(result["local_upload_target"], "/影视资源/本地上传")
                self.assertEqual(result["local_upload_mode"], mode)
            adapter.assert_called()
        for values in (
            {"local_upload_mode": "other"},
            {"local_upload_enabled": "true"},
            {"local_upload_enabled": True},
            {"local_upload_enabled": True, "local_upload_mode": "direct", "local_upload_folder": "/downloads"},
            {"local_upload_folder": "/downloads/../etc"},
            {"local_upload_target": "relative"},
        ):
            with self.subTest(values=values), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, values)

    def test_clouddrive_upload_settings_use_own_storage_and_require_safe_target(self):
        from ed2k_api_test_package import cloud_storage
        values = {
            "local_upload_enabled": True, "local_upload_mode": "clouddrive",
            "local_upload_folder": "/downloads", "local_upload_target": "/115open/upload",
        }
        with patch.object(cloud_storage, "CloudStorage") as storage, \
                patch.object(web_api.clouddrive_upload, "upload_scope", return_value="scope") as scope:
            result = web_api.validate_settings(self.plugin, values)
            self.assertEqual(result["local_upload_mode"], "clouddrive")
            storage.assert_called_once_with("CloudDrive储存")
            scope.assert_called_once()
            for invalid in (
                {**values, "local_upload_target": ""},
                {**values, "local_upload_delete_cloud_copy": True},
            ):
                with self.subTest(invalid=invalid), self.assertRaises(web_api.UserAccountError):
                    web_api.validate_settings(self.plugin, invalid)
            scope.side_effect = cloud_storage.CloudError("目标不是115网盘")
            with self.assertRaisesRegex(web_api.UserAccountError, "不是115"):
                web_api.validate_settings(self.plugin, values)

    def test_upload_endpoint_only_scans_upload_source_and_requires_enabled_worker(self):
        self.authorize()
        self.assertFalse(self.client.post("/local-upload/run").json()["ok"])
        self.plugin.scan.assert_not_called()
        self.plugin._enabled = True
        self.plugin._local_upload_enabled = True
        self.plugin._worker = None
        self.assertFalse(self.client.post("/local-upload/run").json()["ok"])
        self.plugin._worker = Mock()
        self.plugin._worker.is_alive.return_value = True
        self.assertTrue(self.client.post("/local-upload/run").json()["ok"])
        self.plugin.scan.assert_called_once_with(True, True)

    def test_mp_upload_endpoint_reports_receipt_only_recovery(self):
        self.authorize()
        self.plugin._enabled = True
        self.plugin._local_upload_enabled = True
        self.plugin._local_upload_mode = "mp"
        self.plugin._worker = Mock()
        self.plugin._worker.is_alive.return_value = True
        result = self.client.post("/local-upload/run").json()
        self.assertTrue(result["ok"])
        self.assertIn("MP上传成功回执", result["message"])
        self.assertIn("未上传文件不计算", result["message"])
        self.plugin.scan.assert_called_once_with(True, True)

    def test_cloud_delete_source_also_authorizes_and_binds_scope(self):
        from ed2k_api_test_package import cloud_storage
        values = {"cloud_enabled": True, "cloud_storage": "115网盘Plus", "cloud_folder": "/test", "cloud_cron": "*/10 * * * *", "cloud_delete_source": True, "output_enabled": True}
        with patch.object(cloud_storage, "available_storages", return_value=[{"type": "115网盘Plus"}]), patch.object(cloud_storage, "CloudStorage") as adapter:
            adapter.return_value.delete_scope.return_value = "bound-scope"
            result = web_api.validate_settings(self.plugin, values)
            self.assertTrue(result["cloud_delete_enabled"])
            self.assertEqual(result["cloud_delete_scope"], "bound-scope")
            self.assertNotIn("confirm_cloud_delete", result)
            adapter.return_value.delete_prepared.assert_not_called()
            for changed in ({"output_enabled": False}, {"confirm_cloud_delete": "true"}, {"cloud_delete_scope": "forged"}):
                with self.subTest(changed=changed), self.assertRaises(web_api.UserAccountError):
                    web_api.validate_settings(self.plugin, {**values, **changed})
            adapter.return_value.delete_scope.side_effect = cloud_storage.CloudError("Account not available")
            with self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, values)
        result = web_api.validate_settings(self.plugin, {"cloud_delete_enabled": False})
        self.assertEqual(result["cloud_delete_scope"], "")
        self.assertFalse(result["cloud_delete_enabled"])
        result = web_api.validate_settings(self.plugin, {"cloud_delete_enabled": True})
        self.assertFalse(result["cloud_delete_enabled"])

    def test_local_upload_delete_does_not_require_cloud_monitoring_or_cloud_deletion(self):
        from ed2k_api_test_package import cloud_storage
        self.plugin._cloud_delete_enabled = True
        with patch.object(cloud_storage, "CloudStorage") as adapter:
            result = web_api.validate_settings(self.plugin, {
                "local_upload_delete_source": True, "cloud_enabled": False,
                "local_upload_enabled": True, "local_upload_mode": "direct",
                "local_upload_folder": "/media/completed", "local_upload_target": "/upload",
            })
            self.assertTrue(result["local_upload_delete_source"])
            self.assertFalse(result["cloud_delete_enabled"])
            self.assertEqual(result["cloud_delete_scope"], "")
            adapter.return_value.delete_scope.assert_not_called()
            result = web_api.validate_settings(self.plugin, {"cloud_delete_enabled": False})
            self.assertFalse(result["cloud_delete_enabled"])

    def test_uploaded_cloud_copy_delete_uses_monitor_card_authorization_without_monitoring(self):
        from ed2k_api_test_package import cloud_storage
        values = {
            "cloud_enabled": False, "cloud_storage": "115网盘Plus",
            "local_upload_enabled": True,
            "local_upload_mode": "direct", "local_upload_folder": "/media/completed",
            "local_upload_target": "/upload", "local_upload_delete_cloud_copy": True,
            "output_enabled": True,
        }
        with patch.object(cloud_storage, "CloudStorage") as adapter:
            adapter.return_value.delete_scope.return_value = "upload-target-scope"
            result = web_api.validate_settings(self.plugin, values)
        self.assertTrue(result["cloud_delete_enabled"])
        self.assertTrue(result["local_upload_delete_cloud_copy"])
        self.assertEqual(result["cloud_delete_scope"], "")
        self.assertEqual(result["local_upload_cloud_delete_scope"], "upload-target-scope")
        adapter.return_value.delete_scope.assert_called_once_with("/upload", True)

    def test_uploaded_cloud_copy_delete_requires_115_scope_and_direct_upload(self):
        from ed2k_api_test_package import cloud_storage
        values = {
            "cloud_enabled": False, "cloud_storage": "115网盘Plus",
            "local_upload_enabled": True,
            "local_upload_mode": "direct", "local_upload_folder": "/media/completed",
            "local_upload_target": "/upload", "local_upload_delete_cloud_copy": True,
            "output_enabled": True,
        }
        with patch.object(cloud_storage, "CloudStorage") as adapter:
            adapter.return_value.delete_scope.return_value = "upload-scope"
            result = web_api.validate_settings(self.plugin, values)
            self.assertTrue(result["cloud_delete_enabled"])
            values.update(local_upload_mode="mp")
            with self.assertRaisesRegex(web_api.UserAccountError, "直接上传模式"):
                web_api.validate_settings(self.plugin, values)

    def test_upload_rate_limit_validation(self):
        for rate in (0, 8, 128, "16"):
            self.assertEqual(web_api.validate_settings(self.plugin, {"local_upload_rate": rate})["local_upload_rate"], int(rate))
        for rate in (-1, 129, True, "1.5", ""):
            with self.subTest(rate=rate), self.assertRaises(web_api.UserAccountError):
                web_api.validate_settings(self.plugin, {"local_upload_rate": rate})

    def test_cloud_validation_rejects_root_traversal_and_unknown_storage(self):
        from ed2k_api_test_package import cloud_storage
        values = {"cloud_enabled": True, "cloud_storage": "115网盘Plus", "cloud_folder": "/test", "cloud_cron": "*/10 * * * *"}
        with patch.object(cloud_storage, "available_storages", return_value=[{"type": "115网盘Plus"}]):
            self.assertEqual(web_api.validate_settings(self.plugin, values)["cloud_folder"], "/test")
            for changed in ({"cloud_folder": "/"}, {"cloud_folder": "/test/../other"}, {"cloud_storage": "local"}, {"cloud_cron": "invalid"}):
                with self.subTest(changed=changed), self.assertRaises(web_api.UserAccountError):
                    web_api.validate_settings(self.plugin, {**values, **changed})

    def test_cloud_status_and_run_are_admin_only_and_read_only(self):
        self.authorize()
        self.plugin.cloud_status.return_value = {"ok": True, "storages": [], "pending": 0}
        self.plugin.queue_cloud_scan.return_value = {"ok": True, "message": "queued"}
        self.assertTrue(self.client.get("/cloud/status").json()["ok"])
        self.assertTrue(self.client.post("/cloud/run").json()["ok"])
        self.plugin.delete_source.assert_not_called()
        self.plugin.scan.assert_not_called()
