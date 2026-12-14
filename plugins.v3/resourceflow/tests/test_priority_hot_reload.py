import copy
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

from resourceflow.priority_rules import (
    PriorityRuleSnapshot,
    _named_group_fingerprint,
    evaluate_context,
)
from resourceflow.shared_coordinator import CoordinatorStore
from resourceflow.shared_http import ApprovalServer, HTTPSApprovalRPC
from resourceflow.shared_models import ApprovalPeer, SharedSettingsPayload
from resourceflow.shared_plugin import SharedResourceMixin
from resourceflow.shared_protocol import RULE_DEFAULTS, SharedError, policy


class PriorityHotReloadTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.fingerprint = "a" * 64
        self.loader = Mock(side_effect=lambda groups: SimpleNamespace(
            fingerprints={"Drama": self.fingerprint},
        ))
        self.store = CoordinatorStore(
            Path(self.directory.name) / "claims.sqlite3", "resources", [], 5, RULE_DEFAULTS,
            priority_groups={"Drama": "Drama"},
            priority_group_fingerprints={"Drama": self.fingerprint},
            priority_loader=self.loader,
        )
        self.evaluator = patch(
            "resourceflow.shared_coordinator.evaluate_priority_context", side_effect=self.evaluate,
        ).start()
        self.addCleanup(patch.stopall)

    def evaluate(self, *, torrent_fields, **kwargs):
        if "unmatched" in torrent_fields["title"]:
            return {"matched": False}
        order = 100 if "high" in torrent_fields["title"] else 98
        return {
            "matched": True, "group": "Drama", "fingerprint": self.fingerprint,
            "order": order, "priority": 101 - order, "media_type": "tv", "category": "国产剧",
        }

    def send(self, op="policy", *, instance="a" * 32, request_id=None, **extra):
        return self.store.handle(11 if instance == "a" * 32 else 12, request_id or uuid.uuid4().hex, {
            "v": 1, "group": "resources", "instance": instance, "op": op,
            "revision": self.store.policy["revision"], "pack_policy": "partial", **extra,
        })

    def reserve(self, title="low", *, episode=1, instance="a" * 32):
        return self.send("reserve", instance=instance, priority_torrent={
            "title": title, "description": "CHS source evidence", "size": 2000, "labels": ["CHS"],
        }, files=[{
            "id": uuid.uuid4().hex[:24], "title": title, "priority_title": title,
            "media_title": "Drama", "media_type": "tv", "tmdb_id": 123,
            "season": 1, "episodes": [episode], "specs": {"resolution": "2160p", "size": 1000},
            "priority_context": {"type": "电视剧", "title": "Drama", "canonical_category": "国产剧"},
        }])

    def change_rules(self):
        self.fingerprint = "b" * 64
        self.store.refresh_priority_policy(force=True)

    def test_hot_reload_does_not_rewrite_claims_or_evaluate_history(self):
        claim = self.reserve()["approved"][0]["claim"]
        before = self.store.recent()
        self.evaluator.reset_mock()
        self.change_rules()
        self.assertEqual(self.store.recent(), before)
        self.evaluator.assert_not_called()
        self.assertEqual(before[0]["id"], claim)
        self.assertEqual(self.store.policy["priority_group_fingerprints"]["Drama"], "b" * 64)

    def test_completed_resource_is_compared_at_new_rank_not_original_rank(self):
        def rank(**kwargs):
            result = self.evaluate(**kwargs)
            result["order"] = (100 if self.fingerprint == "a" * 64 else
                               95 if kwargs["torrent_fields"]["title"] == "low" else 99)
            result["priority"] = 101 - result["order"]
            return result

        self.evaluator.side_effect = rank
        low = self.reserve()["approved"][0]["claim"]
        self.send("update", updates=[{"claim": low, "state": "completed"}])
        self.change_rules()
        reply = self.reserve("high", instance="b" * 32)
        self.assertEqual(len(reply["approved"]), 1, reply)
        old = next(row for row in self.store.recent() if row["id"] == low)
        self.assertEqual(old["priority_order"], 100)

    def test_blocker_after_upgrade_candidate_prevents_unsafe_replacement(self):
        low = self.reserve()["approved"][0]["claim"]
        self.send("update", updates=[{"claim": low, "state": "queued"}])
        # A stronger completed resource can coexist with a pending lower replacement.
        with self.store.connect() as db:
            row = dict(db.execute("SELECT * FROM claims WHERE id=?", (low,)).fetchone())
            row.update(id="f" * 32, state="completed", priority_order=100)
            db.execute(
                f"INSERT INTO claims ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                tuple(row.values()),
            )
        reply = self.reserve("high", instance="b" * 32)
        self.assertEqual(reply["approved"], [])
        self.assertEqual(reply["rejected"][0]["claim"], "f" * 32)

    def test_http_stale_policy_transports_new_snapshot_for_safe_retry(self):
        token = "A" * 43
        socket = Path(self.directory.name) / "rpc.sock"
        peer = ApprovalPeer(instance_id="a" * 32, sender=11, token_hash=sha256(token.encode()).hexdigest())
        listener = ApprovalServer(socket, self.store, [peer])
        self.addCleanup(listener.stop)
        previous = self.store.policy["revision"]
        self.change_rules()
        transport = HTTPSApprovalRPC("", token, self.store.authority()["authority_id"], local_socket=socket)
        with self.assertRaises(SharedError) as caught:
            transport.exchange(uuid.uuid4().hex, {
                "v": 1, "group": "resources", "instance": "a" * 32, "op": "reserve",
                "revision": previous,
            })
        self.assertTrue(caught.exception.definitive)
        self.assertTrue(caught.exception.policy_changed)
        self.assertEqual(caught.exception.policy, self.store.policy)

    def test_recheck_only_related_episode_and_cache_result(self):
        low = self.reserve()["approved"][0]["claim"]
        self.send("update", updates=[{"claim": low, "state": "completed"}])
        self.reserve(episode=2)
        self.change_rules()
        self.evaluator.reset_mock()
        for _ in range(2):
            reply = self.reserve(instance="b" * 32)
            self.assertEqual(reply["approved"], [])
        # Two candidates and just one historical evaluation.
        self.assertEqual(self.evaluator.call_count, 3)
        historical = [c.kwargs for c in self.evaluator.call_args_list
                      if c.kwargs["torrent_fields"].get("description") == "CHS source evidence"]
        self.assertTrue(historical)
        with self.store.connect() as db:
            cached = db.execute("SELECT claim_id FROM priority_rechecks").fetchall()
        self.assertEqual([row["claim_id"] for row in cached], [low])

    def test_reserve_reuses_history_query_and_recheck_for_same_media_season(self):
        low = self.send("reserve", priority_torrent={
            "title": "low", "description": "CHS source evidence", "size": 2000, "labels": ["CHS"],
        }, files=[{
            "id": uuid.uuid4().hex[:24], "title": "low", "priority_title": "low",
            "media_title": "Drama", "media_type": "tv", "tmdb_id": 123,
            "season": 1, "episodes": [1], "specs": {"resolution": "2160p", "size": 1000},
            "priority_context": {"type": "电视剧", "title": "Drama", "canonical_category": "国产剧"},
        }])["approved"][0]["claim"]
        self.send("update", updates=[{"claim": low, "state": "completed"}])
        self.change_rules()
        self.evaluator.reset_mock()

        statements = []
        original_connect = self.store.connect

        @contextmanager
        def traced_connect(*args, **kwargs):
            with original_connect(*args, **kwargs) as db:
                db.set_trace_callback(statements.append)
                yield db

        files = [{
            "id": uuid.uuid4().hex[:24], "title": f"high E{episode}", "priority_title": f"high E{episode}",
            "media_title": "Drama", "media_type": "tv", "tmdb_id": 123,
            "season": 1, "episodes": [episode], "specs": {"resolution": "2160p", "size": 1000},
            "priority_context": {"type": "电视剧", "title": "Drama", "canonical_category": "国产剧"},
        } for episode in (1, 2)]
        with patch.object(self.store, "connect", side_effect=traced_connect):
            reply = self.send("reserve", priority_torrent={
                "title": "high batch", "description": "CHS source evidence", "size": 2000,
                "labels": ["CHS"],
            }, files=files)

        self.assertEqual(len(reply["approved"]), 2, reply)
        self.assertEqual(self.evaluator.call_count, 3)  # two candidates plus one historical recheck
        claim_queries = [
            statement for statement in statements
            if "SELECT * FROM claims WHERE group_id=" in statement
            and "media_source=" in statement
        ]
        self.assertEqual(len(claim_queries), 1)

    def test_recheck_preserves_original_file_size_labels_and_description(self):
        self.reserve()
        self.change_rules()
        self.evaluator.reset_mock()
        self.reserve("high", instance="b" * 32)
        previous = self.evaluator.call_args_list[1].kwargs["torrent_fields"]
        self.assertEqual(previous["size"], 1000)
        self.assertEqual(previous["labels"], ["CHS"])
        self.assertEqual(previous["description"], "CHS source evidence")
        self.assertEqual(previous["title"], "low")

    def test_active_remote_upgrade_uses_new_evidence_without_changing_old_claim(self):
        low = self.reserve()["approved"][0]["claim"]
        self.send("update", updates=[{"claim": low, "state": "queued"}])
        self.change_rules()
        reply = self.reserve("high", instance="b" * 32)
        high = reply["approved"][0]
        self.assertEqual(high["upgrade_parent_claim"], low)
        self.assertEqual(high["upgrade_state"], "high_starting")
        self.assertEqual(self.send("upgrade_commands", instance="a" * 32)["commands"], [])
        self.assertTrue(self.send(
            "upgrade_result", instance="b" * 32,
            command_id=high["upgrade_command_id"], result="started",
        )["ok"])
        command = self.send("upgrade_commands", instance="a" * 32)["commands"]
        self.assertEqual(len(command), 1)
        self.assertEqual(command[0]["state"], "pause_requested")
        self.assertTrue(self.send(
            "upgrade_ack", instance="a" * 32, command_id=high["upgrade_command_id"],
            action="failed", was_running=True, error="模拟远端暂停暂时失败",
        )["ok"])
        command = self.send("upgrade_commands", instance="a" * 32)["commands"]
        self.assertEqual(len(command), 1)
        self.assertEqual(command[0]["state"], "pause_requested")
        self.assertTrue(self.send(
            "upgrade_ack", instance="a" * 32, command_id=high["upgrade_command_id"],
            action="paused", was_running=True,
        )["ok"])
        status = self.send(
            "upgrade_status", instance="b" * 32, command_id=high["upgrade_command_id"],
        )["command"]
        self.assertEqual(status["state"], "high_started")
        self.assertEqual(self.send("upgrade_commands", instance="a" * 32)["commands"], [])
        old = next(row for row in self.store.recent() if row["id"] == low)
        self.assertEqual(old["state"], "queued")
        self.assertEqual(old["priority_fingerprint"], "a" * 64)

    def test_finished_upgrade_keeps_command_after_policy_change(self):
        low = self.reserve()["approved"][0]["claim"]
        high = self.reserve("high", instance="b" * 32)["approved"][0]
        self.change_rules()
        self.assertTrue(self.send(
            "upgrade_result", instance="b" * 32,
            command_id=high["upgrade_command_id"], result="started",
        )["ok"])
        reply = self.send("upgrade_ack", command_id=high["upgrade_command_id"],
                          action="paused", was_running=True)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(self.send("upgrade_status", instance="b" * 32,
                                  command_id=high["upgrade_command_id"])["command"]["state"], "high_started")
        self.assertEqual(next(row for row in self.store.recent() if row["id"] == low)["state"], "reserved")

    def test_missing_legacy_evidence_blocks_only_related_episode(self):
        low = self.reserve()["approved"][0]["claim"]
        with self.store.connect() as db:
            db.execute("DELETE FROM priority_evidence")
        self.change_rules()
        blocked = self.reserve("high", instance="b" * 32)
        self.assertEqual(blocked["approved"], [])
        self.assertIn("缺少原始", blocked["rejected"][0]["reason"])
        self.assertEqual(blocked["rejected"][0]["claim"], low)
        self.assertEqual(len(self.reserve("high", episode=2)["approved"]), 1)

    def test_unmatched_old_resource_does_not_become_a_fictitious_low_tier(self):
        low = self.reserve("unmatched-old")  # Seed with a known old match.
        self.assertEqual(low["approved"], [])
        self.evaluator.side_effect = lambda **kwargs: {
            **self.evaluate(**{**kwargs, "torrent_fields": {"title": "low"}}),
        }
        claim = self.reserve("unmatched-old")["approved"][0]["claim"]
        self.evaluator.side_effect = self.evaluate
        self.change_rules()
        reply = self.reserve("high", instance="b" * 32)
        self.assertEqual(reply["approved"], [])
        self.assertIn("新规则下未命中", reply["rejected"][0]["reason"])
        self.assertEqual(reply["rejected"][0]["claim"], claim)

    def test_runtime_evaluation_error_is_not_cached_as_unmatched(self):
        self.reserve()
        self.change_rules()
        original = self.evaluate

        def fail_old(**kwargs):
            if kwargs["torrent_fields"]["title"] == "low":
                return {"matched": False, "evaluation_error": True}
            return original(**kwargs)

        self.evaluator.side_effect = fail_old
        reply = self.reserve("high", instance="b" * 32)
        self.assertIn("评估失败", reply["rejected"][0]["reason"])
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM priority_rechecks").fetchone()[0], 0)

    def test_recheck_budget_defers_instead_of_allowing_duplicate(self):
        self.reserve()
        self.change_rules()
        with patch("resourceflow.shared_coordinator.PRIORITY_RECHECK_LIMIT", 0):
            reply = self.reserve("high", instance="b" * 32)
        self.assertEqual(reply["approved"], [])
        self.assertIn("预算", reply["rejected"][0]["reason"])
        self.assertEqual(len(self.reserve("high", instance="b" * 32)["approved"]), 1)

    def test_legacy_local_original_context_can_be_recovered_lazily(self):
        low = self.reserve()["approved"][0]["claim"]
        with self.store.connect() as db:
            source = db.execute("SELECT body FROM priority_evidence").fetchone()["body"]
            body = json.loads(source)
            db.execute("DELETE FROM priority_evidence")
        self.store._priority_evidence_loader = Mock(return_value={
            "revision": body["revision"], "torrent": body["torrent_fields"],
            "file": {
                "id": "d" * 24, "title": "low", "priority_title": "low", "media_type": "tv",
                "tmdb_id": 123, "season": 1, "episodes": [1], "specs": {"size": 1000},
                "priority_context": body["media_context"],
            },
        })
        self.change_rules()
        reply = self.reserve("high", instance="b" * 32)
        self.assertEqual(reply["approved"][0]["upgrade_parent_claim"], low)
        self.store._priority_evidence_loader.assert_called_once()

    def test_stale_reservation_is_definitively_rejected_and_replay_stays_rejected(self):
        previous = self.store.policy["revision"]
        self.change_rules()
        request = uuid.uuid4().hex
        first = self.send("reserve", request_id=request, revision=previous)
        again = self.send("reserve", request_id=request, revision=previous)
        self.assertEqual(first, again)
        self.assertFalse(first["ok"])
        self.assertTrue(first["policy_changed"])
        self.assertEqual(first["policy"], self.store.policy)

    def test_invalid_reload_keeps_previous_policy_and_allows_lifecycle_reports(self):
        low = self.reserve()["approved"][0]["claim"]
        before = copy.deepcopy(self.store.policy)
        self.loader.side_effect = ValueError("Drama missing")
        with self.assertRaisesRegex(SharedError, "Drama"):
            self.store.refresh_priority_policy(force=True)
        self.assertEqual(self.store.policy, before)
        rejected = self.reserve("high", instance="b" * 32)
        self.assertFalse(rejected["ok"])
        updated = self.send("update", updates=[{"claim": low, "state": "completed"}])
        self.assertTrue(updated["ok"], updated)
        self.loader.side_effect = lambda groups: SimpleNamespace(fingerprints={"Drama": "b" * 64})
        self.store.refresh_priority_policy(force=True)
        self.assertTrue(self.send()["ok"])

    def test_concurrent_checks_publish_once_per_check_interval(self):
        self.loader.reset_mock()
        self.fingerprint = "b" * 64
        self.store._priority_checked_at = -1000
        with ThreadPoolExecutor(max_workers=8) as pool:
            policies = list(pool.map(lambda _: self.store.refresh_priority_policy(), range(16)))
        self.loader.assert_called_once()
        self.assertEqual(len({p["revision"] for p in policies}), 1)

    def test_policy_contention_obeys_rpc_timeout(self):
        entered, release = threading.Event(), threading.Event()

        def hold():
            with self.store._policy_lock:
                entered.set()
                release.wait(5)

        thread = threading.Thread(target=hold)
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaises(sqlite3.OperationalError) as caught:
                self.store.handle(11, uuid.uuid4().hex, {}, timeout=0.01)
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        finally:
            release.set()
            thread.join()


