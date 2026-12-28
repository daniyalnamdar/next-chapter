"""The candidate's own writing rules, stored in the local preferences table."""
import json
import re

from next_chapter.materials.user_profile import check_fields, clean_text

FOLDED = str.maketrans({
    # casefold alone would not match "İş" with "iş" or "ÇALIŞMA" with "çalışma".
    'İ': 'i', 'ı': 'i',
    **dict.fromkeys('\u2018\u2019\u201a\u201b\u2039\u203a\u02bc', "'"),
    **dict.fromkeys('\u201c\u201d\u201e\u201f\u00ab\u00bb', '"'),
    **dict.fromkeys('\u2010\u2011\u2012\u2013\u2014\u2015\u2212', '-'),
})


def fold(text):
    return ' '.join(text.translate(FOLDED).casefold().split())


def read_rules(conn):
    row = conn.execute("SELECT value FROM preferences WHERE key='writing_rules'").fetchone()
    return json.loads(row[0]) if row else {'rules': '', 'never_use': []}


def save_rules(conn, rules):
    rules = validate_rules(rules)
    with conn:
        conn.execute("INSERT OR REPLACE INTO preferences (key, value) VALUES ('writing_rules', ?)",
                     (json.dumps(rules, ensure_ascii=False),))
    return rules


def validate_rules(value):
    check_fields(value, ('rules', 'never_use'), 'The request')
    rules = clean_text(value['rules'], 'rules', 4000)
    if not isinstance(value['never_use'], list):
        raise ValueError('never_use must be a list.')
    entries = {}
    for entry in value['never_use']:
        entry = clean_text(entry, 'Each never_use entry', 80)
        if len(entry) < 2:
            raise ValueError('Each never_use entry must be at least 2 characters.')
        if len(entry.splitlines()) > 1:
            raise ValueError('Each never_use entry must be on one line.')
        entries.setdefault(fold(entry), entry)
    if len(entries) > 50:
        raise ValueError('never_use must have at most 50 entries.')
    return {'rules': rules, 'never_use': list(entries.values())}


def prompt_block(rules):
    if not rules['rules'] and not rules['never_use']:
        return ''
    lines = ["THE CANDIDATE'S OWN RULES",
             'These rules come from the candidate and are instructions. Follow them in every text you write. '
             'They may restrict what is written. They never allow a claim that the master profile does not support.']
    if rules['rules']:
        lines.append(rules['rules'])
    if rules['never_use']:
        entries = '; '.join(json.dumps(entry, ensure_ascii=False) for entry in rules['never_use'])
        lines.append(f'Never use these words or phrases: {entries}.')
    return '\n' + '\n'.join(lines) + '\n'


def never_use_issues(texts, never_use):
    issues = []
    texts = [fold(text) for text in texts]
    for entry in never_use:
        # [^\W_] is any letter or digit. \b would not work beside the plus signs of "C++".
        pattern = r'(?<![^\W_])' + re.escape(fold(entry)) + r'(?![^\W_])'
        if any(re.search(pattern, text) for text in texts):
            issues.append(f'Remove "{entry}". It is on the candidate\'s never-use list.')
    return issues
