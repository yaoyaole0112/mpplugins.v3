from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.domain.context import MediaInfo, TorrentInfo
from app.schemas.types import MediaType

from resourceflow import priority_rules


class PriorityRuleTests(unittest.TestCase):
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
                priority_rules.classification_category_resolver_snapshot,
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
