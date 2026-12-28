import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from resourceflow import ResourceFlow
from resourceflow.record_search import (
    aggregate_shared_records, matches_media_category, matches_media_type, matches_owner,
    matches_record, matches_shared_status, matches_site_name, record_display_title, record_page,
)
from resourceflow.shared_coordinator import CoordinatorStore


class RecordSearchTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "title": "The.Show.1080p.mkv", "media_title": "玫瑰战争", "media_type": "tv",
            "tmdb_id": 123, "season": 1, "episodes": [5, 6], "label": "边城旧事",
            "specs": {"resolution": "1080p", "effects": "SDR"}, "state": "completed",
        }

    def test_titles_identity_specs_and_owner(self):
        for query in ("玫瑰 1080P", "the.show", "TMDB 123 S01E06", "边城旧事 SDR", "已完成", "ＴＨＥ"):
            with self.subTest(query=query):
                self.assertTrue(matches_record(self.row, query))
        for query in ("S01E07", "2160p", "玫瑰 HDR"):
            self.assertFalse(matches_record(self.row, query))

    def test_directed_owner_and_media_type_filters(self):
        request = {"download_owners": ["设备A"], "files": [self.row]}
        self.assertTrue(matches_owner(request, "设备A"))
        self.assertTrue(matches_owner(request, "设备a"))
        self.assertFalse(matches_owner(request, "设备B"))
        self.assertTrue(matches_media_type(request, "tv"))
        self.assertFalse(matches_media_type(request, "movie"))

    def test_nested_files_and_rejections(self):
        row = {"files": [self.row], "rejected": [{"owner": "朋友", "reason": "已存在"}],
               "task_name": "Test Site", "downloader": "QB"}
        self.assertTrue(matches_record(row, "玫瑰 S01E05 QB 朋友"))
        self.assertTrue(matches_record(row, "test site"))

    def test_private_payloads_not_searched_and_input_not_changed(self):
        row = {**self.row, "body": {"secret": "dont-find-me"}, "hash": "dont-find-me",
               "private_url": "dont-find-me", "specs": {**self.row["specs"], "private_url": "dont-find-me"}}
        original = copy.deepcopy(row)
        self.assertFalse(matches_record(row, "dont-find-me"))
        self.assertEqual(row, original)

    def test_literal_special_characters_not_sql_or_regex(self):
        for query in ("%", "_", ".*", "' OR 1=1 --"):
            self.assertFalse(matches_record(self.row, query))
        self.assertTrue(matches_record({"title": "100% literal_[x].mkv"}, "literal_[x]"))

    def test_empty_missing_optional_fields(self):
        self.assertTrue(matches_record({}, None))
        self.assertFalse(matches_record({"specs": None, "episodes": None}, "missing"))

    def test_chinese_filename_hints_do_not_override_known_names_or_use_subtitle_tags(self):
        row = {**self.row, "media_title": "English", "path": "后会友期.I.Miss.You.S01E10.2160p.mkv"}
        self.assertEqual(record_display_title(row, {("tv", 123): "已确认中文名"}), "已确认中文名")
        self.assertEqual(record_display_title(row, {("movie", 123): "电影标题"}), "后会友期")
        row["media_title"] = "记录自身中文名"
        self.assertEqual(record_display_title(row, {("tv", 123): "已确认中文名"}), "记录自身中文名")
        self.assertEqual(record_display_title({"title": "[简繁字幕].Gordon.S01E07.1080p.mkv"}, {}), "")

    def test_legacy_invalid_identity_fields_do_not_break_search(self):
        for fields in ({"season": ""}, {"season": 1, "episodes": ["unknown"]}, {"specs": []}):
            self.assertTrue(matches_record({"title": "Legacy", **fields}, "legacy"))
        self.assertFalse(matches_record({}, "剧集"))
        self.assertTrue(matches_record({"rejected": [{"reason": "同规格已占位或已完成"}]}, "资源已完成/已下载"))

    def test_shared_claims_for_one_torrent_aggregate_into_episode_range(self):
        request_id = "a" * 32
        rows = [{
            "id": f"{index:032x}", "request_id": request_id, "file_id": f"{index:024x}",
            "label": "希尔伯特", "title": "New.Chat.S01.1080p.WEB-DL",
            "site_name": "蟹黄堡", "media_title": "新聊斋", "media_type": "tv",
            "media_source": "themoviedb", "media_id": "999", "tmdb_id": 999,
            "season": 1, "episodes": [episode],
            "specs": {"resolution": "1080p", "effects": "SDR", "size": 100 * index},
            "state": state, "media_category": "国产剧", "priority_level": 3,
            "created": 100 + index, "updated": 200 + index,
        } for index, episode, state in ((4, 4, "queued"), (5, 5, "completed"), (6, 6, "completed"))]

        result, = aggregate_shared_records(rows)

        self.assertEqual(result["episodes"], [4, 5, 6])
        self.assertEqual(result["specs"]["size"], 1500)
        self.assertEqual(result["state"], "queued")
        self.assertEqual(result["state_counts"], {"queued": 1, "completed": 2})
        self.assertEqual(result["aggregated_count"], 3)
        self.assertTrue(matches_record(result, "新聊斋 S01E06"))
        self.assertTrue(matches_shared_status(result, "completed"))
        self.assertTrue(matches_media_category(result, "国产剧"))
        self.assertTrue(matches_site_name(result, "蟹黄堡"))
        self.assertFalse(matches_site_name(result, "其他站"))

    def test_shared_aggregation_does_not_merge_different_requests_or_media(self):
        base = {
            "id": "a" * 32, "request_id": "b" * 32, "file_id": "c" * 24,
            "label": "设备A", "title": "Show S01 1080p", "site_name": "站点",
            "media_type": "tv", "media_source": "themoviedb", "media_id": "123",
            "tmdb_id": 123, "season": 1, "episodes": [1], "specs": {},
            "state": "completed",
        }
        rows = [
            base,
            {**base, "id": "d" * 32, "file_id": "e" * 24, "request_id": "f" * 32},
            {**base, "id": "1" * 32, "file_id": "2" * 24, "media_id": "124", "tmdb_id": 124},
        ]

        self.assertEqual(len(aggregate_shared_records(rows)), 3)

    def test_shared_aggregation_merges_files_with_different_display_titles_in_one_request(self):
        base = {
            "request_id": "a" * 32, "label": "设备A", "site_name": "站点",
            "media_title": "剧名", "media_type": "tv", "media_source": "themoviedb",
            "media_id": "123", "tmdb_id": 123, "season": 1, "specs": {},
            "state": "completed",
        }
        rows = [
            {**base, "id": "b" * 32, "file_id": "c" * 24, "title": "Show.E01", "episodes": [1]},
            {**base, "id": "d" * 32, "file_id": "e" * 24, "title": "Show.E02", "episodes": [2]},
        ]

        result, = aggregate_shared_records(rows)

        self.assertEqual(result["episodes"], [1, 2])
        self.assertEqual(result["aggregated_count"], 2)

    def test_shared_aggregation_uses_known_size_when_duplicate_claim_lacks_size(self):
        base = {
            "request_id": "a" * 32, "label": "设备A", "title": "Show S01 1080p",
            "site_name": "站点", "media_title": "剧名", "media_type": "tv",
            "media_source": "themoviedb", "media_id": "123", "tmdb_id": 123,
            "season": 1, "specs": {}, "state": "completed",
        }
        rows = [
            {**base, "id": "b" * 32, "file_id": "c" * 24, "episodes": [1],
             "specs": {"size": 1024}},
            {**base, "id": "d" * 32, "file_id": "c" * 24, "episodes": [2],
             "specs": {}},
        ]

        result, = aggregate_shared_records(rows)

        self.assertEqual(result["episodes"], [1, 2])
        self.assertEqual(result["specs"]["size"], 1024)

    def test_paging_bounds_and_empty_page(self):
        self.assertEqual(record_page([], 99)["page"], 1)
        self.assertEqual(len(record_page(list(range(130)), 0, 999)["items"]), 100)
        self.assertEqual(record_page(list(range(21)), 2)["items"], [20])


