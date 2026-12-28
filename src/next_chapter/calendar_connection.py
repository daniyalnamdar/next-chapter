"""Read-only private Google Calendar feed connection; credentials never leave this host except to Google."""
import hashlib
import threading
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import icalendar
import recurring_ical_events

from next_chapter.online_io import download, read_json, write_json


def validate_feed_url(value):
    message = 'Use the HTTPS “Secret address in iCal format” from Google Calendar → Settings → Integrate calendar.'
    if not isinstance(value, str) or len(value) > 4000 or any(c.isspace() for c in value):
        raise ValueError(message)
    try:
        url = urlsplit(value)
        if (url.scheme != 'https' or url.hostname != 'calendar.google.com' or url.port not in (None,443)
                or url.username or url.password or url.query or url.fragment
                or not url.path.startswith('/calendar/ical/') or not url.path.endswith('/basic.ics')):
            raise ValueError(message)
    except ValueError:
        raise ValueError(message) from None
    return value


def parse_ical(content, today=None):
    today = today or date.today()
    try:
        calendar = icalendar.Calendar.from_ical(content)
        if calendar.name != 'VCALENDAR':
            raise ValueError()
        week_start = today - timedelta(days=today.weekday())
        end_day = today + timedelta(days=14)
        recurring_uids = {str(event.get('UID', '')) for event in calendar.walk('VEVENT') if event.get('RRULE') or event.get('RDATE') or event.get('RECURRENCE-ID')}
        occurrences = recurring_ical_events.of(calendar).between(week_start, end_day)
        if len(occurrences) > 5000:
            raise ValueError()
        result = []
        for event in occurrences:
            if str(event.get('STATUS', '')).upper() == 'CANCELLED':
                continue
            start = event.decoded('DTSTART')
            all_day = not isinstance(start, datetime)
            end = event.decoded('DTEND', start + (timedelta(days=1) if all_day else timedelta()))
            uid = str(event.get('UID', ''))
            if not uid:
                raise ValueError()
            identity = uid
            if uid in recurring_uids:
                original = event.decoded('RECURRENCE-ID', start)
                original_key = original.astimezone(timezone.utc).isoformat() if isinstance(original, datetime) and original.tzinfo else original.isoformat()
                identity += ':' + original_key
            if all_day:
                start = datetime.combine(start,time.min).astimezone()
                end = datetime.combine(end,time.min).astimezone()
            else:
                start, end = start.astimezone(), end.astimezone()
            if not week_start <= start.date() < end_day:
                continue
            if end < start:
                raise ValueError()
            result.append({'id': 'gcal:' + hashlib.sha256(identity.encode()).hexdigest(), 'title': str(event.get('SUMMARY', 'Untitled event')),
                           'start': start.isoformat(), 'end': end.isoformat(), 'description': str(event.get('DESCRIPTION', '')),
                           'all_day': all_day})
        return sorted(result, key=lambda event: event['start'])
    except Exception as error:
        # Never surface third-party feed contents or secret URL fragments in errors.
        raise ValueError('Google returned an unreadable calendar. Check the feed address and try again.') from error


def fetch_calendar(url):
    return download(validate_feed_url(url), maximum=10_000_000)


class CalendarConnection:
    def __init__(self, settings_path, calendar_path, fetcher=fetch_calendar):
        self.settings_path = Path(settings_path)
        self.calendar_path = Path(calendar_path)
        self.fetcher = fetcher
        self.lock = threading.Lock()
        self.memory = None

    def settings(self):
        value = self.memory if self.memory is not None else read_json(self.settings_path)
        return value if isinstance(value, dict) else {}

    def status(self):
        settings = self.settings()
        return {'connected': bool(settings.get('calendar_url')), 'provider': 'Google Calendar',
                'last_synced': settings.get('last_synced'), 'warning': settings.get('warning')}

    def configure(self, url):
        url = validate_feed_url(url)
        with self.lock:
            settings = {'calendar_url': url}
            write_json(self.settings_path, settings)
            self.memory = settings
        return self.status()

    def refresh(self, force=True, today=None):
        today = today or date.today()
        with self.lock:
            settings = self.settings()
            if not settings.get('calendar_url'):
                return {'connected': False, 'synced': False, 'warning': None}
            if not force and settings.get('attempted_date') == today.isoformat():
                return self.status() | {'synced': False}
            settings['attempted_date'] = today.isoformat()
            success = False
            try:
                events = parse_ical(self.fetcher(validate_feed_url(settings['calendar_url'])), today)
                # Validate the complete snapshot before replacing the last good one.
                from next_chapter.applications.tracking import normalize_events
                normalize_events(events)
                write_json(self.calendar_path, events)
                settings['last_synced'] = datetime.now(timezone.utc).isoformat()
                settings['warning'] = None
                success = True
            except (OSError, ValueError, TypeError, TimeoutError):
                settings['warning'] = 'Could not refresh Google Calendar. Your saved schedule and checkoffs are kept. Check your connection or update the private feed address.'
            self.memory = settings
            try:
                write_json(self.settings_path, settings)
            except OSError:
                settings['warning'] = 'Calendar connection status could not be saved. Check local data folder permissions.'
            return self.status() | {'synced': success}
