import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "代码"))
from batch_reports import update_announcement_index


class AnnouncementIndexTests(unittest.TestCase):
    def test_sector_refresh_preserves_other_reports_and_is_repeatable(self):
        first = {"code": "600309", "year": 2025, "period": "年报", "id": "one"}
        other = dict(first, code="600900")
        updated = dict(first, id="two")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "announcements.json"
            update_announcement_index(path, [first, other])
            update_announcement_index(path, [updated])
            update_announcement_index(path, [updated])
            self.assertEqual(json.loads(path.read_text("utf-8")), [updated, other])
