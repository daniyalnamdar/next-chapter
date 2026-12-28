"""Fill an empty folder with an invented job search, for screenshots and for trying the app.

    .venv/bin/python scripts/demo_data.py <folder>

Every person, company and number in it is made up. No request is made and no AI tool is called: where the app
would ask one, this script gives the answer itself, and the app checks and saves it as usual.
"""
import argparse
import copy
import json
import os
import re
import shlex
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

sys.dont_write_bytecode = True  # Nothing is written outside the folder, not even Python's own cache.


def data_paths(folder):
    return {'TRACKER_DATABASE': folder / 'tracker.sqlite3', 'TRACKER_CALENDAR': folder / 'calendar-data.json',
            'JOB_CAREER_WORKSPACE': folder / 'workspace', 'JOB_CRITERIA_FILE': folder / 'search-criteria.json',
            'JOB_PROVIDERS_FILE': folder / 'ai-providers.json'}


NAME = 'Robin Hale'
PROFILE = dict(name=NAME, email='robin.hale@example.com', phone='+49 30 0000 0000', city='Berlin', country='Germany',
               links=[dict(label='Portfolio', url='https://example.com/robin-hale')])
ROLE = dict(role='backend', technologies=['Python', 'PostgreSQL', 'FastAPI', 'Docker', 'AWS', 'Redis'], years=5, level='mid')
LOCATION = dict(country='DE', cities=['Berlin'], other_cities='remote_only', visa_free=['EU'], look_in=['EU'],
                languages=['english', 'german'])

# The lines of the fact sheet. The drafts below quote them word for word, as the app checks.
LATENCY = 'Cut p95 latency of the orders API from 900 ms to 210 ms with Redis caching and two PostgreSQL indexes.'
EVENTS = 'Built FastAPI services that process 40,000 shipment events a day.'
REPORTS = 'Moved nightly reports from cron scripts to a queue, so a failed run retries by itself.'
DEPLOY = 'Packaged the services with Docker and deployed them on AWS.'
BOOKING = 'Wrote REST endpoints in Python for a booking product used by 300 small businesses.'
TESTS = 'Added automated tests that raised coverage of the billing module from 20% to 85%.'
GARDEN = 'Seed Ledger: a small FastAPI and PostgreSQL app that tracks the seed stock of a community garden.'
DEGREE = 'BSc Computer Science, Northgate Institute of Technology'
SKILLS = 'Python, PostgreSQL, FastAPI, Docker, AWS, Redis, Git, pytest'
YEARS = 'Backend developer with five years of experience in Python services.'


def fact_sheet(year):
    return f"""# Fact sheet

## Summary
- {YEARS}

## Experience
### Backend Developer, Tessellate Freight ({year - 3} to today)
- {LATENCY}
- {EVENTS}
- {REPORTS}
- {DEPLOY}

### Junior Software Developer, Copperleaf Studio ({year - 5} to {year - 3})
- {BOOKING}
- {TESTS}

## Projects
- {GARDEN}

## Education
- {DEGREE} ({year - 5})

## Skills
- {SKILLS}

## Languages
- English (fluent), German (B2)

## Notes for writing
"""


def resume(headline, summary, year):
    return dict(
        headline=headline, summary=summary,
        skills=['Python, FastAPI, PostgreSQL, Redis', 'Docker, AWS, Git, pytest'],
        experience=[dict(heading='Backend Developer, Tessellate Freight', context=f'{year - 3} to today',
                         bullets=[LATENCY, EVENTS, REPORTS, DEPLOY]),
                    dict(heading='Junior Software Developer, Copperleaf Studio', context=f'{year - 5} to {year - 3}',
                         bullets=[BOOKING, TESTS])],
        projects=[dict(heading='Seed Ledger', context='Personal project', bullets=[GARDEN])],
        education=[f'{DEGREE} ({year - 5})'], languages=['English (fluent)', 'German (B2)'])


def draft(assessment, **parts):
    """A draft in the shape the app asks the AI tool for."""
    empty = dict(headline='', summary='', skills=[], experience=[], projects=[], education=[], languages=[])
    return dict(assessment=assessment, resume=empty, letter='', answer='', questions=[],
                evidence=[dict(claim=line, source_quote=line) for line in (LATENCY, REPORTS)],
                connection_note='', outreach_message='', posting_questions=[], unverified_claims=[]) | parts


def assessment(score, strengths, gaps):
    return dict(score=score, strengths=strengths, gaps=gaps, blockers=[],
                responsibilities=['Build APIs: FastAPI services for 40,000 events a day.',
                                  'Keep them fast: p95 latency from 900 ms to 210 ms.',
                                  'Keep them running: reports that retry by themselves.'],
                changes=['Put the latency work first.', 'Kept the garden project to one line.'])


LETTER = f"""Dear hiring team,

I would like to apply for the Backend Engineer role at Wrenmoor Systems. At Tessellate Freight I cut p95 latency of the orders API from 900 ms to 210 ms with Redis caching and two PostgreSQL indexes. You are looking for someone who keeps shared services quick and dependable, and that is the work I enjoy most.

In my current role I build FastAPI services that process 40,000 shipment events a day. I start by measuring. Before I change a query, I look at the slow requests, find the part that costs the most and fix that part first. I then check the numbers again, so the team knows the change really helped.

I also care about what happens when something fails. I moved our nightly reports from cron scripts to a queue, so a failed run now retries by itself. Nobody has to restart it in the morning. I packaged our services with Docker and deployed them on AWS, and I am used to looking after what I ship.

Before that, at Copperleaf Studio, I wrote REST endpoints in Python for a booking product used by 300 small businesses. I added automated tests that raised coverage of the billing module from 20% to 85%. That gave us the confidence to change billing code without fear of breaking invoices.

Outside work I keep a small FastAPI and PostgreSQL app that tracks the seed stock of a community garden. It is a good place to try ideas before I bring them to a team.

I would be glad to talk about how I could help your backend team. Thank you for reading my application. I look forward to your reply.

Best regards,
{NAME}"""

