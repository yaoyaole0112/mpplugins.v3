from types import SimpleNamespace
import unittest
from copy import deepcopy
import re
from unittest.mock import Mock, patch

from app.domain.context import MediaInfo, TorrentInfo
from app.schemas.types import MediaType
from app.application.rules import BUILTIN_RULE_SET

from resourceflow import priority_rules


class PriorityRuleTests(unittest.TestCase):
    def test_region_source_and_fallback(self):
        media = SimpleNamespace(origin_country=[" jp ", "US"],
                                production_countries=[{"iso_3166_1": "CN"}])
        self.assertEqual(priority_rules.media_region(media), "JP")
        media.origin_country = ["", "Japan"]
        self.assertEqual(priority_rules.media_region(media), "CN")
        media.production_countries = []
        media.original_language = "ko"
        self.assertEqual(priority_rules.media_region(media), "UNKNOWN")

    def test_region_snapshot_matches_per_file_without_mutating_site_labels(self):
        codes = ["CN", "JP", "KR", "US", "UNKNOWN"]
        group = SimpleNamespace(name="Region", media_type="", category="",
                                rule_string=" > ".join("Area" + code for code in codes))
        rules = {"Area" + code: {"include": [rf"\bRF_REGION_{code}\b"], "match": ["labels"]}
                 for code in codes}
        with patch.object(priority_rules.RuleHelper, "get_rule_groups", return_value=[group]), \
                patch.object(priority_rules.FilterModule, "init_module", lambda m: setattr(m, "rule_set", rules)):
            snapshot = priority_rules.PriorityRuleSnapshot({"Region": "Region"})
        self.assertEqual(snapshot.detail_fields, [])
        fields = {"title": "RF_REGION_CN", "labels": ["CHS", "RF_REGION_CN"]}
        for order, code in enumerate(codes, 1):
            context = {"type": "电视剧", "canonical_category": "动漫"}
            if code != "UNKNOWN":
                context["region"] = code
            result = priority_rules.evaluate_context(
                selected_groups={"Region": "Region"}, media_context=context,
                torrent_fields=fields, rule_snapshot=snapshot,
            )
            self.assertEqual(result.get("priority"), order, result)
            self.assertEqual(fields["labels"], ["CHS", "RF_REGION_CN"])

    def test_detail_fps_lookup_is_limited_to_ambiguous_hfr_priority_candidates(self):
        selected = {"电视剧|国产剧": "China"}
        self.assertTrue(priority_rules.needs_detail_frame_rate(
            selected, "Show S01E01 HFR WEB-DL",
        ))
        self.assertFalse(priority_rules.needs_detail_frame_rate(
            selected, "Show S01E01 HFR 60FPS WEB-DL",
        ))
        self.assertFalse(priority_rules.needs_detail_frame_rate(
            {}, "Show S01E01 HFR WEB-DL",
        ))
        self.assertFalse(priority_rules.needs_detail_frame_rate(
            selected, "Show S01E01 HDR WEB-DL",
        ))

    def test_detail_page_fps_parser_extracts_explicit_frame_rate_only(self):
        self.assertEqual(
            priority_rules.parse_detail_frame_rate(
                "<div>MediaInfo</div><p>帧率：60.000 FPS</p><p>DDP5.1</p>"
            ),
            60,
        )
        self.assertEqual(
            priority_rules.parse_detail_frame_rate(
                "<div>Frame rate: 59.94 FPS</div>"
            ),
            59.94,
        )
        self.assertIsNone(priority_rules.parse_detail_frame_rate(
            "<div>HFR / DDP5.1 / 10bit</div>"
        ))

    def test_detail_lookup_covers_all_selected_quality_fields_not_only_fps(self):
        fields = ["fps", "subtitles", "effects"]
        self.assertTrue(priority_rules.needs_detail_quality_evidence(
            fields, "Show S01E01 2160p HFR WEB-DL H.265",
        ))
        self.assertFalse(priority_rules.needs_detail_quality_evidence(
            fields, "Show S01E01 2160p 60FPS HDR 中文字幕 WEB-DL H.265",
        ))

    def test_selected_rule_groups_publish_quality_fields(self):
        group = SimpleNamespace(
            name="Quality",
            rule_string="P1 > 60FPS+CNSUB+HDR > P3",
        )
        fields = priority_rules.priority_detail_fields(
            {"电视剧|国产剧": "Quality"},
            groups=[group],
            rule_set={
                "P1": {},
                "60FPS": {"include": [r"60fps|60帧"]},
                "CNSUB": {"include": [r"中文|chs|cht"]},
                "HDR": {"include": [r"HDR10?"]},
                "P3": {},
            },
        )
        self.assertEqual(fields, ["effects", "fps", "subtitles"])

    def test_detail_parser_keeps_mediainfo_panel_and_ignores_unrelated_text(self):
        html = """
        <nav>HDR 60FPS 中文字幕 不应作为详情证据</nav>
        <section><h3>MediaInfo</h3><table>
          <tr><td>视频编码</td><td>HEVC H.265</td></tr>
          <tr><td>帧率</td><td>60.000 FPS</td></tr>
          <tr><td>字幕</td><td>简体中文</td></tr>
          <tr><td>Writing library</td><td>x264 cr-i29.0a29.0</td></tr>
        </table></section>
        """
        text = priority_rules.parse_detail_quality_evidence(html)
        self.assertIn("60.000 FPS", text)
        self.assertIn("简体中文", text)
        self.assertNotIn("不应作为详情证据", text)
        selected = priority_rules.selected_detail_quality_evidence(
            text, ["fps", "codec", "effects"],
        )
        self.assertIn("fps: 60.000 FPS", selected)
        self.assertIn("codec: HEVC H.265", selected)
        self.assertNotIn("Writing library", selected)
        self.assertNotIn("cr-i29", selected)
        self.assertNotIn("简体中文", selected)

    def test_priority_description_does_not_match_embedded_mediainfo_noise(self):
        html = """
        <div>
          <p>Series synopsis: a story about a city.</p>
          <section><h3>MediaInfo</h3><pre>
            Video Codec: HEVC
            Writing library: x264 cr-i29.0a29.0
            Frame rate: 25.000 FPS
          </pre></section>
        </div>
        """
        cleaned = priority_rules.strip_mediainfo_from_description(html)
        self.assertIn("Series synopsis", cleaned)
        self.assertNotIn("Writing library", cleaned)
        self.assertNotIn("cr-i29", cleaned)
        self.assertNotIn("25.000 FPS", cleaned)

        plain = (
            "Series synopsis: a story about a city.\n\n"
            "MediaInfo\nWriting library: x264 cr-i29.0a29.0\nFrame rate: 25 FPS"
        )
        cleaned_plain = priority_rules.strip_mediainfo_from_description(plain)
        self.assertIn("Series synopsis", cleaned_plain)
        self.assertNotIn("cr-i29", cleaned_plain)
        self.assertNotIn("25 FPS", cleaned_plain)

    def test_cns_subtitle_rule_does_not_match_english_cht_substring(self):
        module = SimpleNamespace(
            init_module=lambda: None,
            rule_set={"CNSUB": deepcopy(BUILTIN_RULE_SET["CNSUB"])},
        )
        priority_rules._init_filter_module(module)
        pattern = "|".join(module.rule_set["CNSUB"]["include"])

        self.assertIsNotNone(re.search(pattern, "Dutch CHT", re.IGNORECASE))
        self.assertIsNone(re.search(pattern, "Goede Tijden Slechte Tijden", re.IGNORECASE))
        self.assertIsNot(module.rule_set["CNSUB"], BUILTIN_RULE_SET["CNSUB"])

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
