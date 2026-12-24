import unittest

from ed2kfolderwatcher import Ed2kFolderWatcher


class ResourceFlowPackEventTest(unittest.TestCase):
    def test_valid_manifest_is_normalized(self):
        event = {
            "pack_id": "a" * 40 + ":123:1",
            "torrent_hash": "A" * 40,
            "title": "完结剧",
            "download_dir": "/downloads",
            "files": [{"path": "./Season 1/E01.mkv", "size": 123}],
        }

        result = Ed2kFolderWatcher._validate_resourceflow_pack_event(event)

        self.assertEqual(result["torrent_hash"], "a" * 40)
        self.assertEqual(result["files"], [{"path": "Season 1/E01.mkv", "size": 123}])

    def test_invalid_or_ambiguous_manifest_is_rejected(self):
        base = {
            "pack_id": "a" * 40,
            "torrent_hash": "a" * 40,
            "title": "完结剧",
            "files": [{"path": "Season 1/E01.mkv", "size": 123}],
        }
        for change in (
            {"torrent_hash": "not-a-hash"},
            {"files": [{"path": "../outside.mkv", "size": 123}]},
            {"files": [{"path": "same.mkv", "size": 123},
                       {"path": "SAME.mkv", "size": 456}]},
            {"files": [{"path": "/absolute.mkv", "size": 123}]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                Ed2kFolderWatcher._validate_resourceflow_pack_event({**base, **change})


if __name__ == "__main__":
    unittest.main()