ANSWERS = [
    ('Why do you want to work at Wrenmoor Systems?',
     'Your team runs services that other teams depend on every day, and that is the work I enjoy most. At Tessellate '
     'Freight I cut p95 latency of the orders API from 900 ms to 210 ms with Redis caching and two PostgreSQL indexes. '
     'I like to measure first, fix the biggest cost and check the result, and I would like to do that with you.'),
    ('Tell us about a time you made something more reliable.',
     'Our nightly reports ran as cron scripts. I moved them to a queue, so a failed run now retries by itself. It was a '
     'small change, and it removed a morning task that nobody wanted.'),
]

PACK = dict(
    likely_questions=['How did you find the cause of the slow orders API?',
                      'What happens to a report job when its worker stops halfway?',
                      'How would you change an API that other teams depend on?',
                      'When would you add an index, and when would you not?',
                      'Tell us about a disagreement in a code review.'],
    stories=[dict(title='A faster orders API', situation='The orders API was slow at busy hours.',
                  task='Make it quick enough for the teams that call it.',
                  action='Added Redis caching and two PostgreSQL indexes to the orders API.',
                  result='p95 latency fell from 900 ms to 210 ms.', evidence=[LATENCY]),
             dict(title='Reports that recover', situation='Nightly reports ran as cron scripts.',
                  task='Stop a failed run from needing a person.', action='Moved the nightly reports to a queue.',
                  result='A failed run now retries by itself.', evidence=[REPORTS])],
    gaps=[dict(question='Have you run Kubernetes in production?',
               answer='No. I have packaged services with Docker and deployed them on AWS.', evidence=[DEPLOY])],
    questions_to_ask=['Which service gives the team the most trouble today?',
                      'How do you decide what to make faster?', 'What should the new person have done after three months?'])

# Each job: source, company, title, place, work mode, days since it was posted, what the posting says,
# and the ranking: score, reason, gap.
MATCHES = [
    ('Arbeitnow', 'Brindlewave', 'Backend Engineer', 'Berlin, Germany', 'hybrid', 0,
     'Brindlewave plans delivery routes for bakeries. You will build Python and FastAPI services on PostgreSQL and Redis, and run them with Docker on AWS.',
     91, 'Your stack matches line by line, and the team is in Berlin.', ''),
    ('freehire', 'Quorvanta', 'Backend Developer (Python)', 'Remote, Europe', 'remote', 1,
     'Quorvanta makes billing software for small clinics. You will design REST APIs in Python, tune PostgreSQL queries and ship with Docker. Remote within Europe.',
     88, 'Python APIs and PostgreSQL tuning, which you have done.', ''),
    ('LinkedIn', 'Mirelune', 'Backend Engineer, Data Services', 'Berlin, Germany', 'hybrid', 0,
     'Mirelune measures energy use in office buildings. You will write Python services, model data in PostgreSQL and keep a Kafka pipeline healthy.',
     86, 'Strong on Python and PostgreSQL.', 'Kafka is not in your fact sheet.'),
    ('Arbeitnow', 'Cindervale', 'Backend Engineer, Integrations', 'Berlin, Germany', 'hybrid', 1,
     'Cindervale connects warehouse software with carriers. You will build FastAPI integrations in Python, store events in PostgreSQL and handle retries in a queue.',
     84, 'Your queue and event work fits well.', ''),
    ('Himalayas', 'Plumeridge', 'Backend Engineer', 'Remote, Europe', 'remote', 2,
     'Plumeridge is a remote team building a booking tool for climbing halls. Python, FastAPI, PostgreSQL and Redis. You own features from API to deployment.',
     83, 'Close to the booking product you worked on.', ''),
    ('freehire', 'Nimbrel Health', 'Python Engineer', 'Berlin, Germany', 'hybrid', 0,
     'Nimbrel Health sends appointment reminders. You will maintain Python services, improve test coverage and look after PostgreSQL on AWS.',
     79, 'Testing and AWS are both in your background.', ''),
    ('Landing.jobs', 'Embercask', 'Python Developer', 'Lisbon, Portugal', 'hybrid', 3,
     'Embercask keeps the books of craft breweries. You will work on a Python and Django application with PostgreSQL, two days a week in the office.',
     76, 'Good Python fit.', 'The posting asks for Django.'),
    ('freehire', 'Vellumbra', 'Senior Backend Engineer', 'Berlin, Germany', 'hybrid', 2,
     'Vellumbra archives legal documents. You will lead the design of Python services, mentor two developers and set standards for PostgreSQL.',
     81, 'Your technical skills fit. The role asks you to lead.', 'No mentoring experience listed.'),
    ('Relocate.me', 'Driftquill', 'Backend Developer', 'Copenhagen, Denmark', 'onsite', 4,
     'Driftquill forecasts demand for farm shops. You will build Python APIs and scheduled jobs on AWS. We help with the move to Copenhagen.',
     74, 'Good fit, if you want to move.', 'It is an office role abroad.'),
    ('Arbeitnow', 'Ostrevia Logistics', 'API Developer', 'Amsterdam, Netherlands', 'hybrid', 2,
     'Ostrevia Logistics moves flowers across Europe. You will design partner APIs in Python and document them well. Three days a week in Amsterdam.',
     72, 'API design matches your work.', 'Relocation is needed.'),
    ('Landing.jobs', 'Solvantry', 'Backend Software Engineer', 'Remote, Europe', 'remote', 5,
     'Solvantry runs payroll checks for charities. You will write services in Go and Python, and keep PostgreSQL fast. Fully remote in Europe.',
     69, 'PostgreSQL work fits.', 'Much of the code is Go.'),
    ('Arbeitnow', 'Korvessa', 'Software Engineer, Payments', 'Berlin, Germany', 'hybrid', 4,
     'Korvessa handles payments for market stalls. You will work in Kotlin and Python on services that must never charge twice.',
     66, 'Reliability work is a plus.', 'Kotlin is new to you.'),
    ('LinkedIn', 'Hollowfen', 'Software Developer', 'Berlin, Germany', 'hybrid', 3,
     'Hollowfen builds tools for museum ticket desks. You will split your time between a PHP backend and new Python services.',
     61, 'Some Python work.', 'Half of the role is PHP.'),
    ('Himalayas', 'Talvorine', 'Platform Engineer', 'Remote, Europe', 'remote', 5,
     'Talvorine hosts websites for libraries. You will run Kubernetes clusters, write Terraform and help Python teams deploy.',
     58, 'You know Docker and AWS.', 'No Kubernetes or Terraform listed.'),
    ('WeAreDevelopers', 'Fablethorn', 'Full Stack Engineer', 'Berlin, Germany', 'hybrid', 6,
     'Fablethorn makes a reading app for schools. You will build screens in React and endpoints in Node.js, with some PostgreSQL.',
     52, 'The database part fits.', 'React and Node.js are the main work.'),
    ('Remote OK', 'Larkspindle', 'DevOps Engineer', 'Remote, Europe', 'remote', 6,
     'Larkspindle streams weather data. You will own our Kubernetes setup, on-call rota and build pipelines.',
     40, 'A different kind of role.', 'Mostly operations work.'),
]
# The technologies a source tags a job with.
SKILLS_TAGGED = {'Talvorine': ['Python', 'Docker', 'AWS'], 'Fablethorn': ['PostgreSQL']}
# The same vacancy, seen on a second source as well.
ALSO_ON = ('Cindervale', 'LinkedIn')
SAVED = ('Brindlewave', 'Quorvanta', 'Plumeridge')

