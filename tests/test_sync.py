import unittest
from unittest.mock import patch

from utils import sync


class SyncDecisionTests(unittest.TestCase):
    def test_unchanged_snapshot_is_not_written(self):
        rows = {"income": [], "transactions": [], "wishlist": [], "budgetpolicy": []}
        digest = sync._digest(rows)
        snapshot = {"version": 1, "data": rows}
        with (
            patch.object(sync, "config_for", return_value={
                "provider": "github", "settings": b"settings",
                "salt": b"salt", "baseline": digest,
            }),
            patch.object(sync, "_rows", return_value=rows),
            patch.object(sync, "_read", return_value=(b"snapshot", "etag")),
            patch.object(sync, "_open", side_effect=[{}, snapshot]),
            patch.object(sync, "_seal", return_value=b"unchanged"),
            patch.object(sync, "_write") as write,
            patch.object(sync, "_connection"),
        ):
            self.assertEqual(sync.sync(1, "test"), "synced")
            write.assert_not_called()
