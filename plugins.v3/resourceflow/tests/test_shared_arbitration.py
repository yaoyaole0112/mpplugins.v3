import asyncio
import base64
import copy
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
import uuid
import zlib
from zoneinfo import ZoneInfo

from app.sdk.media import MetaInfo
from resourceflow.models import SharedReleaseConfirmPayload
from resourceflow.shared_cache import (
    HIGH_RESOLUTION_PACK_WAIT, HIGH_RESOLUTION_WAIT, find_resource_conflict,
)
from resourceflow.shared_coordinator import BotWorker, CoordinatorStore
from resourceflow.channel_dedup import parse_candidate_file
from resourceflow.shared_models import SharedSettingsPayload
from resourceflow.shared_plugin import SharedResourceMixin
from resourceflow.shared_protocol import (
    MAX_BYTES, RULE_DEFAULTS, SharedError, canonical, decode, digest, encode, parse_part, policy,
)
from resourceflow.telegram_rpc import TelegramRPC
from resourceflow import ResourceFlow
from test_channel_integration import make_torrent


def file_row(number=1, episode=1, **specs):
    return {"id": f"{number:024x}", "title": "Show", "media_type": "tv", "tmdb_id": 123,
            "season": 1, "episodes": [episode], "specs": {"resolution": "1080p", **specs}}


class FakeRequestsExceptions:
    class RequestException(Exception):
        pass

    class ProxyError(RequestException):
        pass

    class SSLError(RequestException):
        pass

    class Timeout(RequestException):
        pass

    class ConnectTimeout(Timeout):
        pass

    class ReadTimeout(Timeout):
        pass

    class ConnectionError(RequestException):
        pass


class PriorityUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.fingerprint = "a" * 64
        self.rules = policy(
            [], 5, RULE_DEFAULTS,
            priority_groups={"tv|国产剧": "📺国产剧"},
            priority_group_fingerprints={"tv|国产剧": self.fingerprint},
        )
        self.record = {
            **file_row(),
            "state": "completed",
            "priority_group": "📺国产剧",
            "priority_order": 98,
            "priority_fingerprint": self.fingerprint,
        }

    def candidate(self, order):
        return {
            **file_row(number=2),
            "priority_group": "📺国产剧",
            "priority_order": order,
            "priority_level": 101 - order,
            "priority_fingerprint": self.fingerprint,
        }

    def test_higher_mp_priority_upgrades_completed_episode(self):
        self.assertIsNone(find_resource_conflict(self.candidate(99), [self.record], self.rules))

    def test_same_or_lower_mp_priority_is_blocked(self):
        conflict = find_resource_conflict(self.candidate(98), [self.record], self.rules)
        self.assertIsNotNone(conflict)
        self.assertIn("未达到更高优先级", conflict["_match_reason"])
        self.assertIsNotNone(find_resource_conflict(self.candidate(97), [self.record], self.rules))

    def test_inflight_episode_is_always_blocked(self):
        active = {**self.record, "state": "queued"}
        self.assertIsNotNone(find_resource_conflict(self.candidate(100), [active], self.rules))

    def test_changed_or_missing_rule_fingerprint_fails_closed(self):
        previous = {**self.record, "priority_fingerprint": "b" * 64}
        self.assertIsNotNone(find_resource_conflict(self.candidate(100), [previous], self.rules))

    def test_parallel_tiers_allow_other_tiers_but_deduplicate_same_tier(self):
        parallel_rules = policy(
            [], 5, RULE_DEFAULTS,
            priority_groups={"tv|国产剧": "📺国产剧"},
            priority_group_fingerprints={"📺国产剧": self.fingerprint},
            priority_modes={"📺国产剧": "parallel_tiers"},
        )
        record = {**self.record, "arbitration_mode": "parallel_tiers"}
        self.assertIsNone(find_resource_conflict(self.candidate(99), [record], parallel_rules))
        same_tier = self.candidate(98)
        self.assertIsNotNone(find_resource_conflict(same_tier, [record], parallel_rules))

class FakeRequests:
    exceptions = FakeRequestsExceptions

    def __init__(self):
        self.post = Mock()


def fake_requests_context(requests_module):
    return patch.dict(sys.modules, {"requests": requests_module})


