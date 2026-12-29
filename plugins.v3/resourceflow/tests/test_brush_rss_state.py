import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

STATE_PATH = Path(__file__).resolve().parents[1] / "brush_rss_state.py"
STATE_SPEC = importlib.util.spec_from_file_location("brush_rss_state", STATE_PATH)
STATE_MODULE = importlib.util.module_from_spec(STATE_SPEC)
STATE_SPEC.loader.exec_module(STATE_MODULE)


class BrushRssStateTests(unittest.TestCase):
    def test_gap_detected_when_previous_watermark_fell_outside_rss_window(self):
        state = {
            "newest_keys": ["page:https://example.org/torrent/10"],
            "newest_pubdate": "2026-12-29T10:00:00+00:00",
        }
        torrents = [
            SimpleNamespace(
                page_url=f"https://example.org/torrent/{number}",
                title=f"torrent-{number}",
                size="1 GiB",
                pubdate=f"2026-12-29T{hour:02d}:00:00+00:00",
            )
            for number, hour in ((12, 12), (11, 11))
        ]

        reason = STATE_MODULE.gap_reason(state, torrents)

        self.assertIn("水位", reason)

    def test_no_gap_when_previous_watermark_is_still_in_rss_results(self):
        state = {
            "newest_keys": ["page_url:https://example.org/torrent/10"],
            "newest_pubdate": "2026-12-29T10:00:00+00:00",
        }
        torrents = [
            SimpleNamespace(
                page_url="https://example.org/torrent/11",
                title="torrent-11",
                size="1 GiB",
                pubdate="2026-12-29T11:00:00+00:00",
            ),
            SimpleNamespace(
                page_url="https://example.org/torrent/10",
                title="torrent-10",
                size="1 GiB",
                pubdate="2026-12-29T10:00:00+00:00",
            ),
        ]

        self.assertIsNone(STATE_MODULE.gap_reason(state, torrents))

    def test_gap_detected_when_site_timestamps_have_minute_precision(self):
        state = {
            "newest_keys": ["page:https://example.org/torrent/10"],
            "newest_pubdate": "2026-12-29T10:00:00+00:00",
        }
        torrents = [
            SimpleNamespace(
                page_url=f"https://example.org/torrent/{number}",
                title=f"torrent-{number}",
                size=1024,
                pubdate="2026-12-29T10:00:00+00:00",
            )
            for number in (12, 11)
        ]

        self.assertIn("水位", STATE_MODULE.gap_reason(state, torrents))

    def test_rss_aliases_allow_dedup_when_feed_urls_differ(self):
        rss = SimpleNamespace(
            enclosure="https://example.org/download?id=7",
            title="  Example   Release ",
            size="1 GiB",
            pubdate="2026-12-29T10:00:00Z",
        )
        browse = SimpleNamespace(
            page_url="https://example.org/torrents/7",
            title="example release",
            size="1 GiB",
            pubdate="2026-12-29T10:00:00+00:00",
        )

        aliases = set(STATE_MODULE.identity_keys(rss))

        self.assertTrue(aliases.intersection(STATE_MODULE.identity_keys(browse)))

    def test_rss_aliases_match_when_only_one_source_has_hash(self):
        rss = SimpleNamespace(
            hash="0123456789abcdef",
            title="Example Release",
            size=1024,
            pubdate="2026-12-29T10:00:00Z",
        )
        browse = SimpleNamespace(
            page_url="https://example.org/torrents/7",
            title=" example release ",
            size=1024,
            pubdate="2026-12-29T10:00:00+00:00",
        )

        self.assertTrue(set(STATE_MODULE.identity_keys(rss)).intersection(
            STATE_MODULE.identity_keys(browse)
        ))

    def test_safety_sweep_is_due_after_six_hour_interval(self):
        state = {"first_seen_at": 100}

        self.assertFalse(STATE_MODULE.safety_sweep_due(state, 100 + 5 * 3600, 6 * 3600))
        self.assertTrue(STATE_MODULE.safety_sweep_due(state, 100 + 6 * 3600, 6 * 3600))

    def test_first_run_sweeps_once_and_failed_sweep_obeys_retry_backoff(self):
        self.assertTrue(STATE_MODULE.safety_sweep_due({}, 100, 6 * 3600, 15 * 60))
        state = {"first_seen_at": 100, "last_browse_attempt_at": 1000}

        self.assertFalse(STATE_MODULE.safety_sweep_due(state, 1001, 6 * 3600, 15 * 60))
        self.assertTrue(STATE_MODULE.safety_sweep_due(state, 1900, 6 * 3600, 15 * 60))
        self.assertFalse(STATE_MODULE.sweep_retry_allowed(state, 1001, 15 * 60))
        self.assertTrue(STATE_MODULE.sweep_retry_allowed(state, 1900, 15 * 60))


if __name__ == "__main__":
    unittest.main()
