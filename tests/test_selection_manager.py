import unittest

from ttos.ui.selection_manager import PageSelectionManager


class TestSelectionManager(unittest.TestCase):
    def test_parse_and_text_roundtrip(self):
        m = PageSelectionManager()
        m.set_total_pages(50)
        m.update_selection_from_text(1, "1-3,5,7-9")
        self.assertEqual(m.get_current_pages(), {1, 2, 3, 5, 7, 8, 9})
        # Toggle one and check text normalization
        text = m.toggle_page(5)
        self.assertEqual(text, "1-3,7-9")

    def test_add_remove_parts_and_persistence(self):
        m = PageSelectionManager()
        m.set_total_pages(10)
        m.update_selection_from_text(1, "1-3")
        p2 = m.add_part()
        self.assertEqual(p2, 2)
        m.update_selection_from_text(2, "5-6")
        data = m.get_all_parts_for_persistence()
        self.assertEqual(data, [
            {"raw_text": "1-3", "pages": [1, 2, 3]},
            {"raw_text": "5-6", "pages": [5, 6]},
        ])
        # Remove current (part 2) and ensure renumbering
        m.remove_part()
        self.assertEqual(m.get_current_part_num(), 1)
        self.assertEqual(m.get_parts()[1].pages, {1, 2, 3})

    def test_unknown_total_pages_behavior(self):
        m = PageSelectionManager()
        # No total pages set; should only clamp lower bound
        m.update_selection_from_text(1, "0, -5, 1-3, 2000000")
        # Negative and 0 drop to 1; duplicates collapse; no upper bound without total_pages
        self.assertTrue(1 in m.get_current_pages())
        self.assertTrue(2 in m.get_current_pages())
        self.assertTrue(3 in m.get_current_pages())

    def test_known_total_pages_drops_out_of_range(self):
        m = PageSelectionManager()
        m.set_total_pages(10)
        m.update_selection_from_text(1, "0, -5, 1-3, 2000000, 8-12")
        self.assertEqual(m.get_current_pages(), {1, 2, 3, 8, 9, 10})


if __name__ == "__main__":
    unittest.main()

