import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from resourcedownload import ResourceDownload


class PriorityDetailFpsTests(unittest.TestCase):
    def setUp(self):
        self.plugin = ResourceDownload.__new__(ResourceDownload)
        self.plugin._priority_detail_quality_cache = {}
        self.plugin._priority_detail_quality_lock = threading.RLock()
        self.torrent = SimpleNamespace(
            title="Gu Le Feng Hua Lu S01E22 2160p HFR WEB-DL",
            page_url="https://pt.example/torrents/123",
            site=7,
            site_cookie="session=secret",
            site_ua="MoviePilot test",
            site_proxy=False,
        )
        self.response = SimpleNamespace(
            ok=True,
            status_code=200,
            text=("<section><h3>MediaInfo</h3><div>视频编码：HEVC H.265；"
                  "帧率：60.000 FPS；字幕：简体中文</div></section>"),
        )

    def test_fetches_authenticated_detail_and_reuses_cached_fps(self):
        with (
            patch("resourcedownload.SitesHelper") as sites,
            patch("resourcedownload.RequestUtils") as request,
            patch("resourcedownload.logger"),
        ):
            sites.return_value.get_indexers.return_value = [{
                "id": 7, "domain": "https://pt.example/",
            }]
            request.return_value.get_res.return_value = self.response

            self.assertIn("60.000 FPS", self.plugin._priority_detail_quality_evidence(self.torrent))
            self.assertIn("60.000 FPS", self.plugin._priority_detail_quality_evidence(self.torrent))

        request.assert_called_once()
        request.assert_called_with(
            cookies="session=secret", proxies=None, ua="MoviePilot test", timeout=6,
        )
        request.return_value.get_res.assert_called_once_with(
            self.torrent.page_url, allow_redirects=False,
        )

    def test_rejects_a_page_url_outside_the_configured_site(self):
        self.torrent.page_url = "https://untrusted.example/torrents/123"
        with (
            patch("resourcedownload.SitesHelper") as sites,
            patch("resourcedownload.RequestUtils") as request,
            patch("resourcedownload.logger"),
        ):
            sites.return_value.get_indexers.return_value = [{
                "id": 7, "domain": "https://pt.example/",
            }]
            self.assertEqual(self.plugin._priority_detail_quality_evidence(self.torrent), "")

        request.assert_not_called()

    def test_failed_detail_fetch_is_cached_briefly_and_returns_no_quality_evidence(self):
        with (
            patch("resourcedownload.SitesHelper") as sites,
            patch("resourcedownload.RequestUtils") as request,
            patch("resourcedownload.logger"),
        ):
            sites.return_value.get_indexers.return_value = [{
                "id": 7, "domain": "https://pt.example/",
            }]
            request.return_value.get_res.return_value = SimpleNamespace(ok=False, status_code=503)

            self.assertEqual(self.plugin._priority_detail_quality_evidence(self.torrent), "")
            self.assertEqual(self.plugin._priority_detail_quality_evidence(self.torrent), "")

        request.return_value.get_res.assert_called_once()

    def test_local_spec_check_reuses_the_priority_page_request(self):
        self.plugin._channel_dedup_attributes = ["codec", "fps"]
        with (
            patch("resourcedownload.SitesHelper") as sites,
            patch("resourcedownload.RequestUtils") as request,
        ):
            sites.return_value.get_indexers.return_value = [{"id": 7, "domain": "pt.example"}]
            request.return_value.get_res.return_value = self.response
            self.assertIn("60.000 FPS", self.plugin._priority_detail_quality_evidence(self.torrent))
            self.assertEqual(self.plugin._local_approval_detail_specs(
                self.torrent, [{"path": "Show.mkv", "size": 1000}], None, "",
            ), {"Show.mkv": {"codec": "H.265", "fps": 60}})
        request.return_value.get_res.assert_called_once()


if __name__ == "__main__":
    unittest.main()
