import unittest

from ttos.ingestion.cleaners import basic_clean


class TestCleaners(unittest.TestCase):
    def test_basic_clean(self):
        raw = "Hello\ufb01 world\nThis-\nthing  has\t  spaces\n\n\nNew para"
        cleaned = basic_clean(raw)
        # Ligature \ufb01 -> "fi" does not introduce a space; hyphen-newline removed
        self.assertEqual(cleaned, "Hellofi world\nThisthing has spaces\n\nNew para")


if __name__ == "__main__":
    unittest.main()

