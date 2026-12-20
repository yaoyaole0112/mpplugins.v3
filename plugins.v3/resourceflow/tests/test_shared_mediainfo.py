import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from resourceflow import ResourceFlow
from resourceflow.channel_dedup import parse_specs
from resourceflow.mediainfo import parse_mediainfo_video


class MediaInfoParsingTests(unittest.TestCase):
    def test_chinese_bdinfo_summary(self):
        html = '''<table><tr><td>MediaInfo/BDInfo</td><td>
        <b>分辨率:</b> 3 840 pixels x 1 606 pixels<br>HDR: Dolby Vision<br>
        <b>帧率:</b> 25.000 FPS<br>档次: Main 10@L5@Main<br>
        <b>格式:</b> HEVC<br>音轨 #1: Chinese E-AC-3<br>
        帧率: 31.250 FPS</td></tr></table><aside>帧率: 60 FPS</aside>'''
        self.assertEqual(parse_mediainfo_video(html), {'codec': 'H.265', 'fps': 25})

    def test_reads_named_video_track_and_ignores_other_tracks(self):
        html = r"""<pre>General
Complete name : C:\Videos\Show.mkv
Format : Matroska
Video
Format : VVC
Codec ID : V_MPEGI/ISO/VVC
Frame rate : 23.976 (24000/1001) FPS
Audio
Format : AC-3
Frame rate : 31.250 FPS
</pre>"""
        self.assertEqual(parse_mediainfo_video(html), {
            "filename": "show.mkv", "codec": "H.266", "fps": 23.976,
        })

    def test_reads_labeled_table_and_video_codec_id(self):
        html = """<table><tr><td>MediaInfo</td><td><table>
        <tr><td colspan="2">Video</td></tr>
        <tr><td>Codec ID</td><td>hvc1</td></tr>
        <tr><td>Frame rate</td><td>25.000 FPS</td></tr>
        </table></td></tr></table><aside>60 FPS</aside>"""
        self.assertEqual(parse_mediainfo_video(html), {"codec": "H.265", "fps": 25})

    def test_rejects_ambiguous_reports_and_unrelated_page_text(self):
        for html in (
            "<div>Video<br>Format : AVC<br>Frame rate : 60 FPS</div>",
            "<pre>Video\nFormat : AVC\nFrame rate : 60 FPS</pre>",
            "<section><h3>MediaInfo</h3><pre>Audio\nFrame rate : 31.250 FPS</pre></section>",
            "<section><h3>MediaInfo</h3><pre>Video #1\nFormat : AVC\n"
            "Video #2\nFormat : HEVC\nFrame rate : 60 FPS</pre></section>",
        ):
            with self.subTest(html=html):
                self.assertEqual(parse_mediainfo_video(html), {})

    def test_vvc_release_name_is_an_explicit_codec(self):
        for codec in ("H.266", "H266", "VVC"):
            self.assertEqual(parse_specs(f"Show.S01E01.1080p.{codec}.mkv")["codec"], "H.266")


class LocalApprovalMediaInfoTests(unittest.TestCase):
    def setUp(self):
        self.plugin = ResourceFlow.__new__(ResourceFlow)
        self.plugin._channel_dedup_attributes = ["codec", "fps"]
        self.plugin._channel_dedup_unknown_policy = "exclude"
        self.torrent = SimpleNamespace(title="Show S01E01 1080p")
        self.path = "Show.S01E01.H.266.mkv"
        self.files = [{"path": self.path, "size": 123}, {"path": "Show.srt", "size": 12}]
        self.plugin._site_detail_quality = Mock(return_value=("", {"codec": "H.264", "fps": 25}))

    def test_single_video_fills_missing_fps_and_does_not_replace_codec(self):
        self.plugin._channel_dedup_priority_groups = {"电视剧|国产剧": "国产剧规则"}
        result = self.plugin._shared_detail_specs(self.torrent, self.files, None, "")
        self.assertEqual(result, {self.path: {"fps": 25}})
        self.plugin._site_detail_quality.assert_called_once_with(self.torrent)

    def test_unnamed_pack_report_is_not_applied_and_known_specs_need_no_fetch(self):
        pack = self.files + [{"path": "Show.S01E02.mkv", "size": 124}]
        self.assertFalse(self.plugin._shared_detail_specs(
            self.torrent, pack, {"accepted": {self.path}}, "",
        ))
        self.plugin._site_detail_quality.assert_called_once()
        self.plugin._site_detail_quality.reset_mock()
        self.assertFalse(self.plugin._shared_detail_specs(self.torrent, self.files, None, "25FPS"))
        self.plugin._site_detail_quality.assert_not_called()

    def test_mismatched_report_filename_does_not_fill_specs(self):
        self.plugin._site_detail_quality.return_value = ("", {"filename": "sample.mkv", "fps": 25})
        self.assertFalse(self.plugin._shared_detail_specs(self.torrent, self.files, None, ""))

    def test_only_accepted_file_fetches_display_specs_without_dedup_fields(self):
        self.assertFalse(self.plugin._shared_detail_specs(
            self.torrent, self.files, {"accepted": set()}, "",
        ))
        self.plugin._site_detail_quality.assert_not_called()
        self.plugin._channel_dedup_attributes = []
        self.assertEqual(self.plugin._shared_detail_specs(self.torrent, self.files, None, ""),
                         {self.path: {"fps": 25}})

    def test_applies_file_evidence_before_unknown_spec_policy(self):
        def candidate(*args, **kwargs):
            return {
                "specs": {"fps": None, "codec": "H.266"},
                "manual_identity": True,
                "priority_group": "rules",
                "priority_context": {"type": "电视剧"},
            }, None, ""

        self.plugin._mp_resource_candidate = Mock(side_effect=candidate)
        self.plugin._channel_dedup_attributes = []
        self.plugin._channel_dedup_priority_groups = {"电视剧|国产剧": "rules"}
        with patch("resourceflow.shared_plugin.parse_torrent_files", return_value=self.files):
            accepted, rejected = self.plugin._shared_candidates(
                b"torrent", "Show", None, None, detail_specs={self.path: {"fps": 25, "codec": "H.264"}},
            )
            self.assertEqual(rejected, [])
            self.assertEqual(accepted[0]["specs"], {"fps": 25, "codec": "H.266"})
