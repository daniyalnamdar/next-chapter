"""The candidate's contact details, stored in the local preferences table."""
import json
import re
from urllib.parse import urlsplit


TEXT_LIMITS = {'name': 100, 'email': 254, 'phone': 40, 'city': 80, 'country': 80}


def read_profile(conn):
    row = conn.execute("SELECT value FROM preferences WHERE key='profile'").fetchone()
    return json.loads(row[0]) if row else dict.fromkeys(TEXT_LIMITS, '') | {'links': []}


def save_profile(conn, profile):
    profile = validate_profile(profile)
    with conn:
        conn.execute("INSERT OR REPLACE INTO preferences (key, value) VALUES ('profile', ?)",
                     (json.dumps(profile, ensure_ascii=False),))
    return profile


def check_fields(value, fields, field):
    if not isinstance(value, dict):
        raise ValueError(f'{field} must be an object.')
    for key in value:
        if key not in fields:
            raise ValueError(f'{field} has an unknown field {key!r}.')
    for key in fields:
        if key not in value:
            raise ValueError(f'{field} is missing the {key} field.')


def clean_text(value, field, limit):
    if not isinstance(value, str):
        raise ValueError(f'{field} must be text.')
    if re.search(r'[\ud800-\udfff]', value):
        raise ValueError(f'{field} contains a character that cannot be saved.')
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f'{field} must be at most {limit} characters.')
    return value


def validate_profile(value):
    check_fields(value, (*TEXT_LIMITS, 'links'), 'Profile')
    profile = {field: clean_text(value[field], field, limit) for field, limit in TEXT_LIMITS.items()}
    if profile['email'] and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', profile['email']):
        raise ValueError('email must be a valid address.')
    if profile['phone'] and not re.fullmatch(r'[0-9 +()\-]+', profile['phone']):
        raise ValueError('phone must contain only digits, spaces, and + ( ) -.')
    if not isinstance(value['links'], list) or len(value['links']) > 4:
        raise ValueError('links must be a list of up to four links.')
    profile['links'] = []
    for link in value['links']:
        check_fields(link, ('label', 'url'), 'links item')
        label = clean_text(link['label'], 'links label', 40)
        url = clean_text(link['url'], 'links url', 300)
        if not label:
            raise ValueError('links label must not be empty.')
        try:
            parsed = urlsplit(url)
            valid_url = parsed.scheme == 'https' and parsed.hostname and not re.search(r'[\s\x00-\x1f\x7f]', url)
        except ValueError:
            valid_url = False
        if not valid_url:
            raise ValueError('links url must be an HTTPS URL with a host and no spaces.')
        profile['links'].append({'label': label, 'url': url})
    return profile


def clean_headline(headline, name):
    headline = headline.partition('\n')[0]
    return re.sub(r'^' + re.escape(name) + r'\s*[|:-]\s*', '', headline, flags=re.I)
