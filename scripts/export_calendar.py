"""Normalize calendar connection JSON into the tracker's local snapshot. No OAuth."""
import argparse
import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]


def event_datetime(value):
    zone = None
    if isinstance(value, dict):
        zone = value.get('timeZone')
        value = value.get('dateTime') or value.get('date')
    if not isinstance(value, str):
        raise ValueError('Every event needs a start and end date/time.')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if zone and not parsed.tzinfo:
            parsed = parsed.replace(tzinfo=ZoneInfo(zone))
        return parsed.astimezone()
    except (ValueError, KeyError):
        raise ValueError('Invalid calendar date/time or timezone.') from None


def convert_events(payload, today=None, days=14):
    today = today or date.today()
    if isinstance(payload, dict):
        if payload.get('nextPageToken'):
            raise ValueError('Calendar response is paginated. Collect every page before exporting a complete snapshot.')
        payload = payload.get('items', payload.get('events'))
    if not isinstance(payload, list):
        raise ValueError('Input must be an event array or a Google Calendar object containing items/events.')
    result = []
    for raw in payload:
        if not isinstance(raw, dict):
            raise ValueError('Every event must be an object.')
        if raw.get('status') == 'cancelled':
            continue
        if raw.get('recurrence'):
            raise ValueError('Expand recurring events into individual occurrences before exporting (singleEvents=true).')
        title = raw.get('title', raw.get('summary', ''))
        if not isinstance(title, str) or not title.strip():
            raise ValueError('Every event needs a title or summary.')
        start, end = event_datetime(raw.get('start')), event_datetime(raw.get('end'))
        if end < start:
            raise ValueError('Event end cannot precede start.')
        if not today <= start.date() < today + timedelta(days=days):
            continue
        item = dict(title=title.strip(), start=start.isoformat(), end=end.isoformat(), description=str(raw.get('description', '')))
        if raw.get('id'):
            if not isinstance(raw['id'], str):
                raise ValueError('Event IDs must be strings.')
            item['id'] = raw['id']
        if raw.get('category'):
            item['category'] = str(raw['category'])
        result.append(item)
    return sorted(result, key=lambda item: item['start'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', default='-', help='JSON file exported via your calendar connection; - reads stdin')
    parser.add_argument('--output', type=Path, default=ROOT / 'data' / 'calendar-data.json')
    parser.add_argument('--days', type=int, default=14, help='Today plus the next N-1 days (default 14)')
    args = parser.parse_args()
    if not 1 <= args.days <= 366:
        parser.error('--days must be from 1 to 366')
    temporary = None
    try:
        if args.input == '-':
            payload = json.load(sys.stdin)
        else:
            with Path(args.input).open(encoding='utf-8') as handle:
                payload = json.load(handle)
        events = convert_events(payload, days=args.days)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=args.output.parent, delete=False) as handle:
            temporary = handle.name
            json.dump(events, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, args.output)
        print(f'Exported {len(events)} events to {args.output.resolve()}')
    except (OSError, ValueError) as error:
        parser.exit(1, f'Export failed; existing calendar file was kept: {error}\n')
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


if __name__ == '__main__':
    main()
