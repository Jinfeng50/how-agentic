"""用临时 SQLite 验证交互确认与并发写入。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import confirm, current
from memory_review import MemoryReview


class MemoryReviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "preferences.sqlite"
        self.scope = {"user_id": "a", "task_id": "trip"}
        self.review = MemoryReview(self.path, self.scope, "每天走3公里，预算500元")
        self.field = "walk_km_per_day"
        confirm(self.path, **self.scope, field=self.field, value=5, source="初始", expected_revision=0)

    def update(self, **kwargs):
        confirm(self.path, **self.scope, field=self.field, value=2, source="另一个会话",
                expected_revision=1, **kwargs)

    def test_write_during_proposal_cannot_be_overwritten(self):
        def read_then_update(*args, **kwargs):
            records = current(*args, **kwargs)
            self.update()
            return records

        with patch("memory_review.current", read_then_update):
            self.review.propose(self.field, 3, "每天走3公里")
        with self.assertRaisesRegex(ValueError, "版本已变化"):
            self.review.accept(self.field)
        self.assertEqual(current(self.path, **self.scope)[self.field]["value"], 2)

    def test_conflict_skips_only_stale_candidate(self):
        self.review.propose(self.field, 3, "每天走3公里")
        self.review.propose("budget_yuan", 500, "预算500元")
        self.update()
        with patch("builtins.input", side_effect=["y", "y"]):
            accepted = self.review.ask()
        self.assertEqual([item["field"] for item in accepted], ["budget_yuan"])
        self.assertFalse(self.review.pending)
        records = current(self.path, **self.scope)
        self.assertEqual(records[self.field]["value"], 2)
        self.assertEqual(records["budget_yuan"]["value"], 500)

    def test_future_revision_is_counted_but_not_displayed_as_current(self):
        self.update(valid_from="2099-01-01T00:00:00Z")
        self.review.propose(self.field, 3, "每天走3公里")
        saved = self.review.accept(self.field)
        self.assertEqual((saved["previous"], saved["revision"]), (5, 3))

    def test_declined_retraction_keeps_existing_value(self):
        review = MemoryReview(self.path, self.scope, "撤回步行限制")
        review.propose(self.field, None, "撤回步行限制")
        with patch("builtins.input", return_value="n"):
            self.assertEqual(review.ask(), [])
        self.assertEqual(current(self.path, **self.scope)[self.field]["revision"], 1)

    def test_other_validation_errors_are_not_swallowed(self):
        self.review.propose(self.field, 3, "每天走3公里")
        with patch("builtins.input", return_value="y"), patch(
            "memory_review.confirm", side_effect=ValueError("其他错误")
        ), self.assertRaisesRegex(ValueError, "其他错误"):
            self.review.ask()
