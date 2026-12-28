import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient
from next_chapter.daily.online_reading import ReadingCache, parse_quote
from next_chapter.calendar_connection import CalendarConnection, parse_ical, validate_feed_url


FEED='https://calendar.google.com/calendar/ical/test%40example.com/private-test/basic.ics'
ICS=b'''BEGIN:VCALENDAR\r
VERSION:2.0\r
PRODID:-//NextChapter//Tests//EN\r
BEGIN:VEVENT\r
UID:gym-test\r
DTSTART:20260923T150000Z\r
DTEND:20260923T160000Z\r
RRULE:FREQ=DAILY;COUNT=3\r
EXDATE:20260924T150000Z\r
SUMMARY:Gym\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:gym-test\r
RECURRENCE-ID:20260925T150000Z\r
DTSTART:20260925T170000Z\r
DTEND:20260925T180000Z\r
SUMMARY:Gym moved\r
END:VEVENT\r
END:VCALENDAR\r
'''


class OnlineReadingTest(unittest.TestCase):
    def test_quote_parser(self):
        quote=parse_quote([{'q':'Keep learning.','a':'An author'}])
        self.assertEqual(quote['text'],'Keep learning.')
        self.assertEqual(quote['source'],'https://zenquotes.io/')

    def test_daily_cache_offline_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'reading.json'
            quote = Mock(return_value={'text': 'Live quote', 'author': 'Author', 'source': 'https://zenquotes.io/'})
            today = date(2026, 9, 23)
            self.assertEqual(ReadingCache(path, quote).get(today=today)['quote']['text'], 'Live quote')
            ReadingCache(path, quote).get(today=today)
            quote.assert_called_once_with()

            quote.side_effect = OSError('offline')
            result = ReadingCache(path, quote).get(today=date(2026, 9, 24))
            self.assertEqual(result['quote']['text'], 'Live quote')
            self.assertTrue(result['quote']['stale'])
            self.assertEqual(len(result['errors']), 1)

    def test_first_run_offline_uses_local_starter(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'reading.json'
            offline = Mock(side_effect=OSError('offline'))
            result = ReadingCache(path, offline).get()
            self.assertTrue(result['quote']['text'])
            self.assertEqual(result['quote']['mode'], 'local fallback')
            ReadingCache(path, offline).get()
            offline.assert_called_once_with()

    def test_daily_api_accepts_legacy_cache_and_saves_only_quote(self):
        from next_chapter.web.app import create_app

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'reading-cache.json'
            day = date.today().isoformat()
            path.write_text(json.dumps({
                'quote': {'value': {'text': 'Saved quote'}, 'attempted_date': day, 'fetched_date': day},
                'poem': {'value': {'text': 'Old verse'}, 'attempted_date': day},
            }))
            app = create_app(root / 'tracker.sqlite3', calendar_path=root / 'calendar.json')
            fetch = Mock(return_value={'text': 'Refreshed quote'})
            app.state.reading_cache.quote_fetcher = fetch
            client = TestClient(app, base_url='http://localhost', follow_redirects=False)

            response = client.get('/api/daily')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(set(response.json()), {'date', 'errors', 'quote'})
            self.assertEqual(response.json()['quote']['text'], 'Saved quote')
            fetch.assert_not_called()

            response = client.post('/api/daily/refresh', json={})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['quote']['text'], 'Refreshed quote')
            self.assertEqual(set(json.loads(path.read_text())), {'quote'})
            fetch.assert_called_once_with()


class CalendarConnectionTest(unittest.TestCase):
    def test_api_connection_and_refresh_use_google_fetcher(self):
        from next_chapter.web.app import create_app
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            app=create_app(root/'tracker.sqlite3',calendar_path=root/'calendar.json')
            client=TestClient(app, base_url='http://localhost', follow_redirects=False)
            calls=[]
            def fetch(url):
                calls.append(url)
                return ICS.replace(b'20260923',date.today().strftime('%Y%m%d').encode())
            app.state.calendar_connection.fetcher=fetch
            self.assertFalse(client.get('/api/calendar/connection').json()['connected'])
            response=client.put('/api/calendar/connection',json={'url':FEED})
            self.assertEqual(response.status_code,200)
            self.assertNotIn('private-test',response.text)
            refreshed=client.post('/api/calendar/refresh',json={'force':True})
            self.assertTrue(refreshed.json()['synced'])
            self.assertTrue(refreshed.json()['tasks'])
            self.assertEqual(calls,[FEED])
            task=refreshed.json()['tasks'][0]
            client.patch('/api/tasks/'+task['key'],json={'done':True})
            again=client.post('/api/calendar/refresh',json={'force':True}).json()
            self.assertTrue(again['tasks'][0]['done'])
            self.assertEqual(len(calls),2)
            self.assertEqual(client.put('/api/calendar/connection',json={'url':FEED},headers={'Origin':'https://example.com'}).status_code,403)

    def test_all_day_event_is_preserved(self):
        content=b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:day\r\nDTSTART;VALUE=DATE:20260923\r\nDTEND;VALUE=DATE:20260924\r\nSUMMARY:Day off\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n'
        result=parse_ical(content,today=date(2026,9,23))
        self.assertTrue(result[0]['all_day'])

    def test_only_google_feed_urls_allowed(self):
        self.assertEqual(validate_feed_url(FEED),FEED)
        for url in ['http://calendar.google.com/calendar/ical/x/basic.ics','https://example.com/feed.ics','https://calendar.google.com.evil.test/calendar/ical/x/basic.ics','https://calendar.google.com@localhost/calendar/ical/x/basic.ics','https://calendar.google.com/calendar/ical/x/basic.ics?secret=x']:
            with self.subTest(url=url), self.assertRaises(ValueError):validate_feed_url(url)

    def test_recurrence_exclusion_and_moved_instance_ids(self):
        rows=parse_ical(ICS,today=date(2026,9,23))
        self.assertEqual(len(rows),2)
        self.assertEqual({r['title'] for r in rows},{'Gym','Gym moved'})
        original=parse_ical(ICS.replace(b'DTSTART:20260925T170000Z',b'DTSTART:20260925T150000Z'),today=date(2026,9,23))
        self.assertEqual(rows[1]['id'],original[1]['id'])
        self.assertNotEqual(rows[0]['id'],rows[1]['id'])

    def test_connection_secret_redaction_and_failed_sync_retains_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); connection=CalendarConnection(root/'settings.json',root/'calendar.json',fetcher=lambda url: ICS)
            connection.configure(FEED)
            self.assertNotIn('private-test',json.dumps(connection.status()))
            self.assertEqual((root/'settings.json').stat().st_mode & 0o777,0o600)
            result=connection.refresh(today=date(2026,9,23))
            self.assertTrue(result['synced'])
            before=(root/'calendar.json').read_bytes()
            connection.fetcher=lambda url: (_ for _ in ()).throw(OSError('private-test should not leak'))
            result=connection.refresh(today=date(2026,9,24))
            self.assertFalse(result['synced'])
            self.assertNotIn('private-test',result['warning'])
            self.assertEqual((root/'calendar.json').read_bytes(),before)

    def test_calendar_auto_sync_once_daily_and_manual_force(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);calls=[]
            def fetch(url):calls.append(url);return ICS
            connection=CalendarConnection(root/'settings.json',root/'calendar.json',fetcher=fetch)
            connection.configure(FEED)
            connection.refresh(today=date(2026,9,23),force=False)
            connection.refresh(today=date(2026,9,23),force=False)
            self.assertEqual(len(calls),1)
            connection.refresh(today=date(2026,9,23),force=True)
            self.assertEqual(len(calls),2)
