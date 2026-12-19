import importlib.util
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

_spec = importlib.util.spec_from_file_location(
    "resourceflow_incremental_claim_store",
    Path(__file__).parents[1] / "incremental_claim_store.py",
)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
IncrementalClaimStore = _module.IncrementalClaimStore


class IncrementalClaimStoreTests(unittest.TestCase):
    def test_migrate_incrementally_restart_and_rollback_export(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "claims.sqlite3"
            legacy = {
                f"{index:032x}": {
                    "request_id": f"{index:032x}", "phase": "queued",
                    "approved": {str(index): "claim-" + str(index)},
                }
                for index in range(21000)
            }
            store = IncrementalClaimStore(path, legacy)
            self.assertTrue(IncrementalClaimStore.is_migrated(path))
            original = store.verify()
            self.assertEqual(original["claims"], 21000)
            self.assertEqual(original["backup"], 21000)
            self.assertEqual(original["claims_digest"], original["backup_digest"])
            self.assertEqual(store.load(), legacy)

            self.assertEqual(store.save(legacy), {"changed": 0, "deleted": 0})
            updated = dict(legacy)
            updated["00000000000000000000000000000001"] = {
                **legacy["00000000000000000000000000000001"], "phase": "completed",
            }
            partial = {"00000000000000000000000000000001": updated["00000000000000000000000000000001"]}
            self.assertEqual(store.save(partial), {"changed": 1, "deleted": 0})
            self.assertEqual(len(store.load()), 21000)
            updated.pop("00000000000000000000000000000002")
            self.assertEqual(
                store.save(updated, delete_ids=("00000000000000000000000000000002",)),
                {"changed": 0, "deleted": 1},
            )

            reopened = IncrementalClaimStore(path, {"stale": {"phase": "legacy"}})
            self.assertEqual(reopened.load(), updated)
            self.assertEqual(reopened.export_for_rollback(), updated)
            after = reopened.verify()
            self.assertEqual(after["backup_digest"], original["backup_digest"])
            self.assertEqual(after["backup"], 21000)
            self.assertEqual(after["claims"], 20999)
            backup = reopened.backup_to(Path(folder) / "backup.sqlite3")
            copied = IncrementalClaimStore(backup)
            self.assertEqual(copied.load(), updated)
            self.assertEqual(copied.verify()["backup"], 21000)

    def test_concurrent_idempotent_saves_and_digest_detection(self):
        with TemporaryDirectory() as folder:
            store = IncrementalClaimStore(Path(folder) / "claims.sqlite3", {
                "request": {"request_id": "request", "phase": "queued"},
            })
            errors = []

            def save():
                try:
                    for _ in range(10):
                        store.save({"request": {"request_id": "request", "phase": "queued"}})
                except Exception as error:
                    errors.append(error)

            workers = [threading.Thread(target=save) for _ in range(4)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            self.assertFalse(errors)
            self.assertEqual(store.load()["request"]["phase"], "queued")
            with closing(store._connect()) as db, db:
                db.execute("UPDATE claims SET value='{}' WHERE request_id='request'")
            with self.assertRaisesRegex(RuntimeError, "digest mismatch"):
                store.verify()

    def test_stale_store_cannot_overwrite_a_newer_request_revision(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "claims.sqlite3"
            initial = {"request": {"request_id": "request", "phase": "queued"}}
            first = IncrementalClaimStore(path, initial)
            stale = IncrementalClaimStore(path)
            self.assertEqual(first.save({
                "request": {"request_id": "request", "phase": "completed"},
            }), {"changed": 1, "deleted": 0})
            self.assertEqual(stale.save({
                "request": {"request_id": "request", "phase": "rejected"},
            }), {"changed": 0, "deleted": 0})
            self.assertEqual(first.load()["request"]["phase"], "completed")


if __name__ == "__main__":
    unittest.main()
