import unittest

from cxdownload.ui import parse_selection


class SelectionTest(unittest.TestCase):
    def test_single(self):
        self.assertEqual(parse_selection('2', 5), [1])

    def test_multiple(self):
        self.assertEqual(parse_selection('1,3,5', 5), [0, 2, 4])

    def test_range(self):
        self.assertEqual(parse_selection('2-4', 5), [1, 2, 3])

    def test_all(self):
        self.assertEqual(parse_selection('a', 3), [0, 1, 2])
        self.assertEqual(parse_selection('全部', 3), [0, 1, 2])

    def test_deduplicate_and_order(self):
        self.assertEqual(parse_selection('3,1,3', 5), [2, 0])

    def test_invalid(self):
        self.assertIsNone(parse_selection('0', 5))
        self.assertIsNone(parse_selection('6', 5))
        self.assertIsNone(parse_selection('abc', 5))
        self.assertIsNone(parse_selection('1-9', 5))


if __name__ == '__main__':
    unittest.main()
