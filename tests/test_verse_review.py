"""Review of the Persian verse: ways the choice could come on, or Ganjoor be asked, without a click. Offline."""
import unittest

import test_verse as verse
from next_chapter.daily.online_reading import parse_poem


class VerseReviewTests(verse.VerseTestCase):
    open = verse.VerseChoiceTests.open

    def test_a_poem_stored_while_on_is_not_asked_for_or_answered_after_off(self):
        client = self.open()
        client.put('/api/preferences/verse', json={'on': True})
        self.assertIn('poem', client.get('/api/daily').json())
        client.put('/api/preferences/verse', json={'on': False})
        self.poem.reset_mock()
        for response in (client.get('/api/daily'), client.post('/api/daily/refresh', json={}), self.open().get('/api/daily')):
            self.assertNotIn('poem', response.json())
        self.poem.assert_not_called()
        self.assertNotIn('ganjoor', (self.root / 'reading-cache.json').read_text(encoding='utf-8'))

    def test_no_stray_request_switches_it_on(self):
        client = self.open()
        url = '/api/preferences/verse'
        self.assertEqual(client.put(url, json={'on': True}, headers={'Origin': 'https://example.com'}).status_code, 403)
        for response in (client.put(url, content='{"on": true}', headers={'Content-Type': 'text/plain'}),
                         client.put(url, json=[True]), client.put(url, json={'on': 1}), client.post(url, json={'on': True})):
            self.assertGreaterEqual(response.status_code, 400)
        self.assertEqual(client.get(url).json(), {'on': False})

    def test_a_path_cannot_change_the_host(self):
        for path in ('//example.com', '/\\example.com', '/x@example.com', 'https://example.com', '/a b', '/a\nb',
                     '/a\tb', '/a:81', '', None, ['/a']):
            with self.subTest(path=path), self.assertRaises(ValueError):
                parse_poem(verse.PAYLOAD | {'fullUrl': path}, 'حافظ')

    def test_a_very_long_couplet_is_cut(self):
        long = [{'vOrder': 1, 'text': 'x' * 5000}, {'vOrder': 2, 'text': 'y' * 5000}]
        self.assertEqual(len(parse_poem(verse.PAYLOAD | {'verses': long}, 'حافظ')['text']), 3000)


if __name__ == '__main__':
    unittest.main()
