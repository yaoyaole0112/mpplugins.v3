from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.domain.context import MediaInfo, TorrentInfo
from app.schemas.types import MediaType

from resourceflow import priority_rules


class PriorityRuleTests(unittest.TestCase):
    def test_priority_miss_explains_rule_name_and_failed_condition(self):
        group = SimpleNamespace(rule_string="SUBS")
        torrent = TorrentInfo(title="测试剧 S01E01 1080p", description="", labels=[], size=1024, seeders=2)
        filter_module = priority_rules.FilterModule()
        filter_module.rule_set = {
            "SUBS": {"name": "中文字幕", "include": ["CHS|简体中文"], "exclude": []},
        }
        filter_module._FilterModule__match_group = Mock(return_value=False)
        filter_module._FilterModule__match_rule = Mock(return_value=False)

        reason = priority_rules._priority_miss_reason(group, torrent, None, filter_module)

        self.assertIn("P1", reason)
        self.assertIn("中文字幕未命中", reason)
        self.assertIn("未匹配包含关键词（搜索字段：标题、简介、标签）", reason)

    def test_priority_miss_explains_resolution_and_exclusion(self):
        group = SimpleNamespace(rule_string="UHD|!BAD")
        torrent = TorrentInfo(title="测试剧 S01E01 1080p BAD", description="", labels=[], size=1024, seeders=2)
        filter_module = priority_rules.FilterModule()
        filter_module.rule_set = {
            "UHD": {"name": "4K", "include": ["4K|2160p"], "exclude": []},
            "BAD": {"name": "不含压制", "include": [], "exclude": ["BAD"]},
        }
        filter_module._FilterModule__match_group = Mock(side_effect=lambda _torrent, tree, _media: tree == "BAD")
        filter_module._FilterModule__match_rule = Mock(return_value=False)

        reason = priority_rules._priority_miss_reason(group, torrent, None, filter_module)

        self.assertIn("4K未命中（未匹配包含关键词（搜索字段：标题、简介、标签））", reason)
        self.assertIn("排除规则 不含压制 命中", reason)

    def test_evaluation_uses_moviepilot_domain_torrent_model(self):
        group = SimpleNamespace(
            name="Anime",
            rule_string="P1",
            media_type="电视剧",
            category="动漫",
        )

        def filter_torrents(_module, _names, torrents, _media):
            self.assertIsInstance(torrents[0], TorrentInfo)
            self.assertTrue(hasattr(torrents[0], "pub_minutes"))
            torrents[0].pri_order = 100
            return torrents

        with (
            patch.object(priority_rules.RuleHelper, "get_rule_groups", return_value=[group]),
            patch.object(priority_rules.RuleHelper, "get_rule_group_by_media", return_value=[group]),
            patch.object(priority_rules.FilterModule, "init_module"),
            patch.object(priority_rules.FilterModule, "filter_torrents", new=filter_torrents),
            patch.object(
                priority_rules,
                "classification_category_resolver_snapshot",
                return_value=SimpleNamespace(
                    resolve_media=Mock(return_value=SimpleNamespace(
                        path=["电视节目", "综艺"], state="resolved",
                    ))
                ),
            ),
        ):
            result = priority_rules.evaluate(
                selected_groups={"电视剧|动漫": "Anime"},
                media=MediaInfo(type=MediaType.TV, title="测试剧", category="动漫"),
                torrent_fields={"title": "测试剧 S01E01 2160p", "pubdate": "2026-12-05 10:00:00"},
            )

        self.assertTrue(result["matched"], result)
        self.assertEqual(result["priority"], 1)
        self.assertEqual(result["group"], "Anime")
        self.assertEqual(result["category"], "电视节目/综艺")


if __name__ == "__main__":
    unittest.main()
