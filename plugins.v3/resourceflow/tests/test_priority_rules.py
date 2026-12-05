from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.domain.context import MediaInfo, TorrentInfo
from app.schemas.types import MediaType

from resourceflow import priority_rules


class PriorityRuleTests(unittest.TestCase):
    def test_priority_miss_uses_short_generic_reason(self):
        group = SimpleNamespace(
            name="Anime",
            rule_string="P1",
            media_type="电视剧",
            category="动漫",
        )
        with (
            patch.object(priority_rules.RuleHelper, "get_rule_groups", return_value=[group]),
            patch.object(priority_rules.RuleHelper, "get_rule_group_by_media", return_value=[group]),
            patch.object(priority_rules.FilterModule, "init_module"),
            patch.object(priority_rules.FilterModule, "filter_torrents", return_value=[]),
            patch.object(
                priority_rules,
                "classification_category_resolver_snapshot",
                return_value=SimpleNamespace(
                    resolve_media=Mock(return_value=SimpleNamespace(
                        path=["电视节目", "动漫"], state="resolved",
                    ))
                ),
            ),
        ):
            result = priority_rules.evaluate(
                selected_groups={"电视剧|动漫": "Anime"},
                media=MediaInfo(type=MediaType.TV, title="测试剧", category="动漫"),
                torrent_fields={"title": "测试剧 S01E01 1080p"},
            )

        self.assertFalse(result["matched"])
        self.assertEqual(
            result["reason"],
            "未命中适用于该媒体类型/类别的已选 MoviePilot 优先级规则",
        )

    def test_evaluate_context_uses_canonical_category_without_reclassifying(self):
        group = SimpleNamespace(
            name="Variety",
            rule_string="P1",
            media_type="电视剧",
            category="综艺",
        )
        seen = {}

        def applicable(*, media, group_names):
            seen["category"] = media.category
            seen["library_category"] = media.library_category
            return [group]

        with (
            patch("app.sdk.classification.classify_media") as classify,
            patch.object(priority_rules.RuleHelper, "get_rule_groups", return_value=[group]),
            patch.object(priority_rules.RuleHelper, "get_rule_group_by_media", side_effect=applicable),
            patch.object(priority_rules.FilterModule, "init_module"),
            patch.object(priority_rules.FilterModule, "filter_torrents", return_value=[]),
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
            result = priority_rules.evaluate_context(
                selected_groups={"电视剧|综艺": "Variety"},
                media_context={
                    "type": "电视剧",
                    "title": "对我来说太刻薄的经纪人",
                    "category": "",
                    "canonical_category": "电视节目/综艺",
                },
                torrent_fields={"title": "测试综艺 S01E01 1080p"},
            )

        classify.assert_not_called()
        self.assertEqual(seen["category"], "电视节目/综艺")
        self.assertEqual(seen["library_category"], "电视节目/综艺")
        self.assertEqual(result["category"], "电视节目/综艺")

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