class ApprovalSearchTests(unittest.TestCase):
    def setUp(self):
        self.plugin = ResourceFlow.__new__(ResourceFlow)
        self.plugin._shared_lock = threading.RLock()
        self.plugin._shared_claims = {}
        self.plugin._task_configs = {"test": SimpleNamespace(name="站点")}
        self.plugin._shared_store = None
        self.plugin._inflight_lock = threading.RLock()
        self.plugin._resource_ledger = {}
        self.plugin._identity_pending = {}
        self.plugin.save_data = Mock()
        created_at = time.time() - 1000
        for index in range(125):
            row = {"request_id": str(index), "title": f"Show {index}", "phase": "queued",
                   "task_id": "test", "created": created_at, "updated": index,
                   "body": {"url": "private-passkey"},
                   "files": [{"media_type": "tv", "media_title": "玫瑰战争", "tmdb_id": 123,
                              "season": 1, "episodes": [index + 1], "specs": {"resolution": "1080p"}}]}
            self.plugin._shared_claims[str(index)] = row
            self.plugin._resource_ledger[str(index)] = {
                **row["files"][0], "title": row["title"], "remembered_at": index}
            self.plugin._identity_pending[str(index)] = {**row["files"][0], "title": row["title"]}

    def test_requests_search_before_paging_beyond_recent_100(self):
        response = self.plugin.get_shared_records(query="S01E01")
        self.assertTrue(response.success)
        self.assertEqual(response.data["total"], 1)
        self.assertEqual(response.data["items"][0]["request_id"], "0")
        self.assertNotIn("private-passkey", str(response.data))

    def test_request_page_reuses_canonical_claim_specs_and_times(self):
        request_id = "a" * 32
        file_id = "b" * 24
        claim_id = "c" * 32
        entry = self.plugin._shared_claims["0"]
        entry.update(
            request_id=request_id,
            created=time.time(),
            updated=time.time(),
            approved={file_id: claim_id},
            files=[{
                "id": file_id, "media_type": "tv", "media_title": "玫瑰战争",
                "tmdb_id": 123, "season": 1, "episodes": [1],
                "specs": {"resolution": "1080p"},
            }],
        )
        self.plugin._shared_claims = {request_id: entry}
        store = Mock()
        store.search_records.return_value = {
            "items": [{
                "id": claim_id, "request_id": request_id, "file_id": file_id,
                "media_type": "tv", "media_title": "玫瑰战争", "tmdb_id": 123,
                "season": 1, "episodes": [1], "specs": {"resolution": "2160p", "size": 4},
                "state": "queued", "created": 120, "updated": 130,
                "title": "Rose S01E01", "site_name": "站点",
            }], "total": 1,
        }
        self.plugin._shared_store = store

        row = self.plugin.get_shared_records(kind="requests").data["items"][0]
        self.assertEqual(row["files"][0]["specs"]["resolution"], "2160p")
        self.assertEqual(row["created"], 120)
        self.assertEqual(row["updated"], 130)

    def test_request_phase_filter_and_paging(self):
        self.plugin._shared_claims["0"]["phase"] = "rejected"
        result = self.plugin.get_shared_records(status="queued", page=2).data
        self.assertEqual(result["total"], 124)
        self.assertEqual(len(result["items"]), 20)
        self.assertEqual(self.plugin.get_shared_records(status="rejected").data["total"], 1)
        self.assertEqual(self.plugin.get_shared_records(query="private-passkey").data["total"], 0)

    def test_hide_priority_filter_option_only_hides_all_priority_rejections(self):
        priority_reason = "本批同集仅保留最高优先级 P2"
        self.plugin._shared_claims["0"].update(
            phase="rejected",
            files=[{"id": "priority", "media_type": "tv", "media_title": "玫瑰战争",
                    "tmdb_id": 123, "season": 1, "episodes": [1], "specs": {}}],
            rejected=[{"id": "priority", "reason": priority_reason}],
        )
        self.plugin._shared_claims["1"].update(
            phase="rejected",
            files=[
                {"id": "priority", "media_type": "tv", "media_title": "玫瑰战争",
                 "tmdb_id": 123, "season": 1, "episodes": [1], "specs": {}},
                {"id": "blacklist", "media_type": "tv", "media_title": "玫瑰战争",
                 "tmdb_id": 123, "season": 1, "episodes": [2], "specs": {}},
            ],
            rejected=[
                {"id": "priority", "reason": priority_reason},
                {"id": "blacklist", "reason": "种子命中黑名单"},
            ],
        )
        self.plugin._shared_claims["2"].update(
            phase="rejected",
            files=[{"id": "other", "media_type": "tv", "media_title": "玫瑰战争",
                    "tmdb_id": 123, "season": 1, "episodes": [3], "specs": {}}],
            rejected=[{"id": "other", "reason": "最近播出日期不在范围内"}],
        )

        visible = self.plugin.get_shared_records(status="rejected", hide_priority=True).data
        self.assertEqual(visible["total"], 2)
        self.assertEqual({row["request_id"] for row in visible["items"]}, {"1", "2"})
        unfiltered = self.plugin.get_shared_records(status="rejected", hide_priority=False).data
        self.assertEqual(unfiltered["total"], 3)

    def test_priority_filter_includes_existing_tiers_and_inapplicable_groups(self):
        examples = (
            "同集同档位已有资源",
            "已选 MoviePilot 优先级规则组均不适用于当前媒体类型/类别",
            "同集已有 P6，候选 P6 未达到更高优先级",
            "同集已有在途下载，暂不重复申请",
            "未命中适用于该媒体类型/类别的已选 MoviePilot 优先级规则",
            "历史资源在新规则下未命中，保留原占位",
            "历史记录缺少相同版本的优先级证据，暂不重复下载",
            "媒体分类上下文无效（AttributeError）",
        )
        for index, reason in enumerate(examples):
            entry = self.plugin._shared_claims[str(index)]
            entry["files"][0]["id"] = "file"
            entry.update(phase="rejected", rejected=[{"id": "file", "reason": reason}])
        entry = self.plugin._shared_claims["20"]
        entry["files"][0]["id"] = "file"
        entry.update(phase="rejected", rejected=[{"id": "file", "reason": "同规格已占位或已完成"}])

        self.assertEqual(self.plugin.get_shared_records(status="rejected").data["total"], len(examples) + 1)
        visible = self.plugin.get_shared_records(status="rejected", hide_priority=True, page_size=1).data
        self.assertEqual(visible["total"], 1)
        self.assertEqual(visible["items"][0]["request_id"], "20")

    def test_hide_priority_filter_covers_whole_pack_rejected_for_one_file(self):
        entry = self.plugin._shared_claims["0"]
        entry["files"][0]["id"] = "file"
        entry["files"].append({**entry["files"][0], "id": "other", "episodes": [2]})
        entry.update(phase="rejected", rejected=[{"id": "file", "reason": "同集同档位已有资源"}])

        entry["body"]["pack_policy"] = "partial"
        self.assertEqual(self.plugin.get_shared_records(status="rejected", hide_priority=True).data["total"], 1)
        entry["body"]["pack_policy"] = "exclude"
        self.assertEqual(self.plugin.get_shared_records(status="rejected", hide_priority=True).data["total"], 0)
        self.assertEqual(self.plugin.get_shared_records(status="rejected").data["total"], 1)

    def test_waiting_qb_files_is_searchable_and_not_already_queued(self):
        self.plugin._shared_claims["0"].update(
            phase="awaiting_start", selection_pending=True, qb_file_list_pending=True)
        pending = self.plugin.get_shared_records(status="awaiting_qb_files", query="等待 QB 文件清单").data
        self.assertEqual(pending["total"], 1)
        self.assertEqual(pending["items"][0]["phase"], "awaiting_qb_files")
        self.assertEqual(self.plugin.get_shared_records(status="queued", query="S01E01").data["total"], 0)

    def test_download_owner_and_media_type_filters_apply_before_paging(self):
        for index in range(125):
            row = self.plugin._shared_claims[str(index)]
            row["approved"] = {"approved": "claim"} if index % 2 else {}
            row["rejected"] = ([{"id": "duplicate", "owner": "设备B", "reason": "同规格已占位或已完成",
                                 "state": "queued"}] if index % 2 == 0 else [])
            row["files"][0]["media_type"] = "movie" if index == 1 else "tv"
        self.plugin._shared_settings = SimpleNamespace(instance_label="设备A", enabled=False)
        result = self.plugin.get_shared_records(owner="设备B", media_type="tv", page=1, page_size=10).data
        self.assertEqual(result["total"], 63)
        self.assertTrue(all(row["files"][0]["media_type"] == "tv" for row in result["items"]))
        own = self.plugin.get_shared_records(owner="设备A", media_type="movie").data
        self.assertEqual(own["total"], 1)
        self.assertEqual(own["items"][0]["request_id"], "1")
        self.assertIn("设备A", own["owners"])

    def test_filtered_label_and_reasons_searchable_with_legacy_alias(self):
        self.plugin._shared_claims["0"].update(phase="rejected", error="规格数值无效", rejected=[{"id": "legacy"}])
        self.plugin._shared_claims["1"].update(phase="rejected", rejected=[
            {"id": "file", "reason": "同规格已占位或已完成", "state": "completed", "owner": "边城旧事"}])
        for query, request_id in (("已过滤 规格数值无效", "0"), ("已排除 资源已下载 边城旧事", "1")):
            result = self.plugin.get_shared_records(query=query).data
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["items"][0]["request_id"], request_id)
        status = self.plugin.get_shared_records(query="规格数值无效").data["items"][0]
        self.assertEqual(status["error"], "规格数值无效")

    def test_requests_created_sort_across_pages_even_after_old_updates(self):
        now = time.time()
        for index, created, updated in (
            (0, now - 30, 80), (1, now - 20, 30), (2, now - 20, 40),
        ):
            self.plugin._shared_claims[str(index)].update(created=created, updated=updated)
        pages = [self.plugin.get_shared_records(page=page, page_size=1).data for page in (1, 2, 3)]
        self.assertEqual([page["items"][0]["request_id"] for page in pages], ["1", "2", "0"])

    def test_request_names_reused_by_tmdb_and_untranslated_titles_fall_back(self):
        unlocalized = self.plugin._shared_claims["0"]["files"][0]
        unlocalized.pop("media_title")
        self.assertEqual(self.plugin.get_shared_records(query="S01E01 玫瑰").data["items"][0]["files"][0]["media_title"],
                         "玫瑰战争")
        unlocalized.update(tmdb_id=340280, path="Gordon.S01E07.1080p.mkv")
        self.assertEqual(self.plugin.get_shared_records(query="Gordon").data["items"][0]["files"][0]["media_title"],
                         "Gordon")
        self.assertNotIn("media_title", unlocalized)

    def test_shared_display_page_uses_gordon_fallback_without_mutating_records(self):
        page = {"items": [{"title": "Gordon S01 1080p NF WEB-DL DDP 5.1 Atmos H.264-CHDWEB", "media_title": ""}]}
        display = self.plugin._shared_record_display_page(page, "records")
        self.assertEqual(display["items"][0]["media_title"], "Gordon")
        self.assertEqual(page["items"][0]["media_title"], "")

    def test_shared_record_display_restores_specs_through_linked_claim(self):
        self.plugin._shared_claims["local-request"] = {
            "files": [{
                "id": "local-file", "specs": {
                    "resolution": "2160p", "effects": "HDR", "size": 2345678901,
                    "codec": "H.265", "source": "WEB-DL", "fps": 60,
                },
            }],
            "approved": {"local-file": "linked-claim"},
        }
        page = {"items": [{
            "id": "linked-claim", "request_id": "coordinator-request", "file_id": "coordinator-file",
            "title": "Show S01E01 2160p HDR", "specs": {"resolution": "2160p"},
        }]}
        item = self.plugin._shared_record_display_page(page, "records")["items"][0]
        self.assertEqual(item["specs"]["effects"], "HDR")
        self.assertEqual(item["specs"]["size"], 2345678901)
        self.assertEqual(
            {key: item["specs"][key] for key in ("codec", "source", "fps")},
            {"codec": "H.265", "source": "WEB-DL", "fps": 60},
        )

    def test_shared_record_display_infers_legacy_effect_from_torrent_title(self):
        page = {"items": [{
            "id": "claim",
            "title": "Fire Investigator 2026 S01E13 2160p WEB-DL 60Fps HQ HDR10 H265",
            "specs": {},
        }]}
        item = self.plugin._shared_record_display_page(page, "records")["items"][0]
        self.assertEqual(
            {key: item["specs"][key] for key in ("codec", "source", "fps", "effects")},
            {"codec": "H.265", "source": "WEB-DL", "fps": 60, "effects": "HDR"},
        )

    def test_shared_record_display_restores_missing_specs_from_local_request_snapshot(self):
        self.plugin._shared_claims["request"] = {
            "files": [{
                "id": "file", "specs": {
                    "resolution": "2160p", "effects": "HDR", "size": 3456789012,
                },
            }],
            "approved": {},
        }
        page = {"items": [{
            "id": "claim", "request_id": "request", "file_id": "file",
            "title": "Original Sound S02E07 2160p",
            "specs": {"resolution": "2160p"},
        }]}
        result = self.plugin._shared_record_display_page(page, "records")
        self.assertEqual(result["items"][0]["specs"]["resolution"], "2160p")
        self.assertEqual(result["items"][0]["specs"]["effects"], "HDR")
        self.assertEqual(result["items"][0]["specs"]["size"], 3456789012)
        self.assertEqual(page["items"][0]["specs"], {"resolution": "2160p"})

    def test_requests_identity_task_and_specs_combined(self):
        result = self.plugin.get_shared_records(query="站点 玫瑰 S01E05 1080p").data
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["task_name"], "站点")

    def test_non_coordinator_empty_and_invalid_kind(self):
        self.assertEqual(self.plugin.get_shared_records(kind="records").data["items"], [])
        self.assertFalse(self.plugin.get_shared_records(kind="private").success)

    def test_ledger_and_pending_search_before_paging(self):
        for state in ("ledger", "pending"):
            result = self.plugin.get_resource_ledger(state=state, query="玫瑰 S01E01", page_size=20).data
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["items"][0]["title"], "Show 0")

    def test_media_type_filter_on_both_tabs(self):
        self.plugin._resource_ledger["movie"] = {"title": "Movie", "media_type": "movie"}
        self.plugin._identity_pending["movie"] = {"title": "Unknown Movie", "media_type": "movie"}
        for state in ("ledger", "pending"):
            self.assertEqual(self.plugin.get_resource_ledger(state=state, media_type="tv").data["total"], 125)
            self.assertEqual(self.plugin.get_resource_ledger(state=state, media_type="movie").data["total"], 1)
            self.assertEqual(self.plugin.get_resource_ledger(state=state, query="missing").data["total"], 0)

    def test_legacy_titles_enriched_from_verified_claims_without_changing_ledger_or_identity(self):
        self.plugin.chain = SimpleNamespace(recognize_media=Mock(side_effect=AssertionError("No recognition calls")))
        for state, records in (("ledger", self.plugin._resource_ledger), ("pending", self.plugin._identity_pending)):
            for row in records.values():
                row.pop("media_title")
            original = copy.deepcopy(records)
            result = self.plugin.get_resource_ledger(state=state, query="玫瑰 S01E01").data
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["items"][0]["media_title"], "玫瑰战争")
            self.assertEqual(records, original)
        self.plugin.chain.recognize_media.assert_not_called()
        self.plugin.save_data.assert_not_called()

    def test_titles_never_cross_movie_tv_identity_and_missing_id_stays_pending(self):
        self.plugin._shared_media_title_cache = {("movie", 123): "电影标题"}
        self.plugin._shared_claims = {}
        self.plugin._identity_pending = {"unknown": {"path": "Unknown.S01E01.mkv", "media_type": "tv",
                                                    "season": 1, "episodes": [1]}}
        for row in self.plugin._resource_ledger.values():
            row.pop("media_title")
        self.assertEqual(self.plugin.get_resource_ledger().data["items"][0]["media_title"], "")
        result = self.plugin.get_resource_ledger(state="pending").data["items"][0]
        self.assertEqual(result["media_title"], "")
        self.assertNotIn("tmdb_id", result)

    def test_pending_chinese_filename_is_only_display_hint(self):
        self.plugin._identity_pending = {"unknown": {
            "path": "[好搭档2].Good.Partner.2.2026.S02E01.1080p.HamiVideo.WEB-DL.H264.AAC-UBWEB.mkv",
            "title": "Good Partner 2 2026 S02E01 1080p", "media_type": "tv", "season": 2, "episodes": [1],
            "reason": "媒体身份未确认（TMDB ID 或名称别名未匹配）",
        }}
        self.plugin.chain = SimpleNamespace(recognize_media=Mock(side_effect=AssertionError("No recognition calls")))
        result = self.plugin.get_resource_ledger(state="pending", query="好搭档2 S02E01").data["items"][0]
        self.assertEqual(result["media_title"], "好搭档2")
        self.assertEqual(result["reason"], "媒体身份未确认（TMDB ID 或名称别名未匹配）")
        self.assertNotIn("tmdb_id", result)
        self.assertNotIn("media_title", self.plugin._identity_pending["unknown"])
        self.plugin.chain.recognize_media.assert_not_called()
        self.plugin.save_data.assert_not_called()

    def test_pending_year_season_repairs_legacy_movie_label_without_changing_identity(self):
        stored = {"path": "你好，星期六.H!6.S2026E45.2026.1080p.mkv", "media_type": "movie",
                  "tmdb_id": None, "season": None, "episodes": []}
        self.plugin._identity_pending = {"legacy": stored}
        result = self.plugin.get_resource_ledger(state="pending", media_type="tv", query="S2026E45").data
        row, = result["items"]
        self.assertEqual((row["media_type"], row["source_season"], row["season"], row["episodes"]),
                         ("tv", 2026, 2026, [45]))
        self.assertIsNone(row["tmdb_id"])
        self.assertEqual(stored["media_type"], "movie")
        self.plugin.save_data.assert_not_called()

    def test_localized_store_titles_and_existing_title_priority(self):
        self.plugin._shared_claims = {}
        self.plugin._shared_store = SimpleNamespace(media_titles=lambda: {("tv", 123): "共享中文剧名"})
        self.plugin._resource_ledger["0"]["media_title"] = "记录自身中文名"
        self.plugin._resource_ledger["1"].pop("media_title")
        self.assertEqual(self.plugin.get_resource_ledger(query="记录自身中文名").data["total"], 1)
        self.assertEqual(self.plugin.get_resource_ledger(query="共享中文剧名").data["total"], 1)


class StoreSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = CoordinatorStore(Path(self.temp.name) / "store.sqlite3", "resources", ["resolution"], 5)
        now = time.time()
        with self.store.connect() as db:
            db.executemany(
                """INSERT INTO claims (
                    id, group_id, sender, instance, label, request_id, file_id, media_type,
                    tmdb_id, season, episodes, specs, title, media_title, state, created, updated
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(str(index), "resources" if index < 125 else "other", 11, "instance-secret", "边城旧事",
                  "request-secret", "file", "tv", 123, 1, f"[{index + 1}]",
                  '{"resolution":"1080p","effects":"HDR Vivid"}', f"Show {index}", "玫瑰战争",
                  "queued" if index else "completed", now - index, now - index)
                 for index in range(126)])

    def test_store_search_beyond_recent_100_and_private_projection(self):
        self.assertEqual(len(self.store.recent()), 100)
        result = self.store.search_records(query="玫瑰 S01E01")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["id"], "0")
        self.assertEqual(result["items"][0]["specs"]["effects"], "HDR")
        for secret in ("instance-secret", "request-secret"):
            self.assertEqual(self.store.search_records(query=secret)["total"], 0)
            self.assertNotIn(secret, str(result))

    def test_store_status_filter_pagination_and_group_isolation(self):
        self.assertEqual(self.store.search_records(status="queued")["total"], 124)
        self.assertEqual(self.store.search_records(status="completed")["total"], 1)
        self.assertEqual(self.store.search_records(query="S01E126")["total"], 0)
        page = self.store.search_records(page=2, page_size=20)
        self.assertEqual(page["total"], 125)
        self.assertEqual(len(page["items"]), 20)
        self.assertEqual(page["items"][0]["id"], "104")
        self.assertEqual(self.store.search_records(query="' OR 1=1 --")["total"], 0)
        self.assertEqual(self.store.search_records(query="边城旧事 1080P")["total"], 125)

    def test_store_owner_filter_is_applied_before_pagination_and_returns_all_owners(self):
        with self.store.connect() as db:
            db.execute("UPDATE claims SET label='设备A' WHERE id='0'")
            db.execute("UPDATE claims SET label='设备B' WHERE id='1'")
        result = self.store.search_records(owner="设备B", page=1, page_size=1)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["id"], "1")
        self.assertEqual(result["owners"], ["设备A", "设备B", "边城旧事"])

    def test_grouped_filter_keeps_all_files_in_a_matching_request(self):
        request_id = "a" * 32
        with self.store.connect() as db:
            db.execute(
                "UPDATE claims SET request_id=?,file_id=lower(printf('%024x',CAST(id AS INTEGER)+1))",
                (request_id,),
            )
        result = self.store.search_records(status="completed", grouped=True)
        self.assertEqual(result["total"], 1)
        row, = result["items"]
        self.assertEqual(row["aggregated_count"], 125)
        self.assertEqual(row["state_counts"], {"completed": 1, "queued": 124})

    def test_record_lookup_by_ids_returns_only_requested_canonical_rows(self):
        rows = self.store.records_by_ids({"0", "124", "missing"})
        self.assertEqual(set(rows), {"0", "124"})
        self.assertEqual(rows["0"]["id"], "0")

    def test_old_claims_are_hidden_from_display_but_retained_in_ledger(self):
        expired = time.time() - 6 * 24 * 60 * 60
        with self.store.connect() as db:
            db.execute("UPDATE claims SET created=?,updated=? WHERE id='124'", (expired, expired))
        self.assertEqual(self.store.search_records()["total"], 124)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM claims WHERE id='124'").fetchone()[0], 1)

    def test_media_titles_are_group_scoped_and_latest_wins(self):
        with self.store.connect() as db:
            db.execute("UPDATE claims SET media_title='其他共享组' WHERE group_id='other'")
            db.execute("UPDATE claims SET media_title='最新中文名称' WHERE id='124'")
        self.assertEqual(self.store.media_titles(), {("tv", 123): "最新中文名称"})

    def test_existing_bilingual_claim_titles_are_searchable_without_updating_the_ledger(self):
        with self.store.connect() as db:
            db.executemany(
                "UPDATE claims SET tmdb_id=338938, episodes=?, title=?, media_title=? WHERE id=?",
                [(f"[{episode}]", f"后会友期.I.Miss.You.S01.2026/后会友期.I.Miss.You.S01E{episode:02d}.2026.2160p.mkv",
                  stored_title, str(episode))
                 for episode, stored_title in ((9, ""), (10, "Miss You"))],
            )
        result = self.store.search_records(query="后会友期 TMDB 338938", page_size=10)
        self.assertEqual([(row["episodes"], row["media_title"]) for row in result["items"]],
                         [([10], "后会友期"), ([9], "后会友期")])
        with self.store.connect() as db:
            self.assertEqual({row[0]: row[1] for row in db.execute(
                "SELECT id,media_title FROM claims WHERE tmdb_id=338938")}, {"9": "", "10": "Miss You"})

    def test_sort_on_download_time_and_search_reused_chinese_title(self):
        with self.store.connect() as db:
            db.execute("UPDATE claims SET updated=10000,media_title='' WHERE id='123'")
            db.execute("UPDATE claims SET media_title='' WHERE id='124'")
        first = self.store.search_records(query="玫瑰 1080p", page=1, page_size=1)["items"][0]
        second = self.store.search_records(query="玫瑰 1080p", page=2, page_size=1)["items"][0]
        self.assertEqual((first["id"], second["id"]), ("124", "123"))
        self.assertEqual(first["media_title"], "玫瑰战争")


if __name__ == "__main__":
    unittest.main()