# Each application: company, title, days since applying, status, days since the last contact (None: none yet), note,
# rejection stage and reason, and the job it came from as source, place, work mode and posting (None: typed in by hand).
APPLICATIONS = [
    ('Vantreska', 'Backend Engineer', 0, 'Applied', None, 'Sent this morning.', None,
     ('freehire', 'Berlin, Germany', 'hybrid',
      'Vantreska books repair visits for bicycle shops. The backend is Python and FastAPI, the data sits in PostgreSQL.')),
    ('Cresthollow', 'API Developer', 1, 'Applied', None, 'They reply within two weeks.', None,
     ('Landing.jobs', 'Amsterdam, Netherlands', 'hybrid',
      'Cresthollow lets museums sell timed tickets. You would own the public API: Python, PostgreSQL and clear documentation.')),
    ('Marlowick', 'Software Engineer', 3, 'Applied', None, 'Remote team, written interviews.', None,
     ('Himalayas', 'Remote, Europe', 'remote',
      'Marlowick is remote first and builds tools for choir directors. Expect Python services, Redis caches and small releases.')),
    ('Thornquist Analytics', 'Backend Developer', 9, 'Screening', 1, 'Recruiter call is booked.', None,
     ('Arbeitnow', 'Berlin, Germany', 'hybrid',
      'Thornquist Analytics turns sensor readings from greenhouses into reports. Python jobs, PostgreSQL and AWS.')),
    ('Gildersea Health', 'Python Backend Engineer', 12, 'Applied', None, 'Sent through the company form.', None,
     ('LinkedIn', 'Berlin, Germany', 'hybrid',
      'Gildersea Health schedules home care visits. You will keep FastAPI services reliable and the PostgreSQL schema tidy.')),
    ('Wrenmoor Systems', 'Backend Engineer', 20, 'Interview', 2, 'Technical interview is booked. Revise queue design.', None,
     ('freehire', 'Berlin, Germany', 'hybrid',
      'Wrenmoor Systems runs the order services that several teams depend on. You will build APIs with Python and FastAPI, '
      'keep PostgreSQL queries fast, add caching with Redis and deploy with Docker on AWS. Some Kubernetes is welcome.')),
    ('Aldermint', 'Platform Engineer', 25, 'Interview', 6, 'Second round done. Waiting for a date.', None,
     ('Himalayas', 'Remote, Europe', 'remote',
      'Aldermint hosts internal tools for architects. The platform group writes Python, runs Docker and watches AWS costs.')),
    ('Kettlemoor', 'Python Developer', 30, 'Rejected', 21, '', ('cv_screen', 'The role was filled inside the company.'),
     ('Arbeitnow', 'Berlin, Germany', 'hybrid',
      'Kettlemoor sells software to tea importers. A Python developer maintains their stock and customs modules.')),
    ('Sablecourt', 'Senior Backend Engineer', 38, 'Rejected', 17, 'Kind feedback after the interview.',
     ('after_interview', 'They wanted more Kubernetes experience.'),
     ('LinkedIn', 'Berlin, Germany', 'hybrid',
      'Sablecourt plans court and pool bookings for sports clubs. Senior role on Python services running on Kubernetes.')),
    ('Olmbury Labs', 'Backend Developer', 45, 'Offer', 2, 'Offer received. Answer by the end of the week.', None, None),
    ('Ravensholm', 'Software Engineer', 50, 'No response', None, 'Found on their own careers page.', None, None),
    ('Juniperwick', 'Backend Developer', 64, 'Applied', None, 'No answer so far.', None,
     ('Relocate.me', 'Copenhagen, Denmark', 'onsite',
      'Juniperwick tracks seed orders for plant nurseries. Python APIs on AWS, with help for people who move to Copenhagen.')),
]