class PriorityClientReloadTests(unittest.TestCase):
    def setUp(self):
        self.old = policy([], 5, RULE_DEFAULTS, priority_groups={"Drama": "Drama"},
                          priority_group_fingerprints={"Drama": "a" * 64})
        self.new = policy([], 5, RULE_DEFAULTS, priority_groups={"Drama": "Drama"},
                          priority_group_fingerprints={"Drama": "b" * 64})
        self.plugin = SharedResourceMixin()
        self.plugin._shared_claims = {}
        self.plugin._shared_settings = SharedSettingsPayload()
        self.plugin._shared_probe = {"policy": self.old, "authority_id": "f" * 32}
        self.plugin._channel_state_lock = threading.RLock()
        self.plugin._channel_identity_cache = {}
        self.plugin._channel_generation = 0
        self.plugin._save_config = Mock()
        self.plugin.save_data = Mock()
        self.plugin._channel_dedup_attributes = []
        self.plugin._channel_dedup_size_tolerance_pct = 5

    def test_client_retries_stale_policy_with_new_id_but_identical_candidate(self):
        p = self.plugin
        entry = {"request_id": "1" * 32, "title": "show", "attempted_add": False,
                 "body": {"op": "reserve", "revision": self.old["revision"],
                          "pack_policy": "partial", "files": [{"id": "2" * 24}]}}
        p._shared_claims[entry["request_id"]] = entry
        error = SharedError("changed")
        error.definitive, error.policy_changed, error.policy = True, True, self.new
        p._shared_exchange = Mock(side_effect=[error, {"ok": True}])
        self.assertEqual(p._exchange_shared_reservation(entry), {"ok": True})
        self.assertNotEqual(entry["request_id"], "1" * 32)
        self.assertNotIn("1" * 32, p._shared_claims)
        self.assertEqual(entry["body"]["files"], [{"id": "2" * 24}])
        self.assertEqual(entry["body"]["revision"], self.new["revision"])
        self.assertEqual(p._shared_probe["policy"], self.new)

    def test_ambiguous_network_failure_never_changes_request_id(self):
        entry = {"request_id": "1" * 32, "title": "show", "body": {"op": "reserve"}}
        p = self.plugin
        p._shared_exchange = Mock(side_effect=SharedError("timeout"))
        with self.assertRaisesRegex(SharedError, "timeout"):
            p._exchange_shared_reservation(entry)
        self.assertEqual(entry["request_id"], "1" * 32)
        p._shared_exchange.assert_called_once()

    def test_invalid_new_policy_does_not_skip_existing_download_reconciliation(self):
        p = self.plugin
        error = SharedError("invalid new rules")
        error.policy_unavailable = True
        p._shared_settings = SharedSettingsPayload(enabled=True)
        p._shared_rpc_lock = threading.RLock()
        p._shared_lock = threading.RLock()
        p._shared_stopping = False
        p._shared_policy_checked_at = 0
        p._shared_exchange = Mock(side_effect=error)
        p._poll_shared_upgrade_commands = Mock()
        p._reconcile_shared_entry_safely = Mock()
        p._sync_shared_record_cache = Mock()
        entry = {"phase": "queued", "checked_at": 0}
        p._shared_claims = {"a" * 32: entry}
        p.reconcile_shared_claims()
        p._reconcile_shared_entry_safely.assert_called_once_with(entry)
        p._poll_shared_upgrade_commands.assert_called_once()

    def test_priority_edit_does_not_change_history_acknowledgement_scope(self):
        p = self.plugin
        p._local_shared_policy = Mock(return_value=self.old)
        old_scope = p._shared_history_policy_scope()
        p._local_shared_policy.return_value = self.new
        self.assertEqual(p._shared_history_policy_scope(), old_scope)
        p._local_shared_policy.return_value = policy(
            [], 5, RULE_DEFAULTS, {"TMDB 123": 456}, priority_groups={"Drama": "Drama"},
            priority_group_fingerprints={"Drama": "b" * 64},
        )
        self.assertNotEqual(p._shared_history_policy_scope(), old_scope)

    def test_host_does_not_reject_or_adopt_a_response_from_replaced_snapshot(self):
        p = self.plugin
        p._shared_settings = SharedSettingsPayload(host_coordinator=True)
        p._channel_dedup_priority_groups = {"Drama": "Drama"}
        p._shared_store = SimpleNamespace(policy=self.new)
        p._apply_shared_policy(self.old)
        self.assertEqual(p._local_shared_policy(), self.new)


