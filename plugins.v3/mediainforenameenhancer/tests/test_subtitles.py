import importlib.util
import json
import logging
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


def load_plugin():
    modules = {
        name: ModuleType(name)
        for name in ("app.sdk.events", "app.sdk.logging", "app.plugins", "app.schemas.types")
    }
    modules["app.sdk.events"].Event = SimpleNamespace
    modules["app.sdk.events"].eventmanager = SimpleNamespace(
        register=lambda _: lambda handler: handler
    )
    modules["app.sdk.logging"].logger = logging.getLogger(__name__)
    modules["app.plugins"]._PluginBase = object
    modules["app.schemas.types"].ChainEventType = SimpleNamespace(
        TransferRenameBuild="transfer_rename_build"
    )
    spec = importlib.util.spec_from_file_location(
        "mediainforenameenhancer_under_test",
        Path(__file__).resolve().parents[1] / "__init__.py",
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module.MediaInfoRenameEnhancer


Plugin = load_plugin()


def parse(*languages):
    tracks = [{"@type": "Text", "Language": language} for language in languages]
    return Plugin._parse_mediainfo({"media": {"track": tracks}}, Path("episode.mkv"), None)


class SubtitleFieldsTest(unittest.TestCase):
    def test_keeps_all_five_languages_from_seven_tracks(self):
        result = parse("en-US", "hi-IN", "hi-IN", "es-419", "es-ES", "fr-FR", "it-IT")
        self.assertEqual(result["miSubtitle"], "EN-ES-FR-HI-IT")
        self.assertEqual(
            result["miSubtitleZh"],
            "英文字幕-西班牙语字幕-法语字幕-印地语字幕-意大利语字幕",
        )

    def test_preserves_other_languages_when_grouping_chinese_and_english(self):
        result = parse("fra", "eng", "chi", "zh_Hant")
        self.assertEqual(result["miSubtitle"], "ZH-EN-FR")
        self.assertEqual(result["miSubtitleZh"], "中-英字幕-法语字幕")

    def test_single_languages_and_exact_combination(self):
        cases = [
            (("zh",), "中文字幕"),
            (("en",), "英文字幕"),
            (("fr",), "法语字幕"),
            (("en", "zh"), "中-英字幕"),
        ]
        for languages, expected in cases:
            with self.subTest(languages=languages):
                self.assertEqual(parse(*languages)["miSubtitleZh"], expected)

    def test_no_two_language_limit_without_chinese_or_english(self):
        result = parse("hin", "ita", "fr", "nl")
        self.assertEqual(result["miSubtitle"], "FR-HI-IT-NL")
        self.assertEqual(
            result["miSubtitleZh"],
            "法语字幕-印地语字幕-意大利语字幕-荷兰语字幕",
        )

    def test_translates_languages_reported_in_user_example(self):
        codes = ["CS", "DA", "EL", "FI", "HE", "HR", "HU", "MS", "NL", "NO",
                 "PL", "RO", "SK", "SV", "TR"]
        expected = [
            "捷克语字幕", "丹麦语字幕", "希腊语字幕", "芬兰语字幕", "希伯来语字幕",
            "克罗地亚语字幕", "匈牙利语字幕", "马来语字幕", "荷兰语字幕", "挪威语字幕",
            "波兰语字幕", "罗马尼亚语字幕", "斯洛伐克语字幕", "瑞典语字幕",
            "土耳其语字幕",
        ]
        self.assertEqual(Plugin._subtitle_labels_zh(codes), "-".join(expected))

    def test_unknown_or_missing_languages_omit_both_fields(self):
        for result in (parse(), parse(None, "und", "mul", "zxx", "n/a")):
            self.assertNotIn("miSubtitle", result)
            self.assertNotIn("miSubtitleZh", result)

    def test_event_injects_both_fields_alongside_original_metadata(self):
        tracks = [
            {"@type": "Video", "Width": "1920", "Format": "AVC"},
            {"@type": "Audio", "Format": "E-AC-3", "Channels": "6", "Language": "ja"},
            {"@type": "Text", "Language": "und", "Title": "简英双语"},
        ]
        with TemporaryDirectory() as directory:
            source = Path(directory) / "episode.mkv"
            source.touch()
            plugin = Plugin()
            plugin.init_plugin({"enabled": True, "mediainfo_path": "/usr/bin/mediainfo"})
            fields = {"title": "episode"}
            event = SimpleNamespace(
                event_data=SimpleNamespace(
                    source_path=str(source),
                    source_item=SimpleNamespace(storage="local"),
                    rename_dict=fields,
                )
            )
            completed = SimpleNamespace(stdout=json.dumps({"media": {"track": tracks}}))
            with patch("subprocess.run", return_value=completed) as run:
                plugin.on_transfer_rename_build(event)
            self.assertEqual(run.call_args.args[0][0], "/usr/bin/mediainfo")

        self.assertEqual(fields["title"], "episode")
        self.assertEqual(fields["miVideoFormat"], "1080p")
        self.assertEqual(fields["miAudioCodec"], "DDP 5.1")
        self.assertEqual(fields["miSubtitle"], "ZH-EN")
        self.assertEqual(fields["miSubtitleZh"], "中-英字幕")


if __name__ == "__main__":
    unittest.main()