# Interview rounds: company, name, days from today, time.
ROUNDS = [
    ('Olmbury Labs', 'Recruiter screen', -35, '10:00'), ('Olmbury Labs', 'Technical interview', -28, '14:00'),
    ('Olmbury Labs', 'Final round', -16, '11:00'), ('Sablecourt', 'Technical interview', -24, '15:00'),
    ('Aldermint', 'Recruiter screen', -18, '09:30'), ('Aldermint', 'System design round', -6, '13:00'),
    ('Wrenmoor Systems', 'Recruiter screen', -9, '11:00'), ('Wrenmoor Systems', 'Technical interview', 2, '14:00'),
    ('Thornquist Analytics', 'Recruiter call', 1, '11:00'),
]


def coding(summary, pattern, recognise, hints, brute, steps, solution, walkthrough, complexity, mistakes, variations,
           say_it, key_points, remember, recall):
    return dict(summary=summary, pattern=pattern, recognise=recognise, hints=hints, brute_force=brute, steps=steps,
                solution=solution, walkthrough=walkthrough, complexity=dict(zip(('time', 'space', 'why'), complexity)),
                mistakes=mistakes, variations=variations, say_it=say_it, key_points=key_points, remember=remember, recall=recall)


def topic(one_liner, why, sections, flow, example, tradeoffs, mistakes, questions, terms, key_points, remember, recall):
    def rows(names, values):
        return [dict(zip(names, value)) for value in values]

    return dict(one_liner=one_liner, why=why, sections=rows(('heading', 'body'), sections), flow=rows(('step', 'detail'), flow),
                example=dict(zip(('title', 'body', 'code'), example)), tradeoffs=rows(('option', 'good', 'cost'), tradeoffs),
                mistakes=mistakes, questions=rows(('q', 'a'), questions), terms=rows(('term', 'meaning'), terms),
                key_points=key_points, remember=remember, recall=recall)


