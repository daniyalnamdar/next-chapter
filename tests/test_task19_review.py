"""Independent offline checks for Task 19; no app, feed or AI calls."""
import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from next_chapter.daily import daily
from next_chapter.jobs import criteria, role
from next_chapter import prep
from next_chapter.calendar_connection import validate_feed_url


def before_choice():
    # The previous selection rule, retained as a reference without requiring the local Git history.
    def choose(rows, stored, limit, general_places=0):
        matches = [entry for wanted in stored['technologies'] for entry in rows
                   if daily.location.folded(wanted) in map(daily.location.folded, entry.get('technologies', []))]
        matches += [entry for entry in rows if stored['role'] in entry.get('roles', [])]
        own = []
        for entry in matches:
            if entry not in own:
                own.append(entry)
        general = [entry for entry in rows if not entry.get('roles') and not entry.get('technologies')]
        return (own[:limit - min(general_places, len(general))] + general)[:limit]
    return choose


def row(name, **fields):
    return {'name': name, **fields}


def names(rows):
    return [entry['name'] for entry in rows]


class ChoiceReviewTests(unittest.TestCase):
    def setUp(self):
        self.old = before_choice()
        _, self.feeds, self.channels = daily.news_sources(daily.CONTENT / 'news-sources.json')
        self.roles = list(role.presets().values())
        self.general = [row(f'G{n}') for n in range(4)]
        self.ai = [row(f'A{n}', topic='AI', technologies=[f'AI{n}']) for n in range(4)]

    def choose(self, rows, technologies=(), limit=8, general=2, ai=2, role_id='backend'):
        return daily.choose_sources(rows, {'role': role_id, 'technologies': list(technologies)}, limit, general, ai)

    def test_exact_four_five_six_and_many_own_feeds(self):
        for count in (4, 5, 6, 10):
            own = [row(f'O{n}', technologies=['Tool']) for n in range(count)]
            with self.subTest(own=count):
                self.assertEqual(names(self.choose(own + self.general + self.ai, ['Tool'])),
                                 ['O0', 'O1', 'O2', 'O3', 'G0', 'G1', 'A0', 'A1'])

    def test_unused_places_keep_all_possible_general_feeds(self):
        for count in range(5):
            own = [row(f'O{n}', technologies=['Tool']) for n in range(count)]
            result = self.choose(own + self.general + self.ai, ['Tool'])
            with self.subTest(own=count):
                self.assertEqual(names(result), names(own + self.general[:min(4, 6 - count)] + self.ai[:2]))

    def test_one_and_all_four_ai_feeds_are_own(self):
        self.assertEqual(names(self.choose(self.general + self.ai, ['AI2'])),
                         ['A2', 'G0', 'G1', 'G2', 'G3', 'A0', 'A1'])
        self.assertEqual(names(self.choose(self.general + self.ai, ['AI2', 'AI0', 'AI3', 'AI1'])),
                         ['A2', 'A0', 'A3', 'A1', 'G0', 'G1', 'G2', 'G3'])

    def test_fewer_ai_and_general_rows_release_the_places(self):
        own = [row(f'O{n}', technologies=['Tool']) for n in range(10)]
        for ai_count in (0, 1, 2):
            for general_count in (0, 1, 2):
                expected = own[:8 - ai_count - general_count] + self.general[:general_count] + self.ai[:ai_count]
                with self.subTest(ai=ai_count, general=general_count):
                    self.assertEqual(self.choose(own + self.general[:general_count] + self.ai[:ai_count], ['Tool']), expected)

    def test_a_limit_smaller_than_reserved_places_is_still_a_limit(self):
        for limit in (0, 1, 2, 3):
            result = self.choose(self.general + self.ai, limit=limit)
            with self.subTest(limit=limit, selected=names(result)):
                self.assertLessEqual(len(result), limit)
                self.assertEqual(len(names(result)), len(set(names(result))))

    def test_general_ai_rows_do_not_leave_free_places_while_own_feeds_wait(self):
        own = [row(f'O{n}', technologies=['Tool']) for n in range(10)]
        for general_ai_count in (1, 2):
            ai = [item | {'technologies': []} for item in self.ai[:general_ai_count]] + self.ai[general_ai_count:]
            result = self.choose(own + ai, ['Tool'])
            with self.subTest(general_ai=general_ai_count, selected=names(result)):
                self.assertEqual(len(result), 8)
                self.assertEqual(len(result), len(set(names(result))))

    def test_no_role_and_channels_are_identical_to_before(self):
        for entry in self.roles:
            for technologies in ([], entry['technologies'], role.AI_TECHNOLOGIES,
                                 *([name] for name in entry['technologies'] + role.AI_TECHNOLOGIES)):
                stored = {'role': entry['id'], 'technologies': technologies}
                with self.subTest(role=entry['id'], technologies=technologies[:2]):
                    self.assertEqual(daily.choose_sources(self.channels, stored, 11), self.old(self.channels, stored, 11))
                    stored = stored | {'role': ''}
                    self.assertEqual(daily.choose_sources(self.feeds, stored, 8, 2, 2), self.old(self.feeds, stored, 8, 2))

    def test_exact_shipped_roles_and_which_previous_feeds_are_lost(self):
        role_only_lost = {
            'backend': [], 'frontend': ['The Pragmatic Engineer'],
            'fullstack': ['Martin Fowler', 'The Pragmatic Engineer'],
            'devops': ['Martin Fowler', 'The Pragmatic Engineer'], 'mobile': [], 'data': []}
        full_lost = {
            'backend': ['.NET Blog', 'AWS Architecture Blog'],
            'frontend': ['Martin Fowler', 'The Pragmatic Engineer'],
            'fullstack': ['Chrome for Developers', 'PostgreSQL News'],
            'devops': ['Python Insider', 'The Go Blog'],
            'mobile': ['Inside Java', 'Android Developers Blog'],
            'data': ['PostgreSQL News', 'Docker Blog']}
        for entry in self.roles:
            for technologies, losses in (([], role_only_lost), (entry['technologies'], full_lost)):
                stored = {'role': entry['id'], 'technologies': technologies}
                old = self.old(self.feeds, stored, 8, 2)
                new = daily.choose_sources(self.feeds, stored, 8, 2, 2)
                with self.subTest(role=entry['id'], technologies=bool(technologies)):
                    self.assertEqual([item['name'] for item in old if item not in new], losses[entry['id']])
                    self.assertEqual(names(new[-2:]), ['OpenAI News', 'Google AI Blog'])
                    self.assertEqual(len(new), len(set(names(new))))
                    self.assertEqual(len(new), 8)
                    self.assertEqual([item for item in new if item['topic'] != 'AI'], [item for item in old if item in new])


