import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from history import already_sent, title_key


class SentTitleTests(unittest.TestCase):
    def test_title_key_normalizes_spaces_and_case(self):
        self.assertEqual(title_key("  Example   SERIES "), "exampleseries")

    def test_any_prior_successful_title_blocks_resend(self):
        history = [
            {"title": "此刻的生活", "type": "电视剧", "year": 2025},
            {"title": "Another Show", "type": "电影", "year": 2024},
        ]
        self.assertTrue(already_sent(history, " 此刻的 生活 "))
        self.assertTrue(already_sent(history, "another show"))
        self.assertFalse(already_sent(history, "全新剧集"))

    def test_malformed_history_is_ignored(self):
        self.assertFalse(already_sent([None, "bad row", {}], "新剧"))


if __name__ == "__main__":
    unittest.main()