LESSONS = {
    'lc-two-sum': coding(
        'Find the positions of two numbers that add up to a target. Example: [2, 7, 11] with target 9 gives [0, 1].',
        'Hash map of seen values', 'You look for a pair, and each number tells you which partner it needs.',
        ['For one number, which other number would finish the sum?', 'How can you find that number without a second loop?',
         'Remember each number and its position as you go.'],
        'Try every pair. The time grows with the square of the list length.',
        ['Keep a map from number to position.', 'For each number, look up target minus the number.',
         'If it is there, return both positions. If not, store the number.'],
        'def two_sum(numbers, target):\n    seen = {}\n    for index, number in enumerate(numbers):\n'
        '        if target - number in seen:\n            return [seen[target - number], index]\n        seen[number] = index',
        '2 needs 7: not seen, store 2. 7 needs 2: seen at 0, return [0, 1].',
        ('O(n)', 'O(n)', 'Each number is looked up once and stored once.'),
        ['Storing before looking up, which pairs a number with itself.', 'Returning the numbers instead of their positions.'],
        ['Sorted input: use one pointer at each end.', 'All pairs: collect them instead of returning the first.'],
        'As I read the list I remember what I have seen, and ask whether the partner of this number is already there.',
        ['Look up before you store.', 'A map turns a search into one step.', 'One pass is enough.'],
        'Ask for the partner, not for the pair.',
        ['What do you store in the map?', 'Why look up first?', 'What does one pass cost?']),
    'lc-contains-duplicate': coding(
        'Say whether any number appears twice. Example: [1, 4, 1] gives True.', 'Set of seen values',
        'The question is only whether you have seen a value before.',
        ['What must you remember as you read?', 'Order does not matter.', 'A set answers "seen before?" in one step.'],
        'Compare every pair. The time grows with the square of the list length.',
        ['Start with an empty set.', 'If the number is in the set, return True.', 'Otherwise add it, and return False at the end.'],
        'def contains_duplicate(numbers):\n    seen = set()\n    for number in numbers:\n        if number in seen:\n'
        '            return True\n        seen.add(number)\n    return False',
        '1: new. 4: new. 1: already there, return True.',
        ('O(n)', 'O(n)', 'Each number is checked and added once.'),
        ['Using a list, which makes each check slow.', 'Returning False inside the loop.'],
        ['No extra memory: sort first, then compare neighbours.', 'Within k places: keep only the last k values.'],
        'I keep a set of what I have seen and stop at the first repeat.',
        ['A set checks membership quickly.', 'Stop at the first repeat.', 'Sorting trades time for memory.'],
        'Seen it? Then you are done.', ['Why a set and not a list?', 'What is the memory cost?', 'How does sorting help?']),
    'lc-valid-anagram': coding(
        'Say whether two words use the same letters the same number of times. Example: "listen" and "silent" give True.',
        'Counting letters', 'Two things are equal when their counts are equal, whatever the order.',
        ['Does the order of the letters matter?', 'Compare the lengths first.', 'Count each letter in both words.'],
        'Sort both words and compare them. Simple, and a little slower.',
        ['Return False if the lengths differ.', 'Count the letters of each word.', 'Compare the two counts.'],
        'from collections import Counter\n\ndef is_anagram(first, second):\n    return Counter(first) == Counter(second)',
        'listen and silent both hold one each of e, i, l, n, s, t.',
        ('O(n)', 'O(1)', 'Each letter is counted once, and the alphabet has a fixed size.'),
        ['Forgetting that "aab" and "ab" differ.', 'Ignoring upper case when the task asks for it.'],
        ['Unicode text: the count still works with a map.', 'Very long input: count in one pass and subtract.'],
        'I count the letters of both words and compare the counts.',
        ['Counts ignore order.', 'Sorting also works.', 'Check what counts as a letter.'],
        'Same counts, same letters.', ['What do you compare?', 'Why is the memory constant?', 'What does sorting cost?']),
    'lc-group-anagrams': coding(
        'Put words that are anagrams of each other into one group. Example: ["tea", "ate", "bat"] gives [["tea", "ate"], ["bat"]].',
        'Group by a shared key', 'Items belong together when some simple form of them is the same.',
        ['What do two anagrams have in common?', 'Sorted letters are the same for both.', 'Use that as a key in a map.'],
        'Compare each word with each group. It repeats the same work again and again.',
        ['Make a map from key to list.', 'Use the sorted letters of a word as its key.', 'Return the lists.'],
        'from collections import defaultdict\n\ndef group_anagrams(words):\n    groups = defaultdict(list)\n'
        '    for word in words:\n        groups["".join(sorted(word))].append(word)\n    return list(groups.values())',
        'tea and ate both give the key aet; bat gives abt.',
        ('O(n k log k)', 'O(n k)', 'Each of n words of length k is sorted once.'),
        ['Using a list as a map key.', 'Losing words that appear twice.'],
        ['Use letter counts as the key to avoid sorting.', 'Return only the largest group.'],
        'I give each word a key that all its anagrams share, and group by that key.',
        ['Choose a good key.', 'A map of lists groups in one pass.', 'Keys must not change.'],
        'Same key, same family.', ['What is the key?', 'What is another possible key?', 'What does sorting cost here?']),
    'sd-system-design-interview-framework': topic(
        'A fixed order of steps for a design question.', 'It keeps you calm and shows the interviewer how you think.',
        [('Ask first', 'Find out what the system must do, how many people use it and what may be slow.'),
         ('Draw the parts', 'Show the client, the service and the store. Then follow one request through them.'),
         ('Go deep once', 'Pick the hardest part and explain its choices.')],
        [('Scope', 'Agree on two or three features.'), ('Size', 'Estimate requests and storage.'),
         ('Design', 'Draw it, then improve the weakest part.')],
        ('A link shortener', 'Start with create and follow. Reads are far more common than writes, so cache them.', ''),
        [('Start simple', 'Easy to explain.', 'You must add scale later.'),
         ('Start big', 'Shows range.', 'Hard to defend in the time you have.')],
        ['Drawing before asking.', 'Naming tools without saying why.'],
        [('What do you ask first?', 'What the system must do.'), ('Why estimate?', 'The size decides the design.'),
         ('How much detail?', 'One part in depth.'), ('What if you are stuck?', 'Say so, and compare two options.'),
         ('How do you end?', 'Name the limits of your design.')],
        [('Throughput', 'How many requests each second.'), ('Latency', 'How long one request takes.'),
         ('Bottleneck', 'The part that limits the whole.')],
        ['Ask before you draw.', 'Say why for each choice.', 'End with the limits.'], 'Questions, numbers, boxes, depth.',
        ['What are the four steps?', 'Why estimate the size?', 'How do you finish?']),
    'bc-tell-me-about-yourself-software-engineer': topic(
        'A short story: where you are, what you did, what you want next.',
        'It opens most interviews and sets what they ask about.',
        [('Now', 'Your role and what you work on, in two sentences.'), ('Before', 'One result with a number.'),
         ('Next', 'Why this role is the step you want.')],
        [('Now', 'Name the role and the stack.'), ('Proof', 'Tell one result.'), ('Link', 'Connect it to their work.')],
        ('A backend developer', 'I build Python services. I brought one API from 900 ms to 210 ms, and I want to work on '
         'services that more people depend on.', ''),
        [('Short answer', 'Leaves room for questions.', 'You must choose what to leave out.'),
         ('Long answer', 'Covers everything.', 'The listener stops following.')],
        ['Reading your CV aloud.', 'Giving no reason for this role.'],
        [('How long?', 'About 90 seconds.'), ('Start where?', 'With today.'), ('Mention hobbies?', 'Only if they help.'),
         ('Use numbers?', 'One or two.'), ('How to end?', 'With why you are here.')],
        [('Hook', 'The part that makes them ask more.'), ('Stack', 'The technologies you work with.'),
         ('Result', 'What changed because of your work.')],
        ['Now, before, next.', 'One result with a number.', 'End on their role.'], 'Three parts, ninety seconds.',
        ['What are the three parts?', 'How long should it be?', 'How does it end?']),
    'bc-star-method-behavioral-interview': topic(
        'Situation, task, action, result: a shape for stories about your work.',
        'It keeps a story short and shows what you did yourself.',
        [('Situation and task', 'Two sentences on the problem and your job in it.'),
         ('Action', 'What you did, step by step. Say "I", not "we".'), ('Result', 'What changed, with a number if you have one.')],
        [('Set the scene', 'Where and when.'), ('Act', 'Your own choices.'), ('Close', 'The result and what you learned.')],
        ('Failed reports', 'Reports failed at night. I moved them to a queue, and failed runs now retry by themselves.', ''),
        [('Prepared stories', 'You stay clear under pressure.', 'They can sound learned by heart.'),
         ('Free answers', 'Sound natural.', 'Easy to wander.')],
        ['Spending most of the time on the situation.', 'Leaving out the result.'],
        [('Which part is longest?', 'The action.'), ('No number?', 'Say what people could do afterwards.'),
         ('A failure story?', 'Say what you changed next time.'), ('How many stories?', 'About five cover most questions.'),
         ('How long?', 'Two minutes at most.')],
        [('Behavioural question', 'A question about something you really did.'), ('Outcome', 'What happened in the end.'),
         ('Follow-up', 'The next question about your story.')],
        ['Most time on the action.', 'Say what you did yourself.', 'Always give the result.'], 'No result, no story.',
        ['What do the four letters mean?', 'Where goes most of the time?', 'How many stories do you need?']),
}
# What has been learned: item, then each review as (days ago, rating).
PRACTICE = [('lc-two-sum', [(6, 'good'), (3, 'good')]), ('lc-contains-duplicate', [(2, 'good')]),
            ('lc-valid-anagram', [(1, 'hard')]), ('bc-tell-me-about-yourself-software-engineer', [(0, 'good')])]

