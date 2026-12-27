"""Tests for scripts/validate_bulletins.py."""
import importlib.util
import unittest
from pathlib import Path

import fetch_bulletins as fb

_spec = importlib.util.spec_from_file_location(
    "validate_bulletins",
    Path(__file__).resolve().parent.parent / "scripts" / "validate_bulletins.py")
validate_bulletins = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate_bulletins)


def _record(month="2026-12", chart="FAD", cat="F1", area="India", date="2024-01-01"):
    return {"m": month, "type": chart, "cat": cat, "area": area, "date": date}


def _complete_dataset():
    records = []
    for chart in ("FAD", "DF"):
        for i in range(1, 6):
            for area in fb.AREAS:
                records.append(_record(chart=chart, cat=f"F{i}", area=area, date="C"))
    return {"records": records, "meta": {"complete_months": ["2026-12"], "attempts": {}}}


class TestValidateBulletins(unittest.TestCase):
    def test_valid_complete_dataset_passes(self):
        self.assertEqual(validate_bulletins.validate(_complete_dataset()), [])

    def test_shrinking_dataset_rejected_against_baseline(self):
        baseline = _complete_dataset()
        smaller = {"records": baseline["records"][:10], "meta": {"complete_months": []}}
        errors = validate_bulletins.validate(smaller, baseline)
        self.assertTrue(any("shrank" in e for e in errors), errors)

    def test_duplicate_and_bad_date_rejected(self):
        data = {"records": [_record(date="2023-02-29"), _record(date="2023-02-29")],
                "meta": {}}
        errors = validate_bulletins.validate(data)
        self.assertTrue(any("invalid date" in e for e in errors), errors)
        self.assertTrue(any("duplicate" in e for e in errors), errors)

    def test_complete_month_claim_requires_complete_records(self):
        data = {"records": [_record()], "meta": {"complete_months": ["2026-12"]}}
        errors = validate_bulletins.validate(data)
        self.assertTrue(any("complete" in e for e in errors), errors)

    def test_unknown_area_rejected(self):
        data = {"records": [_record(area="Atlantis")], "meta": {}}
        errors = validate_bulletins.validate(data)
        self.assertTrue(any("unknown area" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
