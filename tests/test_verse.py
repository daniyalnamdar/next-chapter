"""The Persian verse on Home: off until the user switches it on. Nothing here reaches outside."""
import json
import tempfile
import unittest
from datetime import date
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from next_chapter.daily.online_reading import ReadingCache, fetch_poem, parse_poem
from next_chapter.web.app import create_app

DAY, NEXT = date(2026, 9, 23), date(2026, 9, 24)
COUPLETS = Path(__file__).resolve().parents[1] / 'content' / 'poems.json'
QUOTE = {'text': 'Live quote', 'author': 'Author', 'source': 'https://zenquotes.io/'}
POEM = {'text': 'خط یک\nخط دو', 'author': 'حافظ', 'work': 'غزل', 'source': 'https://ganjoor.net/hafez/ghazal/sh1'}
PAYLOAD = {'title': 'غزل شمارهٔ ۱', 'fullUrl': '/hafez/ghazal/sh1',
           'verses': [{'vOrder': 3, 'text': 'سوم'}, {'vOrder': 2, 'text': 'دوم'}, {'vOrder': 1, 'text': 'اول'}]}
FAILED = 'Poem could not be refreshed online. Showing saved reading; use Refresh reading to retry.'


class VerseTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.download = self.enterContext(patch('next_chapter.daily.online_reading.download_json',
                                                side_effect=AssertionError('a request went outside')))
        self.quote = Mock(return_value=dict(QUOTE))
        self.poem = Mock(return_value=dict(POEM))


