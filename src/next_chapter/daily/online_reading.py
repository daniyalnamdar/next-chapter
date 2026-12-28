"""Live quote and, when switched on, Persian verse providers, independently cached each day."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from http.client import HTTPException
from pathlib import Path

from next_chapter.daily.daily import daily_content
from next_chapter.online_io import download_json, read_json, write_json


def parse_quote(payload):
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
        raise ValueError('Unexpected quote response.')
    item = payload[0]
    if not isinstance(item.get('q'), str) or not item['q'].strip() or not isinstance(item.get('a'), str):
        raise ValueError('The quote source returned no quote.')
    if 'zenquotes.io' in item['q'].lower() or item['a'].lower() == 'zenquotes.io':
        raise ValueError('Quote provider returned a service message.')
    return {'text': item['q'][:3000], 'author': item['a'][:200], 'source': 'https://zenquotes.io/', 'provider': 'ZenQuotes'}


def fetch_quote():
    return parse_quote(download_json('https://zenquotes.io/api/today'))


def parse_poem(payload, author):
    if not isinstance(payload, dict) or not isinstance(payload.get('verses'), list):
        raise ValueError('Unexpected poetry response.')
    verses = [verse for verse in payload['verses'] if isinstance(verse, dict) and isinstance(verse.get('text'), str) and verse['text'].strip()]
    verses.sort(key=lambda verse: verse.get('vOrder', 0))
    path = payload.get('fullUrl')
    # The path comes from outside and may only lead further into ganjoor.net.
    if (not verses or not isinstance(path, str) or not path.startswith('/') or '//' in path
            or any(character in ':@\\' or character.isspace() for character in path)):
        raise ValueError('The poetry source returned no readable verse.')
    title = payload.get('title')
    # A compact opening couplet; link to the complete classical poem.
    poem = {'text': '\n'.join(verse['text'] for verse in verses[:2])[:3000], 'author': author,
            'work': title[:250] if isinstance(title, str) else '', 'source': 'https://ganjoor.net' + path, 'provider': 'Ganjoor'}
    ''.join(poem.values()).encode()  # Raises on half a surrogate pair, which could be neither saved nor sent.
    return poem


def fetch_poem(today):
    poet_id, author = [(2, 'حافظ'), (5, 'مولانا'), (7, 'سعدی')][today.toordinal() % 3]
    return parse_poem(download_json(f'https://api.ganjoor.net/api/ganjoor/poem/random?poetId={poet_id}'), author)


class ReadingCache:
    def __init__(self, path, quote_fetcher=fetch_quote, poem_fetcher=fetch_poem):
        self.path = Path(path)
        self.quote_fetcher = quote_fetcher
        self.poem_fetcher = poem_fetcher
        self.lock = threading.Lock()
        self.memory = {}

    def get(self, force=False, today=None, verse=False):
        """The quote, and with verse=True the poem too. Without it no poem is fetched, answered or written."""
        today = today or date.today()
        day = today.isoformat()
        names = ('quote', 'poem') if verse else ('quote',)
        with self.lock:
            stored = self.memory or read_json(self.path)
            if not isinstance(stored, dict):
                stored = {}
            for name in names:
                entry = stored.get(name)
                if not isinstance(entry, dict) or ('value' in entry and (
                        not isinstance(entry['value'], dict) or not isinstance(entry['value'].get('text'), str))):
                    stored[name] = {}
            fallback = daily_content(today)
            errors = []
            pending = [name for name in names if force or stored[name].get('attempted_date') != day]
            if pending:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    jobs = {name: pool.submit(self.poem_fetcher, today) if name == 'poem' else pool.submit(self.quote_fetcher)
                            for name in pending}
                    for name, job in jobs.items():
                        entry = stored[name]
                        entry['attempted_date'] = day
                        try:
                            value = job.result()
                            if not isinstance(value, dict) or not isinstance(value.get('text'), str) or not value['text'].strip():
                                raise ValueError('Empty daily reading.')
                            entry.update(value=value, fetched_date=day, fetched_at=datetime.now(timezone.utc).isoformat(), error=None)
                        except (OSError, ValueError, TypeError, HTTPException):
                            entry['error'] = f"{'Quote' if name == 'quote' else 'Poem'} could not be refreshed online. Showing saved reading; use Refresh reading to retry."
                stored = {name: stored[name] for name in names}
                try:
                    write_json(self.path, stored)
                except OSError:
                    errors.append('Daily reading could not be saved to disk. It remains available in this session.')
                self.memory = stored
            result = {'date': day, 'errors': errors}
            for name in names:
                entry = stored[name]
                value = entry.get('value') or fallback[name]
                if entry.get('error'):
                    errors.append(entry['error'])
                result[name] = (value | {'mode': 'online' if entry.get('value') else 'local fallback',
                                         'stale': entry.get('fetched_date') != day or bool(entry.get('error')),
                                         'fetched_at': entry.get('fetched_at'), 'fetched_date': entry.get('fetched_date')}) if value else None
            return result
