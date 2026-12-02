"""The website (docs/index.html) must match what scripts/build_site.py generates."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_builder():
    spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SiteTest(unittest.TestCase):
    def test_docs_index_is_up_to_date(self):
        page = load_builder().build()
        current = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        self.assertTrue(current == page, "docs/index.html is stale: run python3 scripts/build_site.py")
        self.assertLess(len(page.encode("utf-8")), 2_000_000)
        self.assertNotIn("<script src=", page)
        self.assertNotIn("<link", page)


if __name__ == "__main__":
    unittest.main()