class ParsePoemTests(VerseTestCase):
    def test_the_opening_couplet_in_the_order_of_the_verses(self):
        self.assertEqual(parse_poem(PAYLOAD, 'حافظ'), {'text': 'اول\nدوم', 'author': 'حافظ', 'work': 'غزل شمارهٔ ۱',
                                                       'source': 'https://ganjoor.net/hafez/ghazal/sh1', 'provider': 'Ganjoor'})

    def test_missing_parts(self):
        for payload in (None, [], {}, {'fullUrl': '/a'}, PAYLOAD | {'verses': []}, PAYLOAD | {'verses': 'text'},
                        PAYLOAD | {'verses': [None, {'vOrder': 1}, {'text': '  '}, {'text': 7}]}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse_poem(payload, 'حافظ')
        self.assertEqual(parse_poem({key: value for key, value in PAYLOAD.items() if key != 'title'}, 'حافظ')['work'], '')
        self.assertEqual(parse_poem(PAYLOAD | {'verses': [None, {'text': 'تنها'}]}, 'حافظ')['text'], 'تنها')

    def test_hostile_text_stays_text_and_is_cut(self):
        poem = parse_poem({'title': '<img src=x onerror=alert(1)>' + 'ع' * 400, 'fullUrl': '/a',
                           'verses': [{'text': '<script>x</script>'}, {'text': 'ب' * 5000}]}, 'حافظ')
        self.assertTrue(poem['text'].startswith('<script>x</script>\nب'))
        self.assertEqual((len(poem['text']), len(poem['work'])), (3000, 250))
        for title in (None, 7, {'a': 'b'}):
            self.assertEqual(parse_poem(PAYLOAD | {'title': title}, 'حافظ')['work'], '')
        for half in ({'verses': [{'text': 'half \ud800'}]}, {'title': 'half \udc00'}, {'fullUrl': '/\ud800'}):
            with self.subTest(half=half), self.assertRaises(ValueError):
                parse_poem(PAYLOAD | half, 'حافظ')

    def test_a_path_that_could_leave_ganjoor_is_refused(self):
        for path in (None, 7, '', 'hafez/sh1', '.evil.example', '@evil.example', 'https://evil.example/a', '//evil.example', '/a//b',
                     '/a@example.com', '/javascript:alert(1)', '\\evil.example', '/\\evil.example', '/a b', '/a\nb', '/a\tb'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                parse_poem(PAYLOAD | {'fullUrl': path}, 'حافظ')

    def test_the_request_and_the_poets_in_turn_by_date(self):
        self.download.side_effect = None
        self.download.return_value = PAYLOAD
        asked = []
        for number in range(1, 5):
            author = fetch_poem(date(2026, 1, number))['author']
            asked.append((self.download.call_args.args, author))
        base = 'https://api.ganjoor.net/api/ganjoor/poem/random?poetId='
        self.assertEqual(set(asked), {((base + '2',), 'حافظ'), ((base + '5',), 'مولانا'), ((base + '7',), 'سعدی')})
        self.assertEqual(len(set(asked[:3])), 3)
        self.assertEqual(asked[3], asked[0])


class VerseCacheTests(VerseTestCase):
    def cache(self):
        return ReadingCache(self.root / 'reading.json', self.quote, self.poem)

    def stored(self):
        return json.loads((self.root / 'reading.json').read_text(encoding='utf-8'))

    def test_without_the_choice_no_poem_is_fetched_answered_or_stored(self):
        cache = self.cache()
        for force, day in ((False, DAY), (True, DAY), (False, NEXT)):
            self.assertEqual(set(cache.get(force=force, today=day)), {'date', 'errors', 'quote'})
        self.poem.assert_not_called()
        self.assertEqual(set(self.stored()), {'quote'})

    def test_fetched_once_a_day_kept_and_again_on_demand(self):
        first = self.cache().get(today=DAY, verse=True)
        self.assertEqual((first['poem']['text'], first['poem']['mode'], first['poem']['stale'], first['errors']),
                         (POEM['text'], 'online', False, []))
        self.assertEqual(self.cache().get(today=DAY, verse=True)['poem']['text'], POEM['text'])
        self.poem.assert_called_once_with(DAY)
        self.assertEqual(set(self.stored()), {'quote', 'poem'})
        self.poem.return_value = POEM | {'text': 'تازه'}
        self.assertEqual(self.cache().get(force=True, today=DAY, verse=True)['poem']['text'], 'تازه')
        self.cache().get(today=NEXT, verse=True)
        self.assertEqual(self.poem.call_count, 3)

    def test_switched_on_later_in_the_day_only_the_poem_is_fetched(self):
        cache = self.cache()
        cache.get(today=DAY)
        self.assertEqual(cache.get(today=DAY, verse=True)['poem']['text'], POEM['text'])
        self.quote.assert_called_once_with()
        self.poem.assert_called_once_with(DAY)

    def test_the_last_good_verse_stays_when_the_fetch_fails(self):
        self.cache().get(today=DAY, verse=True)
        for error in (OSError('offline'), ValueError('unreadable'), TypeError('verse order'), IncompleteRead(b'')):
            self.poem.side_effect = error
            with self.subTest(error=type(error).__name__):
                result = self.cache().get(force=True, today=NEXT, verse=True)
                self.assertEqual((result['poem']['text'], result['poem']['stale'], result['poem']['fetched_date']),
                                 (POEM['text'], True, DAY.isoformat()))
                self.assertEqual(result['errors'], [FAILED])
                self.assertEqual(result['quote']['text'], 'Live quote')

    def test_without_a_stored_verse_a_couplet_of_the_file_is_shown(self):
        self.poem.side_effect = OSError('offline')
        poem = self.cache().get(today=DAY, verse=True)['poem']
        self.assertIn(poem['text'], [item['text'] for item in json.loads(COUPLETS.read_text(encoding='utf-8'))])
        self.assertEqual((poem['mode'], poem['stale']), ('local fallback', True))

    def test_the_couplets_of_the_file(self):
        poems = json.loads(COUPLETS.read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(poems), 6)
        self.assertTrue(all(p['author'] and p['text'] and p['source'].startswith('https://ganjoor.net/') for p in poems))


class VerseChoiceTests(VerseTestCase):
    def open(self, fakes=True):
        app = create_app(self.root / 'tracker.sqlite3', calendar_path=self.root / 'calendar.json')
        if fakes:
            app.state.reading_cache.quote_fetcher = self.quote
            app.state.reading_cache.poem_fetcher = self.poem
        return TestClient(app, base_url='http://localhost', follow_redirects=False)

    def test_off_for_a_new_user_and_for_one_with_settings(self):
        client = self.open()
        self.assertEqual(client.get('/api/preferences/verse').json(), {'on': False})
        client.put('/api/preferences/theme', json={'theme': 'dark'})
        self.assertEqual(self.open().get('/api/preferences/verse').json(), {'on': False})

    def test_off_never_asks_for_a_poem_also_on_refresh(self):
        client = self.open()
        for response in (client.get('/api/daily'), client.post('/api/daily/refresh', json={})):
            self.assertEqual((response.status_code, set(response.json())), (200, {'date', 'errors', 'quote'}))
        self.poem.assert_not_called()

    def test_the_real_fetchers_reach_ganjoor_only_when_switched_on(self):
        self.download.side_effect = OSError('offline')
        client = self.open(fakes=False)
        self.download.assert_not_called()
        client.get('/api/daily')
        client.post('/api/daily/refresh', json={})
        self.assertEqual([call.args[0] for call in self.download.call_args_list], ['https://zenquotes.io/api/today'] * 2)
        client.put('/api/preferences/verse', json={'on': True})
        self.download.reset_mock()
        self.assertTrue(client.get('/api/daily').json()['poem']['text'])
        self.assertEqual([call.args[0].split('?')[0] for call in self.download.call_args_list],
                         ['https://api.ganjoor.net/api/ganjoor/poem/random'])

    def test_switched_on_and_off_without_a_restart_and_kept_over_one(self):
        client = self.open()
        client.get('/api/daily')
        self.assertEqual(client.put('/api/preferences/verse', json={'on': True}).json(), {'on': True})
        self.assertEqual(client.get('/api/daily').json()['poem']['text'], POEM['text'])
        client.get('/api/daily')
        self.assertEqual(self.poem.call_count, 1)
        self.assertEqual(client.post('/api/daily/refresh', json={}).json()['poem']['text'], POEM['text'])
        self.assertEqual(self.poem.call_count, 2)
        self.assertEqual(self.open().get('/api/preferences/verse').json(), {'on': True})
        self.assertEqual(client.put('/api/preferences/verse', json={'on': False}).json(), {'on': False})
        for response in (client.get('/api/daily'), client.post('/api/daily/refresh', json={})):
            self.assertNotIn('poem', response.json())
        self.assertEqual(self.poem.call_count, 2)

    def test_only_true_or_false_is_saved(self):
        client = self.open()
        client.put('/api/preferences/verse', json={'on': True})
        for body in ({}, {'on': 'false'}, {'on': 0}, {'on': None}, [False], False):
            with self.subTest(body=body):
                response = client.put('/api/preferences/verse', json=body)
                self.assertEqual((response.status_code, response.json()), (400, {'error': 'Choose on or off.'}))
        self.assertEqual(client.get('/api/preferences/verse').json(), {'on': True})
