"""Keep operator defaults in sync without reading any deployed configuration."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class OperatorGuide(unittest.TestCase):
    def test_documented_defaults(self):
        sample = (ROOT / ".env.example").read_text(encoding="utf-8")
        settings = (ROOT / "docs/settings.md").read_text(encoding="utf-8")
        expected = {name: value or "empty" for name, value in
                    re.findall(r"^([A-Z_0-9]+)=(.*)$", sample, re.M)}
        entries = re.findall(r"^\| `([A-Z_0-9]+)` \| `([^`]+)` \|", settings, re.M)
        self.assertTrue(expected)
        self.assertEqual(len(entries), len(dict(entries)), "duplicate setting")
        self.assertDictEqual(dict(entries), expected)
