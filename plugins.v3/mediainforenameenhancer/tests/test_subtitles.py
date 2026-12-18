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


def parse(*languages, original_language=None):
    tracks = [
        {"@type": "Audio", "Language": original_language, "Default": "Yes"},
        *({"@type": "Text", "Language": language} for language in languages),
    ]
    return Plugin._parse_mediainfo({"media": {"track": tracks}}, Path("episode.mkv"), None)


class SubtitleFieldsTest(unittest.TestCase):
    def test_keeps_audio_language_and_chinese_english_only(self):
        result = parse(
            "en-US", "hi-IN", "hi-IN", "es-419", "es-ES", "fr-FR", "it-IT",
            original_language="hi-IN",
        )
        self.assertEqual(result["miSubtitle"], "EN-HI")
        self.assertEqual(
            result["miSubtitleZh"],
            "英文字幕-印地语字幕",
        )

    def test_keeps_chinese_english_when_original_audio_language_missing(self):
        result = parse("fra", "eng", "chi", "zh_Hant", "it-IT")
        self.assertEqual(result["miSubtitle"], "ZH-EN")
        self.assertEqual(result["miSubtitleZh"], "中-英字幕")

    def test_normalizes_mandarin_and_cantonese_language_tags(self):
        result = parse(
            "cmn-Hans", "cmn-Hant", "yue-Hant", "en",
            original_language="en",
        )
        self.assertEqual(result["miSubtitle"], "ZH-EN")
        self.assertEqual(result["miSubtitleZh"], "中-英字幕")

    def test_keeps_italian_original_language_with_chinese_and_english(self):
        result = parse(
            "it-IT", "zh-Hans", "en-US", "fr-FR", "es-ES",
            original_language="it-IT",
        )
        self.assertEqual(result["miSubtitle"], "ZH-EN-IT")
        self.assertEqual(result["miSubtitleZh"], "中-英字幕-意大利语字幕")

    def test_single_languages_and_exact_combination(self):
        cases = [
            (("zh",), "中文字幕"),
            (("en",), "英文字幕"),
            (("fr",), "法语字幕"),
            (("en", "zh"), "中-英字幕"),
        ]
        for languages, expected in cases:
            with self.subTest(languages=languages):
                self.assertEqual(
                    parse(*languages, original_language=languages[0])["miSubtitleZh"],
                    expected,
                )

    def test_translates_each_supported_language_when_it_is_original_audio(self):
        translations = {
            "CS": "捷克语字幕",
            "DA": "丹麦语字幕",
            "EL": "希腊语字幕",
            "FI": "芬兰语字幕",
            "HE": "希伯来语字幕",
            "HR": "克罗地亚语字幕",
            "HU": "匈牙利语字幕",
            "MS": "马来语字幕",
            "NL": "荷兰语字幕",
            "NO": "挪威语字幕",
            "PL": "波兰语字幕",
            "RO": "罗马尼亚语字幕",
            "SK": "斯洛伐克语字幕",
            "SV": "瑞典语字幕",
            "TR": "土耳其语字幕",
        }
        tracks = [{"@type": "Text", "Language": code} for code in translations]
        for code, expected in translations.items():
            with self.subTest(code=code):
                kept = Plugin._subtitle_languages(tracks, code)
                self.assertEqual(kept, [code])
                self.assertEqual(Plugin._subtitle_labels_zh(kept), expected)

    def test_drops_languages_outside_original_chinese_english(self):
        tracks = [{"@type": "Text", "Language": code} for code in ("cs", "da", "fr")]
        self.assertEqual(Plugin._subtitle_languages(tracks, "IT"), [])

    def test_unknown_or_missing_languages_omit_both_fields(self):
        for result in (
            parse(),
            parse(None, "und", "mul", "zxx", "n/a", original_language="it"),
        ):
            self.assertNotIn("miSubtitle", result)
            self.assertNotIn("miSubtitleZh", result)

    def test_event_injects_both_fields_alongside_original_metadata(self):
        tracks = [
            {"@type": "Video", "Width": "1920", "Format": "AVC"},
            {"@type": "Audio", "Format": "E-AC-3", "Channels": "6", "Language": "it", "Default": "Yes"},
            {"@type": "Text", "Language": "und", "Title": "简英双语"},
            {"@type": "Text", "Language": "fr"},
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
            command = run.call_args.args[0]
            self.assertEqual(command[0], "/usr/bin/mediainfo")
            self.assertEqual(command[1:3], ["--Output=JSON", "--"])
            self.assertNotIn("--Full", command)
            self.assertEqual(run.call_args.kwargs["timeout"], 60)

        self.assertEqual(fields["title"], "episode")
        self.assertEqual(fields["miVideoFormat"], "1080p")
        self.assertEqual(fields["miAudioCodec"], "DDP 5.1")
        self.assertEqual(fields["miSubtitle"], "ZH-EN")
        self.assertEqual(fields["miSubtitleZh"], "中-英字幕")


if __name__ == "__main__":
    unittest.main()
