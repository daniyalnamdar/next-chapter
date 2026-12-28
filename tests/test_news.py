import json
import tempfile
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch
from xml.sax.saxutils import escape

from fastapi.testclient import TestClient
from next_chapter.jobs import role
from next_chapter.web.app import create_app
from next_chapter.daily.daily import (AI_FEEDS, CONTENT, FEED_ACCEPT, FEED_LIMIT, GENERAL_FEEDS, NO_ROLE, TOP_URL, NewsCache,
                                      choose_sources, news_sources)
from next_chapter.jobs.location import folded
from test_role import AI


RSS_URL = 'https://example.com/rss'
ATOM_URL = 'https://example.com/atom'
FIRST = 'UC' + 'a' * 22
SECOND = 'UC' + 'b' * 22
THIRD = 'UC' + 'c' * 22


def video_feed_url(channel_id):
    return f'https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}'


def rss(*entries, prefix=''):
    items = ''.join(f'<item><title>{escape(title)}</title><link>https://example.com/{index}</link>'
                    f'<pubDate>{published}</pubDate></item>'
                    for index, (title, published) in enumerate(entries))
    return f'{prefix}<rss version="2.0"><channel>{items}</channel></rss>'.encode()


def atom(*entries):
    items = ''.join(f'<entry>{entry}</entry>' for entry in entries)
    return ('<feed xmlns="http://www.w3.org/2005/Atom" '
            'xmlns:yt="http://www.youtube.com/xml/schemas/2015">' + items + '</feed>').encode()


def video(video_id, published, *, link='https://untrusted.example/watch'):
    return (f'<yt:videoId>{video_id}</yt:videoId><title>Video {video_id}</title>'
            f'<published>{published}</published><link rel="alternate" href="{link}"/>')


class NewsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'news-cache.json'
        self.sources = self.root / 'news-sources.json'
        self.day = date(2026, 12, 24)
        self.calls = []
        self.post_date = '2026-12-22T10:00:00Z'
        self.config = dict(top={'count': 2}, feeds=[
            dict(name='RSS Blog', topic='PHP', url=RSS_URL),
            dict(name='Atom Blog', topic='Symfony', url=ATOM_URL),
        ], channels=[
            dict(name='First', id=FIRST, group='Software', quick=False),
            dict(name='Second', id=SECOND, group='PHP and Symfony', quick=True),
        ])
        self.configure()
        self.payloads = {
            TOP_URL: self.headlines(self.hit('Original top story', 5)),
            RSS_URL: rss(('RSS post', 'Tue, 22 Dec 2026 10:00:00 +0000')),
            ATOM_URL: atom(),
            video_feed_url(FIRST): atom(video('a' * 11, self.post_date)),
            video_feed_url(SECOND): atom(video('b' * 11, self.post_date)),
        }

    def configure(self):
        self.sources.write_text(json.dumps(self.config), encoding='utf-8')

    def hit(self, title, points, **fields):
        return dict(title=title, points=points, created_at=self.post_date, num_comments=7,
                    url='https://www.example.com/story', objectID='123') | fields

    def headlines(self, *hits):
        return json.dumps({'hits': hits}).encode()

    def fetch(self, url, **kwargs):
        self.calls.append((url, kwargs))
        value = self.payloads[url]
        if value is None:
            raise HTTPError(url, 503, 'Unavailable', {}, None)
        return value

    def cache(self):
        return NewsCache(self.path, fetcher=self.fetch, sources_path=self.sources)

    def test_top_stories_sort_count_link_and_discussion(self):
        self.config['top']['count'] = 3
        self.configure()
        self.payloads[TOP_URL] = self.headlines(
            self.hit('Low', 1), self.hit(' High\n points  ', 200, url=None, objectID='998'),
            self.hit('Unsafe', 400, url='javascript:alert(1)'),
            self.hit('No discussion', 80, objectID='12#bad'),
            self.hit('x' * 310, 100, objectID='765'),
            self.hit('Bad date', 450, created_at='unreadable'),
        )
        items = self.cache().get(today=self.day)['sections']['top']['items']
        self.assertEqual([item['title'] for item in items], ['High points', 'x' * 300, 'No discussion'])
        self.assertEqual(items[0]['url'], 'https://news.ycombinator.com/item?id=998')
        self.assertEqual(items[0]['discussion'], items[0]['url'])
        self.assertEqual(items[0]['source'], 'Hacker News')
        self.assertEqual(items[1]['source'], 'example.com')
        self.assertEqual(items[1]['comments'], 7)
        self.assertIsNone(items[2]['discussion'])
        self.assertIn((TOP_URL, {'accept': 'application/json', 'timeout': 8}), self.calls)

    def test_rss_and_atom_normalize_dates_and_keep_three_newest_per_feed(self):
        self.payloads[RSS_URL] = rss(
            ('Old', 'Sun, 01 Nov 2026 10:00:00 GMT'), ('Fourth', 'Sun, 20 Dec 2026 10:00:00 GMT'),
            ('Newest', 'Wed, 23 Dec 2026 10:00:00 +0300'), ('Wrong date', '?'),
            ('Third', 'Mon, 21 Dec 2026 10:00:00 GMT'), ('Second', 'Tue, 22 Dec 2026 10:00:00 GMT'),
        )
        self.payloads[ATOM_URL] = atom(
            '<title>Atom post</title><link rel="self" href="https://example.com/feed"/>'
            '<link href="https://example.com/atom-post"/><updated>2026-12-23T10:00:00Z</updated>',
            '<title>Skip</title><link rel="alternate" href="https://example.com/skip"/>'
            '<published>not a date</published>',
        )
        items = self.cache().get(today=self.day)['sections']['stack']['items']
        self.assertEqual([item['title'] for item in items], ['Atom post', 'Newest', 'Second', 'Third'])
        self.assertEqual(items[1]['published'], '2026-12-23T07:00:00+00:00')
        for item in items:
            self.assertEqual(set(item), {'title', 'url', 'source', 'topic', 'published'})
        self.assertEqual(items[0]['url'], 'https://example.com/atom-post')
        self.assertEqual(items[0]['topic'], 'Symfony')
        self.assertIn((RSS_URL, {'accept': FEED_ACCEPT, 'timeout': 8}), self.calls)

    def test_a_post_that_two_feeds_list_is_shown_once(self):
        def entry(title, link, hour):
            return (f'<title>{title}</title><link href="https://example.com/{link}"/>'
                    f'<published>2026-12-22T{hour:02}:00:00Z</published>')

        self.payloads[RSS_URL] = rss(*((title, f'Tue, 22 Dec 2026 {hour:02}:00:00 +0000')
                                       for title, hour in (('Shared', 12), ('Own', 11), ('Older', 7), ('Fourth', 6))))
        # Links 0 to 3 are the first feed's. It takes three of them, so its fourth is still the second feed's to show.
        self.payloads[ATOM_URL] = atom(entry('Shared copy', 0, 12), entry('C', 'c', 10), entry('C twice', 'c', 10),
                                       entry('D', 'd', 9), entry('Fourth copy', 3, 6))
        section = self.cache().get(today=self.day)['sections']['stack']
        self.assertEqual([(item['title'], item['source']) for item in section['items']],
                         [('Shared', 'RSS Blog'), ('Own', 'RSS Blog'), ('C', 'Atom Blog'), ('D', 'Atom Blog'),
                          ('Older', 'RSS Blog'), ('Fourth copy', 'Atom Blog')])

    def test_the_page_fetches_two_ai_feeds_once_a_role_is_chosen(self):
        _, feeds, _ = news_sources(CONTENT / 'news-sources.json')
        ai = [row['url'] for row in feeds if row['topic'] == 'AI']
        for role_id, expected in (('backend', ai[:2]), ('', [])):
            urls = []

            def fetch(url, **_):
                urls.append(url)
                return atom()

            NewsCache(self.root / f'cache-{role_id}.json', fetch).get(lambda: dict(role=role_id, technologies=[]))
            with self.subTest(role=role_id):
                self.assertEqual(sorted(set(urls) & set(ai)), sorted(expected))

    def test_doctype_is_refused_in_prolog_only(self):
        malicious = rss(('Blocked', 'Tue, 22 Dec 2026 10:00:00 GMT'),
                        prefix='<?xml version="1.0"?><!-- lead --><!DOCTYPE rss []>')
        self.payloads[RSS_URL] = malicious.decode().encode('utf-16')
        self.payloads[ATOM_URL] = atom(
            '<title>HTML <![CDATA[<!DOCTYPE html>]]></title><link href="https://example.com/html"/>'
            '<published>2026-12-22T18:00:00Z</published><content><![CDATA[<!DOCTYPE html>]]></content>',
        )
        section = self.cache().get(today=self.day)['sections']['stack']
        self.assertEqual([item['title'] for item in section['items']], ['HTML <!DOCTYPE html>'])
        self.assertIsNone(section['error'])

    def test_long_prolog_is_read_and_a_doctype_after_it_is_refused(self):
        comments = '<!-- a -->' * 2000
        self.payloads[RSS_URL] = rss(('After comments', 'Tue, 22 Dec 2026 10:00:00 GMT'), prefix=comments)
        cache = self.cache()
        section = cache.get(today=self.day)['sections']['stack']
        self.assertEqual([item['title'] for item in section['items']], ['After comments'])
        self.payloads[RSS_URL] = rss(('Blocked', 'Wed, 23 Dec 2026 10:00:00 GMT'),
                                     prefix=comments + '<!DOCTYPE rss []>')
        section = cache.get(today=self.day, force=True)['sections']['stack']
        self.assertEqual([item['title'] for item in section['items']], ['After comments'])
        self.assertEqual(section['note'], '1 of the 2 feeds did not answer. Try Refresh later.')

    def test_video_ids_short_flags_and_channel_metadata(self):
        self.payloads[video_feed_url(FIRST)] = atom(
            video('c' * 11, '2026-12-20T10:00:00Z'),
            video('d' * 11, '2026-12-23T10:00:00Z', link='https://www.youtube.com/shorts/example'),
            video('e' * 11, '2026-12-21T10:00:00Z'),
            video('bad?videoid', '2026-12-24T10:00:00Z'),
        )
        section = self.cache().get(today=self.day)['sections']['watch']
        items = section['items']
        self.assertEqual([item['title'] for item in items], ['Video ' + char * 11 for char in 'dbe'])
        self.assertEqual(items[0]['url'], 'https://www.youtube.com/watch?v=' + 'd' * 11)
        self.assertEqual(items[0]['thumbnail'], 'https://i.ytimg.com/vi/' + 'd' * 11 + '/mqdefault.jpg')
        self.assertTrue(items[0]['short'])
        self.assertFalse(items[0]['quick'])
        self.assertTrue(items[1]['quick'])
        self.assertEqual(items[1]['group'], 'PHP and Symfony')
        self.assertEqual([channel['name'] for channel in section['channels']], ['First', 'Second'])

    def test_total_video_outage_still_lists_channels(self):
        self.payloads[video_feed_url(FIRST)] = self.payloads[video_feed_url(SECOND)] = None
        section = self.cache().get(today=self.day)['sections']['watch']
        self.assertEqual(section['items'], [])
        self.assertEqual(section['channels'][0], dict(
            name='First', group='Software', url=f'https://www.youtube.com/channel/{FIRST}/videos'))
        self.assertEqual(section['error'], 'Videos could not be loaded. Try Refresh later.')
        self.assertIsNone(section['note'])

    def test_partial_video_outage_retains_only_recent_items_from_failed_channel(self):
        self.payloads[video_feed_url(FIRST)] = atom(
            video('a' * 11, self.post_date), video('c' * 11, '2026-11-24T10:00:00Z'))
        cache = self.cache()
        initial = cache.get(today=self.day)['sections']['watch']
        self.assertEqual(len(initial['items']), 3)
        self.assertIsNone(initial['note'])
        self.payloads[video_feed_url(FIRST)] = None
        self.payloads[video_feed_url(SECOND)] = atom(video('z' * 11, '2026-12-24T10:00:00Z'))
        section = cache.get(today=self.day + timedelta(days=1))['sections']['watch']
        self.assertEqual([item['title'] for item in section['items']], ['Video ' + char * 11 for char in 'za'])
        self.assertIsNone(section['error'])
        self.assertEqual(section['note'], 'YouTube did not answer for 1 of the 2 channels. Try Refresh later.')

    def test_bad_sources_are_skipped_and_broken_file_is_reloaded_on_refresh(self):
        cache = self.cache()
        self.sources.write_text('{broken', encoding='utf-8')
        with self.assertLogs('next_chapter.daily.daily', 'WARNING'):
            sections = cache.get(today=self.day)['sections']
        self.assertTrue(all(section['items'] == [] for section in sections.values()))
        self.assertEqual(self.calls, [])
        self.config['feeds'].append(dict(name='Bad', topic='PHP', url='http://example.com/insecure'))
        self.config['channels'].append(dict(name='Bad', id='not-an-id', group='Software', quick=True))
        self.config['channels'].append(dict(name='Bad quick', id='UC' + 'd' * 22, group='Software', quick='yes'))
        self.config['channels'].append(dict(name='No quick', id=THIRD, group='Software'))
        self.payloads[video_feed_url(THIRD)] = atom(video('q' * 11, self.post_date))
        self.configure()
        sections = cache.get(today=self.day, force=True)['sections']
        self.assertEqual([channel['name'] for channel in sections['watch']['channels']],
                         ['First', 'Second', 'No quick'])
        self.assertEqual([item['quick'] for item in sections['watch']['items'] if item['channel'] == 'No quick'],
                         [False])
        self.assertEqual(len(self.calls), 6)

    def test_a_row_with_broken_roles_or_technologies_is_skipped(self):
        good = {name: list(self.config[name]) for name in ('feeds', 'channels')}
        for field in ('roles', 'technologies'):
            for broken in ('backend', None, {'backend': True}, ['backend', 7], ['backend', ' ']):
                with self.subTest(field=field, broken=broken):
                    self.config['feeds'] = [good['feeds'][0] | {'name': 'Broken', field: broken}, *good['feeds']]
                    self.config['channels'] = [good['channels'][0] | {'name': 'Broken', field: broken}, *good['channels']]
                    self.configure()
                    self.assertEqual(news_sources(self.sources), (2, good['feeds'], good['channels']))

    def test_all_sources_failing_keeps_its_section_while_other_sections_update(self):
        previous = self.cache().get(today=self.day)
        previous['sections']['stack']['fetched_at'] = datetime(2026, 12, 23, 12).astimezone().isoformat()
        self.path.write_text(json.dumps(previous), encoding='utf-8')
        self.payloads[RSS_URL] = self.payloads[ATOM_URL] = None
        self.payloads[TOP_URL] = self.headlines(self.hit('Updated top', 10))
        self.payloads[video_feed_url(FIRST)] = atom(video('z' * 11, self.post_date))
        sections = self.cache().get(today=self.day + timedelta(days=1))['sections']
        self.assertEqual(sections['stack']['items'], previous['sections']['stack']['items'])
        self.assertEqual(sections['stack']['fetched_at'], previous['sections']['stack']['fetched_at'])
        self.assertEqual(sections['stack']['error'], 'Posts could not be refreshed. Showing the ones saved on 23 Dec.')
        self.assertEqual(sections['top']['items'][0]['title'], 'Updated top')
        self.assertTrue(any(i['title'] == 'Video ' + 'z' * 11 for i in sections['watch']['items']))
        self.assertIsNone(sections['top']['error'])
        self.assertIsNone(sections['watch']['error'])
        self.assertTrue(all(section['note'] is None for section in previous['sections'].values()))
        self.assertIsNone(sections['stack']['note'])

    def test_partial_stack_outage_keeps_failed_feed_without_error(self):
        cache = self.cache()
        cache.get(today=self.day)
        self.payloads[RSS_URL] = None
        self.payloads[ATOM_URL] = atom(
            '<title>Fresh</title><link href="https://example.com/fresh"/>'
            '<published>2026-12-23T11:00:00Z</published>')
        section = cache.get(today=self.day, force=True)['sections']['stack']
        self.assertEqual([item['title'] for item in section['items']], ['Fresh', 'RSS post'])
        self.assertIsNone(section['error'])
        self.assertEqual(section['note'], '1 of the 2 feeds did not answer. Try Refresh later.')

    def test_old_shape_refetched_once_per_day_and_force_refreshes(self):
        self.path.write_text(json.dumps(dict(articles=[], attempted_date=self.day.isoformat())), encoding='utf-8')
        result = self.cache().get(today=self.day)
        self.assertEqual(set(result), {'sections', 'fetched_at', 'attempted_date', 'chosen_for'})
        self.assertEqual(result['attempted_date'], self.day.isoformat())
        self.assertEqual(result, self.cache().get(today=self.day))
        self.assertEqual(len(self.calls), 5)
        self.cache().get(today=self.day, force=True)
        self.assertEqual(len(self.calls), 10)
        self.cache().get(today=self.day + timedelta(days=1))
        self.assertEqual(len(self.calls), 15)

    def test_cache_write_failure_still_caches_in_memory(self):
        cache = self.cache()
        with patch('next_chapter.daily.daily.write_json', side_effect=OSError('read-only folder')), self.assertLogs('next_chapter.daily.daily', 'WARNING'):
            self.assertEqual(cache.get(today=self.day), cache.get(today=self.day))
        self.assertEqual(len(self.calls), 5)

    def test_news_endpoints_and_image_csp(self):
        with patch('next_chapter.web.app.NewsCache', return_value=self.cache()):
            client = TestClient(create_app(self.root / 'tracker.sqlite3'), base_url='http://localhost', follow_redirects=False)
        response = client.get('/')
        directives = response.headers['Content-Security-Policy'].split('; ')
        self.assertIn("img-src 'self' https://i.ytimg.com", directives)
        self.assertEqual(len([part for part in directives if part.startswith('img-src')]), 1)
        result = client.get('/api/news').json()
        self.assertEqual(set(result), {'sections', 'fetched_at', 'attempted_date', 'chosen_for'})
        self.assertEqual(client.get('/api/news').json(), result)
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(client.post('/api/news/refresh', json={}).status_code, 200)
        self.assertEqual(len(self.calls), 10)

    def test_a_change_of_role_or_technologies_fetches_again_on_the_same_day(self):
        self.config['feeds'][0]['technologies'] = ['PHP']
        self.config['feeds'][1]['roles'] = ['devops']
        self.config['channels'][0]['technologies'] = ['PHP']
        self.config['channels'][1]['roles'] = ['devops']
        self.configure()
        self.payloads[ATOM_URL] = atom('<title>Atom post</title><link href="https://example.com/atom-post"/>'
                                       f'<published>{self.post_date}</published>')

        def shown(cache, **stored):
            sections = cache.get(lambda: stored, today=self.day)['sections']
            return ([item['title'] for item in sections['stack']['items']],
                    [item['channel'] for item in sections['watch']['items']],
                    [channel['name'] for channel in sections['watch']['channels']])

        cache = self.cache()
        php = (['RSS post'], ['First'], ['First'])
        self.assertEqual(shown(cache, role='backend', technologies=['PHP'], years=1), php)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(shown(cache, role='backend', technologies=['PHP'], years=2), php)
        self.assertEqual(shown(self.cache(), role='backend', technologies=['PHP']), php)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(shown(cache, role='backend', technologies=[]), ([], [], []))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(shown(cache, role='devops', technologies=[]), (['Atom post'], ['Second'], ['Second']))
        self.assertEqual(len(self.calls), 7)

    def test_a_failed_fetch_after_a_change_shows_nothing_of_the_old_sources(self):
        self.config['feeds'][0]['technologies'] = ['PHP']
        self.config['feeds'][1]['roles'] = ['devops']
        self.configure()
        cache = self.cache()
        cache.get(lambda: dict(role='', technologies=['PHP']), today=self.day)
        self.payloads[ATOM_URL] = None
        section = cache.get(lambda: dict(role='devops', technologies=[]), today=self.day)['sections']['stack']
        self.assertEqual(section['items'], [])
        self.assertEqual(section['error'], 'Posts could not be loaded. Try Refresh later.')

    def test_the_role_is_read_while_the_news_is_locked(self):
        cache, locked = self.cache(), []

        def read_role(_conn):
            locked.append(cache.lock.locked())
            return NO_ROLE

        with patch('next_chapter.web.app.NewsCache', return_value=cache), patch('next_chapter.web.app.read_role', read_role):
            client = TestClient(create_app(self.root / 'tracker.sqlite3'), base_url='http://localhost', follow_redirects=False)
            client.get('/api/news')
            client.post('/api/news/refresh', json={})
        self.assertEqual(locked, [True, True])

    def test_news_follows_the_role_that_is_saved_through_the_routes(self):
        now = datetime.now(timezone.utc).isoformat()
        self.config['feeds'] = [dict(name='Atom Blog', topic='Kubernetes', url=ATOM_URL, technologies=['Kubernetes'])]
        self.config['channels'][1]['roles'] = ['devops']
        self.configure()
        self.payloads[ATOM_URL] = atom('<title>Atom post</title><link href="https://example.com/atom-post"/>'
                                       f'<published>{now}</published>')
        self.payloads[video_feed_url(FIRST)] = atom()
        self.payloads[video_feed_url(SECOND)] = atom(video('b' * 11, now))
        with patch('next_chapter.web.app.NewsCache', return_value=self.cache()):
            client = TestClient(create_app(self.root / 'tracker.sqlite3'), base_url='http://localhost', follow_redirects=False)
        sections = client.get('/api/news').json()['sections']
        self.assertEqual(sections['stack']['items'], [])
        self.assertEqual([channel['name'] for channel in sections['watch']['channels']], ['First'])
        stored = dict(role='devops', technologies=['kubernetes'], years=5, level='senior')
        self.assertEqual(client.put('/api/role', json=stored).status_code, 200)
        for answer in (client.get('/api/news'), client.post('/api/news/refresh', json={})):
            sections = answer.json()['sections']
            self.assertEqual([item['title'] for item in sections['stack']['items']], ['Atom post'])
            self.assertEqual([item['channel'] for item in sections['watch']['items']], ['Second'])
            self.assertEqual([channel['name'] for channel in sections['watch']['channels']], ['Second', 'First'])