# News headlines: the section, then title, source, topic.
TOP_STORIES = [('A small database that fits in one file, explained', 'Example Weekly', 412, 96),
               ('What we learned from a year of on-call', 'Example Engineering', 288, 141),
               ('Reading a query plan without guessing', 'Example Data Blog', 215, 57),
               ('Why our team writes fewer, better tests', 'Example Weekly', 164, 73)]
STACK_POSTS = [('Faster startup for web services in Python', 'Example Python Notes', 'Python'),
               ('Three indexes you may not need', 'Example Data Blog', 'PostgreSQL'),
               ('Smaller container images, step by step', 'Example Engineering', 'Docker'),
               ('Background jobs that survive a restart', 'Example Python Notes', 'Python'),
               ('Reviewing code that an assistant wrote', 'Example Weekly', 'AI')]


def posting_url(company):
    return 'https://example.com/jobs/' + re.sub(r'\W+', '-', company.lower())


def build(folder):
    from fastapi.testclient import TestClient

    from next_chapter import prep
    from next_chapter.applications import application_workflow, tracking
    from next_chapter.daily.daily import daily_content
    from next_chapter.daily.online_reading import ReadingCache
    from next_chapter.jobs import job_search, location
    from next_chapter.jobs.role import read_role
    from next_chapter.materials import preparations
    from next_chapter.online_io import write_json
    from next_chapter.web.app import create_app

    paths = data_paths(folder)
    if job_search.CAREER != paths['JOB_CAREER_WORKSPACE']:
        raise RuntimeError('next_chapter was loaded before the folder was set. Run this script on its own.')
    app = create_app(paths['TRACKER_DATABASE'], paths['TRACKER_CALENDAR'])
    client = TestClient(app, base_url='http://localhost')  # The app in this process: no server and no port.
    radar, store, workflow = app.state.job_radar, app.state.preparations, app.state.application_workflow
    instant = location.local_time()
    today = instant.date()

    def day(ago):
        return (today - timedelta(days=ago)).isoformat()

    def send(method, url, body):
        response = client.request(method, url, json=body)
        if response.status_code >= 300:
            raise RuntimeError(f'{method} {url}: {response.status_code} {response.text}')
        return response.json()

    send('PUT', '/api/role', ROLE)
    send('PUT', '/api/location', LOCATION)
    send('PUT', '/api/profile', PROFILE)
    send('PUT', '/api/writing-rules', dict(rules='Write short sentences. Name the result of the work.',
                                           never_use=['passionate', 'rockstar']))
    send('PUT', '/api/connect/pitch', dict(pitch='I build Python services and care about clear APIs.'))
    send('PUT', '/api/fact-sheet', dict(text=fact_sheet(today.year)))
    # Paused, so that the app reads no job site on its own and the invented list stays as it is.
    send('PUT', '/api/jobs/settings', dict(enabled=False, daily_time='08:00'))
    send('PUT', '/api/setup', dict(finished=True))

    # Jobs. Each is stored with the clock set to the day the app would have found it.
    def ingest(source, company, title, place, mode, posted, description):
        found = instant - timedelta(days=posted)
        real_now, job_search.now = job_search.now, found.isoformat
        try:
            radar.ingest([dict(title=title, company=company, location=place, work_mode=mode, description=description,
                               url=posting_url(company), date=(found - timedelta(minutes=30)).isoformat(),
                               skills=SKILLS_TAGGED.get(company, []))], source)
        finally:
            job_search.now = real_now

    for source, company, title, place, mode, posted, description, *_ in MATCHES:
        ingest(source, company, title, place, mode, posted, description)
        if company == ALSO_ON[0]:
            ingest(ALSO_ON[1], company, title, place, mode, posted, description)
    for company, title, ago, *_, job in APPLICATIONS:
        if job:
            source, place, mode, description = job
            ingest(source, company, title, place, mode, ago + 2, description)

    verdicts = {company: dict(score=score, reason=reason, gaps=[gap] if gap else [],
                              eligibility_note='Open to you without a visa.')
                for _, company, *_, score, reason, gap in MATCHES}
    verdicts |= {company: dict(score=92 - 3 * number, reason='Python services with your database.', gaps=[],
                               eligibility_note='Open to you without a visa.')
                 for number, (company, *_, job) in enumerate(APPLICATIONS) if job}
    # The two with stored materials show the same score there as in the list.
    verdicts['Wrenmoor Systems']['score'], verdicts['Gildersea Health']['score'] = 84, 79
    job_search.evaluate_with_claude = lambda profile, jobs, career: {job['id']: verdicts[job['company']] for job in jobs}
    radar.evaluate_candidates(limit=len(verdicts))
    jobs = {job['company']: job['id'] for job in radar.jobs()}
    for company in SAVED:
        send('PATCH', f'/api/jobs/{jobs[company]}', dict(disposition='saved'))
    for source in job_search.active_sources():
        radar.health(source, 'ok', 'Read without problems.')

    # Application materials, made before the application is recorded, so that it keeps them.
    reply, notes = {}, []

    def draft_reply(prompt, schema, career=None):
        if schema is preparations.AUDIT_SCHEMA:
            return dict(approved=True, issues=[], edits=[], assessment_notes=list(notes))
        return copy.deepcopy(reply)

    preparations.codex_json = draft_reply
    store.start_thread = lambda target, argument: target(argument)  # One after the other, in this thread.

    def write(company, kind, answer, question=''):
        reply.clear()
        reply.update(answer)
        task = store.enqueue(jobs[company], kind, question)
        with store.connect() as conn:
            row = conn.execute('SELECT status,error,result FROM preparation_tasks WHERE id=?', (task,)).fetchone()
        if row['status'] != 'done':
            raise RuntimeError(f"The {kind} for {company} was not saved: {row['error'] or row['result']}")

    strong = assessment(84, ['Python and FastAPI in daily work.', 'A measured speed-up of a busy API.',
                             'Has run services on AWS.'], ['No Kubernetes in your fact sheet.'])
    cv = resume('Backend Developer | Python, FastAPI, PostgreSQL',
                'Backend developer with five years of experience building Python services. Works mainly with FastAPI and '
                'PostgreSQL, and deploys with Docker on AWS. Measures before changing things. Likes clear APIs, useful '
                'tests and background jobs that recover on their own when something fails along the way.', today.year)
    message = ('Hello, I’m applying for the Backend Engineer role. I cut p95 latency of an orders API from 900 ms to '
               '210 ms. Who would be the right person to talk to about the team?')
    notes[:] = ['Every number in this draft is in your fact sheet.',
                'The posting welcomes some Kubernetes. Your fact sheet has none, so the résumé claims none.']
    write('Wrenmoor Systems', 'resume', draft(strong, resume=cv, outreach_message=message,
                                             connection_note='I’m applying for the Backend Engineer role. Could we chat?'))
    notes[:] = ['The letter claims nothing beyond your fact sheet.']
    write('Wrenmoor Systems', 'cover_letter', draft(strong, letter=LETTER))
    notes[:] = []
    for question, text in ANSWERS:
        write('Wrenmoor Systems', 'answer', draft(strong, answer=text), question)
    write('Gildersea Health', 'resume', draft(assessment(79, ['Python services on PostgreSQL.'], ['No health-care work yet.']),
                                             resume=cv))

    # Applications. No interview pack is written on its own while they are recorded.
    write_pack, workflow.enqueue_pack = workflow.enqueue_pack, lambda *args, **kwargs: None
    applications = {}
    for company, title, ago, status, contact_ago, note, rejection, job in APPLICATIONS:
        fields = dict(company=company, role=title, job_url='', date_applied=day(ago), status=status,
                      last_contact_date='' if contact_ago is None else day(contact_ago), note=note)
        if rejection:
            fields.update(rejection_stage=rejection[0], rejection_reason=rejection[1])
        if job:
            number = send('POST', f'/api/jobs/{jobs[company]}/applied', dict(date_applied=day(ago)))['application_id']
            fields['job_url'] = posting_url(company)
            send('PUT', f'/api/applications/{number}', fields)
        else:
            number = send('POST', '/api/applications', fields)['id']
        applications[company] = number
    workflow.enqueue_pack = write_pack

    for company, name, offset, at in ROUNDS:
        send('POST', '/api/activities', dict(kind='interview', name=name, date=day(-offset), time=at,
                                             application_id=applications[company]))

    def pack_reply(prompt, *args, **kwargs):
        def words(text):
            return set(re.findall(r'\w+', text.casefold()))

        claims = json.loads(prompt.split('DATA:\n')[-1])['cv_claims']
        lines = [line.removeprefix('- ') for line in fact_sheet(today.year).splitlines() if line and not line.startswith(('# ', '## '))]
        return copy.deepcopy(PACK) | {'claims': [dict(index=claim['index'], note='', evidence=[
            max(lines, key=lambda line: len(words(line) & words(claim['text'])))]) for claim in claims]}

    application_workflow.codex_json = pack_reply
    pack = workflow.enqueue_pack(applications['Wrenmoor Systems'], launch=False)['id']
    workflow.run_pack(pack)
    saved_pack = workflow.packs(applications['Wrenmoor Systems'])[0]
    if saved_pack['status'] != 'ready':
        raise RuntimeError('The interview pack was not saved: ' + saved_pack['error'])

    # Contacts for Connect: an old invitation, an accepted one, a reply and one sent today.
    def contact(name, company, ago):
        return send('POST', '/api/activities', dict(kind='networking', name=name, date=day(ago), platform='LinkedIn',
                                                    application_id=applications[company]))['id']

    contact('Jordan Pike', 'Gildersea Health', 9)
    send('PUT', f"/api/connect/people/{contact('Mina Carrow', 'Wrenmoor Systems', 1)}", dict(stage='connected'))
    send('PUT', f"/api/connect/people/{contact('Noor Castell', 'Thornquist Analytics', 3)}", dict(stage='replied'))
    send('POST', '/api/connect/people', dict(name='Sasha Oren', company='Mirelune', audience='engineer'))
    for name, ago, extra in (('Valid Anagram', 0, dict(kind='leetcode', difficulty='Easy', topic='Arrays')),
                             ('Two Sum', 3, dict(kind='leetcode', difficulty='Easy', topic='Arrays')),
                             ('Contains Duplicate', 2, dict(kind='leetcode', difficulty='Easy', topic='Arrays')),
                             ('Design a link shortener', 1, dict(kind='system_design', confidence=3))):
        send('POST', '/api/activities', dict(name=name, date=day(ago), **extra))

    # The calendar: three past weeks and this one.
    events = []

    def event(date, hour, title, category=''):
        start = datetime.combine(date, time(hour))
        events.append(dict(id=f'demo-{len(events)}', title=title, start=start.isoformat(),
                           end=(start + timedelta(hours=1)).isoformat(), category=category))

    first = today - timedelta(days=today.weekday() + 21)
    for offset in range(28):
        date = first + timedelta(days=offset)
        if date == today or date.weekday() > 4:
            continue
        event(date, 9, 'Coding practice', 'practice')
        event(date, 11, 'Send one application' if date.weekday() % 2 == 0 else 'Message two people')
        if date.weekday() in (1, 3):
            event(date, 18, 'Gym', 'gym')
    event(today, 9, 'Coding practice: two problems', 'practice')
    event(today, 11, 'Follow up with Gildersea Health')
    event(today, 15, 'Prepare the Wrenmoor interview')
    event(today, 18, 'Gym', 'gym')
    write_json(paths['TRACKER_CALENDAR'], events)
    with store.connect() as conn:
        tracking.sync_calendar(conn, paths['TRACKER_CALENDAR'])
        tasks = conn.execute('SELECT key,day FROM tasks ORDER BY day,start').fetchall()
    past = [task for task in tasks if task['day'] < today.isoformat()]
    done = [task for number, task in enumerate(past) if number % 5 != 4]
    done += [task for task in tasks if task['day'] == today.isoformat()][:1]
    for task in done:
        send('PATCH', f"/api/tasks/{task['key']}", dict(done=True))
    for text in ('Answer Olmbury Labs before the end of the week.', 'Read about queues before the Wrenmoor interview.'):
        send('POST', f'/api/daily-notes/{today.isoformat()}/items', dict(text=text))

    # Prep: lessons for what was learned and for what comes next, so that opening one asks no AI tool.
    writer = app.state.prep_writer
    for item, lesson in LESSONS.items():
        writer.generator = lambda *args, lesson=lesson, **kwargs: copy.deepcopy(lesson)
        with writer.connect() as conn:
            with conn:
                prep.queue_lesson(conn, item)
        writer.write(item)
    intervals = prep.load_curriculum(prep.CURRICULUM_PATH)[0]['intervals']
    with writer.connect() as conn:
        for item, reviews in PRACTICE:
            progress = None
            for ago, rating in reviews:
                with conn:
                    progress = prep.save_rating(conn, item, progress, rating, today - timedelta(days=ago), intervals)

    # The CV as a PDF, drawn by the app's own renderer.
    store.render(paths['JOB_CAREER_WORKSPACE'] / 'cv.pdf', 'resume', dict(resume=cv), PROFILE)

    # Today's quote and news, so that the first visit of the day asks no other site.
    ReadingCache(folder / 'reading-cache.json', quote_fetcher=lambda: daily_content(today)['quote']).get(today=today)

    def published(hours):
        return (instant - timedelta(hours=hours)).isoformat()

    top = [dict(title=title, url=f'https://example.com/news/top-{number}', source=source, published=published(3 + number * 4),
                points=points, comments=comments, discussion=None)
           for number, (title, source, points, comments) in enumerate(TOP_STORIES)]
    stack = [dict(title=title, url=f'https://example.com/news/post-{number}', source=source, topic=topic_name,
                  published=published(8 + number * 20))
             for number, (title, source, topic_name) in enumerate(STACK_POSTS)]
    with store.connect() as conn:
        role = read_role(conn)
    write_json(folder / 'news-cache.json', dict(
        attempted_date=today.isoformat(), fetched_at=instant.isoformat(),
        chosen_for=dict(role=role['role'], technologies=role['technologies']),
        sections={name: dict(items=items, fetched_at=instant.isoformat() if items else None, error=None, note=None)
                  for name, items in (('top', top), ('stack', stack), ('watch', []))}))


