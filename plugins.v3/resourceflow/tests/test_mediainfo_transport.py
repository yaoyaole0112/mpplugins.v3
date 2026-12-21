"""Isolated MediaInfo tests. Never import or initialize the MoviePilot plugin.

Run with ``python3 -m unittest tests.test_mediainfo_transport``.
Only BeautifulSoup is required in addition to the standard library.
"""

import ast
from collections import Counter
import hashlib
import importlib
import json
from pathlib import Path
import re
import sys
import threading
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "_resourceflow_mediainfo_isolated"
package = ModuleType(PACKAGE)
package.__path__ = [str(ROOT)]
sys.modules[PACKAGE] = package
parser = importlib.import_module(f"{PACKAGE}.mediainfo")
transport = importlib.import_module(f"{PACKAGE}.detail_mediainfo")
channel = importlib.import_module(f"{PACKAGE}.channel_dedup")
rule_source = ast.parse((ROOT / "priority_rules.py").read_text())
detail_parser_environment = {"re": re}
detail_parser_nodes = [
    node for node in rule_source.body
    if (isinstance(node, ast.FunctionDef) and node.name == "parse_detail_quality_evidence")
    or (isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "_QUALITY_FIELD_MARKERS"
                for target in node.targets))
]
exec(compile(ast.Module(body=detail_parser_nodes, type_ignores=[]),
             str(ROOT / "priority_rules.py"), "exec"), detail_parser_environment)


def isolated_plugin():
    """Compile only the three methods under test, with all service access mocked."""
    source = ast.parse((ROOT / "__init__.py").read_text())
    cls = next(node for node in source.body if isinstance(node, ast.ClassDef) and node.name == "ResourceFlow")
    names = {"_shared_detail_specs", "_site_detail_quality", "_priority_detail_quality_evidence"}
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names]
    environment = {
        "Counter": Counter, "Path": Path, "hashlib": hashlib, "time": time,
        "urlparse": urlparse, "TorrentInfo": object,
        "media_filename": parser.media_filename,
        "parse_mediainfo_evidence": parser.parse_mediainfo_evidence,
        "mteam_detail_request": transport.mteam_detail_request,
        "mteam_mediainfo_html": transport.mteam_mediainfo_html,
        "candidate_file_specs": channel.candidate_file_specs,
        "parse_detail_quality_evidence": detail_parser_environment["parse_detail_quality_evidence"],
        "SitesHelper": Mock(), "RequestUtils": Mock(), "logger": Mock(),
        "settings": SimpleNamespace(PROXY=None),
    }
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(ROOT / "__init__.py"), "exec"), environment)
    plugin_class = type("IsolatedResourceFlow", (), {name: environment[name] for name in names})
    plugin = plugin_class()
    plugin._priority_detail_quality_cache = {}
    plugin._priority_detail_quality_lock = threading.RLock()
    plugin.PRIORITY_DETAIL_QUALITY_TIMEOUT = 6
    plugin.PRIORITY_DETAIL_QUALITY_SUCCESS_TTL = 300
    plugin.PRIORITY_DETAIL_QUALITY_FAILURE_TTL = 30
    plugin.PRIORITY_DETAIL_QUALITY_CACHE_MAX = 50
    plugin._video_file = lambda path: Path(path).suffix.lower() in {".mkv", ".mp4"}
    plugin._apply_pending_candidate_override = lambda candidate, *args: candidate
    return plugin, environment


def report(name="Show.S01E01.mkv", fps=25):
    return (f"General\nComplete name : {name}\nFormat : Matroska\n"
            f"Video\nFormat : HEVC\nFrame rate : {fps} FPS\n"
            "Audio\nFormat : E-AC-3\nFrame rate : 31.250 FPS\n")