class ProtocolTests(unittest.TestCase):
    def test_priority_groups_are_canonicalized_by_name_and_keep_legacy_fingerprints(self):
        fingerprint = "c" * 64
        configured = policy(
            [], 5, RULE_DEFAULTS,
            priority_groups={"tv|国产剧": "📺国产剧"},
            priority_group_fingerprints={"tv|国产剧": fingerprint},
        )
        self.assertEqual(configured["priority_groups"], {"📺国产剧": "📺国产剧"})
        self.assertEqual(configured["priority_group_fingerprints"], {"📺国产剧": fingerprint})

    def test_round_trip_multipart_and_out_of_order_assembly(self):
        body = {"random": [uuid.uuid4().hex for _ in range(500)]}
        parts = encode(body, "a" * 32)
        self.assertGreater(len(parts), 1)
        parsed = sorted([parse_part(part) for part in reversed(parts)], key=lambda row: row[1])
        self.assertEqual(decode([row[3] for row in parsed]), body)

    def test_bounded_decompression_and_invalid_envelopes(self):
        bomb = base64.urlsafe_b64encode(zlib.compress(b" " * (MAX_BYTES + 1))).decode()
        with self.assertRaises(SharedError):
            decode([bomb])
        for text in ("RFQ1 bad 1/1 eA==", f"RFQ1 {'a'*32} 0/1 eA==", f"RFA1 {'a'*32} 1/1 eA=="):
            with self.subTest(text=text), self.assertRaises(SharedError):
                parse_part(text)
        with self.assertRaises(SharedError):
            encode({"large": "a" * MAX_BYTES}, "a" * 32)
        for raw in (b'{"value":NaN}', b'{"value":Infinity}', b'{"value":1e400}',
                    b'{"value":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}'):
            with self.assertRaises(SharedError):
                decode([base64.urlsafe_b64encode(zlib.compress(raw)).decode()])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "claims.sqlite3"
        self.store = CoordinatorStore(self.path, "resources", ["resolution"], 5)

    def request(self, files=None, instance="a" * 32, **extra):
        return {"v": 1, "group": "resources", "instance": instance, "label": instance[:2], "op": "reserve",
                "revision": self.store.policy["revision"], "pack_policy": "partial",
                "files": files or [file_row()], **extra}

    def send(self, body, sender=11, rid=None):
        return self.store.handle(sender, rid or uuid.uuid4().hex, body)

    def test_status_report_fills_blank_site_without_overwriting_it(self):
        claim = self.send(self.request())["approved"][0]["claim"]
        for (state, name, expected) in (
            ("queued", "https://private.invalid/x?token=secret", ""),
            ("completed", "  观众  ", "观众"),
            ("completed", "其他站点", "观众"),
        ):
            reply = self.send({
                "v": 1, "group": "resources", "instance": "a" * 32, "op": "update",
                "site_name": name, "updates": [{"claim": claim, "state": state}],
            })
            self.assertTrue(reply["ok"], reply)
            self.assertEqual(self.store.recent()[0]["site_name"], expected)

    def test_cross_instance_upgrade_command_is_durable_and_acknowledged(self):
        low = self.send(self.request())["approved"][0]["claim"]
        # Bind the second peer before exercising command ownership checks.
        self.send({"v": 1, "group": "resources", "instance": "b" * 32,
                   "label": "B", "op": "policy"}, sender=12)
        command_id = "c" * 32
        now = time.time()
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO upgrade_commands "
                "(id,group_id,lower_claim,high_claim,lower_instance,lower_sender,"
                "high_instance,high_sender,state,created,updated,expires) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (command_id, "resources", low, "d" * 32, "a" * 32, 11,
                 "b" * 32, 12, "pause_requested", now, now, now + 3600),
            )
        command = self.send({
            "v": 1, "group": "resources", "instance": "a" * 32,
            "label": "A", "op": "upgrade_commands",
        })["commands"][0]
        self.assertEqual(command["state"], "pause_requested")
        self.assertTrue(self.send({
            "v": 1, "group": "resources", "instance": "a" * 32,
            "label": "A", "op": "upgrade_ack", "command_id": command_id,
            "action": "paused", "was_running": True,
        })["ok"])
        status = self.send({
            "v": 1, "group": "resources", "instance": "b" * 32,
            "label": "B", "op": "upgrade_status", "command_id": command_id,
        }, sender=12)["command"]
        self.assertEqual(status["state"], "paused")
        self.assertTrue(status["lower_was_running"])
        self.assertTrue(self.send({
            "v": 1, "group": "resources", "instance": "b" * 32,
            "label": "B", "op": "upgrade_result", "command_id": command_id,
            "result": "started",
        }, sender=12)["ok"])
        status = self.send({
            "v": 1, "group": "resources", "instance": "b" * 32,
            "label": "B", "op": "upgrade_status", "command_id": command_id,
        }, sender=12)["command"]
        self.assertEqual(status["state"], "high_started")

    def test_missing_selected_specs_follow_coordinator_policy(self):
        unknown = file_row(effects=None)
        self.store = CoordinatorStore(
            self.path, "resources", ["resolution", "effects"], 5,
            {**RULE_DEFAULTS, "unknown_policy": "allow"},
        )
        allowed = self.send(self.request([unknown]))
        self.assertTrue(allowed["ok"], allowed)
        self.assertEqual(len(allowed["approved"]), 1)
        known = self.send(self.request([file_row(effects="HDR")], instance="b" * 32), sender=12)
        self.assertTrue(known["ok"], known)
        self.assertEqual(len(known["approved"]), 1)

        strict_path = Path(self.temp.name) / "strict.sqlite3"
        strict = CoordinatorStore(strict_path, "resources", ["resolution", "effects"], 5)
        rejected = strict.handle(
            11, uuid.uuid4().hex,
            {"v": 1, "group": "resources", "instance": "b" * 32, "op": "reserve",
             "revision": strict.policy["revision"], "pack_policy": "partial", "files": [unknown]},
        )
        self.assertFalse(rejected["ok"])
        self.assertIn("缺少共享规则勾选的规格", rejected["error"])

    def test_coordinator_evaluates_priority_and_persists_its_result(self):
        fingerprint = "a" * 64
        self.store = CoordinatorStore(
            self.path, "resources", ["effects"], 5, RULE_DEFAULTS,
            priority_groups={"tv|国产剧": "📺国产剧"},
            priority_group_fingerprints={"tv|国产剧": fingerprint},
        )
        row = {
            **file_row(effects="HDR"),
            "priority_context": {"type": "电视剧", "title": "测试剧", "category": "国产剧"},
            "priority_title": "测试剧 S01E01 2160p.mkv",
        }
        result = {
            "matched": True, "group": "📺国产剧", "fingerprint": fingerprint,
            "media_type": "tv", "category": "国产剧",
            "order": 99, "priority": 2,
        }
        with patch("resourceflow.shared_coordinator.evaluate_priority_context", return_value=result) as evaluate:
            response = self.send(
                self.request([row], priority_torrent={
                    "title": "测试剧 S01 2160p", "description": "release metadata", "size": 1000,
                    "seeders": 5, "peers": 2, "grabs": 3, "labels": ["国产剧"], "site_name": "站点A",
                })
            )
        self.assertEqual(len(response["approved"]), 1)
        evaluate.assert_called_once()
        stored = self.store.recent()[0]
        self.assertEqual((stored["priority_group"], stored["priority_order"]), ("📺国产剧", 99))
        self.assertEqual(stored["priority_fingerprint"], fingerprint)
        self.assertEqual(stored["media_category"], "国产剧")

    def test_reserve_batch_keeps_only_highest_strict_priority_for_same_episode(self):
        fingerprint = "a" * 64
        self.store = CoordinatorStore(
            self.path, "resources", [], 5, RULE_DEFAULTS,
            priority_groups={"tv|国产剧": "📺国产剧"},
            priority_group_fingerprints={"📺国产剧": fingerprint},
            priority_modes={"📺国产剧": "strict_upgrade"},
        )
        rows = [
            {
                **file_row(number=index, effects="HDR"),
                "priority_context": {"type": "电视剧", "title": "测试剧", "category": "国产剧"},
                "priority_title": f"测试剧 S01E01 tier-{tier}",
            }
            for index, tier in ((1, "low"), (2, "high"))
        ]

        def evaluate(*, media_context, torrent_fields, **_kwargs):
            order = 99 if "high" in torrent_fields["title"] else 97
            return {
                "matched": True, "group": "📺国产剧", "fingerprint": fingerprint,
                "media_type": "tv", "category": "国产剧", "order": order,
                "priority": 101 - order,
            }

        with patch("resourceflow.shared_coordinator.evaluate_priority_context", side_effect=evaluate):
            response = self.send(self.request(rows, priority_torrent={"title": "测试剧"}))
        self.assertEqual([row["id"] for row in response["approved"]], [rows[1]["id"]])
        self.assertIn("最高优先级", response["rejected"][0]["reason"])

    def test_priority_evaluation_failure_does_not_create_a_claim(self):
        self.store = CoordinatorStore(
            self.path, "resources", ["effects"], 5, RULE_DEFAULTS,
            priority_groups={"tv|国产剧": "📺国产剧"},
            priority_group_fingerprints={"tv|国产剧": "a" * 64},
        )
        row = {
            **file_row(effects="HDR"),
            "priority_context": {"type": "电视剧", "title": "测试剧", "category": "国产剧"},
        }
        with patch(
            "resourceflow.shared_coordinator.evaluate_priority_context",
            return_value={"matched": False, "reason": "未命中所选 MoviePilot 优先级规则组"},
        ):
            response = self.send(self.request([row], priority_torrent={"title": "测试剧"}))
        self.assertEqual(response["approved"], [])
        self.assertIn("未命中所选", response["rejected"][0]["reason"])
        self.assertEqual(self.store.recent(), [])

    def test_concurrent_clients_only_one_wins_and_reopen_preserves_claim(self):
        barrier = threading.Barrier(2)

        def reserve(index):
            barrier.wait()
            return self.send(self.request(instance=str(index) * 32), sender=index)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(reserve, (1, 2)))
        self.assertEqual(sum(len(row["approved"]) for row in replies), 1)
        self.assertEqual(sum(len(row["rejected"]) for row in replies), 1)
        restored = CoordinatorStore(self.path, "resources", ["resolution"], 5)
        self.assertEqual(len(restored.recent()), 1)
        self.assertTrue(restored.has_unfinished())

    def test_completed_2160p_blocks_lower_resolution_even_when_resolution_is_not_selected(self):
        self.store = CoordinatorStore(self.path, "resources", ["effects"], 5, RULE_DEFAULTS)
        high = file_row(resolution="4K", effects="SDR")
        approved = self.send(self.request([high]))["approved"][0]
        self.assertTrue(self.send({"v": 1, "group": "resources", "instance": "a" * 32, "op": "update",
                                   "updates": [{"claim": approved["claim"], "state": "queued"}]})["ok"])
        self.assertTrue(self.send({"v": 1, "group": "resources", "instance": "a" * 32, "op": "update",
                                   "updates": [{"claim": approved["claim"], "state": "completed"}]})["ok"])

        lower = file_row(resolution="1080p", effects="HDR")
        reply = self.send(self.request([lower], instance="b" * 32), sender=22)
        self.assertEqual(reply["approved"], [])
        self.assertEqual(reply["rejected"][0]["reason"], "已有2160p/4K高分辨率资源")

    def test_2160p_rule_is_episode_scoped_and_keeps_2160p_candidate(self):
        self.store = CoordinatorStore(self.path, "resources", ["effects"], 5, RULE_DEFAULTS)
        high = file_row(resolution="2160p", effects="SDR")
        approved = self.send(self.request([high]))["approved"][0]
        for state in ("queued", "completed"):
            self.send({"v": 1, "group": "resources", "instance": "a" * 32, "op": "update",
                       "updates": [{"claim": approved["claim"], "state": state}]})
        other_episode = self.send(self.request(
            [dict(file_row(2, 2, resolution="1080p", effects="HDR"))], instance="b" * 32), sender=22)
        same_quality = self.send(self.request(
            [dict(file_row(3, 1, resolution="2160p", effects="HDR"))], instance="c" * 32), sender=33)
        self.assertTrue(other_episode["ok"], other_episode)
        self.assertTrue(same_quality["ok"], same_quality)
        self.assertEqual(len(other_episode["approved"]), 1)
        self.assertEqual(len(same_quality["approved"]), 1)

    def test_2160p_holds_lower_pack_until_confirmed_release(self):
        self.store = CoordinatorStore(self.path, "resources", ["effects"], 5, RULE_DEFAULTS)
        high = {**file_row(resolution="4K", effects="SDR"), "tmdb_id": 272177,
                "season": 3, "episodes": [5]}
        low = {**high, "specs": {"resolution": "1080p", "effects": "HDR"}}
        other = {**low, "id": "2" * 24, "episodes": [6]}
        high_claim = self.send(self.request([high]))["approved"][0]["claim"]
        peer = self.request([low, other], instance="b" * 32)
        update = {"v": 1, "group": "resources", "instance": "a" * 32, "op": "update"}

        for state in ("reserved", "queued"):
            blocked = self.send(peer, sender=22)
            self.assertEqual(blocked["approved"], [])
            self.assertEqual(blocked["rejected"][0]["state"], state)
            self.assertEqual(blocked["rejected"][0]["reason"], HIGH_RESOLUTION_WAIT)
            self.assertEqual(blocked["rejected"][1]["reason"], HIGH_RESOLUTION_PACK_WAIT)
            self.assertEqual(len(self.store.recent()), 1)
            if state == "reserved":
                self.assertTrue(self.send({**update, "updates": [{"claim": high_claim, "state": "queued"}]})["ok"])

        release = {**update, "updates": [{"claim": high_claim, "state": "released"}]}
        self.assertFalse(self.send(release)["ok"])
        self.assertEqual(self.send(peer, sender=22)["approved"], [])
        self.assertTrue(self.send({**release, "confirmed_absent": True})["ok"])
        self.assertEqual(len(self.send(peer, sender=22)["approved"]), 2)

    def test_2160p_completed_filters_only_overlapping_files_in_pack(self):
        high = file_row(resolution="4k")
        low = file_row(2, 1, resolution="1080p")
        unrelated = file_row(3, 2, resolution="720p")
        claim = self.send(self.request([high]))["approved"][0]["claim"]
        self.assertTrue(self.send({"v": 1, "group": "resources", "instance": "a" * 32, "op": "update",
                                   "updates": [{"claim": claim, "state": "completed"}]})["ok"])
        reply = self.send(self.request([low, unrelated], instance="b" * 32), sender=22)
        self.assertEqual([item["id"] for item in reply["approved"]], [unrelated["id"]])
        self.assertEqual(reply["rejected"][0]["state"], "completed")

    def test_recent_claim_includes_creation_and_update_times_without_private_rpc(self):
        before = time.time()
        self.send(self.request())
        row = self.store.recent()[0]
        self.assertGreaterEqual(row["created"], before)
        self.assertEqual(row["created"], row["updated"])
        self.assertEqual(row["specs"], {"resolution": "1080p"})
        for field in ("sender", "instance", "request_id", "fingerprint", "response"):
            self.assertNotIn(field, row)

    def test_claim_displays_chinese_media_title_and_migrates_existing_schema(self):
        self.send(self.request([{
            **file_row(),
            "media_title": "玫瑰战争",
        }]))
        self.assertEqual(self.store.recent()[0]["media_title"], "玫瑰战争")

        old_path = Path(self.temp.name) / "old-claims.sqlite3"
        import sqlite3
        with sqlite3.connect(old_path) as db:
            db.execute("""CREATE TABLE claims (
                id TEXT PRIMARY KEY, group_id TEXT NOT NULL, sender INTEGER NOT NULL,
                instance TEXT NOT NULL, label TEXT NOT NULL, request_id TEXT NOT NULL,
                file_id TEXT NOT NULL, media_type TEXT NOT NULL, tmdb_id INTEGER NOT NULL,
                season INTEGER, episodes TEXT NOT NULL, specs TEXT NOT NULL,
                title TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL
            )""")
        migrated = CoordinatorStore(old_path, "resources", ["resolution"], 5)
        with migrated.connect() as db:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(claims)")}
            self.assertIn("media_title", columns)
            self.assertIn("site_name", columns)

    def test_selected_resolution_only_ignores_unknown_or_different_other_fields(self):
        self.assertTrue(self.send(self.request())["approved"])
        body = self.request([file_row(codec="H.265", effects="HDR10", fps=60)], instance="b" * 32)
        self.assertFalse(self.send(body, sender=22)["approved"])
        body["files"][0]["specs"]["resolution"] = "2160p"
        self.assertTrue(self.send(body, sender=22)["approved"])

    def test_all_selected_fields_are_required_and_must_match(self):
        self.store = CoordinatorStore(self.path, "resources", ["resolution", "effects"], 5)
        self.assertFalse(self.send(self.request())["ok"])
        self.assertTrue(self.send(self.request([file_row(effects="SDR")]))["approved"])
        self.assertTrue(self.send(self.request([file_row(effects="HDR10")]))["approved"])
        self.assertFalse(self.send(self.request([file_row(effects="SDR")]))["approved"])

    def test_unselected_null_or_invalid_specs_are_ignored_and_not_stored(self):
        row = file_row(effects=None, codec=[], source=False, fps=None, size=-1)
        self.assertTrue(self.send(self.request([row]))["approved"])
        self.assertEqual(self.store.recent()[0]["specs"], {"resolution": "1080p"})
        row["specs"].update(effects="HDR10", fps=60, size=999)
        self.assertFalse(self.send(self.request([row], instance="b" * 32), sender=22)["approved"])

    def test_each_selected_spec_still_rejects_missing_or_invalid_values(self):
        valid = {"resolution": "1080p", "effects": "SDR", "codec": "H.264",
                 "source": "WEB-DL", "fps": 25, "size": 123456}
        for field in valid:
            self.store = CoordinatorStore(self.path, "resources", [field], 5)
            bad_values = [None, "", False, -1] if field in {"fps", "size"} else [None, "", 25]
            for value in bad_values:
                with self.subTest(field=field, value=value):
                    specs = {key: None for key in valid}
                    specs[field] = value
                    self.assertFalse(self.send(self.request([file_row(**specs)]))["ok"])
            with self.subTest(field=field, value="valid"):
                specs[field] = valid[field]
                self.assertTrue(self.send(self.request([file_row(**specs)]))["approved"])

    def test_production_filename_with_unknown_fps_passes_and_peer_is_rejected(self):
        self.store = CoordinatorStore(self.path, "resources", ["resolution", "effects"], 5)
        row = parse_candidate_file(
            "Shuiro.no.Kamen.S01E06.2026.1080p.Viu.WEB-DL.H264.AAC-ADWeb.mkv",
            123456, allow_movie=True)
        row.update(id="1" * 24, media_type="tv", tmdb_id=295420)
        self.assertIsNone(row["specs"]["fps"])
        body = self.request([row])
        wire = decode([parse_part(part)[3] for part in encode(body, "f" * 32)])
        self.assertTrue(self.send(wire)["approved"])
        self.assertFalse(self.send(self.request([row], instance="b" * 32), sender=22)["approved"])

    def test_partial_pack_and_exclude_pack_are_atomic(self):
        self.send(self.request())
        rows = [file_row(), file_row(2, 2)]
        rejected = self.send(self.request(rows, pack_policy="exclude"))
        self.assertTrue(rejected["pack_rejected"])
        self.assertFalse(rejected["approved"])
        self.assertEqual(len(self.store.recent()), 1)
        partial = self.send(self.request(rows))
        self.assertEqual([row["id"] for row in partial["approved"]], [rows[1]["id"]])

    def test_movie_tv_and_season_episode_namespaces_are_separate(self):
        self.send(self.request())
        for changed in ({"season": 2}, {"episodes": [2]}, {"tmdb_id": 124},
                        {"media_type": "movie", "season": None, "episodes": []}):
            self.assertTrue(self.send(self.request([{**file_row(), **changed}]))["approved"])

    def test_multi_episode_file_with_any_overlap_is_excluded(self):
        self.send(self.request())
        self.assertFalse(self.send(self.request([{**file_row(), "episodes": [1, 2]}]))["approved"])

    def test_mixed_seasons_and_titles_in_one_batch_do_not_conflict(self):
        rows = [file_row(), {**file_row(2), "season": 2}, {**file_row(3), "tmdb_id": 124},
                {**file_row(4), "media_type": "movie", "season": None, "episodes": []}]
        self.assertEqual(len(self.send(self.request(rows))["approved"]), 4)

    def test_idempotent_replay_survives_restart_and_rejects_changed_body(self):
        rid, body = uuid.uuid4().hex, self.request()
        reply = self.send(body, rid=rid)
        self.store = CoordinatorStore(self.path, "resources", ["resolution"], 5)
        self.assertEqual(self.send(body, rid=rid), reply)
        with self.assertRaises(SharedError):
            self.send({**body, "label": "changed"}, rid=rid)
        self.assertEqual(len(self.store.recent()), 1)

    def test_cached_terminal_release_rejection_is_replayed_with_current_idempotent_handler(self):
        claim = self.send(self.request())["approved"][0]["claim"]
        self.assertTrue(self.send(self.request(
            op="update", updates=[{"claim": claim, "state": "completed"}]
        ))["ok"])

        body = self.request(op="update", updates=[{"claim": claim, "state": "released"}])
        body["confirmed_absent"] = True
        rid = uuid.uuid4().hex
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO rpc (sender,request_id,fingerprint,response,created) VALUES (?,?,?,?,?)",
                (11, rid, digest(body), canonical({
                    "ok": False, "error": "不能回退已完成或已释放的占位",
                }), time.time()),
            )

        reply = self.store.handle(11, rid, body)

        self.assertTrue(reply["ok"], reply)
        self.assertEqual(
            next(row for row in self.store.recent() if row["id"] == claim)["state"],
            "completed",
        )
        with self.store.connect() as db:
            cached = db.execute(
                "SELECT response FROM rpc WHERE sender=? AND request_id=?", (11, rid)
            ).fetchone()
        self.assertTrue(json.loads(cached["response"])["ok"])

    def test_owner_binding_and_release_confirmation(self):
        claim = self.send(self.request())["approved"][0]["claim"]
        body = self.request(op="update", updates=[{"claim": claim, "state": "released"}])
        self.assertFalse(self.send(body, sender=22)["ok"])
        self.assertFalse(self.send(body)["ok"])
        self.assertTrue(self.send({**body, "confirmed_absent": True})["ok"])
        self.assertTrue(self.send(self.request())["approved"])

    def test_completion_is_permanent_and_bad_batch_cannot_partially_update(self):
        reply = self.send(self.request([file_row(), file_row(2, 2)]))
        claim = reply["approved"][0]["claim"]
        body = self.request(op="update", updates=[{"claim": claim, "state": "completed"},
                                                   {"claim": "missing", "state": "queued"}])
        self.assertFalse(self.send(body)["ok"])
        self.assertEqual({row["state"] for row in self.store.recent()}, {"reserved"})
        body["updates"] = body["updates"][:1]
        self.assertTrue(self.send(body)["ok"])
        body["updates"][0]["state"] = "queued"
        self.assertFalse(self.send(body)["ok"])

    def test_release_is_idempotent_for_completed_and_released_claims(self):
        completed_claim = self.send(self.request())["approved"][0]["claim"]
        self.assertTrue(self.send(self.request(
            op="update", updates=[{"claim": completed_claim, "state": "completed"}]
        ))["ok"])

        released_claim = self.send(self.request([file_row(2, 2)]))["approved"][0]["claim"]
        release_batch = self.request(op="update", updates=[
            {"claim": completed_claim, "state": "released"},
            {"claim": released_claim, "state": "released"},
        ])
        release_batch["confirmed_absent"] = True
        self.assertTrue(self.send(release_batch)["ok"])
        self.assertTrue(self.send(release_batch)["ok"])

        rows = {row["id"]: row for row in self.store.recent()}
        self.assertEqual(rows[completed_claim]["state"], "completed")
        released_row = rows[released_claim]
        self.assertEqual(released_row["state"], "released")

    def test_fragment_replay_and_authorized_private_chat_only(self):
        message = encode(self.request(), "c" * 32)[0]
        updates = [
            {"update_id": 1, "message": {"from": {"id": 99}, "chat": {"id": 99, "type": "private"}, "text": message}},
            {"update_id": 2, "message": {"from": {"id": 11}, "chat": {"id": -1, "type": "group"}, "text": message}},
            {"update_id": 3, "message": {"from": {"id": 11}, "chat": {"id": 11, "type": "private"}, "text": message}},
        ]
        call = Mock(side_effect=lambda method, payload: updates if method == "getUpdates" else True)
        worker = BotWorker(self.store, "fake", "testbot", [11], call=call)
        worker.poll_once()
        self.assertEqual(sum(item.args[0] == "sendMessage" for item in call.call_args_list), 1)
        self.assertEqual(self.store.meta("offset"), 4)
        self.assertEqual(len(self.store.recent()), 1)

    def test_failed_reply_does_not_advance_cursor_and_retry_uses_same_claim(self):
        message = encode(self.request(), "d" * 32)[0]
        update = {"update_id": 1, "message": {"from": {"id": 11},
                    "chat": {"id": 11, "type": "private"}, "text": message}}

        def call(method, payload):
            if method == "getUpdates":
                return [update]
            raise SharedError("network")

        worker = BotWorker(self.store, "fake", "testbot", [11], call=call)
        with self.assertRaises(SharedError):
            worker.poll_once()
        self.assertEqual(self.store.meta("offset", 0), 0)
        saved = self.store.recent()[0]["id"]
        worker.custom_call = lambda method, payload: [update] if method == "getUpdates" else True
        worker.poll_once()
        self.assertEqual(self.store.recent()[0]["id"], saved)
        self.assertEqual(self.store.meta("offset"), 2)

    def test_bot_http_transport_errors_are_specific_and_do_not_expose_token(self):
        worker = BotWorker(self.store, "12345:private-token", "testbot", [11])
        cases = (
            (FakeRequestsExceptions.ProxyError("proxy url could contain token"), "代理连接失败"),
            (FakeRequestsExceptions.ConnectTimeout("connect timed out"), "连接超时"),
            (FakeRequestsExceptions.ReadTimeout("read timed out"), "响应超时"),
            (FakeRequestsExceptions.SSLError("bad certificate"), "TLS 握手失败"),
        )
        for failure, expected in cases:
            requests_module = FakeRequests()
            requests_module.post.side_effect = failure
            with self.subTest(error=type(failure).__name__), fake_requests_context(requests_module):
                with self.assertRaises(SharedError) as caught:
                    worker.call("getUpdates", {})
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn(worker.token, str(caught.exception))
                self.assertNotIn("proxy url", str(caught.exception))

    def test_bot_http_invalid_json_identifies_gateway_response(self):
        worker = BotWorker(self.store, "fake", "testbot", [11])
        response = Mock(status_code=502)
        response.json.side_effect = ValueError("html body")
        requests_module = FakeRequests()
        requests_module.post.return_value = response
        with fake_requests_context(requests_module):
            with self.assertRaisesRegex(SharedError, "HTTP 502.*非 JSON 页面"):
                worker.call("getUpdates", {})

    def test_bot_api_rate_limit_reports_wait_and_persists_retry(self):
        worker = BotWorker(self.store, "fake", "testbot", [11])
        response = Mock(status_code=429)
        response.json.return_value = {"ok": False, "error_code": 429,
                                      "parameters": {"retry_after": 37}}
        requests_module = FakeRequests()
        requests_module.post.return_value = response
        with fake_requests_context(requests_module):
            with self.assertRaisesRegex(SharedError, "限流.*37 秒"):
                worker.call("getUpdates", {})
        self.assertGreater(self.store.meta("retry_at"), time.time() + 30)

    def test_bot_worker_uses_exponential_backoff_and_suppresses_duplicate_warnings(self):
        worker = BotWorker(self.store, "fake", "testbot", [11])
        with patch("resourceflow.shared_coordinator.logger") as log:
            delays = [worker._record_failure(SharedError("Telegram Bot getUpdates 响应超时"))
                      for _ in range(8)]
            self.assertEqual(delays, [5, 10, 20, 40, 80, 160, 300, 300])
            self.assertEqual(log.warning.call_count, 1)
            self.assertIn("连续失败 8 次，300 秒后重试", worker.last_error)

            worker._record_success()
            self.assertEqual(worker.last_error, "")
            self.assertEqual(worker._consecutive_failures, 0)
            log.info.assert_called_once()

            limited = SharedError("Telegram Bot getUpdates 限流")
            limited.retry_after = 37
            self.assertEqual(worker._record_failure(limited), 37)


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        worker = patch("resourceflow.shared_plugin.ThreadHelper")
        self.thread_helper = worker.start()
        self.addCleanup(worker.stop)
        self.plugin = SharedResourceMixin()
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(enabled=True, bot_username="@testbot")
        p._shared_stopping = False
        p._shared_lock, p._shared_rpc_lock = threading.RLock(), threading.Lock()
        p._shared_claims, p._inflight_entries = {}, {}
        p._shared_qb_file_retries = {}
        p._inflight_lock = threading.RLock()
        p._inflight_key = lambda downloader, torrent_hash: f"{downloader}:{torrent_hash}"
        p._channel_dedup_attributes, p._channel_dedup_size_tolerance_pct = ["resolution"], 5
        p._channel_dedup_pack_policy = "partial"
        p._sync_shared_history = Mock()
        p._shared_candidates = Mock(return_value=([{**file_row(), "path": "Show.S01E01.mkv"},
                                                  {**file_row(2, 2), "path": "Show.S01E02.mkv"}], []))
        p.save_data = Mock()
        p._shared_claim_store = Mock()
        p._save_inflight_entries = Mock()
        p._shared_task_ready = Mock(return_value=True)
        p._add_local_prechecked_torrent = Mock(return_value="a" * 40)
        self.downloader = Mock()
        self.downloader.get_files.return_value = [
            {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0, "priority": 1},
            {"index": 1, "name": "Show.S01E02.mkv", "size": 10, "progress": 0, "priority": 0},
        ]

        helper = Mock()
        helper.get_service.return_value = SimpleNamespace(instance=self.downloader)
        helper.is_downloader.return_value = True
        patcher = patch("resourceflow.shared_plugin.DownloaderHelper", return_value=helper)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.task = SimpleNamespace(id="t", downloader="QB", enabled=True, spec_dedup_enabled=True,
                                    name="test", brush_tag="resourceflow-test")
        p._task_configs = {"t": self.task}
        self.events = []

        def exchange(rid, body):
            self.events.append(body["op"])
            if body["op"] == "reserve":
                return {"ok": True, "approved": [{"id": file_row()["id"], "claim": "b" * 32}],
                        "rejected": [{"id": file_row(2)["id"], "reason": "duplicate"}],
                        "policy": p._local_shared_policy(), "pack_rejected": False}
            return {"ok": True, "updated": len(body["updates"])}

        p._shared_exchange = Mock(side_effect=exchange)
        p._add_local_prechecked_torrent.side_effect = lambda *args: self.events.append("add") or "a" * 40
        self.downloader.start_torrents.side_effect = lambda value: self.events.append("start") or True

    def test_shared_media_title_uses_chinese_tmdb_detail_and_caches_it(self):
        media = SimpleNamespace(tmdb_id=253372, title="The Institute", names=[])
        candidate = {
            "tmdb_id": 253372, "media_type": "tv",
            "path": "The.Institute.S02E02.720p.WEB-DL.H264.mkv",
        }
        cache = {}
        with patch("resourceflow.shared_plugin.TmdbApi") as tmdb:
            tmdb.return_value.get_info.return_value = {"name": "奥德赛", "names": ["奥德赛", "The Odyssey"]}
            self.assertEqual(self.plugin._shared_media_title(candidate, cache, media=media), "奥德赛")
            self.assertEqual(self.plugin._shared_media_title(candidate, cache, media=media), "奥德赛")
            tmdb.return_value.get_info.assert_called_once()

    def test_shared_media_title_uses_bilingual_filename_when_tmdb_has_no_chinese_title(self):
        media = SimpleNamespace(tmdb_id=338938, title="I Miss You", names=[])
        candidate = {"tmdb_id": 338938, "media_type": "tv",
                     "path": "后会友期.I.Miss.You.S01E10.2026.2160p.MGTV.WEB-DL.mkv"}
        with patch("resourceflow.shared_plugin.TmdbApi") as tmdb:
            tmdb.return_value.get_info.return_value = {"name": "I Miss You"}
            self.assertEqual(self.plugin._shared_media_title(candidate, {}, media=media), "后会友期")

    def add(self):
        return self.plugin._add_prechecked_torrent(b"torrent", None, self.task, self.downloader, Mock(),
                                                   "a" * 40, None, "Show")

    def entry(self):
        return next(iter(self.plugin._shared_claims.values()))

    def test_reserve_and_queue_upload_actual_site_without_task_registry(self):
        self.plugin._task_configs.clear()
        self.assertEqual(self.plugin._add_prechecked_torrent(
            b"torrent", None, self.task, self.downloader, Mock(), "a" * 40, None, "Show",
            site_name="  观众  ",
        ), "a" * 40)
        self.assertEqual(self.entry()["site_name"], "观众")
        self.assertEqual(
            [call.args[1].get("site_name") for call in self.plugin._shared_exchange.call_args_list],
            ["观众", "观众"],
        )

    def test_atomic_approval_then_paused_subset_then_queue_ack_then_start(self):
        self.assertEqual(self.add(), "a" * 40)
        self.assertEqual(self.events, ["reserve", "add", "update", "start"])
        self.assertIn("download_started_at", self.entry())
        self.assertNotIn("start_attempt_at", self.entry())
        selection = self.plugin._add_local_prechecked_torrent.call_args.args[6]
        self.assertEqual(selection["accepted"], {"Show.S01E01.mkv"})
        self.assertTrue(selection["hold_paused"])
        self.assertEqual(selection["shared_request_id"], self.entry()["request_id"])
        self.assertNotIn("shared_tag", selection)
        self.assertEqual(self.entry()["phase"], "queued")

    def test_same_local_spec_reuses_claim_without_second_reserve(self):
        self.assertEqual(self.add(), "a" * 40)
        events = list(self.events)
        self.plugin._shared_candidates.return_value = ([file_row()], [])
        self.assertIsNone(self.plugin._add_prechecked_torrent(
            b"torrent", None, self.task, self.downloader, Mock(), "c" * 40, None, "Same show"
        ))
        self.assertEqual(self.events, events)
        self.assertEqual(
            sum(call.args[1].get("op") == "reserve"
                for call in self.plugin._shared_exchange.call_args_list),
            1,
        )

    def test_local_duplicate_filter_keeps_unmatched_episode_for_partial_pack(self):
        first = {**file_row(), "path": "Show.S01E01.mkv"}
        second = {**file_row(2, 2), "path": "Show.S01E02.mkv"}
        self.plugin._shared_claims = {
            "d" * 32: {
                "request_id": "d" * 32, "phase": "queued", "approved": {first["id"]: "b" * 32},
                "files": [first, second], "done": [], "rejected": [],
            }
        }
        available, blocked = self.plugin._shared_filter_local_duplicates(
            [{**first, "id": "e" * 24}, {**second, "id": "f" * 24}], "Show"
        )
        self.assertEqual([row["episodes"] for row in available], [[2]])
        self.assertEqual(len(blocked), 1)

    def test_wire_request_contains_only_selected_specs(self):
        self.plugin._shared_candidates.return_value[0][0]["specs"].update(fps=None, effects=None)
        self.assertEqual(self.add(), "a" * 40)
        self.assertEqual(self.entry()["body"]["files"][0]["specs"], {"resolution": "1080p"})

    def test_cooldown_does_not_create_unsent_request_or_add_torrent(self):
        self.plugin._shared_retry_at = time.time() + 30
        self.plugin._shared_error = "Telegram 请求超时"
        self.assertIsNone(self.add())
        self.assertEqual(self.plugin._shared_claims, {})
        self.plugin._shared_exchange.assert_not_called()
        self.plugin._add_local_prechecked_torrent.assert_not_called()

    def test_lost_reservation_reply_never_adds_and_persists_request(self):
        self.plugin._shared_exchange.side_effect = SharedError("timeout")
        self.assertIsNone(self.add())
        self.plugin._add_local_prechecked_torrent.assert_not_called()
        self.downloader.start_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "requesting")
        self.assertTrue(self.entry()["body"]["files"])

    def test_lost_queued_confirmation_preserves_paused_ownership_and_reservation(self):
        exchange = self.plugin._shared_exchange.side_effect

        def fail(rid, body):
            if body["op"] == "update":
                raise SharedError("timeout")
            return exchange(rid, body)

        self.plugin._shared_exchange.side_effect = fail
        self.assertEqual(self.add(), "a" * 40)
        self.downloader.start_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "awaiting_start")
        self.assertIn("action", self.entry())

    def test_failed_add_never_releases_early(self):
        self.plugin._add_local_prechecked_torrent.side_effect = None
        self.plugin._add_local_prechecked_torrent.return_value = None
        self.assertIsNone(self.add())
        self.assertEqual(self.events, ["reserve"])
        self.assertEqual(self.entry()["phase"], "uncertain")

    def test_temporary_file_list_failure_keeps_paused_task_and_retries_selection(self):
        def add_with_pending_selection(*args):
            args[6]["selection_pending"] = True
            return "a" * 40

        self.plugin._add_local_prechecked_torrent.side_effect = add_with_pending_selection
        self.assertEqual(self.add(), "a" * 40)
        self.assertTrue(self.entry()["selection_pending"])
        self.assertEqual(self.entry()["phase"], "awaiting_start")
        self.assertIn("等待重试选集", self.entry()["error"])

        self.plugin._select_recent_episode_files = Mock(return_value=True)
        snapshot = [{"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.2, "priority": 1},
                    {"index": 1, "name": "Show.S01E02.mkv", "size": 10, "progress": 0, "priority": 0}]
        self.reconcile(torrents=[{"tags": self.plugin._shared_tag(self.entry())}], files=snapshot)
        self.plugin._select_recent_episode_files.assert_called_once()
        self.assertFalse(self.entry()["selection_pending"])
        self.assertEqual(self.entry()["phase"], "queued")

    def add_waiting_for_qb_files(self):
        p = self.plugin
        p._select_recent_episode_files = ResourceFlow._select_recent_episode_files
        self.downloader.get_files.return_value = None

        def paused_add(*args):
            self.events.append("add")
            selection = args[6]
            self.assertFalse(p._select_recent_episode_files(self.downloader, "a" * 40, selection, "qbittorrent", "test"))
            selection["selection_pending"] = True
            return "a" * 40

        p._add_local_prechecked_torrent.side_effect = paused_add
        with patch("resourceflow.shared_plugin.time.monotonic", return_value=100):
            self.assertEqual(self.add(), "a" * 40)
        self.downloader.get_torrents.return_value = ([{"tags": self.task.brush_tag}], False)
        self.assertEqual(p._shared_request_status(self.entry())["phase"], "awaiting_qb_files")
        self.assertEqual(self.events, ["reserve", "add"])

    def test_short_qb_file_retry_selects_and_starts_without_new_reservation(self):
        self.add_waiting_for_qb_files()
        p = self.plugin
        selected = [
            {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0, "priority": 1},
            {"index": 1, "name": "Show.S01E02.mkv", "size": 10, "progress": 0, "priority": 0},
        ]
        self.downloader.get_files.side_effect = [[], selected, selected, selected]
        with patch("resourceflow.shared_plugin.time.monotonic", return_value=103):
            p.retry_shared_qb_files()
        self.assertEqual(self.events, ["reserve", "add"])
        self.downloader.start_torrents.assert_not_called()
        with patch("resourceflow.shared_plugin.time.monotonic", return_value=106):
            p.retry_shared_qb_files()
        self.assertEqual(self.events, ["reserve", "add", "update", "start"])
        self.assertEqual(p._shared_request_status(self.entry())["phase"], "queued")
        self.assertEqual(self.entry()["error"], "")
        self.assertFalse(p._shared_qb_file_retries)
        self.assertEqual(
            [call.kwargs for call in self.downloader.set_files.call_args_list],
            [{"torrent_hash": "a" * 40, "file_ids": [1], "priority": 0},
             {"torrent_hash": "a" * 40, "file_ids": [0], "priority": 1}],
        )

    def test_short_qb_file_retries_stop_after_budget_without_releasing(self):
        self.add_waiting_for_qb_files()
        for clock in (102, 103, 106, 109, 112, 115, 118, 121, 124):
            with patch("resourceflow.shared_plugin.time.monotonic", return_value=clock):
                self.plugin.retry_shared_qb_files()
        self.assertEqual(self.downloader.get_files.call_count, 9)  # Initial lookup and eight retries.
        self.assertEqual(self.events, ["reserve", "add"])
        self.assertFalse(self.plugin._shared_qb_file_retries)
        self.assertEqual(self.plugin._shared_request_status(self.entry())["phase"], "awaiting_qb_files")

    def test_short_qb_file_retry_does_not_start_with_unapproved_file_still_selected(self):
        self.add_waiting_for_qb_files()
        self.downloader.get_files.return_value = [
            {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0, "priority": 1},
            {"index": 1, "name": "Show.S01E02.mkv", "size": 10, "progress": 0, "priority": 1},
        ]
        with patch("resourceflow.shared_plugin.time.monotonic", return_value=103):
            self.plugin.retry_shared_qb_files()
        self.assertEqual(self.events, ["reserve", "add"])
        self.assertEqual(self.plugin._shared_request_status(self.entry())["phase"], "awaiting_start")
        self.assertIn("未经批准", self.entry()["error"])
        self.assertTrue(self.entry()["selection_pending"])
        self.assertIn(self.entry()["request_id"], self.plugin._shared_qb_file_retries)

    def test_start_verification_mismatch_queues_automatic_reselection(self):
        self.downloader.get_files.return_value = [
            {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0, "priority": 1},
            {"index": 1, "name": "Show.S01E02.mkv", "size": 10, "progress": 0, "priority": 1},
        ]
        self.assertEqual(self.add(), "a" * 40)
        self.assertTrue(self.entry()["selection_pending"])
        self.assertIn(self.entry()["request_id"], self.plugin._shared_qb_file_retries)
        self.downloader.start_torrents.assert_not_called()

    def test_task_off_bypasses_shared_transport(self):
        self.task.spec_dedup_enabled = False
        self.assertEqual(self.add(), "a" * 40)
        self.plugin._shared_exchange.assert_not_called()
        self.assertFalse(self.plugin._shared_claims)

    def test_task_changed_after_approval_does_not_add(self):
        self.plugin._shared_task_ready.return_value = False
        self.assertIsNone(self.add())
        self.plugin._add_local_prechecked_torrent.assert_not_called()
        self.assertEqual(self.entry()["phase"], "reserved")

    def test_duplicate_same_hash_is_not_submitted_twice(self):
        self.add()
        self.assertIsNone(self.add())
        self.assertEqual(self.plugin._add_local_prechecked_torrent.call_count, 1)

    def test_ambiguous_coordinator_reply_is_rejected(self):
        reply = {"approved": [], "rejected": [], "policy": policy(["resolution"], 5)}
        self.plugin._shared_exchange.side_effect = None
        self.plugin._shared_exchange.return_value = reply
        self.assertIsNone(self.add())
        self.plugin._add_local_prechecked_torrent.assert_not_called()

    def reconcile(self, torrents=None, files=None):
        helper = Mock()
        helper.get_service.return_value = SimpleNamespace(instance=self.downloader)
        helper.is_downloader.return_value = True
        self.downloader.get_torrents.return_value = (torrents or [], None)
        self.downloader.get_files.return_value = files
        with patch("resourceflow.shared_plugin.DownloaderHelper", return_value=helper):
            self.plugin._reconcile_shared_entry(self.entry())

    def test_unstarted_approved_claim_is_automatically_released_after_absence_confirmation(self):
        self.plugin._add_local_prechecked_torrent.side_effect = lambda *args: None
        self.add()
        self.reconcile()
        self.assertEqual(self.entry()["phase"], "uncertain")
        self.entry()["created"] = time.time() - 400
        self.reconcile()
        self.assertEqual(self.entry()["phase"], "released")
        self.assertIn("自动释放", self.entry()["release_reason"])
        self.assertEqual(self.entry()["approved"], {file_row()["id"]: "b" * 32})
        self.assertTrue(any(call.args[1].get("confirmed_absent")
                            for call in self.plugin._shared_exchange.call_args_list))

    def test_approved_but_never_added_claim_releases_immediately_after_successful_absence_check(self):
        self.add()
        entry = self.entry()
        entry["attempted_add"] = False
        self.reconcile()
        self.assertEqual(entry["phase"], "released")
        self.assertIn("自动释放", entry["release_reason"])

    def test_manual_release_requires_a_fresh_successful_absence_check(self):
        self.add()
        entry = self.entry()
        self.plugin._shared_phase(entry, "uncertain", error="等待核验")
        helper = Mock()
        helper.get_service.return_value = SimpleNamespace(instance=self.downloader)
        with patch("resourceflow.shared_plugin.DownloaderHelper", return_value=helper):
            self.downloader.get_torrents.return_value = ([], None)
            response = self.plugin.confirm_shared_release(
                SharedReleaseConfirmPayload(request_id=entry["request_id"])
            )
        self.assertTrue(response.success)
        self.assertEqual(entry["phase"], "released")
        self.assertTrue(self.plugin._shared_exchange.call_args.args[1]["confirmed_absent"])

    def test_manual_release_accepts_approved_legacy_request_before_uncertain_phase(self):
        self.add()
        entry = self.entry()
        self.assertEqual(entry["phase"], "queued")
        helper = Mock()
        helper.get_service.return_value = SimpleNamespace(instance=self.downloader)
        with patch("resourceflow.shared_plugin.DownloaderHelper", return_value=helper):
            self.downloader.get_torrents.return_value = ([], None)
            response = self.plugin.confirm_shared_release(
                SharedReleaseConfirmPayload(request_id=entry["request_id"])
            )
        self.assertTrue(response.success)
        self.assertEqual(entry["phase"], "released")
        self.assertTrue(self.plugin._shared_exchange.call_args.args[1]["confirmed_absent"])

    def test_manual_release_refuses_existing_or_unqueryable_task(self):
        self.add()
        entry = self.entry()
        self.plugin._shared_phase(entry, "uncertain", error="等待核验")
        helper = Mock()
        helper.get_service.return_value = SimpleNamespace(instance=self.downloader)
        payload = SharedReleaseConfirmPayload(request_id=entry["request_id"])
        with patch("resourceflow.shared_plugin.DownloaderHelper", return_value=helper):
            for result, error in (([{"hash": "a" * 40}], None), ([], True)):
                with self.subTest(error=error):
                    self.downloader.get_torrents.return_value = (result, error)
                    response = self.plugin.confirm_shared_release(payload)
                    self.assertFalse(response.success)
                    self.assertEqual(entry["phase"], "uncertain")
                    self.assertFalse(any(
                        call.args[1].get("confirmed_absent")
                        for call in self.plugin._shared_exchange.call_args_list
                    ))

    def test_recovery_refuses_unowned_task_and_unapproved_extra_files(self):
        self.add()
        with self.assertRaises(SharedError):
            self.reconcile(torrents=[{"tags": "somebody-else"}])
        snapshot = [{"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.5, "priority": 1},
                    {"index": 1, "name": "unapproved.mkv", "size": 10, "progress": 0, "priority": 1}]
        with self.assertRaises(SharedError):
            self.reconcile(torrents=[{"tags": self.plugin._shared_tag(self.entry())}], files=snapshot)

    def test_new_claim_recovers_with_only_the_existing_task_tag(self):
        self.add()
        original_tag = self.task.brush_tag
        self.task.brush_tag = "renamed-task"
        snapshot = [{"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.5, "priority": 1}]
        self.reconcile(torrents=[{"tags": original_tag}], files=snapshot)
        self.assertEqual(self.entry()["phase"], "queued")
        self.downloader.get_files.assert_called()

    def test_active_legacy_marker_is_kept_when_no_normal_tag_confirms_ownership(self):
        self.add()
        self.entry().pop("task_tag")
        torrent = {"tags": self.plugin._shared_tag(self.entry())}
        self.plugin._remove_legacy_shared_tag(self.entry(), self.task, self.downloader, "qbittorrent", torrent)
        self.downloader.remove_torrents_tag.assert_not_called()

    def test_old_claim_marker_is_removed_without_removing_task_tag(self):
        self.add()
        self.entry()["download_started_at"] = time.time()
        torrent = {"tags": f"{self.task.brush_tag},{self.plugin._shared_tag(self.entry())}"}
        self.downloader.remove_torrents_tag.return_value = True
        self.plugin._remove_legacy_shared_tag(self.entry(), self.task, self.downloader, "qbittorrent", torrent)
        self.downloader.remove_torrents_tag.assert_called_once_with(
            ids="a" * 40, tag=self.plugin._shared_tag(self.entry()))

    def test_completion_report_and_no_release_of_completed_claim(self):
        self.add()
        snapshot = [{"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 1, "priority": 1}]
        self.reconcile(torrents=[{"tags": self.plugin._shared_tag(self.entry())}], files=snapshot)
        self.assertEqual(self.entry()["phase"], "completed")
        self.assertEqual(self.plugin._shared_exchange.call_args.args[1]["updates"][0]["state"], "completed")

    def test_observed_completion_survives_downloader_deletion(self):
        self.add()
        self.entry()["observed_completed"] = [file_row()["id"]]
        self.reconcile()
        self.assertEqual(self.entry()["phase"], "completed")
        self.downloader.get_torrents.assert_not_called()

    def test_pending_completion_action_is_replayed_before_absence_release(self):
        self.add()
        body = {"op": "update", "updates": [{"claim": "b" * 32, "state": "completed"}], "confirmed_absent": False}
        self.entry()["action"] = {"id": "c" * 32, "body": body}
        self.reconcile()
        self.assertEqual(self.entry()["phase"], "completed")
        self.assertNotIn("action", self.entry())
        self.downloader.get_torrents.assert_not_called()

    def test_crash_during_add_revalidates_selection_before_queue_and_start(self):
        self.add()
        self.entry()["phase"] = "adding"
        self.events.clear()
        self.plugin._select_recent_episode_files = Mock(return_value=True)
        snapshot = [{"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.5, "priority": 1}]
        self.reconcile(torrents=[{"tags": self.plugin._shared_tag(self.entry())}], files=snapshot)
        self.plugin._select_recent_episode_files.assert_called_once()
        self.assertEqual(self.events, ["update", "start"])
        self.assertEqual(self.entry()["phase"], "queued")

    def observe_speed(self, seconds, downloaded=0, state="stalledDL", files=None, active_time=None):
        owned = [{"tags": self.plugin._shared_tag(self.entry()), "state": state,
                  "downloaded": downloaded, "time_active": active_time}]
        if files is None:
            files = [{"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.4, "priority": 1}]
        with patch("resourceflow.shared_plugin.time.monotonic", return_value=seconds):
            self.reconcile(torrents=owned, files=files)

    def test_slow_download_releases_only_unfinished_files_and_keeps_completed_claim(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        second_id = file_row(2, 2)["id"]
        self.entry()["approved"][second_id] = "c" * 32
        snapshot = [
            {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 1, "priority": 1},
            {"index": 1, "name": "Show.S01E02.mkv", "size": 10, "progress": 0.4, "priority": 1},
        ]
        self.observe_speed(100, files=snapshot)
        owned = [{"tags": self.plugin._shared_tag(self.entry()), "state": "stalledDL", "downloaded": 0}]
        self.downloader.get_torrents.side_effect = [(owned, None), ([], None)]
        self.downloader.stop_torrents.return_value = True
        self.downloader.delete_torrents.return_value = True
        self.observe_speed(160, files=snapshot)

        updates = [call.args[1] for call in self.plugin._shared_exchange.call_args_list
                   if call.args[1]["op"] == "update"]
        flattened = [row for body in updates for row in body["updates"]]
        self.assertEqual({(row["claim"], row["state"]) for row in flattened
                          if row["state"] in {"completed", "released"}},
                         {("b" * 32, "completed"), ("c" * 32, "released")})
        release_body = next(body for body in updates
                            if any(row["state"] == "released" for row in body["updates"]))
        self.assertTrue(release_body["confirmed_absent"])
        self.assertEqual(self.entry()["phase"], "released")
        self.assertTrue(self.plugin._shared_cache_sync_failed)
        self.assertEqual(self.plugin._shared_cache_next_sync, 0)
        self.assertIn("数据保留", self.entry()["error"])
        self.assertIn("平均下载速度 0.0 KiB/s", self.entry()["error"])
        self.downloader.delete_torrents.assert_called_once_with(ids="a" * 40, delete_file=False)
        self.thread_helper.return_value.submit.assert_called_once_with(
            self.plugin._refresh_after_released_download, self.entry(),
        )

    def test_long_running_download_is_kept_until_window_is_complete_and_when_average_meets_threshold(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        self.entry()["download_started_at"] = time.time() - 3600
        self.observe_speed(100, downloaded=200)
        self.observe_speed(159, downloaded=200)
        self.observe_speed(160, downloaded=200 + 60 * 100 * 1024)
        self.observe_speed(220, downloaded=200 + 2 * 60 * 110 * 1024)
        self.downloader.stop_torrents.assert_not_called()
        self.downloader.delete_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")

    def test_pause_queue_counter_reset_and_observation_gap_restart_window(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        self.observe_speed(100, downloaded=1000)
        self.observe_speed(120, downloaded=1000, state="queuedDL")
        self.observe_speed(150, downloaded=1000)
        self.observe_speed(170, downloaded=1000, state="stoppedDL")
        self.observe_speed(210, downloaded=1000)
        self.observe_speed(280, downloaded=0)
        self.observe_speed(500, downloaded=0)
        self.observe_speed(530, downloaded=0)
        self.downloader.stop_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")

    def test_slow_download_releases_after_sparse_checks_with_continuous_qb_active_time(self):
        self.plugin._shared_slow_download_minutes = 10
        self.add()
        self.observe_speed(100, active_time=1000)
        self.observe_speed(460.4, active_time=1360)
        self.downloader.stop_torrents.assert_not_called()
        owned = [{"tags": self.plugin._shared_tag(self.entry()), "state": "stalledDL",
                  "downloaded": 0, "time_active": 1600}]
        self.downloader.get_torrents.side_effect = [(owned, None), ([], None)]
        self.downloader.stop_torrents.return_value = True
        self.downloader.delete_torrents.return_value = True
        self.observe_speed(700.8, active_time=1600)
        self.assertEqual(self.entry()["phase"], "released")
        self.assertIn("观察 10.0 分钟", self.entry()["release_reason"])
        self.assertIn("平均下载速度 0.0 KiB/s", self.entry()["release_reason"])
        self.downloader.delete_torrents.assert_called_once_with(ids="a" * 40, delete_file=False)

    def test_sparse_checks_keep_download_with_sufficient_average_speed(self):
        self.plugin._shared_slow_download_minutes = 10
        self.add()
        self.observe_speed(100, downloaded=1000, active_time=1000)
        self.observe_speed(460, downloaded=1000 + 360 * 110 * 1024, active_time=1360)
        self.observe_speed(700, downloaded=1000 + 600 * 110 * 1024, active_time=1600)
        self.downloader.stop_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")

    def test_sparse_checks_restart_window_without_matching_active_time(self):
        self.plugin._shared_slow_download_minutes = 10
        self.add()
        for active_time in (None, True, -1, "1600", 1600.0, 500, 1000, 1590, 1700):
            with self.subTest(active_time=active_time):
                self.plugin._shared_speed_observations = {}
                self.observe_speed(100, active_time=1000)
                self.observe_speed(700, active_time=active_time)
                self.downloader.stop_torrents.assert_not_called()
                self.assertEqual(self.entry()["phase"], "queued")

    def test_active_time_detects_pause_between_otherwise_regular_checks(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        self.observe_speed(100, active_time=1000)
        self.observe_speed(140, active_time=1000)
        self.observe_speed(160, active_time=1020)
        self.downloader.stop_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")

    def test_observed_pause_resets_window_even_with_matching_active_time(self):
        self.plugin._shared_slow_download_minutes = 10
        self.add()
        self.observe_speed(100, active_time=1000)
        self.observe_speed(460, state="stoppedDL", active_time=1360)
        self.observe_speed(700, active_time=1600)
        self.downloader.stop_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")

    def test_query_failure_resets_window_even_with_matching_active_time(self):
        self.plugin._shared_slow_download_minutes = 10
        self.add()
        self.observe_speed(100, active_time=1000)
        with patch.object(self.plugin, "_reconcile_shared_entry", side_effect=SharedError("查询失败")):
            self.plugin._reconcile_shared_entry_safely(self.entry())
        self.observe_speed(700, active_time=1600)
        self.downloader.stop_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")

    def test_speed_policy_change_resets_window_even_with_matching_active_time(self):
        self.plugin._shared_slow_download_minutes = 10
        self.add()
        self.observe_speed(100, active_time=1000)
        self.plugin._shared_slow_download_minutes = 5
        self.observe_speed(700, active_time=1600)
        self.downloader.stop_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")

    def test_zero_threshold_disables_cleanup_and_old_pending_timeout_is_not_replayed(self):
        self.plugin._shared_slow_download_minutes = 1
        self.plugin._shared_min_download_kib_s = 0
        self.add()
        self.entry().update(phase="timeout_cancel_pending", timeout_cancel_pending=True,
                            timeout_at=50, timeout_reason="旧版超时")
        self.observe_speed(100)
        self.observe_speed(160)
        self.downloader.stop_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "queued")
        self.assertNotIn("timeout_cancel_pending", self.entry())

    def test_slow_download_checks_for_completion_after_stop_before_delete(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        self.observe_speed(100)
        partial = {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.4, "priority": 1}
        self.downloader.get_files.side_effect = [[partial], [{**partial, "progress": 1}]]
        self.downloader.stop_torrents.return_value = True
        self.observe_speed(160)
        self.downloader.delete_torrents.assert_not_called()
        self.assertEqual(self.entry()["phase"], "completed")

    def test_slow_download_releases_when_only_companion_subtitle_is_extra_selected_file(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        snapshot = [
            {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.4, "priority": 1},
            {"index": 1, "name": "Show.S01E01.ass", "size": 1, "progress": 0.4, "priority": 1},
        ]
        self.observe_speed(100, files=snapshot)
        owned = [{"tags": self.plugin._shared_tag(self.entry()), "state": "stalledDL", "downloaded": 0}]
        self.downloader.get_torrents.side_effect = [(owned, None), ([], None)]
        self.downloader.stop_torrents.return_value = True
        self.downloader.delete_torrents.return_value = True
        self.observe_speed(160, files=snapshot)
        self.assertEqual(self.entry()["phase"], "released")
        self.downloader.delete_torrents.assert_called_once_with(ids="a" * 40, delete_file=False)

    def test_low_speed_observation_runs_before_unapproved_video_selection_check(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        snapshot = [
            {"index": 0, "name": "Show.S01E01.mkv", "size": 10, "progress": 0.4, "priority": 1},
            {"index": 1, "name": "Show.S01E02.mkv", "size": 10, "progress": 0.4, "priority": 1},
        ]
        with self.assertRaisesRegex(SharedError, "未经批准"):
            self.observe_speed(100, files=snapshot)
        self.downloader.stop_torrents.return_value = True
        with self.assertRaisesRegex(SharedError, "未经批准"):
            self.observe_speed(160, files=snapshot)
        self.assertEqual(self.entry()["phase"], "slow_cancel_pending")
        self.downloader.stop_torrents.assert_called_once_with("a" * 40)
        self.downloader.delete_torrents.assert_not_called()

    def test_slow_download_keeps_claims_when_task_removal_is_not_confirmed(self):
        self.plugin._shared_slow_download_minutes = 1
        self.add()
        self.observe_speed(100)
        self.downloader.stop_torrents.return_value = True
        self.downloader.delete_torrents.return_value = True
        with self.assertRaisesRegex(SharedError, "继续保留占位"):
            self.observe_speed(160)
        self.assertEqual(self.entry()["phase"], "slow_cancel_pending")
        self.assertFalse(any(
            row["state"] == "released"
            for call in self.plugin._shared_exchange.call_args_list
            if call.args[1]["op"] == "update"
            for row in call.args[1]["updates"]
        ))
        self.thread_helper.return_value.submit.assert_not_called()


class TransportTests(unittest.TestCase):
    def setUp(self):
        TelegramRPC._last_send.clear()
        with TelegramRPC._session_locks_guard:
            TelegramRPC._session_locks.clear()

    def account(self, reply_ok=True):
        rid = "a" * 32
        peer = SimpleNamespace(bot=True, username="testbot", id=99)
        client = SimpleNamespace(connect=AsyncMock(), is_user_authorized=AsyncMock(return_value=True),
                                 get_me=AsyncMock(return_value=SimpleNamespace(bot=False)),
                                 get_input_entity=AsyncMock(return_value=peer),
                                 get_entity=AsyncMock(return_value=peer),
                                 send_message=AsyncMock(return_value=SimpleNamespace(id=10)))
        replies = [SimpleNamespace(id=11, out=False, sender_id=88, message="irrelevant")]
        replies += [SimpleNamespace(id=12 + index, out=False, sender_id=99, message=text)
                    for index, text in enumerate(encode({"ok": reply_ok, "error": "denied", "answer": 42}, rid, True))]

        async def messages(target, **kwargs):
            self.assertIs(target, peer)
            for row in replies:
                yield row

        client.iter_messages = messages
        account = SimpleNamespace(session_path=Path("/tmp/test-resourceflow.session"),
                                  _credentials=Mock(return_value={}), _client=Mock(return_value=client),
                                  _disconnect=AsyncMock(), locked=False)

        @contextmanager
        def exclusive(**kwargs):
            account.locked = True
            try:
                yield
            finally:
                account.locked = False

        account.exclusive = exclusive
        return account, client

    def test_only_designated_bot_private_conversation_is_read_and_session_released(self):
        account, client = self.account()
        with patch("resourceflow.telegram_rpc.asyncio.sleep", new=AsyncMock()):
            self.assertEqual(TelegramRPC(account, "@testbot").exchange("a" * 32, {"op": "policy"})["answer"], 42)
        self.assertFalse(account.locked)
        account._disconnect.assert_awaited_once_with(client)
        client.get_input_entity.assert_awaited_once_with("@testbot")
        client.get_entity.assert_awaited_once_with(client.get_input_entity.return_value)

    def test_separate_exchanges_share_send_pacing_under_the_session_lock(self):
        account, client = self.account()
        with patch("resourceflow.telegram_rpc.asyncio.sleep", new=AsyncMock()) as sleep, patch(
                "resourceflow.telegram_rpc.time.monotonic", return_value=100):
            for _ in range(2):
                TelegramRPC(account, "@testbot").exchange("a" * 32, {"op": "policy"})
            self.assertEqual(client.send_message.await_count, 2)
            self.assertTrue(any(call.args[0] > 1 for call in sleep.await_args_list))

    def test_flood_wait_preserves_server_delay_and_method_without_secret(self):
        account, client = self.account()
        flood = type("FloodWaitError", (Exception,), {})("must-not-leak-secret")
        flood.seconds = 125
        flood.request = type("ResolveUsernameRequest", (), {})()
        client.get_input_entity.side_effect = flood
        with self.assertRaises(SharedError) as caught:
            TelegramRPC(account, "@testbot").exchange("a" * 32, {"op": "policy"})
        self.assertEqual(caught.exception.retry_after, 126)
        self.assertIn("ResolveUsernameRequest", str(caught.exception))
        self.assertNotIn("secret", str(caught.exception))
        self.assertFalse(account.locked)
        client.send_message.assert_not_awaited()
        account._disconnect.assert_awaited_once()

    def test_cached_peer_still_requires_correct_bot_identity(self):
        account, client = self.account()
        client.get_entity.return_value = SimpleNamespace(id=99, bot=True, username="wrongbot")
        with self.assertRaisesRegex(SharedError, "不是指定"):
            TelegramRPC(account, "@testbot").exchange("a" * 32, {"op": "policy"})
        client.send_message.assert_not_awaited()

    def test_definitive_denial_and_transport_failure_are_distinguishable(self):
        account, client = self.account(False)
        with patch("resourceflow.telegram_rpc.asyncio.sleep", new=AsyncMock()), self.assertRaises(SharedError) as caught:
            TelegramRPC(account, "@testbot").exchange("a" * 32, {})
        self.assertTrue(caught.exception.definitive)
        client.connect.side_effect = RuntimeError("must-not-leak-secret")
        with self.assertRaises(SharedError) as caught:
            TelegramRPC(account, "@testbot").exchange("a" * 32, {})
        self.assertFalse(getattr(caught.exception, "definitive", False))
        self.assertNotIn("secret", str(caught.exception))
        self.assertFalse(account.locked)


class PluginSetupTests(unittest.TestCase):
    def setUp(self):
        self.plugin = ResourceFlow.__new__(ResourceFlow)
        self.plugin.chain = SimpleNamespace(recognize_media=Mock(return_value=None))
        self.plugin._mp_recognize_media = self.plugin.chain.recognize_media
        tmdb = patch("resourceflow.shared_plugin.TmdbApi")
        tmdb.start().return_value.get_info.return_value = {}
        self.addCleanup(tmdb.stop)
        self.plugin.get_data = Mock(return_value=None)
        self.plugin.save_data = Mock()
        self.plugin.update_config = Mock()
        self.plugin.init_plugin({})

    def test_independent_plugin_identity_and_persisted_instance_id(self):
        self.assertEqual(self.plugin.plugin_name, "资源刷流")
        self.assertEqual(self.plugin.plugin_config_prefix, "resourceflow_")
        config = self.plugin.update_config.call_args.args[0]
        self.assertEqual(config["shared"]["instance_id"], self.plugin._shared_instance_id)
        self.assertFalse(self.plugin._channel_dedup_enabled)
        self.assertEqual(self.plugin._channel_dedup_channels, [])
        self.assertEqual(self.plugin._shared_claims, {})

    def test_shared_client_does_not_require_coordinator_priority_group_locally(self):
        from resourceflow.models import ChannelDedupSettingsPayload

        p = self.plugin
        p._shared_settings = SharedSettingsPayload(
            enabled=True, bot_username="@testbot", instance_label="设备B",
        )
        p._channel_dedup_priority_groups = {"tv|国产剧": "📺国产剧"}
        with patch("resourceflow.groups_payload", return_value=[]) as local_groups:
            response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(
                priority_groups={"tv|国产剧": "📺国产剧"},
            ))
        self.assertTrue(response.success)
        local_groups.assert_not_called()

    def test_local_coordinator_is_recreated_before_admission_when_missing(self):
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(
            host_coordinator=True, bot_username="@testbot", bot_token="12345:" + "x" * 30,
            allowed_users=[11],
        )
        worker = SimpleNamespace(thread=SimpleNamespace(is_alive=lambda: True),
                                 ready_event=threading.Event(), last_error="")
        worker.ready_event.set()
        store = SimpleNamespace(policy=p._local_shared_policy())

        def start():
            p._shared_store = store
            p._shared_http_server = worker

        p._start_shared_worker = Mock(side_effect=start)
        p._ensure_shared_worker()
        p._start_shared_worker.assert_called_once()
        self.assertIs(p._shared_store, store)

    def test_local_coordinator_start_failure_is_reported_and_rate_limited(self):
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(
            host_coordinator=True, bot_username="@testbot", bot_token="12345:" + "x" * 30,
            allowed_users=[11],
        )
        p._shared_error = "协调服务启动失败（OperationalError）"
        p._shared_worker_retry_at = time.time() + 30
        p._start_shared_worker = Mock()
        with self.assertRaisesRegex(SharedError, "OperationalError"):
            p._ensure_shared_worker()
        p._start_shared_worker.assert_not_called()

    def test_local_coordinator_restart_window_does_not_spawn_another_worker(self):
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(
            host_coordinator=True, bot_username="@testbot", bot_token="12345:" + "x" * 30,
            allowed_users=[11],
        )
        p._shared_stopping = True
        p._start_shared_worker = Mock()
        with self.assertRaisesRegex(SharedError, "正在停止或重启"):
            p._ensure_shared_worker()
        p._start_shared_worker.assert_not_called()

    def test_name_save_survives_reload_without_restarting_coordinator(self):
        p = self.plugin
        p._refresh_scheduler = Mock()
        p._shared_settings = SharedSettingsPayload(
            host_coordinator=True, bot_username="@testbot", bot_token="12345:" + "x" * 30,
            allowed_users=[11], instance_label="old")
        p._shared_worker = SimpleNamespace(thread=None, last_error="", last_ok=None)
        p._shared_store = SimpleNamespace(recent=lambda: [], has_unfinished=lambda: True,
                                         authority=lambda: {"authority_id": "a" * 32})
        p._stop_shared = Mock()
        response = p.update_shared_settings(p._shared_settings.model_copy(update={"instance_label": "NAS A"}))
        self.assertTrue(response.success)
        self.assertEqual(response.data["instance_label"], "NAS A")
        p._stop_shared.assert_not_called()
        saved = p.update_config.call_args.args[0]
        self.assertEqual(saved["shared"]["instance_label"], "NAS A")
        # Reconstruct from the persisted snapshot without starting a real Bot.
        p._start_shared_worker = Mock()
        p.init_plugin(saved)
        self.assertEqual(p.get_shared_status().data["instance_label"], "NAS A")

    def test_status_returns_detailed_safe_request_projection_and_legacy_defaults(self):
        p = self.plugin
        p._task_configs = {"task": SimpleNamespace(name="Test site")}
        first = {**file_row(), "path": "Show.S01E01.mkv", "private_url": "do-not-expose"}
        second = {**file_row(2, 2), "path": "Show.S01E02.mkv"}
        third = {**file_row(3, 3), "path": "Show.S01E03.mkv"}
        created = time.time() - 120
        updated = created + 60
        entry = {"request_id": "a" * 32, "title": "Show S01", "phase": "queued", "task_id": "task",
                 "created": created, "updated": updated, "downloader": "QB", "files": [first, second, third],
                 "approved": {first["id"]: "b" * 32}, "done": [first["id"]],
                 "rejected": [{"id": second["id"], "reason": "同规格已占位或已完成", "owner": "Peer"}],
                 "body": {"secret": "do-not-expose"}, "hash": "do-not-expose"}
        p._shared_claims = {entry["request_id"]: entry}
        summary = p.get_shared_status(summary_only=True).data
        self.assertNotIn("requests", summary)
        self.assertNotIn("records", summary)
        response = p.get_shared_status().data["requests"][0]
        self.assertEqual(response["created"], entry["created"])
        self.assertEqual(response["updated"], entry["updated"])
        self.assertEqual((response["task_name"], response["downloader"]), ("Test site", "QB"))
        self.assertEqual((response["file_count"], response["approved"], response["completed"]), (3, 1, 1))
        self.assertEqual([row["decision"] for row in response["files"]], ["approved", "rejected", "pending"])
        self.assertEqual(response["files"][1]["owner"], "Peer")
        self.assertEqual(response["files"][0]["tmdb_id"], 123)
        self.assertNotIn("do-not-expose", str(response))
        entry["phase"] = "rejected"
        self.assertEqual(p._shared_request_status(entry)["files"][2]["decision"], "not_approved")
        old = {"request_id": "c" * 32, "title": "Old", "phase": "rejected", "task_id": "removed"}
        response = p._shared_request_status(old)
        self.assertIsNone(response["created"])
        self.assertIsNone(response["task_name"])
        self.assertEqual(response["files"], [])

    def test_shared_dedup_rules_are_fixed_and_standalone_identity_bindings_are_saved(self):
        from resourceflow.models import ChannelDedupSettingsPayload
        p = self.plugin
        p._refresh_scheduler = Mock()
        before = p._local_shared_policy()
        response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(
            inflight_enabled=False, pack_dedup_enabled=False, prefer_2160p=False,
            pack_policy="exclude", identity_policy="allow",
        ))
        self.assertTrue(response.success)
        self.assertEqual(p._shared_rules(), RULE_DEFAULTS)
        self.assertEqual(p._local_shared_policy(), before)
        for changes in ({"attributes": ["size"]},):
            response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(**changes))
            self.assertFalse(response.success)
            self.assertEqual(p._local_shared_policy(), before)
        response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(identity_aliases="Show = 123"))
        self.assertTrue(response.success)
        self.assertEqual(p._channel_dedup_identity_aliases, {"Show": 123})
        self.assertNotEqual(p._local_shared_policy(), before)

    def test_client_syncs_fixed_coordinator_rules_before_local_filters_and_persists(self):
        p = self.plugin
        expected = policy(["resolution"], 3, RULE_DEFAULTS, {"TMDB 336181": 336292})
        p._shared_exchange = Mock(return_value={"ok": True, "policy": expected, "user_id": 11,
                                              "authority_version": 4, "authority_id": "f" * 32})
        p._sync_shared_policy()
        self.assertEqual(p._local_shared_policy(), expected)
        self.assertEqual(p.update_config.call_args.args[0]["channel_dedup_pack_policy"], "partial")
        self.assertEqual(p.update_config.call_args.args[0]["channel_dedup_identity_aliases"],
                         {"TMDB 336181": 336292})
        p._shared_exchange.return_value = {"ok": True, "policy": policy(["resolution"], 3)}
        p._shared_policy_checked_at = 0
        with self.assertRaisesRegex(SharedError, "更新"):
            p._sync_shared_policy()
        self.assertEqual(p._local_shared_policy(), expected)

    def test_client_rejects_valid_but_legacy_custom_rule_policy(self):
        p = self.plugin
        legacy = policy(["resolution"], 3, {**RULE_DEFAULTS, "pack_policy": "exclude"})
        with self.assertRaisesRegex(SharedError, "更新协调端"):
            p._apply_shared_policy(legacy)
        self.assertEqual(p._local_shared_policy()["rules"], RULE_DEFAULTS)

    def test_policy_cache_does_not_slide_and_never_skips_history_or_audit(self):
        p = self.plugin
        p._sync_shared_history = Mock()
        p._audit_shared_links = Mock()
        reply = {"ok": True, "policy": p._local_shared_policy(),
                 "authority_version": 4, "authority_id": "f" * 32}
        p._shared_exchange = Mock(return_value=reply)
        with patch("resourceflow.shared_plugin.time.time", return_value=1000):
            p._sync_shared_policy()
        with patch("resourceflow.shared_plugin.time.time", return_value=1599):
            p._sync_shared_policy()
        self.assertEqual(p._shared_exchange.call_count, 1)
        self.assertEqual(p._shared_policy_checked_at, 1000)
        self.assertEqual(p._sync_shared_history.call_count, 2)
        self.assertEqual(p._audit_shared_links.call_count, 2)
        with patch("resourceflow.shared_plugin.time.time", return_value=1600):
            p._sync_shared_policy()
        self.assertEqual(p._shared_exchange.call_count, 2)
        p._shared_retry_at = time.time() + 60
        with self.assertRaisesRegex(SharedError, "退避等待"):
            p._sync_shared_policy()
        self.assertEqual(p._shared_exchange.call_count, 2)

    def test_valid_rejected_replay_clears_previous_transient_error(self):
        p = self.plugin
        row = file_row()
        entry = {"request_id": "a" * 32, "title": "Show", "task_id": "t", "files": [row],
                 "approved": {}, "phase": "requesting", "error": "共享审批退避等待",
                 "downloader": "QB", "hash": "b" * 40,
                 "body": {"revision": p._local_shared_policy()["revision"], "pack_policy": "partial",
                          "files": [row]}}
        p._shared_claims = {entry["request_id"]: entry}
        p._shared_exchange = Mock(return_value={
            "approved": [], "rejected": [{"id": row["id"], "reason": "duplicate"}],
            "pack_rejected": False, "policy": p._local_shared_policy(),
        })
        p._reconcile_shared_entry(entry)
        self.assertEqual(entry["phase"], "rejected")
        self.assertEqual(entry["error"], "")
        entry["error"] = "旧版本残留退避等待"
        self.assertEqual(p._shared_request_status(entry)["error"], "")
        entry["rejected"] = []
        self.assertEqual(p._shared_request_status(entry)["error"], entry["error"])

    def test_client_with_empty_legacy_fields_adopts_policy_and_rejects_tampering(self):
        p = self.plugin
        p._channel_dedup_attributes = []
        expected = policy(["resolution"], 5, RULE_DEFAULTS)
        p._apply_shared_policy(expected)
        self.assertEqual(p._local_shared_policy(), expected)
        with self.assertRaisesRegex(SharedError, "版本或内容无效"):
            p._apply_shared_policy({**expected, "rules": {**RULE_DEFAULTS, "pack_policy": "exclude"}})
        self.assertEqual(p._local_shared_policy(), expected)

    def test_unchanged_host_rules_or_identity_bindings_do_not_restart_worker(self):
        from resourceflow.models import ChannelDedupSettingsPayload
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(host_coordinator=True, bot_username="@testbot",
                                                   allowed_users=[11])
        p._refresh_scheduler = Mock()
        p._shared_policy_changed = Mock()
        response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(
            **p._local_shared_policy()["rules"], attributes=p._channel_dedup_attributes,
            size_tolerance_pct=p._channel_dedup_size_tolerance_pct,
            identity_aliases=p._channel_dedup_identity_aliases))
        self.assertTrue(response.success)
        p._shared_policy_changed.assert_not_called()

    def test_host_identity_binding_change_is_versioned_and_restarts_coordinator(self):
        from resourceflow.models import ChannelDedupSettingsPayload
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(host_coordinator=True, bot_username="@testbot",
                                                   allowed_users=[11])
        p._refresh_scheduler = Mock()
        p._shared_policy_changed = Mock()
        old_revision = p._local_shared_policy()["revision"]
        response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(
            identity_aliases="TMDB 336181 = 336292"))
        self.assertTrue(response.success)
        self.assertNotEqual(p._local_shared_policy()["revision"], old_revision)
        self.assertEqual(p._local_shared_policy()["identity_aliases"], {"TMDB 336181": 336292})
        p._shared_policy_changed.assert_called_once()

    def test_shared_client_cannot_change_coordinator_identity_bindings(self):
        from resourceflow.models import ChannelDedupSettingsPayload
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(enabled=True, host_coordinator=False)
        before = p._local_shared_policy()
        response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(
            identity_aliases="TMDB 336181 = 336292"))
        self.assertFalse(response.success)
        self.assertIn("协调端", response.message)
        self.assertEqual(p._local_shared_policy(), before)

    def test_rule_revision_covers_pack_and_local_resource_rules(self):
        original = policy(["resolution"], 5, RULE_DEFAULTS)
        changed = policy(["resolution"], 5, {**RULE_DEFAULTS, "pack_policy": "exclude"})
        identity_changed = policy(["resolution"], 5, RULE_DEFAULTS, {"TMDB 336181": 336292})
        self.assertNotEqual(original["revision"], changed["revision"])
        self.assertNotEqual(original["revision"], identity_changed["revision"])
        with TemporaryDirectory() as directory:
            store = CoordinatorStore(Path(directory) / "host.sqlite3", "resources", ["resolution"], 5,
                                     {**RULE_DEFAULTS, "pack_policy": "exclude"})
            body = {"v": 1, "group": "resources", "instance": "a" * 32, "op": "reserve",
                    "revision": store.policy["revision"], "pack_policy": "partial", "files": [file_row()]}
            reply = store.handle(11, uuid.uuid4().hex, body)
            self.assertFalse(reply["ok"])
            self.assertFalse(store.recent())

    def test_shared_batch_does_not_enter_local_filtering_when_rule_sync_fails(self):
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(enabled=True, bot_username="@testbot")
        p._sync_shared_policy = Mock(side_effect=SharedError("offline"))
        p._validate_task_reference = Mock()
        task = SimpleNamespace(spec_dedup_enabled=True)
        with self.assertRaisesRegex(SharedError, "offline"):
            p._run_brush(task, {})
        p._validate_task_reference.assert_not_called()
        task.spec_dedup_enabled = False
        p._validate_task_reference.return_value = False
        p._run_brush(task, {})
        p._validate_task_reference.assert_called_once()

    def test_definitive_refusal_does_not_backoff_other_requests(self):
        error = SharedError("规格数值无效")
        error.definitive = True
        with patch.object(self.plugin, "_https_shared_exchange") as rpc:
            rpc.side_effect = [error, {"ok": True}]
            with self.assertRaisesRegex(SharedError, "规格数值无效"):
                self.plugin._shared_exchange("a" * 32, {"op": "policy"})
            self.assertEqual(self.plugin._shared_retry_at, 0)
            self.assertTrue(self.plugin._shared_exchange("b" * 32, {"op": "policy"})["ok"])
            self.assertEqual(rpc.call_count, 2)

    def test_transport_failure_backs_off_with_reason_and_success_clears_state(self):
        p = self.plugin
        with patch.object(p, "_https_shared_exchange") as rpc:
            rpc.side_effect = [SharedError("HTTPS 请求超时"), {"ok": True}]
            with self.assertRaisesRegex(SharedError, "HTTPS 请求超时"):
                p._shared_exchange("a" * 32, {"op": "policy"})
            self.assertGreater(p._shared_retry_at, time.time())
            p.save_data.assert_any_call("shared_retry_error_https", "HTTPS 请求超时")
            with self.assertRaisesRegex(SharedError, "退避等待.*上次原因：HTTPS 请求超时"):
                p._shared_exchange("b" * 32, {"op": "policy"})
            self.assertEqual(rpc.call_count, 1)
            p._shared_retry_at = time.time() - 1
            self.assertTrue(p._shared_exchange("b" * 32, {"op": "policy"})["ok"])
            self.assertEqual(p._shared_retry_at, 0)
            p.save_data.assert_any_call("shared_retry_error_https", "")

    def test_stopped_message_is_distinct_from_backoff(self):
        self.plugin._shared_stopping = True
        with self.assertRaisesRegex(SharedError, "^共享审批已停止$"):
            self.plugin._shared_exchange("a" * 32, {"op": "policy"})

    def test_http_json_settings_routes_preserve_pydantic_body_contract(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        app.post("/shared/settings")(self.plugin.update_shared_settings)
        app.post("/rules")(self.plugin.update_channel_dedup_settings)
        self.plugin._refresh_scheduler = Mock()
        with TestClient(app) as client:
            response = client.post("/shared/settings", json={"enabled": False, "bot_username": "@testbot"})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["success"])
            self.assertNotIn("bot_token", response.json()["data"])
            self.assertNotIn("bot_username", response.json()["data"])
            self.assertFalse(client.post("/shared/settings", json={"enabled": True}).json()["success"])
            response = client.post("/rules", json={"attributes": ["resolution"], "enabled": False})
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["success"])
            self.assertEqual(client.post("/rules", json={"attributes": ["not-a-field"]}).status_code, 422)

    def test_real_candidate_parser_requires_only_selected_specs(self):
        p = self.plugin
        p._mp_recognize_media.return_value = SimpleNamespace(type="电视剧", tmdb_id=123, title="Show")
        p._channel_dedup_attributes = ["resolution"]
        task = SimpleNamespace(spec_dedup_enabled=True, name="test")
        path = "Show.2026.(tmdbid=123).S02E05.1080p.mkv"
        files, rejected = p._shared_candidates(make_torrent([(path, 123456)]), "Show", task, None)
        self.assertFalse(rejected)
        self.assertEqual((files[0]["tmdb_id"], files[0]["season"], files[0]["episodes"]), (123, 2, [5]))
        self.assertEqual(files[0]["specs"]["resolution"], "1080p")
        p._channel_dedup_attributes = ["resolution", "fps"]
        files, rejected = p._shared_candidates(make_torrent([(path, 123456)]), "Show", task, None)
        self.assertFalse(files)
        self.assertEqual(rejected, [path])

    def test_douban_only_candidates_obey_global_action_without_pending(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution"]
        p._shared_media_title_cache = {}
        p._shared_media_title = Mock(return_value="豆瓣独有剧")
        p._mp_recognize_media.return_value = SimpleNamespace(
            type="电视剧", media_source="douban", media_id="9876543", title="豆瓣独有剧",
        )
        task = SimpleNamespace(id="task", name="test", spec_dedup_enabled=True)
        path = "豆瓣独有剧.S01E05.2026.1080p.WEB-DL.mkv"
        content = make_torrent([(path, 123456)])

        p._douban_only_action = "exclude"
        files, rejected = p._shared_candidates(content, "豆瓣独有剧 S01E05", task, None)
        self.assertFalse(files)
        self.assertEqual(rejected, [path])
        self.assertEqual(p._identity_pending, {})

        p._douban_only_action = "download"
        files, rejected = p._shared_candidates(content, "豆瓣独有剧 S01E05", task, None)
        self.assertFalse(rejected)
        self.assertEqual((files[0]["media_source"], files[0]["media_id"], files[0]["tmdb_id"]),
                         ("douban", "9876543", None))

    def test_shared_missing_specs_allow_policy_passes_unmatched_candidate(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution", "fps"]
        p._channel_dedup_unknown_policy = "allow"
        p._mp_recognize_media.return_value = SimpleNamespace(
            type="电视剧", tmdb_id=123, title="Show",
        )
        task = SimpleNamespace(id="task", name="test", spec_dedup_enabled=True)
        path = "Show.2026.S02E05.1080p.mkv"

        files, rejected = p._shared_candidates(
            make_torrent([(path, 123456)]), "Show S02E05", task, None,
        )

        self.assertFalse(rejected)
        self.assertEqual(len(files), 1)
        self.assertIsNone(files[0]["specs"]["fps"])

    def test_movie_candidate_splits_bilingual_names_before_tmdb_identity_check(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution", "effects"]
        p.chain.recognize_media.return_value = SimpleNamespace(
            type="电影", tmdb_id=1633056, title="八仙！",
            en_title="All Wishes Come True", year="2026", release_date="2026-01-01",
            names=["八仙！"],
        )
        path = "八仙！.All.Wishes.Come.True.2026.1080p.WEB-DL.AAC.H264-HDSWEB.mkv"
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        files, rejected = p._shared_candidates(
            make_torrent([(path, 123456)]),
            "All Wishes Come True 2026 1080p WEB-DL AAC H264-HDSWEB", task, None,
        )
        self.assertFalse(rejected)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["tmdb_id"], 1633056)
        self.assertEqual(files[0]["specs"]["effects"], "SDR")

    def test_shared_accepts_mp_identity_even_when_site_translation_differs(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution"]
        p._shared_media_title = Mock(return_value="遗产疯云")
        media = SimpleNamespace(type="电视剧", tmdb_id=275204, title="遗产疯云",
                                original_name="Dhindora", year="2021")
        p._mp_recognize_media.return_value = media
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        paths = [f"[夸夸其谈 第二季].Dhindora.2026.S02E{ep:02d}.1080p.NF.WEB-DL.mkv" for ep in (6, 7, 8)]
        p._identity_pending = {
            "old": {"path": paths[0], "task_id": task.id, "task_name": task.name},
            "manual": {"path": paths[1], "task_id": task.id, "task_name": task.name, "manual_state": "queued"},
            "other": {"path": paths[0], "task_id": "another", "task_name": task.name},
        }
        files, rejected = p._shared_candidates(make_torrent([(path, 123456) for path in paths]),
            "Dhindora 2026 S02 Complete 1080p NF WEB-DL H264 DDP5.1 Atmos-UBWEB", task, None)
        self.assertFalse(rejected)
        self.assertEqual([(row["tmdb_id"], row["season"], row["episodes"]) for row in files],
                         [(275204, 2, [ep]) for ep in (6, 7, 8)])
        self.assertEqual([call.args[0].begin_episode for call in p._mp_recognize_media.call_args_list], [6, 7, 8])
        self.assertEqual(set(p._identity_pending), {"manual", "other"})

    def test_shared_accepts_mp_identity_for_translated_and_variant_names(self):
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        p = self.plugin
        p._channel_dedup_attributes = ["resolution"]
        p._shared_media_title = Mock(return_value="")
        for file_title, release_title, media in (
            ("[今天是太阳雨].Sunshine.Through.the.Rain.2026.S01E05",
             "Sunshine Through the Rain 2026 S01E05",
             SimpleNamespace(type="电视剧", tmdb_id=342265, title="一起淋场太阳雨",
                             en_title="Sunshine Through the Rain", year="2026")),
            ("[转生后的大圣女，极力隐瞒圣女的身分].Tensei.shita.Daiseijo.wa.Seijo.de.Aru.Koto.wo.2026.S01E09",
             "Tensei shita Daiseijo wa Seijo de Aru Koto wo 2026 S01E09",
             SimpleNamespace(type="电视剧", tmdb_id=285899, title="转生后的大圣女，极力隐瞒圣女的身份",
                             names=["Tensei shita Daiseijo wa Seijo de Aru Koto wo Hitakakusu"], year="2026")),
            ("[隐瞒圣女的身分].2026.S01E09", "隐瞒圣女的身分 2026 S01E09",
             SimpleNamespace(type="电视剧", tmdb_id=285899, title="隐瞒圣女的身份", year="2026")),
        ):
            with self.subTest(title=file_title):
                p._mp_recognize_media.reset_mock()
                p._mp_recognize_media.return_value = media
                path = file_title + ".2160p.WEB-DL.H265.mkv"
                files, rejected = p._shared_candidates(
                    make_torrent([(path, 123456)]), release_title + " 2160p WEB-DL H265", task, None)
                self.assertFalse(rejected)
                self.assertEqual([row["tmdb_id"] for row in files], [media.tmdb_id])
                p._mp_recognize_media.assert_called_once()

    def test_shared_reports_incomplete_mp_result_and_does_not_inherit_title_episodes(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution"]
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        for path, media, reason in (
            ("Sunshine.(tmdbid=123).S01E05.1080p.mkv", None, "未确认电影或电视剧身份"),
            ("Sunshine.S01E05.1080p.mkv", SimpleNamespace(type="电视剧"), "未返回 TMDB 或豆瓣身份"),
            ("Sunshine.S01E05.1080p.mkv", SimpleNamespace(type="电影", tmdb_id=123), "识别为电影"),
            ("Sunshine.S01E05-E07/Broadcast.1080p.mkv",
             SimpleNamespace(type="电视剧", tmdb_id=123), "单一季号和集号"),
        ):
            with self.subTest(reason=reason, path=path):
                p._mp_recognize_media.return_value = media
                with patch.object(p, "_pending_identity") as pending, \
                     patch("resourceflow.shared_plugin.logger") as log:
                    files, rejected = p._shared_candidates(
                        make_torrent([(path, 123456)]), "Sunshine 2026 S01E05-E07", task, None)
                    self.assertFalse(files)
                    self.assertEqual(rejected, [path])
                    pending.assert_not_called()
                    self.assertTrue(any(reason in call.args[0] for call in log.info.call_args_list))

    def test_shared_identity_falls_back_to_release_title_without_inheriting_pack_episodes(self):
        p = ResourceFlow.__new__(ResourceFlow)
        media = SimpleNamespace(type="电视剧", tmdb_id=153217, title="二十世纪电气目录")
        p._mp_recognize_media = Mock(side_effect=[None, media, None])
        p._channel_dedup_attributes = ["resolution"]
        p._shared_media_title_cache = {}
        p._shared_media_title = Mock(return_value=media.title)
        p._pending_identity = Mock()
        p._resolve_pending_identity = Mock()
        task = SimpleNamespace(id="task", name="HH", site_id=1, spec_dedup_enabled=True)
        paths = [f"20th Century Electric Catalogue S01E{ep}.mkv" for ep in (12, 13)]
        title = "Sparks of Tomorrow S01 Complete 2026 1080p NF WEB-DL x264 AAC 2.0-COLAWEB"

        files, rejected = p._shared_candidates(make_torrent([(path, 123456) for path in paths]), title, task, None)

        self.assertFalse(rejected)
        self.assertEqual([(row["media_type"], row["tmdb_id"], row["season"], row["episodes"])
                          for row in files], [("tv", 153217, 1, [12]), ("tv", 153217, 1, [13])])
        self.assertEqual(p._mp_recognize_media.call_count, 3)
        self.assertIn("Sparks", p._mp_recognize_media.call_args_list[1].args[0].org_string)

    def test_release_title_does_not_override_confirmed_file_identity(self):
        p = self.plugin
        existing = SimpleNamespace(type="电影", tmdb_id=123)
        p._mp_recognize_media.return_value = existing
        _, media, _, _, reason = p._mp_file_recognition(
            "Different.S01E12.mkv", standard_only=True, title_hint="Sparks of Tomorrow S01 Complete",
        )
        self.assertIs(media, existing)
        self.assertIn("识别为电影", reason)
        p._mp_recognize_media.assert_called_once()

    def test_file_identity_fallback_uses_release_description_but_keeps_file_episodes(self):
        p = ResourceFlow.__new__(ResourceFlow)
        expected = SimpleNamespace(type="电视剧", tmdb_id=341693, title="你为谁诉讼")
        calls = []

        def recognize(meta):
            calls.append(meta)
            return expected if getattr(meta, "subtitle", None) else None

        p._mp_recognize_media = Mock(side_effect=recognize)
        title = "Ni Wei Shui Su Song S01E01 2160p iQIYI WEB-DL H265"
        description = "你为谁诉讼 | 2026 | 第1季第1集"
        meta, media, season, episodes, reason = p._mp_file_recognition(
            "Ni.Wei.Shui.Su.Song.S01E01.2160p.iQIYI.WEB-DL.H265.mkv",
            standard_only=True,
            title_hint=title,
            title_hint_description=description,
            title_cache={},
        )

        self.assertFalse(reason)
        self.assertIs(media, expected)
        self.assertEqual((season, episodes), (1, [1]))
        self.assertEqual(calls[1].subtitle, description)

    def test_release_identity_replaces_conflicting_file_tv_match(self):
        p = ResourceFlow.__new__(ResourceFlow)
        wrong_file_match = SimpleNamespace(type="电视剧", tmdb_id=106434, title="碰撞搜查线")
        release_match = SimpleNamespace(type="电视剧", tmdb_id=341693, title="你为谁诉讼")
        calls = []

        def recognize(meta):
            calls.append(meta)
            return release_match if getattr(meta, "subtitle", None) else wrong_file_match

        p._mp_recognize_media = Mock(side_effect=recognize)
        title = "Ni Wei Shui Su Song S01E01 2160p iQIYI WEB-DL H265"
        description = "你为谁诉讼 | 2026 | 第1季第1集"
        _, media, season, episodes, reason = p._mp_file_recognition(
            "Ni.Wei.Shui.Su.Song.S01E01.2160p.iQIYI.WEB-DL.H265.mkv",
            standard_only=True,
            title_hint=title,
            title_hint_description=description,
            title_cache={},
        )

        self.assertFalse(reason)
        self.assertIs(media, release_match)
        self.assertEqual((season, episodes), (1, [1]))
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1].subtitle, description)

    def test_mp_recognition_words_drive_recent_dates_and_shared_admission(self):
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(enabled=True, bot_username="@testbot")
        p._channel_dedup_attributes = ["resolution"]
        p._mp_recognize_media.return_value = SimpleNamespace(
            type="电视剧", tmdb_id=280042, title="野生的大魔王出现了！", year="2025")
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        title = "Yasei no Last Boss ga Arawareta S02E09 2026 1080p CR WEB-DL H264 AAC-AnimeS@ADWeb"
        path = title.replace(" ", ".") + ".mkv"
        content = make_torrent([(path, 123456)])
        aired = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        with patch("resourceflow.MetaInfo", side_effect=lambda value: MetaInfo(value, custom_words=[
            "S02E09(?=.*ADWeb) => S01E21",
        ])), patch("resourceflow.TmdbChain") as dates:
            dates.return_value.tmdb_episodes.return_value = [SimpleNamespace(episode_number=21, air_date=aired)]
            selection = p._recent_episode_file_selection(content, title, task=task)
            self.assertEqual(selection["accepted"], {path})
            files, rejected = p._shared_candidates(content, title, task, selection)
        dates.return_value.tmdb_episodes.assert_called_once_with(tmdbid=280042, season=1, episode_group=None)
        p._mp_recognize_media.assert_called_once()
        self.assertFalse(rejected)
        self.assertEqual((files[0]["tmdb_id"], files[0]["season"], files[0]["episodes"]), (280042, 1, [21]))
        self.assertEqual(files[0]["path"], path)

        with TemporaryDirectory() as directory:
            store = CoordinatorStore(Path(directory) / "host.sqlite3", "resources", ["resolution"], 5)
            fields = ("id", "title", "media_type", "tmdb_id", "media_title", "season", "episodes")
            request_file = {field: files[0][field] for field in fields}
            request_file["specs"] = {"resolution": "1080p"}
            request = {"v": 1, "group": "resources", "op": "reserve",
                       "revision": store.policy["revision"], "pack_policy": "partial", "files": [request_file]}
            self.assertTrue(store.handle(11, uuid.uuid4().hex, {**request, "instance": "a" * 32})["approved"])
            reply = store.handle(22, uuid.uuid4().hex, {**request, "instance": "b" * 32})
            self.assertFalse(reply["approved"])
            self.assertEqual(reply["rejected"][0]["reason"], "同规格已占位或已完成")

    def test_shared_manual_identity_still_uses_the_confirmed_file_only(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution"]
        path, other = "Video.1080p.mkv", "Extra.1080p.mkv"
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        overrides = {path: {"media_type": "tv", "tmdb_id": 280042, "media_title": "野生的大魔王出现了！",
                            "season": 1, "episodes": [21]}}
        files, rejected = p._shared_candidates(make_torrent([(path, 1), (other, 1)]),
                                               "Release 1080p", task, {"accepted": {path}},
                                               candidate_overrides=overrides)
        self.assertFalse(rejected)
        self.assertEqual([(f["path"], f["season"], f["episodes"]) for f in files], [(path, 1, [21])])
        self.assertTrue(files[0]["manual_identity"])
        p._mp_recognize_media.assert_not_called()

    def test_year_season_is_resolved_to_standard_tv_season_for_shared_approval(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution"]
        p.chain.recognize_media.return_value = SimpleNamespace(
            type="电视剧", tmdb_id=154770, title="你好，星期六", year="2022", names=["H!6"],
        )
        path = "你好，星期六.H!6.S2026E45.2026.1080p.WEB-DL.H265.AAC-ADWeb.mkv"
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        with patch.object(p, "_tmdb_year_season", return_value=5) as season:
            files, rejected = p._shared_candidates(
                make_torrent([(path, 123456)]), "H!6 S2026E45", task, None,
            )
        self.assertFalse(rejected)
        season.assert_called_once_with(154770, 2026)
        self.assertEqual((files[0]["media_type"], files[0]["tmdb_id"], files[0]["season"],
                          files[0]["episodes"]), ("tv", 154770, 5, [45]))
        with patch.object(p, "_tmdb_year_season", return_value=None), patch.object(p, "_pending_identity") as pending:
            files, rejected = p._shared_candidates(
                make_torrent([(path, 123456)]), "H!6 S2026E45", task, None,
            )
        self.assertFalse(files)
        self.assertEqual(rejected, [path])
        self.assertEqual(pending.call_args.args[3], "年份季未匹配 TMDB 标准季号")

    def test_movie_candidate_reports_the_exact_missing_selected_spec(self):
        p = self.plugin
        p._channel_dedup_attributes = ["resolution", "fps"]
        p.chain.recognize_media.return_value = SimpleNamespace(
            type="电影", tmdb_id=1633056, title="八仙！",
            en_title="All Wishes Come True", year="2026", release_date="2026-01-01",
            names=["八仙！"],
        )
        path = "八仙！.All.Wishes.Come.True.2026.1080p.WEB-DL.AAC.H264-HDSWEB.mkv"
        task = SimpleNamespace(id="task", spec_dedup_enabled=True, name="test")
        with patch("resourceflow.shared_plugin.logger") as log:
            files, rejected = p._shared_candidates(
                make_torrent([(path, 123456)]),
                "All Wishes Come True 2026 1080p WEB-DL AAC H264-HDSWEB", task, None,
            )
        self.assertFalse(files)
        self.assertEqual(rejected, [path])
        self.assertTrue(any("缺少勾选规格：fps" in call.args[0] for call in log.info.call_args_list))

    def test_host_cannot_abandon_remote_claims_or_change_their_policy(self):
        from resourceflow.models import ChannelDedupSettingsPayload

        p = self.plugin
        with TemporaryDirectory() as directory:
            store = CoordinatorStore(Path(directory) / "host.sqlite3", "resources", ["resolution"], 5)
            reply = store.handle(11, uuid.uuid4().hex, {
                "v": 1, "group": "resources", "instance": "a" * 32, "op": "reserve",
                "revision": store.policy["revision"], "pack_policy": "partial", "files": [file_row()]})
            self.assertTrue(reply["approved"])
            p._shared_store = store
            p._shared_settings = SharedSettingsPayload(enabled=True, host_coordinator=True,
                bot_username="@testbot", bot_token="12345:" + "x" * 30, allowed_users=[11])
            p._shared_worker = SimpleNamespace(stop=Mock())
            p._start_shared_worker = Mock()
            response = p.update_shared_settings(SharedSettingsPayload(enabled=True, bot_username="@testbot"))
            self.assertFalse(response.success)
            self.assertTrue(p._shared_settings.host_coordinator)
            p._shared_store = store
            p._channel_dedup_attributes = ["resolution"]
            response = p.update_channel_dedup_settings(ChannelDedupSettingsPayload(attributes=["codec"]))
            self.assertFalse(response.success)
            self.assertEqual(p._channel_dedup_attributes, ["resolution"])


if __name__ == "__main__":
    unittest.main()
