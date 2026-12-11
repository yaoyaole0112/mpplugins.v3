import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from resourceflow import ResourceFlow


class PriorityDetailFpsTests(unittest.TestCase):
    def setUp(self):
        self.plugin = ResourceFlow.__new__(ResourceFlow)
        self.plugin._priority_detail_fps_cache = {}
        self.plugin._priority_detail_fps_lock = threading.RLock()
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
            text="<section>MediaInfo</section><div>帧率：60.000 FPS</div>",
        )

    def test_fetches_authenticated_detail_and_reuses_cached_fps(self):
        with (
            patch("resourceflow.SitesHelper") as sites,
            patch("resourceflow.RequestUtils") as request,
            patch("resourceflow.logger"),
        ):
            sites.return_value.get_indexers.return_value = [{
                "id": 7, "domain": "https://pt.example/",
            }]
            request.return_value.get_res.return_value = self.response

            self.assertEqual(self.plugin._priority_detail_frame_rate(self.torrent), 60)
            self.assertEqual(self.plugin._priority_detail_frame_rate(self.torrent), 60)

        request.assert_called_once()
        request.assert_called_with(
            cookies="session=secret", proxies=None, ua="MoviePilot test", timeout=6,
        )
        request.return_value.get_res.assert_called_once_with(
            self.torrent.page_url, allow_redirects=True,
        )

    def test_rejects_a_page_url_outside_the_configured_site(self):
        self.torrent.page_url = "https://untrusted.example/torrents/123"
        with (
            patch("resourceflow.SitesHelper") as sites,
            patch("resourceflow.RequestUtils") as request,
            patch("resourceflow.logger"),
        ):
            sites.return_value.get_indexers.return_value = [{
                "id": 7, "domain": "https://pt.example/",
            }]
            self.assertIsNone(self.plugin._priority_detail_frame_rate(self.torrent))

        request.assert_not_called()

    def test_failed_detail_fetch_is_cached_briefly_and_returns_no_fps(self):
        with (
            patch("resourceflow.SitesHelper") as sites,
            patch("resourceflow.RequestUtils") as request,
            patch("resourceflow.logger"),
        ):
            sites.return_value.get_indexers.return_value = [{
                "id": 7, "domain": "https://pt.example/",
            }]
            request.return_value.get_res.return_value = SimpleNamespace(ok=False, status_code=503)

            self.assertIsNone(self.plugin._priority_detail_frame_rate(self.torrent))
            self.assertIsNone(self.plugin._priority_detail_frame_rate(self.torrent))

        request.return_value.get_res.assert_called_once()


if __name__ == "__main__":
    unittest.main()