class ParserTests(unittest.TestCase):
    def test_real_site_report_fixtures(self):
        fixtures = ROOT / "tests" / "fixtures" / "mediainfo"
        cases = {
            "mteam.json": (25, "H.265"), "hhan.html": (25, "H.265"),
            "soulvoice.html": (23.976, "H.264"), "audiences.html": (23.976, "H.264"),
            "rainbow_island.html": (50, "H.265"),
        }
        for name, (fps, codec) in cases.items():
            with self.subTest(site=name):
                content = (fixtures / name).read_text()
                if name.endswith(".json"):
                    content = transport.mteam_mediainfo_html(json.loads(content))
                specs = parser.parse_mediainfo_evidence(content)
                self.assertEqual((specs.get("fps"), specs.get("codec")), (fps, codec))

    def test_rainbow_island_padded_report_preserves_file_identity(self):
        fixture = ROOT / "tests" / "fixtures" / "mediainfo" / "rainbow_island.html"
        specs = parser.parse_mediainfo_evidence(fixture.read_text())
        self.assertEqual(specs, {
            "filename": (
                "the.guangzhou.age.s01e01.2026.2160p.web-dl.h.265.hdr."
                "50fps.ddp5.1-chdweb.mkv"
            ),
            "codec": "H.265",
            "fps": 50,
        })

    def test_mteam_actual_response_shape(self):
        html = transport.mteam_mediainfo_html({"code": "0", "data": {
            "mediainfo": report("Phantom.Evidence.S01E11.mkv"),
            "descr": "Frame rate : 60 FPS",
        }})
        self.assertEqual(parser.parse_mediainfo_evidence(html), {
            "filename": "phantom.evidence.s01e11.mkv", "codec": "H.265", "fps": 25,
        })
        self.assertNotIn("60 FPS", html)

    def test_hhan_named_summary_with_spaced_chinese_labels(self):
        html = """<table><tr><td>MediaInfo</td><td><div>
        文 件 名：宇宙闪烁请注意.Wander.Together.S02E05.mp4<br>
        分辨率：3 840 pixels x 2 160 pixels<br>
        帧 率：25.000 FPS</div></td></tr></table>"""
        self.assertEqual(parser.parse_mediainfo_evidence(html), {
            "filename": "宇宙闪烁请注意.wander.together.s02e05.mp4", "fps": 25,
        })

    def test_hdfans_summary_in_following_table_cell(self):
        html = """<table><tr>
        <td><strong>MediaInfo</strong></td>
        <td><div>Runtime: 1 h 41 min<br>
        Resolution: 1 920 pixels x 1 080 pixels<br>
        Frame rate: 23.976 (23976/1000) FPS<br>
        Audio: English E-AC-3 6 channels @ 256 kb/s</div></td>
        </tr></table>"""
        self.assertEqual(parser.parse_mediainfo_evidence(html), {"fps": 23.976})

    def test_ttg_quote_container_with_general_and_video_tracks(self):
        html = """<div class="quotetitle">Quote:</div><div class="quote">
        General<br>
        Complete name : [疯了！我女友是女性主义者].My.Crazy.Feminist.Girlfriend.2026.2160p.NF.WEB-DL.H265.10bit.DDP5.1-UBWEB.mkv<br>
        Format : Matroska<br>
        Frame rate : 23.976 FPS<br>
        Video<br>
        Format : HEVC<br>
        Frame rate : 23.976 (24000/1001) FPS<br>
        Audio<br>
        Format : E-AC-3<br>
        Frame rate : 31.250 FPS
        </div>"""
        self.assertEqual(parser.parse_mediainfo_evidence(html), {
            "filename": "[疯了!我女友是女性主义者].my.crazy.feminist.girlfriend.2026.2160p.nf.web-dl.h265.10bit.ddp5.1-ubweb.mkv",
            "codec": "H.265",
            "fps": 23.976,
        })

    def test_collapsed_and_textarea_reports_used_by_other_sites(self):
        html = """<details><summary>MediaInfo</summary><textarea>
        General
        Complete name : Other.Show.S01E01.mkv
        Video
        Format : AVC
        Frame rate : 59.940 (60000/1001) FPS
        Audio
        Frame rate : 31.250 FPS
        </textarea></details>"""
        self.assertEqual(parser.parse_mediainfo_evidence(html), {
            "filename": "other.show.s01e01.mkv", "codec": "H.264", "fps": 59.94,
        })

    def test_raw_fieldset_without_mediainfo_heading(self):
        html = "<fieldset><legend>引用</legend>" + report().replace("\n", "<br>") + "</fieldset>"
        self.assertEqual(parser.parse_mediainfo_evidence(html)["fps"], 25)

    def test_table_key_value_fields(self):
        html = """<section class="mediainfo"><table>
        <tr><td colspan="2">Video</td></tr>
        <tr><td>Codec ID</td><td>hvc1</td></tr>
        <tr><td>Frame rate</td><td>23.976 FPS</td></tr>
        </table></section>"""
        self.assertEqual(parser.parse_mediainfo_evidence(html), {"codec": "H.265", "fps": 23.976})

    def test_independent_reports_in_one_block_keep_file_identity(self):
        html = "<pre>" + report("Show.E01.mkv", 25) + report("Show.E02.mkv", 60) + "</pre>"
        self.assertEqual(parser.parse_mediainfo_video(html), {})
        files = parser.parse_mediainfo_evidence(html)["files"]
        self.assertEqual({row["filename"]: row["fps"] for row in files},
                         {"show.e01.mkv": 25, "show.e02.mkv": 60})

    def test_conflicting_reports_for_same_filename_are_discarded(self):
        html = "<pre>" + report(fps=25) + report(fps=60) + "</pre>"
        self.assertEqual(parser.parse_mediainfo_evidence(html), {})

    def test_audio_and_unrelated_page_fps_are_not_video_evidence(self):
        for html in (
            "<aside>Frame rate : 60 FPS</aside>",
            "<pre>General\nComplete name : Music.flac\nAudio\nFrame rate : 31.25 FPS</pre>",
            '<div class="mediainfo">Audio\nFormat : AAC\nFrame rate : 31.25 FPS</div>',
        ):
            self.assertEqual(parser.parse_mediainfo_evidence(html), {})

    def test_bdinfo_video_table(self):
        html = """<div class="mi-card__raw">DISC INFO:<br>PLAYLIST REPORT:<br>
        VIDEO:<br>Codec Bitrate Description<br>
        MPEG-4 AVC Video 37156 kbps 1080p / 23.976 fps / 16:9<br>
        AUDIO:<br>DTS-HD 31.25 fps</div>"""
        self.assertEqual(parser.parse_mediainfo_evidence(html), {"codec": "H.264", "fps": 23.976})
        self.assertEqual(parser.parse_mediainfo_evidence(
            html.replace("AUDIO:", "HEVC Video 2160p / 60 fps<br>AUDIO:")), {})

    def test_mteam_request_validates_host_key_and_id(self):
        site = {"apikey": "test-key"}
        url, headers, data = transport.mteam_detail_request(site, "https://kp.m-team.cc/detail/1317134")
        self.assertEqual(url, "https://api.m-team.cc/api/torrent/detail")
        self.assertEqual(headers, {"x-api-key": "test-key"})
        self.assertEqual(data, {"id": "1317134"})
        self.assertIsNone(transport.mteam_detail_request(site, "https://other.example/detail/1"))
        for site, url in (
            ({}, "https://kp.m-team.cc/detail/1"),
            ({"apikey": "x", "api_domain": "evil.example"}, "https://kp.m-team.cc/detail/1"),
            ({"apikey": "x"}, "https://kp.m-team.cc/detail/invalid"),
        ):
            with self.assertRaises(ValueError):
                transport.mteam_detail_request(site, url)
        self.assertEqual(transport.mteam_mediainfo_html({"code": "1", "data": {"mediainfo": report()}}), "")


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.plugin, self.env = isolated_plugin()
        self.torrent = SimpleNamespace(title="Show 2160p", site=2, page_url="https://kp.m-team.cc/detail/1")

    def test_mteam_api_transport_and_cache(self):
        self.env["SitesHelper"].return_value.get_indexers.return_value = [
            {"id": 2, "domain": "m-team.cc", "apikey": "test-key"},
        ]
        response = SimpleNamespace(ok=True, status_code=200, json=lambda: {
            "code": "0", "data": {"mediainfo": report()},
        })
        self.env["RequestUtils"].return_value.post_res.return_value = response
        for _ in range(2):
            self.assertEqual(self.plugin._site_detail_quality(self.torrent)[1]["fps"], 25)
            self.assertIn("25 FPS", self.plugin._priority_detail_quality_evidence(self.torrent))
        client = self.env["RequestUtils"]
        client.assert_called_once()
        client.return_value.post_res.assert_called_once_with(
            "https://api.m-team.cc/api/torrent/detail", data={"id": "1"}, allow_redirects=False,
        )
        client.return_value.get_res.assert_not_called()

    def test_audiences_bdinfo_fps_is_forwarded_to_priority_rules(self):
        fixture = ROOT / "tests" / "fixtures" / "mediainfo" / "audiences.html"
        self.torrent.site = 6
        self.torrent.site_name = "观众"
        self.torrent.page_url = "https://audiences.me/details.php?id=123"
        self.env["SitesHelper"].return_value.get_indexers.return_value = [
            {"id": 6, "domain": "audiences.me", "cookie": "pass=private"},
        ]
        self.env["RequestUtils"].return_value.get_res.return_value = SimpleNamespace(
            ok=True, status_code=200, text=fixture.read_text(),
        )
        text = self.plugin._priority_detail_quality_evidence(self.torrent)
        self.assertIn("23.976 FPS", text)
        self.assertIn("H.264", text)
        self.assertEqual(self.plugin._site_detail_quality(self.torrent)[1], {
            "codec": "H.264", "fps": 23.976,
        })
        self.assertIn("[观众]", self.env["logger"].info.call_args.args[0])

    def test_other_sites_keep_cookie_get_and_failure_cache(self):
        self.torrent.page_url = "https://pt.example/details.php?id=1"
        self.torrent.site_cookie = "session=test"
        self.env["SitesHelper"].return_value.get_indexers.return_value = [{"id": 2, "domain": "pt.example"}]
        self.env["RequestUtils"].return_value.get_res.return_value = SimpleNamespace(ok=False, status_code=503)
        self.assertEqual(self.plugin._site_detail_quality(self.torrent), ("", {}))
        self.assertEqual(self.plugin._site_detail_quality(self.torrent), ("", {}))
        self.env["RequestUtils"].return_value.get_res.assert_called_once()
        self.assertEqual(self.env["RequestUtils"].call_args.kwargs["cookies"], "session=test")

    def test_generic_configured_sites_use_each_indexer_cookie_and_host(self):
        for site_id, host, cookie in (
            (3, "rainbow.example", "sid=friend"),
            (7, "another-pt.example", "pass=local"),
        ):
            with self.subTest(host=host):
                self.plugin._priority_detail_quality_cache.clear()
                self.torrent.site = site_id
                self.torrent.page_url = f"https://{host}/details.php?id=9"
                self.torrent.site_cookie = None
                self.env["SitesHelper"].return_value.get_indexers.return_value = [
                    {"id": site_id, "domain": host, "cookie": cookie},
                ]
                self.env["RequestUtils"].return_value.get_res.return_value = SimpleNamespace(
                    ok=True, status_code=200,
                    text="<div class='mediainfo'><pre>" + report() + "</pre></div>",
                )
                self.assertEqual(self.plugin._site_detail_quality(self.torrent)[1]["fps"], 25)
                self.assertEqual(
                    self.env["RequestUtils"].call_args.kwargs["cookies"], cookie,
                )
                self.env["RequestUtils"].return_value.get_res.assert_called_with(
                    self.torrent.page_url, allow_redirects=False,
                )

    def test_wrong_site_host_is_never_requested(self):
        self.env["SitesHelper"].return_value.get_indexers.return_value = [{"id": 2, "domain": "pt.example"}]
        self.assertEqual(self.plugin._site_detail_quality(self.torrent), ("", {}))
        self.env["RequestUtils"].assert_not_called()

    def test_pack_uses_named_report_for_matching_file_only(self):
        self.plugin._site_detail_quality = Mock(return_value=("", {
            "filename": "show.s01e01.mkv", "fps": 25, "codec": "H.264",
        }))
        files = [{"path": "Show.S01E01.mkv", "size": 100}, {"path": "Show.S01E02.mkv", "size": 101}]
        result = self.plugin._shared_detail_specs(self.torrent, files, None, "")
        self.assertEqual(result, {"Show.S01E01.mkv": {"codec": "H.264", "fps": 25}})
        self.plugin._site_detail_quality.assert_called_once()

    def test_known_codec_is_preserved(self):
        self.plugin._site_detail_quality = Mock(return_value=("", {"fps": 25, "codec": "H.264"}))
        files = [{"path": "Show.S01E01.H265.mkv", "size": 100}]
        self.assertEqual(self.plugin._shared_detail_specs(self.torrent, files, None, ""),
                         {"Show.S01E01.H265.mkv": {"fps": 25}})

    def test_pack_never_uses_unnamed_report_or_duplicate_basename(self):
        files = [{"path": "a/Show.mkv", "size": 100}, {"path": "b/Show.mkv", "size": 101}]
        for evidence in ({"fps": 25}, {"filename": "show.mkv", "fps": 25}):
            self.plugin._site_detail_quality = Mock(return_value=("", evidence))
            self.assertEqual(self.plugin._shared_detail_specs(self.torrent, files, None, ""), {})

    def test_multifile_reports_and_selection(self):
        self.plugin._site_detail_quality = Mock(return_value=("", {"files": [
            {"filename": "show.e01.mkv", "fps": 25}, {"filename": "show.e02.mkv", "fps": 60},
        ]}))
        files = [{"path": "Show.E01.mkv", "size": 100}, {"path": "Show.E02.mkv", "size": 101}]
        self.assertEqual(self.plugin._shared_detail_specs(self.torrent, files, {"accepted": {"Show.E02.mkv"}}, ""),
                         {"Show.E02.mkv": {"fps": 60}})

    def test_no_fetch_when_selection_empty_or_specs_known(self):
        self.plugin._site_detail_quality = Mock()
        files = [{"path": "Show.E01.H265.25FPS.mkv", "size": 100}]
        self.assertEqual(self.plugin._shared_detail_specs(self.torrent, files, None, ""), {})
        self.assertEqual(self.plugin._shared_detail_specs(self.torrent, files, {"accepted": set()}, ""), {})
        self.plugin._site_detail_quality.assert_not_called()


if __name__ == "__main__":
    unittest.main()
