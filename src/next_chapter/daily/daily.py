"""Offline daily reading and an atomic, once-per-day news cache."""
import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timezone, timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from next_chapter import ROOT
from next_chapter.jobs import location
from next_chapter.online_io import download, read_json, write_json

CONTENT = ROOT / 'content'


def daily_selection(items, today=None):
    return items[(today or date.today()).toordinal() % len(items)] if items else None


def daily_content(today=None):
    today = today or date.today()
    result = {'date': today.isoformat(), 'errors': []}
    for name, filename in [('quote', 'quotes.json'), ('poem', 'poems.json')]:
        try:
            items = json.loads((CONTENT / filename).read_text(encoding='utf-8'))
            if not isinstance(items, list) or not items or any(not isinstance(item, dict) or not isinstance(item.get('text'), str) or not item['text'].strip() for item in items):
                raise ValueError('Expected a nonempty list of objects with text.')
            result[name] = daily_selection(items, today)
        except (OSError, ValueError):
            result[name] = None
            result['errors'].append(f'Could not read content/{filename}. Check that it is a nonempty JSON array.')
    return result


def safe_url(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme in ('https', 'http') and bool(parsed.hostname) and not any(c.isspace() for c in value)
    except (TypeError, ValueError):
        return False


TOP_URL = 'https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30'
FEED_ACCEPT = 'application/atom+xml, application/rss+xml, application/xml;q=0.9, */*;q=0.8'
ATOM = '{http://www.w3.org/2005/Atom}'
YOUTUBE = '{http://www.youtube.com/xml/schemas/2015}'
CHANNEL_ID = re.compile(r'UC[A-Za-z0-9_-]{22}')
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}')
# Possessive (*+): a comment ends at its first "-->" and an instruction at its first "?>",
# so a long prolog cannot backtrack.
XML_DOCTYPE = re.compile(rb'^(?:\s|<!--.*?-->|<\?.*?\?>)*+<!DOCTYPE', re.I | re.S)
SECTION_LABELS = {'top': 'Top stories', 'stack': 'Posts', 'watch': 'Videos'}
FEED_LIMIT, CHANNEL_LIMIT, GENERAL_FEEDS, AI_FEEDS = 8, 11, 2, 2
NO_ROLE = {'role': '', 'technologies': []}
LOGGER = logging.getLogger(__name__)


def text_list(value):
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def news_sources(path):
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(config, dict):
            raise ValueError('Expected a JSON object.')
    except (OSError, ValueError) as error:
        LOGGER.warning('Could not read News sources: %s', error)
        return 0, [], []

    def entries(key, fields):
        rows = config.get(key, [])
        if not isinstance(rows, list):
            LOGGER.warning('News sources: expected a list for %s.', key)
            return []
        return [row for row in rows if isinstance(row, dict) and
                all(isinstance(row.get(field), str) and row[field].strip() for field in fields) and
                all(text_list(row.get(field, [])) for field in ('roles', 'technologies'))]

    top = config.get('top', {})
    count = top.get('count', 0) if isinstance(top, dict) else 0
    if type(count) is not int or count < 0:
        LOGGER.warning('News sources: invalid top story count.')
        count = 0
    feeds = [row for row in entries('feeds', ('name', 'topic', 'url'))
             if safe_url(row['url']) and urlsplit(row['url']).scheme == 'https']
    channels = [row for row in entries('channels', ('name', 'id', 'group'))
                if CHANNEL_ID.fullmatch(row['id']) and type(row.get('quick', False)) is bool]
    return count, feeds, channels


def choose_sources(rows, role, limit, general_places=0, ai_places=0):
    """The user's technologies first, in the user's order, then the user's role, then the general rows.

    The last places are kept for general rows and, for a user with a role, for rows with the topic "AI" that are not
    among the user's own, as far as there are any. A row that is both takes one place. General rows also fill every place
    that is still free. A limit too small for all kept places keeps the AI ones: the general places give way first."""
    matches = [row for wanted in role['technologies'] for row in rows
               if location.folded(wanted) in map(location.folded, row.get('technologies', []))]
    matches += [row for row in rows if role['role'] in row.get('roles', [])]
    own = []
    for row in matches:
        if row not in own:
            own.append(row)
    general = [row for row in rows if not row.get('roles') and not row.get('technologies')]
    ai = [row for row in rows if row.get('topic') == 'AI'] if role['role'] else []
    # Take the most own rows that still leave the kept places.
    for taken in range(min(len(own), limit), -1, -1):
        first = own[:taken]
        kept = [row for row in ai if row not in first][:min(ai_places, limit)]
        rest = [row for row in general if row not in kept]
        if taken + len(kept) + min(general_places, len(rest)) <= limit:
            break
    return (first + rest)[:limit - len(kept)] + kept