def main():
    parser = argparse.ArgumentParser(description='Fill an empty folder with an invented job search.')
    parser.add_argument('folder', type=Path, help='a new or empty folder outside the repository')
    folder = parser.parse_args().folder.expanduser().resolve()
    # Before anything is listed or made. samefile, not the text: macOS also takes the path in other capitals.
    repository = Path(__file__).resolve().parents[1]
    if any(place.exists() and place.samefile(repository) for place in (folder, *folder.parents)):
        sys.exit(f'{folder} is in the repository, so nothing was changed. Give a folder outside it.')
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        sys.exit(f'{folder} is not an empty folder, so nothing was changed. Give a new or empty folder.')
    if not folder.parent.is_dir():
        sys.exit(f'{folder.parent} does not exist, so nothing was changed.')
    folder.mkdir(exist_ok=True)
    paths = data_paths(folder)
    # Set before next_chapter is loaded, and over whatever the shell has: real data must stay out of reach.
    os.environ.update({name: str(path) for name, path in paths.items()}, PYTHONDONTWRITEBYTECODE='1')
    build(folder)
    command = ' '.join(f'{name}={shlex.quote(str(path))}' for name, path in paths.items())
    print(f'The demo data is in {folder}\nStart the app on it with:\n\n'
          f'{command} {shlex.quote(sys.executable)} -m next_chapter\n\n'
          'The daily job search is paused in this data. The quote, the news and the dates are for today, '
          'so build a new folder on the day you take screenshots. If port 5055 is taken, put PORT=5057 first.')


if __name__ == '__main__':
    main()