class SourceChoiceTest(unittest.TestCase):
    ROWS = [
        dict(name='General'),
        dict(name='Empty lists', roles=[], technologies=[]),
        dict(name='Data', roles=['data']),
        dict(name='DevOps', roles=['devops', 'backend']),
        dict(name='Kubernetes', roles=['devops'], technologies=['Kubernetes', 'K8s']),
        dict(name='Go', technologies=['Go', 'Golang']),
        dict(name='Go and Kubernetes', technologies=['Go', 'Kubernetes']),
        dict(name='Rust', technologies=['Rust']),
    ]

    def names(self, role_id, *technologies, limit=8, general_places=0, rows=ROWS):
        chosen = choose_sources(rows, dict(role=role_id, technologies=list(technologies)), limit, general_places)
        return [row['name'] for row in chosen]

    def test_technologies_in_the_users_order_then_role_then_general_rows(self):
        self.assertEqual(self.names('devops', 'Go', 'Kubernetes'),
                         ['Go', 'Go and Kubernetes', 'Kubernetes', 'DevOps', 'General', 'Empty lists'])
        self.assertEqual(self.names('devops', 'Kubernetes', 'Go'),
                         ['Kubernetes', 'Go and Kubernetes', 'Go', 'DevOps', 'General', 'Empty lists'])

    def test_case_and_other_spellings_do_not_matter(self):
        self.assertEqual(self.names('', 'GOLANG', 'k8S'), ['Go', 'Kubernetes', 'General', 'Empty lists'])
        for written, listed in (('İOS', 'iOS'), ('ios', 'İOS')):
            self.assertEqual(self.names('', written, rows=[dict(name='Apple', technologies=[listed])]), ['Apple'])

    def test_without_a_role_that_has_rows_technologies_and_general_rows_remain(self):
        for role_id in ('', 'astronaut', 'mobile'):
            with self.subTest(role=role_id):
                self.assertEqual(self.names(role_id), ['General', 'Empty lists'])
                self.assertEqual(self.names(role_id, 'Rust', 'COBOL'), ['Rust', 'General', 'Empty lists'])

    def test_the_limit_keeps_the_first_rows(self):
        self.assertEqual(self.names('devops', 'Go', 'Kubernetes', limit=4),
                         ['Go', 'Go and Kubernetes', 'Kubernetes', 'DevOps'])

    def test_the_last_places_are_kept_for_general_rows(self):
        wanted = ('devops', 'Go', 'Kubernetes')
        self.assertEqual(self.names(*wanted, limit=4, general_places=2), ['Go', 'Go and Kubernetes', 'General', 'Empty lists'])
        self.assertEqual(self.names(*wanted, limit=4, general_places=2, rows=self.ROWS[1:]),
                         ['Go', 'Go and Kubernetes', 'Kubernetes', 'Empty lists'])
        self.assertEqual(self.names(*wanted, limit=4, general_places=2, rows=self.ROWS[2:]),
                         ['Go', 'Go and Kubernetes', 'Kubernetes', 'DevOps'])
        self.assertEqual(self.names('data', limit=4, general_places=2), ['Data', 'General', 'Empty lists'])

    def test_the_page_uses_eight_feeds_two_of_them_general_and_eleven_channels(self):
        def used(own, general):
            tagged = [dict(technologies=['Go'])] * own + [{}] * general
            urls = []

            def fetch(url, **_):
                urls.append(url)
                return atom()

            with tempfile.TemporaryDirectory() as folder:
                sources = Path(folder) / 'news-sources.json'
                sources.write_text(json.dumps(dict(
                    feeds=[dict(name=f'Feed {n}', topic='Go', url=f'https://example.com/{n:02}', **extra)
                           for n, extra in enumerate(tagged)],
                    channels=[dict(name=f'Channel {n}', id=f'UC{n:022}', group='Go', **extra)
                              for n, extra in enumerate(tagged)],
                )), encoding='utf-8')
                sections = NewsCache(Path(folder) / 'cache.json', fetch, sources_path=sources).get(
                    lambda: dict(role='', technologies=['Go']))['sections']
            return (sorted(int(url[-2:]) for url in urls if 'example.com' in url),
                    [int(channel['name'].split()[1]) for channel in sections['watch']['channels']])

        self.assertEqual(used(own=12, general=3), ([0, 1, 2, 3, 4, 5, 12, 13], list(range(11))))
        self.assertEqual(used(own=12, general=0), (list(range(8)), list(range(11))))
        self.assertEqual(used(own=0, general=12), (list(range(8)), list(range(11))))


class ShippedSourcesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads((CONTENT / 'news-sources.json').read_text(encoding='utf-8'))
        cls.count, cls.feeds, cls.channels = news_sources(CONTENT / 'news-sources.json')
        cls.roles = json.loads(role.CONTENT_PATH.read_text(encoding='utf-8'))

    def test_every_row_is_valid_and_unique(self):
        self.assertEqual((self.count, self.feeds, self.channels),
                         (self.raw['top']['count'], self.raw['feeds'], self.raw['channels']))
        for rows, address in ((self.feeds, 'url'), (self.channels, 'id')):
            for field in ('name', address):
                self.assertEqual([value for value, times in Counter(row[field] for row in rows).items() if times > 1], [])

    def posts(self, role_id, *technologies):
        chosen = choose_sources(self.feeds, dict(role=role_id, technologies=list(technologies)),
                                FEED_LIMIT, GENERAL_FEEDS, AI_FEEDS)
        return [row['name'] for row in chosen]

    def test_the_four_ai_feeds_are_in_the_file(self):
        self.assertEqual([(row['name'], row['url']) for row in self.feeds if row['topic'] == 'AI'], [
            ('OpenAI News', 'https://openai.com/news/rss.xml'),
            ('Google AI Blog', 'https://blog.google/technology/ai/rss/'),
            ("Simon Willison's Weblog", 'https://simonwillison.net/atom/everything/'),
            ('GitHub Blog, AI and ML', 'https://github.blog/ai-and-ml/feed/')])

    def test_what_five_users_get(self):
        general = ['Stack Overflow Blog', 'GitHub Blog', 'Martin Fowler', 'The Pragmatic Engineer']
        openai, google, simon, github = [row['name'] for row in self.feeds if row['topic'] == 'AI']
        # Many technologies: four of their own, two general and two AI.
        self.assertEqual(self.posts('backend', 'PHP', 'Laravel', 'Python', 'PostgreSQL', 'Docker', 'AWS'),
                         ['PHP.net', 'The PHP Foundation', 'Laravel News', 'Python Insider', *general[:2], openai, google])
        # One technology, and a role only: general feeds fill what is free.
        self.assertEqual(self.posts('data', 'dbt'),
                         ['dbt Developer Blog', 'Data Engineering Weekly', *general, openai, google])
        self.assertEqual(self.posts('backend'), ['Docker Blog', 'AWS Architecture Blog', *general, openai, google])
        # AI picked: two AI feeds are their own, and the AI places go to the two that are not.
        self.assertEqual(self.posts('backend', 'AI'),
                         [openai, google, 'Docker Blog', 'AWS Architecture Blog', *general[:2], simon, github])
        # No role: as before.
        self.assertEqual(self.posts(''), general)

    def test_ai_places_that_are_not_needed_go_back_to_the_users_own(self):
        openai, google, simon, github = [row['name'] for row in self.feeds if row['topic'] == 'AI']
        self.assertEqual(self.posts('backend', 'LLM', 'AI', 'GitHub Copilot'),
                         [openai, simon, google, github, 'Docker Blog', 'AWS Architecture Blog',
                          'Stack Overflow Blog', 'GitHub Blog'])
        # The fourth AI feed is the user's next own one, so it takes no kept place from the role feed behind it.
        self.assertEqual(self.posts('backend', 'LLM', 'AI', 'Docker', 'GitHub Copilot'),
                         [openai, simon, google, 'Docker Blog', github, 'AWS Architecture Blog',
                          'Stack Overflow Blog', 'GitHub Blog'])

    def test_every_user_with_a_role_gets_ai_feeds_and_no_feed_twice(self):
        ai = {row['name'] for row in self.feeds if row['topic'] == 'AI'}
        for entry in self.roles:
            for technologies in ([], entry['technologies'], AI, *([name] for name in AI)):
                chosen = self.posts(entry['id'], *technologies)
                with self.subTest(role=entry['id'], technologies=technologies[:2]):
                    self.assertEqual(len(chosen), len(set(chosen)))
                    self.assertGreaterEqual(len(ai & set(chosen)), 2)
                    self.assertLessEqual(len(chosen), FEED_LIMIT)

    def test_an_ai_feed_for_nobody_in_particular_is_not_shown_twice(self):
        rows = [dict(name='Plain AI', topic='AI'), dict(name='General', topic='Software')]
        for role_id, expected in (('backend', ['General', 'Plain AI']), ('', ['Plain AI', 'General'])):
            chosen = choose_sources(rows, dict(role=role_id, technologies=[]), 8, 2, 2)
            self.assertEqual([row['name'] for row in chosen], expected)

    def test_which_rows_stay_when_an_ai_feed_is_for_everyone(self):
        rows = [dict(name=f'Own {n}', technologies=['Go']) for n in range(6)] + [
            dict(name='AI for all', topic='AI'), dict(name='AI', topic='AI', technologies=['LLM']), dict(name='General')]

        def names(limit):
            chosen = choose_sources(rows, dict(role='backend', technologies=['Go']), limit, 2, 2)
            return [row['name'] for row in chosen]

        self.assertEqual(names(8), ['Own 0', 'Own 1', 'Own 2', 'Own 3', 'Own 4', 'General', 'AI for all', 'AI'])
        # Too small for both kinds of kept places: the general one gives way first.
        self.assertEqual(names(3), ['General', 'AI for all', 'AI'])
        self.assertEqual(names(2), ['AI for all', 'AI'])

    def test_every_role_id_exists(self):
        used = {role_id for row in self.feeds + self.channels for role_id in row.get('roles', [])}
        self.assertLessEqual(used, {entry['id'] for entry in self.roles})

    def test_every_role_has_sources_of_its_own(self):
        for entry in self.roles:
            shipped = set(map(folded, entry['technologies']))
            feeds = [row['name'] for row in self.feeds if entry['id'] in row.get('roles', [])
                     or shipped & set(map(folded, row.get('technologies', [])))]
            channels = [row['name'] for row in self.channels if entry['id'] in row.get('roles', [])]
            with self.subTest(role=entry['id'], feeds=feeds, channels=channels):
                self.assertGreaterEqual(len(feeds), 3)
                self.assertGreaterEqual(len(channels), 2)

    def test_a_mobile_developer_gets_no_server_channel(self):
        mobile = role.preset('mobile')
        chosen = choose_sources(self.channels, dict(role='mobile', technologies=mobile['technologies']), 11)
        self.assertEqual({row['group'] for row in chosen}, {'Mobile', 'Software', 'System design and interviews'})

    def test_spring_boot_is_found_with_and_without_a_space(self):
        for written in ('Spring Boot', 'SpringBoot'):
            chosen = choose_sources(self.channels, dict(role='', technologies=[written]), 11)
            self.assertEqual(chosen[0]['name'], 'Spring Developer')

    def test_an_empty_role_has_general_sources(self):
        nobody = dict(role='', technologies=[])
        self.assertGreaterEqual(len(choose_sources(self.feeds, nobody, 8)), 3)
        self.assertGreaterEqual(len(choose_sources(self.channels, nobody, 11)), 3)

    def test_no_technology_has_more_than_two_feeds(self):
        times = Counter(name for row in self.feeds for name in set(map(folded, row.get('technologies', []))))
        self.assertEqual({name: number for name, number in times.items() if number > 2}, {})