def news_title(value):
    return ' '.join(value.split())[:300].rstrip() if isinstance(value, str) else ''


def news_date(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        parsed = datetime.fromisoformat(value.removesuffix('Z') + ('+00:00' if value.endswith('Z') else ''))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    try:
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def top_stories(fetch, count):
    payload = json.loads(fetch(TOP_URL, accept='application/json', timeout=8))
    if not isinstance(payload, dict) or not isinstance(payload.get('hits'), list):
        raise ValueError('Unexpected Hacker News response.')
    items = []
    for hit in payload['hits']:
        if not isinstance(hit, dict):
            continue
        title = news_title(hit.get('title'))
        published = hit.get('created_at')
        object_id = hit.get('objectID')
        discussion = (f'https://news.ycombinator.com/item?id={object_id}'
                      if isinstance(object_id, str) and re.fullmatch(r'[0-9]+', object_id) else None)
        url = hit.get('url') or discussion
        if not title or not safe_url(url) or not news_date(published):
            continue
        host = urlsplit(url).hostname.removeprefix('www.')
        points, comments = hit.get('points'), hit.get('num_comments')
        items.append(dict(title=title, url=url, source=host if hit.get('url') else 'Hacker News',
                          published=published, points=points if type(points) is int else 0,
                          comments=comments if type(comments) is int else 0,
                          discussion=discussion if safe_url(discussion) else None))
    return sorted(items, key=lambda item: item['points'], reverse=True)[:count]


def feed_root(fetch, url):
    data = fetch(url, accept=FEED_ACCEPT, timeout=8)
    # XML delimiters are ASCII, including in supported UTF-16 encodings.
    prolog = data.replace(b'\x00', b'').lstrip(b'\xef\xbb\xbf\xff\xfe')
    if XML_DOCTYPE.match(prolog):
        raise ValueError('Feed declares a DOCTYPE.')
    return ElementTree.fromstring(data)


def alternate_link(entry):
    return next((link.get('href') for link in entry.findall(ATOM + 'link')
                 if link.get('rel', 'alternate') == 'alternate' and link.get('href')), '')


def stack_posts(fetch, source):
    root = feed_root(fetch, source['url'])
    if root.tag == 'rss':
        entries = ((entry.findtext('title'), entry.findtext('link'), entry.findtext('pubDate'))
                   for entry in root.findall('channel/item'))
    elif root.tag == ATOM + 'feed':
        entries = ((entry.findtext(ATOM + 'title'), alternate_link(entry),
                    entry.findtext(ATOM + 'published') or entry.findtext(ATOM + 'updated'))
                   for entry in root.findall(ATOM + 'entry'))
    else:
        raise ValueError('Expected an RSS or Atom feed.')
    items = []
    for text, link, value in entries:
        title, published = news_title(text), news_date(value)
        url = (link or '').strip()
        if title and published and safe_url(url):
            items.append(dict(title=title, url=url, source=source['name'], topic=source['topic'],
                              published=published.isoformat()))
    return items


def youtube_videos(fetch, channel):
    root = feed_root(fetch, f"https://www.youtube.com/feeds/videos.xml?channel_id={channel['id']}")
    if root.tag != ATOM + 'feed':
        raise ValueError('Expected a YouTube Atom feed.')
    items = []
    for entry in root.findall(ATOM + 'entry'):
        video_id = entry.findtext(YOUTUBE + 'videoId', '')
        title = news_title(entry.findtext(ATOM + 'title'))
        published = news_date(entry.findtext(ATOM + 'published'))
        if not VIDEO_ID.fullmatch(video_id) or not title or not published:
            continue
        url = f'https://www.youtube.com/watch?v={video_id}'
        thumbnail = f'https://i.ytimg.com/vi/{video_id}/mqdefault.jpg'
        if safe_url(url) and safe_url(thumbnail):
            items.append(dict(title=title, url=url, thumbnail=thumbnail, channel=channel['name'],
                              group=channel['group'], quick=channel.get('quick', False),
                              short='/shorts/' in alternate_link(entry), published=published.isoformat()))
    return items


def newest_items(items, cutoff, limit):
    dated = [(news_date(item.get('published')), item) for item in items]
    recent = [(published, item) for published, item in dated if published and published >= cutoff]
    recent.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in recent[:limit]]