class PrioritySnapshotTests(unittest.TestCase):
    def test_snapshot_uses_frozen_mp_groups_and_rule_definitions(self):
        group = SimpleNamespace(name="Drama", rule_string="WEB", media_type="", category="")
        module = Mock()
        module.rule_set = {"WEB": {"include": ["WEB"]}}
        module.filter_torrents.side_effect = lambda names, torrents, media: [
            setattr(torrents[0], "pri_order", 100) or torrents[0]
        ]
        with patch("resourceflow.priority_rules.FilterModule", return_value=module), \
                patch("resourceflow.priority_rules.RuleHelper.get_rule_groups", return_value=[group]), \
                patch("app.application.rules.describe_rule_string_error", return_value=None):
            snapshot = PriorityRuleSnapshot({"Drama": "Drama"})
        group.rule_string = "changed"
        with patch("resourceflow.priority_rules.RuleHelper.get_rule_groups",
                   side_effect=AssertionError("must not read live rules")), \
                patch("resourceflow.priority_rules.classification_category_resolver_snapshot",
                      return_value=SimpleNamespace(resolve_media=Mock(return_value=SimpleNamespace(
                          path=["国产剧"], state="resolved",
                      )))):
            result = evaluate_context(
                selected_groups={"Drama": "Drama"},
                media_context={"type": "电视剧", "title": "Drama", "canonical_category": "国产剧"},
                torrent_fields={"title": "WEB"}, rule_snapshot=snapshot,
            )
        self.assertTrue(result["matched"], result)
        self.assertEqual(snapshot.groups[0].rule_string, "WEB")
        self.assertEqual(module.rulehelper.get_rule_groups()[0].rule_string, "WEB")

    def test_invalid_rule_group_is_not_published(self):
        group = SimpleNamespace(name="Drama", rule_string="(", media_type="", category="")
        module = Mock(rule_set={})
        with patch("resourceflow.priority_rules.FilterModule", return_value=module), \
                patch("resourceflow.priority_rules.RuleHelper.get_rule_groups", return_value=[group]), \
                patch("app.application.rules.describe_rule_string_error", return_value="invalid expression"):
            with self.assertRaisesRegex(ValueError, "Drama"):
                PriorityRuleSnapshot({"Drama": "Drama"})

    def test_same_named_groups_for_different_categories_are_snapshotted_together(self):
        groups = [
            SimpleNamespace(name="🍬综艺", rule_string="WEB", media_type="电视剧", category="综艺"),
            SimpleNamespace(name="🍬综艺", rule_string="WEB", media_type="电视剧", category="国产剧"),
        ]
        module = Mock()
        module.rule_set = {"WEB": {"include": ["WEB"]}}
        module.filter_torrents.side_effect = lambda names, torrents, media: [
            setattr(torrents[0], "pri_order", 100) or torrents[0]
        ]
        with patch("resourceflow.priority_rules.FilterModule", return_value=module), \
                patch("resourceflow.priority_rules.RuleHelper.get_rule_groups", return_value=groups), \
                patch("app.application.rules.describe_rule_string_error", return_value=None):
            snapshot = PriorityRuleSnapshot({"电视剧|综艺": "🍬综艺"})

        self.assertEqual(len(snapshot.groups), 2)
        self.assertIn("🍬综艺", snapshot.fingerprints)
        self.assertEqual(
            snapshot.fingerprints["🍬综艺"],
            _named_group_fingerprint(groups, module),
        )

    def test_missing_selected_group_still_fails_closed(self):
        with patch("resourceflow.priority_rules.FilterModule") as filter_module, \
                patch("resourceflow.priority_rules.RuleHelper.get_rule_groups", return_value=[]):
            filter_module.return_value.rule_set = {}
            with self.assertRaisesRegex(ValueError, "不存在"):
                PriorityRuleSnapshot({"电视剧|综艺": "🍬综艺"})

    def test_legacy_spec_mode_can_accept_context_without_priority_torrent(self):
        with TemporaryDirectory() as directory:
            store = CoordinatorStore(Path(directory) / "claims.sqlite3", "resources",
                                     ["resolution"], 5, RULE_DEFAULTS)
            reply = store.handle(11, uuid.uuid4().hex, {
                "v": 1, "group": "resources", "instance": "a" * 32, "op": "reserve",
                "revision": store.policy["revision"], "pack_policy": "partial",
                "files": [{
                    "id": "a" * 24, "title": "Show", "media_type": "tv", "tmdb_id": 123,
                    "season": 1, "episodes": [1], "specs": {"resolution": "1080p"},
                    "priority_context": {"type": "电视剧", "title": "Drama"},
                }],
            })
            self.assertTrue(reply["ok"], reply)
            self.assertEqual(len(reply["approved"]), 1)

if __name__ == "__main__":
    unittest.main()