class MatchingReviewTests(unittest.TestCase):
    def finds(self, name, text):
        return bool(criteria.found(name, {'term_patterns': {}}, text=text))

    def test_short_names_use_real_matcher(self):
        for text in ('experience with AI tools', 'AI/ML', 'AI-powered', 'Gen AI', '(AI)'):
            with self.subTest(text=text):
                self.assertTrue(self.finds('AI', text))
        for text in ('maintain', 'email', 'Thai', 'AIR', 'https://example.com/ai/tools'):
            with self.subTest(text=text):
                self.assertFalse(self.finds('AI', text))
        for name, yes, no in (('RAG', 'RAG pipelines', ['storage', 'leverage', 'drag', 'rag pipelines']),
                              ('Cursor', 'Cursor editor', ['a cursor-based pagination', 'cursor editor'])):
            self.assertTrue(self.finds(name, yes))
            for text in no:
                self.assertFalse(self.finds(name, text))

    def test_known_plural_and_ambiguity_limits_are_explicit(self):
        for name, text in (('LLM', 'LLMs'), ('AI agents', 'AI agent'), ('OpenAI API', 'OpenAI APIs')):
            self.assertFalse(self.finds(name, text))
        for name, text in (('MCP', 'Microsoft MCP certificate'), ('RAG', 'RAG status'),
                           ('Claude', 'Claude Code'), ('Claude Code', 'Claude Code')):
            self.assertTrue(self.finds(name, text))

    def test_case_rule_also_applies_to_manually_typed_names(self):
        for typed, lowercase, official in (('cursor', 'cursor pagination', 'Cursor editor'), ('rag', 'rag pipelines', 'RAG pipelines')):
            self.assertFalse(self.finds(typed, lowercase))
            self.assertTrue(self.finds(typed, official))

    def test_existing_user_overrides_can_still_explicitly_make_ai_a_gap(self):
        self.assertEqual(criteria.complete({'gap_terms': ['AI', 'RAG']})['gap_terms'], ['AI', 'RAG'])

    def test_a_role_stored_before_this_change_has_no_unpicked_ai(self):
        self.addCleanup(criteria.use_role, {'role': '', 'technologies': []}, None)
        with sqlite3.connect(':memory:') as conn:
            conn.execute('CREATE TABLE preferences (key TEXT PRIMARY KEY, value TEXT)')
            for entry in role.presets().values():
                for technologies in ([], entry['technologies'][:1]):
                    stored = {'role': entry['id'], 'technologies': technologies, 'years': 3, 'level': 'mid'}
                    conn.execute('INSERT OR REPLACE INTO preferences VALUES (?, ?)', ('role', json.dumps(stored)))
                    self.assertEqual(role.read_role(conn), stored)
                    role.hand_over(conn)
                    generated = criteria.chosen_role()
                    self.assertEqual(generated.technologies, technologies)
                    self.assertFalse(set(generated.rules['gap_terms']) & set(role.AI_TECHNOLOGIES))

    def test_ai_names_obey_the_existing_entry_and_length_limits(self):
        stored = {'role': 'backend', 'technologies': [*role.AI_TECHNOLOGIES, *(f'Tool {n}' for n in range(18))],
                  'years': 0, 'level': ''}
        self.assertEqual(len(role.validate_role(stored)['technologies']), 30)
        with self.assertRaisesRegex(ValueError, 'at most 30'):
            role.validate_role(stored | {'technologies': [*stored['technologies'], 'Another']})
        with self.assertRaisesRegex(ValueError, 'at most 40'):
            role.validate_role(stored | {'technologies': ['A' * 41]})

    def test_unpicked_ai_is_absent_from_all_generated_inputs(self):
        for entry in role.presets().values():
            for technologies in ([], entry['technologies'], entry['technologies'][:1]):
                stored = {'role': entry['id'], 'technologies': technologies, 'years': 0, 'level': ''}
                rules = criteria.role_rules(stored, entry, [entry['titles'][0].rpartition(' ')[0]])
                fields = [*rules['gap_terms'], *rules['common_terms'], *rules['stacks']['main']['terms'],
                          json.dumps(rules['search_queries']), prep.opening(stored)]
                with self.subTest(role=entry['id'], technologies=len(technologies)):
                    for name in role.AI_TECHNOLOGIES:
                        self.assertFalse(any(self.finds(name, text) for text in fields))

    def test_picked_ai_has_normal_scoring_queries_and_prep_inputs(self):
        entry = role.preset('backend')
        for name in role.AI_TECHNOLOGIES:
            stored = {'role': 'backend', 'technologies': [name], 'years': 0, 'level': ''}
            rules = criteria.role_rules(stored, entry, ['Backend'])
            with self.subTest(name=name):
                self.assertEqual(rules['stacks']['main']['terms'], {name: 85})
                self.assertIn(name, json.dumps(rules['search_queries']))
                self.assertIn(name, prep.opening(stored))
                self.assertEqual(role.validate_role(stored), stored)


class PostsReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.sources = self.root / 'sources.json'
        self.sources.write_text(json.dumps({'top': {'count': 2}, 'feeds': [
            {'name': 'First', 'topic': 'AI', 'url': 'https://example.com/first'},
            {'name': 'Second', 'topic': 'Software', 'url': 'https://example.com/second'}], 'channels': []}))
        self.cache = daily.NewsCache(self.root / 'cache.json', sources_path=self.sources,
                                     fetcher=lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError('No network')))
        self.day = date(2026, 12, 24)

    def post(self, title, url, source='First', day=23):
        return {'title': title, 'url': url, 'source': source, 'topic': 'AI', 'published': f'2026-12-{day:02}T10:00:00Z'}

    def test_exact_links_only_and_refill_and_cached_second_load(self):
        first = [self.post('first keeps', 'https://example.com/shared')]
        second = [self.post('copy', 'https://example.com/shared', 'Second'),
                  self.post('query stays', 'https://example.com/shared?a=1', 'Second'),
                  self.post('slash stays', 'https://example.com/shared/', 'Second'),
                  self.post('case stays', 'https://example.com/Shared', 'Second')]
        with patch.object(daily, 'stack_posts', side_effect=lambda _f, source: first if source['name'] == 'First' else second), \
                patch.object(daily, 'top_stories', return_value=[]):
            answer = self.cache.get(today=self.day)
        self.assertEqual([item['title'] for item in answer['sections']['stack']['items']],
                         ['first keeps', 'query stays', 'slash stays', 'case stays'])
        self.assertEqual(self.cache.get(today=self.day), answer)
        self.assertEqual(daily.NewsCache(self.cache.path, sources_path=self.sources).get(today=self.day), answer)

    def test_top_and_videos_do_not_deduplicate(self):
        self.sources.write_text(json.dumps({'top': {'count': 2}, 'feeds': [], 'channels': [
            {'name': 'First', 'group': 'Software', 'id': 'UC' + 'a' * 22},
            {'name': 'Second', 'group': 'Software', 'id': 'UC' + 'b' * 22}]}))
        item = self.post('same', 'https://example.com/shared')
        with patch.object(daily, 'top_stories', return_value=[item, item]), \
                patch.object(daily, 'youtube_videos', return_value=[item]):
            result = self.cache.get(today=self.day)['sections']
        self.assertEqual(len(result['top']['items']), 2)
        self.assertEqual(len(result['watch']['items']), 2)

    def test_posts_without_links_never_reach_deduplication_from_feeds(self):
        xml = b'<rss><channel><item><title>Missing</title><pubDate>23 Dec 2026 10:00:00 GMT</pubDate></item><item><title>Empty</title><link></link><pubDate>23 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'
        self.assertEqual(daily.stack_posts(lambda *_a, **_k: xml, {'url': 'https://example.com', 'name': 'Feed', 'topic': 'AI'}), [])


class FeedAddressReviewTests(unittest.TestCase):
    def test_ai_addresses_pass_news_validation_and_have_no_tracking_parts(self):
        path = daily.CONTENT / 'news-sources.json'
        raw = json.loads(path.read_text())
        _, accepted, _ = daily.news_sources(path)
        for feed in [entry for entry in raw['feeds'] if entry['topic'] == 'AI']:
            self.assertIn(feed, accepted)
            parsed = urlsplit(feed['url'])
            self.assertEqual(parsed.scheme, 'https')
            self.assertFalse(parsed.query or parsed.fragment or parsed.username or parsed.password)
            # This similarly named function accepts only private Google Calendar iCal URLs, not News feeds.
            with self.assertRaises(ValueError):
                validate_feed_url(feed['url'])