class NewsCache:
    def __init__(self, path, fetcher=download, *, sources_path=CONTENT / 'news-sources.json'):
        self.path = Path(path)
        self.sources_path = Path(sources_path)
        self.fetcher = fetcher
        self.lock = threading.Lock()
        self.memory = {}

    def refresh(self, saved, now, cutoff, role):
        count, feeds, channels = news_sources(self.sources_path)
        feeds = choose_sources(feeds, role, FEED_LIMIT, GENERAL_FEEDS, AI_FEEDS)
        channels = choose_sources(channels, role, CHANNEL_LIMIT)
        jobs = {
            'top': [(None, top_stories, count)] if count else [],
            'stack': [(source['name'], stack_posts, source) for source in feeds],
            'watch': [(channel['name'], youtube_videos, channel) for channel in channels],
        }
        sections = {}
        with ThreadPoolExecutor(max_workers=20) as pool:
            pending = {section: [(name, pool.submit(fetch, self.fetcher, arg))
                                 for name, fetch, arg in work] for section, work in jobs.items()}
            for section, futures in pending.items():
                previous = saved.get(section, {})
                field = 'source' if section == 'stack' else 'channel'
                limit = 3 if section == 'stack' else 2
                items, successes, taken = [], 0, set()
                for name, future in futures:
                    try:
                        source_items = future.result()
                        successes += 1
                    except (OSError, ValueError, LookupError, ElementTree.ParseError, HTTPException):
                        source_items = [item for item in previous.get('items', [])
                                        if section == 'top' or item.get(field) == name]
                    if section == 'stack':
                        # GitHub's two feeds can list one post. The first feed keeps it, and the other still gives its 3.
                        fresh = {}
                        for item in source_items:
                            if item.get('url') not in taken:
                                fresh.setdefault(item.get('url'), item)
                        source_items = list(fresh.values())
                    if section != 'top':
                        source_items = newest_items(source_items, cutoff, limit)
                    taken.update(item.get('url') for item in source_items)
                    items.extend(source_items)
                if section != 'top':
                    items = newest_items(items, cutoff, 18)
                fetched_at = now if successes else previous.get('fetched_at')
                if not futures:
                    fetched_at = None
                error = None
                if not successes:
                    label = SECTION_LABELS[section]
                    saved_at = news_date(fetched_at)
                    if items and saved_at:
                        saved_date = location.local_time(saved_at)
                        error = f"{label} could not be refreshed. Showing the ones saved on {saved_date.day} {saved_date:%b}."
                    else:
                        error = f'{label} could not be loaded. Try Refresh later.'
                failed, note = len(futures) - successes, None
                if successes and failed:
                    note = (f'YouTube did not answer for {failed} of the {len(futures)} channels. Try Refresh later.'
                            if section == 'watch' else
                            f'{failed} of the {len(futures)} feeds did not answer. Try Refresh later.')
                sections[section] = dict(items=items, fetched_at=fetched_at, error=error, note=note)

        sections['watch']['channels'] = [
            dict(name=channel['name'], group=channel['group'], url=url)
            for channel in channels
            if safe_url(url := f"https://www.youtube.com/channel/{channel['id']}/videos")
        ]
        return sections

    def get(self, read_role=lambda: NO_ROLE, force=False, today=None):
        now = datetime.now(timezone.utc)
        day = today or location.local_time(now).date()
        cutoff = (datetime.combine(today, time.min, tzinfo=location.local_time().tzinfo) if today else now) - timedelta(days=30)
        attempted_date = day.isoformat()
        with self.lock:
            # Read here, so that a request that waited does not overwrite the news of a newer role.
            role = read_role()
            chosen_for = {field: role[field] for field in NO_ROLE}
            if self.memory.get('attempted_date') == attempted_date:
                data = self.memory
            else:
                data = read_json(self.path)
            saved = data.get('sections') if isinstance(data, dict) else None
            if (not force and isinstance(saved, dict) and data.get('attempted_date') == attempted_date
                    and data.get('chosen_for') == chosen_for):
                return data
            sections = self.refresh(saved if isinstance(saved, dict) else {}, now.isoformat(), cutoff, chosen_for)
            fetched_at = max((section['fetched_at'] for section in sections.values() if section['fetched_at']),
                             default=None)
            data = dict(sections=sections, fetched_at=fetched_at, attempted_date=attempted_date, chosen_for=chosen_for)
            try:
                write_json(self.path, data)
            except OSError:
                LOGGER.warning('News could not be saved to disk.', exc_info=True)
            self.memory = data
            return data
