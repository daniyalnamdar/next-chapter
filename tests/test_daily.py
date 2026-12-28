import json
import unittest
from datetime import date
from pathlib import Path

from next_chapter.daily.daily import daily_selection


class DailyTest(unittest.TestCase):
    def test_rotation_stable_and_changes_tomorrow(self):
        items = ['one', 'two', 'three']
        day = date(2026, 9, 23)
        self.assertEqual(daily_selection(items, day), daily_selection(items, day))
        self.assertNotEqual(daily_selection(items, day), daily_selection(items, date(2026, 9, 24)))
        self.assertIsNone(daily_selection([], day))

    def test_quote_collection(self):
        root = Path(__file__).resolve().parents[1] / 'content'
        quotes = json.loads((root / 'quotes.json').read_text())
        self.assertTrue(30 <= len(quotes) <= 50)
        self.assertEqual(len({q['text'] for q in quotes}), len(quotes))
