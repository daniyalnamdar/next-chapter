import unittest
from datetime import date
from scripts.export_calendar import convert_events


class ExportTest(unittest.TestCase):
    def test_google_shape_and_complete_local_array(self):
        raw={'items':[{'id':'stable','summary':'Gym','start':{'dateTime':'2026-09-23T10:00:00+03:00'},'end':{'dateTime':'2026-09-23T11:00:00+03:00'}},
                      {'id':'deleted','status':'cancelled'},
                      {'id':'old','summary':'Old','start':{'date':'2026-09-01'},'end':{'date':'2026-09-02'}}]}
        events=convert_events(raw,date(2026,9,23),14)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['id'],'stable')
        self.assertEqual(events[0]['title'],'Gym')
        self.assertEqual(convert_events(events,date(2026,9,23),14),events)

    def test_rejects_malformed_source(self):
        for data in [{}, {'items':'wrong'}, [dict(title='Missing dates')]]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                convert_events(data,date(2026,9,23),14)
